"""HTTP routes.

/v1/hooks/*            called by the peg's post-save hook, signed (hook_auth);
                       the saved row is read back from Workpeg (workpeg_rows)
/v1/workpeg/permission Workpeg's signed inbound-permission callback
/ical/<token>.ics      the export feed one booking site imports
/healthz               for the host's health check
"""
import json
import logging
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app import config, domain, hook_auth, ical, store, workpeg_inbound, workpeg_rows
from app.db import Database
from app.domain import BookingError
from app.store import Conflict
from app.worker import FeedError, Worker, check_url

logging.basicConfig(level=logging.INFO)
MAX_BODY = 64 * 1024
KEY = re.compile(r"^[A-Za-z0-9:_\-.]{1,120}$")

db = Database(config.DATABASE_URL)
worker = Worker(db)


@asynccontextmanager
async def lifespan(app):
    if config.RUN_WORKER:
        worker.start()
    yield


app = FastAPI(title="StaySync channel sync", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


def problem(status, detail):
    return JSONResponse({"detail": detail}, status_code=status)


async def signed_body(request):
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise BookingError("Request too large.")
    business = hook_auth.verify(db, request.headers, raw)
    body = json.loads(raw)
    if not isinstance(body, dict):
        raise BookingError("Body must be a JSON object.")
    return business, body


async def saved(request, kind):
    """The business, row id and row data of a signed hook call, the data
    read from Workpeg itself: the call's body only names the row."""
    business, body = await signed_body(request)
    table, row_id = body.get("table"), body.get("row_id")
    if not isinstance(table, str) or not isinstance(row_id, str):
        raise BookingError("Say which table and row were saved.")
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    data = workpeg_rows.saved_row(business, table, row_id, token, kind)
    # Workpeg may hold null for an empty column; the rules below want text.
    return business, row_id, {k: ("" if v is None else v) for k, v in data.items()}


def text(body, name, limit, required=True):
    value = body.get(name, "")
    if not isinstance(value, str):
        raise BookingError(f"{name} must be text.")
    value = value.strip()
    if required and not value:
        raise BookingError(f"{name} is required.")
    if len(value) > limit:
        raise BookingError(f"{name} is too long.")
    return value


def key(body, name):
    value = text(body, name, 120)
    if not KEY.fullmatch(value):
        raise BookingError(f"{name} is not a valid key.")
    return value


@app.exception_handler(BookingError)
async def booking_error(request, exc):
    return problem(422, str(exc))


@app.exception_handler(Conflict)
async def conflict(request, exc):
    return problem(409, str(exc))


@app.exception_handler(workpeg_rows.NotConfirmed)
async def not_confirmed(request, exc):
    return problem(403, str(exc))


@app.exception_handler(hook_auth.Unauthorized)
async def unauthorized(request, exc):
    return problem(401, str(exc))


@app.get("/healthz")
def healthz():
    with db.transaction() as tx:
        tx.one("SELECT 1 AS ok")
    return {"status": "ok"}


@app.post("/v1/hooks/room")
async def hook_room(request: Request):
    business, row_id, data = await saved(request, "room")
    room = {"room_key": row_id,
            "code": text(data, "code", 40),
            "name": text(data, "name", 120),
            "active": data.get("active") is not False}
    with db.transaction() as tx:
        store.upsert_room(tx, business, room)
    return {"ok": True}


@app.post("/v1/hooks/channel")
async def hook_channel(request: Request):
    business, row_id, data = await saved(request, "channel")
    source = text(data, "source", 40)
    if source not in domain.CHANNEL_SOURCES:
        raise BookingError("Choose which booking site this calendar is from.")
    url = text(data, "import_url", 2000)
    try:
        check_url(url)
    except FeedError as exc:
        raise BookingError(str(exc)) from None
    channel = {"channel_key": row_id,
               "room_key": key(data, "room_key"),
               "source": source, "import_url": url,
               "active": data.get("active") is not False}
    with db.transaction() as tx:
        token = store.upsert_channel(tx, business, channel)
    worker.wake.set()                  # read the new calendar now
    return {"export_url": f"{config.PUBLIC_URL}/ical/{token}.ics"}


@app.post("/v1/hooks/reservation")
async def hook_reservation(request: Request):
    business, row_id, data = await saved(request, "reservation")
    if not text(data, "reservation_key", 120, required=False):
        data["reservation_key"] = f"desk:{row_id}"
    res = {"reservation_key": key(data, "reservation_key"),
           "room_key": key(data, "room_key"),
           "check_in": text(data, "check_in", 10),
           "check_out": text(data, "check_out", 10),
           "status": text(data, "status", 20, required=False) or "confirmed",
           "source": text(data, "source", 40, required=False) or "phone",
           "external_id": text(data, "external_id", 500, required=False)}
    room = None
    if text(data, "room_code", 40, required=False):
        room = {"code": text(data, "room_code", 40),
                "name": text(data, "room_name", 120, required=False) or text(data, "room_code", 40),
                "active": True}
    with db.transaction() as tx:
        status = store.record(tx, business, res, room)
    worker.wake.set()                  # push any waiting rows soon
    return {"status": status}


@app.post("/v1/workpeg/permission")
async def permission_callback(request: Request):
    raw = await request.body()
    if len(raw) > workpeg_inbound.MAX_CALLBACK:
        return problem(413, "Too large.")
    try:
        event, delivery, body = workpeg_inbound.verify_callback(request.headers, raw)
        result = workpeg_inbound.handle_callback(db, event, delivery, body)
    except workpeg_inbound.BadCallback as exc:
        return problem(400, str(exc))
    worker.wake.set()
    return {"result": result}


@app.get("/ical/{token}.ics")
def export_feed(token: str):
    if not re.fullmatch(r"[A-Za-z0-9_\-]{16,64}", token):
        return Response(status_code=404)
    with db.transaction() as tx:
        found = store.feed(tx, token)
    if found is None:
        return Response(status_code=404)
    name, blocks = found
    return Response(ical.render(name, blocks),
                    media_type="text/calendar; charset=utf-8",
                    headers={"Cache-Control": "no-store"})
