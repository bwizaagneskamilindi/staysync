"""HTTP API used by the Workpeg save hook and booking-channel adapters."""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
from contextlib import asynccontextmanager

import requests
from fastapi import FastAPI, HTTPException, Request
from psycopg import errors
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .auth import (
    decrypt_derived_key, encrypt_derived_key, key_digest,
    valid_derived_key, verify_signature,
)
from .domain import validate_booking
from .outbox import deliver_batch
from .permissions import confirm_inbound_key, verify_callback
from .store import (
    LegacyImportRequired, enqueue_workpeg_row, lock_channel_booking,
    save_channel_reservation, save_workpeg_rooms, save_workpeg_snapshot,
)

logger = logging.getLogger("staysync.api")

WORKPEG_API = "https://api.workpeg.com"
WORKPEG_NAMESPACE = "staysync"
WORKPEG_SIGNING_LABEL = "staysync-bookings-v1"
ADMIN_TOKEN = os.environ.get("STAYSYNC_ADMIN_TOKEN", "")
DATABASE_URL = os.environ.get("DATABASE_URL", "")
SOURCE_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")


def make_pool():
    if not DATABASE_URL:
        raise RuntimeError("Set DATABASE_URL to the shared PostgreSQL database.")
    if len(ADMIN_TOKEN) < 32:
        raise RuntimeError("Set STAYSYNC_ADMIN_TOKEN to a random value of at least 32 characters.")
    try:
        from cryptography.fernet import Fernet

        Fernet(os.environ.get("STAYSYNC_ENCRYPTION_KEY", "").encode("ascii"))
    except (ImportError, ValueError, UnicodeError):
        raise RuntimeError("Set STAYSYNC_ENCRYPTION_KEY to a valid Fernet key.") from None
    return ConnectionPool(DATABASE_URL, min_size=1, max_size=12, open=True)


@asynccontextmanager
async def lifespan(app):
    # Fail startup when storage is unavailable; a booking service must not
    # silently run without its shared, durable availability database.
    app.state.pool = make_pool()
    with app.state.pool.connection() as conn:
        conn.execute("SELECT 1")
    worker = asyncio.create_task(outbox_loop(app))
    yield
    worker.cancel()
    try:
        await worker
    except asyncio.CancelledError:
        pass
    app.state.pool.close()


app = FastAPI(title="StaySync Booking API", version="1.0.0", lifespan=lifespan)


def pool_of(request):
    return request.app.state.pool


async def outbox_loop(app):
    """Retry channel-to-Workpeg row mirrors while the service is running."""
    while True:
        try:
            await asyncio.to_thread(deliver_batch, app.state.pool)
        except Exception as exc:
            # Failures remain in PostgreSQL for retry; log only the class so
            # credentials and guest data never enter worker logs.
            logger.error("Outbox worker batch failed: %s", type(exc).__name__)
        await asyncio.sleep(5)


def bearer(request):
    value = request.headers.get("authorization", "")
    if not value.startswith("Bearer "):
        return ""
    return value[7:].strip()


async def json_object(request, max_bytes=262_144):
    """Return a bounded JSON object and turn malformed input into 4xx errors."""
    body = await request.body()
    if len(body) > max_bytes:
        raise HTTPException(413, "Request body is too large.")
    try:
        data = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "Request body must be valid JSON.") from None
    if not isinstance(data, dict):
        raise HTTPException(422, "Request body must be a JSON object.")
    return data


def integration(request, required_source=None):
    """Find a hashed integration key and enforce its provider scope."""
    raw = bearer(request)
    if not raw:
        raise HTTPException(401, "Integration API key required.")
    with pool_of(request).connection() as conn:
        row = conn.execute(
            """SELECT business_id, source FROM integration_keys
               WHERE key_hash = %s AND revoked_at IS NULL""",
            (key_digest(raw),),
        ).fetchone()
    if row is None:
        raise HTTPException(401, "Integration API key is invalid or revoked.")
    business_id, source = row
    if required_source and source not in (required_source, "room_admin"):
        raise HTTPException(403, "This key is not allowed for that source.")
    return business_id, source


def verify_workpeg_token(business_id, token):
    """Ask Workpeg to validate a fresh call token before trusting a new Vault key."""
    if not token:
        return False
    try:
        response = requests.get(
            f"{WORKPEG_API}/v1/businesses/{business_id}/tables/",
            headers={
                "Authorization": f"Bearer {token}",
                "Peg-Namespace": WORKPEG_NAMESPACE,
            },
            params={"limit": 1},
            timeout=5,
        )
        return response.status_code == 200
    except requests.RequestException:
        return False


async def workpeg_payload(request):
    """Verify the raw body Workpeg signed, then decode it once."""
    body = await request.body()
    business_id = request.headers.get("x-staysync-business", "").strip()
    key_id = request.headers.get("x-staysync-key-id", "").strip()
    signature = request.headers.get("x-staysync-signature", "")
    if len(body) > 8_000_000:
        raise HTTPException(413, "Workpeg request body is too large.")
    if not business_id or not key_id:
        raise HTTPException(400, "Workpeg request is missing required headers.")

    pool = pool_of(request)
    with pool.connection() as conn:
        row = conn.execute(
            """SELECT derived_key FROM workpeg_signing_keys
               WHERE business_id = %s AND key_id = %s
                 AND (retire_at IS NULL OR retire_at > now())""",
            (business_id, key_id),
        ).fetchone()

    key = ""
    if row:
        try:
            key = decrypt_derived_key(row[0])
        except (ValueError, UnicodeError):
            raise HTTPException(503, "Workpeg signing key encryption is unavailable.") from None
        if valid_derived_key(row[0].strip()):
            # Convert a pre-encryption deployment row on first successful use.
            with pool.connection() as conn:
                conn.execute(
                    """UPDATE workpeg_signing_keys SET derived_key = %s
                       WHERE business_id = %s AND key_id = %s""",
                    (encrypt_derived_key(key), business_id, key_id),
                )
    if not row:
        # First use or Vault rotation: enroll only after a Workpeg-minted,
        # business-scoped token has been checked by Workpeg's API.
        candidate_key = request.headers.get("x-staysync-derived-key", "")
        if not valid_derived_key(candidate_key):
            raise HTTPException(401, "Workpeg signing key is not registered.")
        if not verify_workpeg_token(business_id, bearer(request)):
            raise HTTPException(401, "Could not verify this Workpeg save.")
        expected = hmac.new(candidate_key.encode("ascii"), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise HTTPException(401, "Workpeg request signature is invalid.")
        with pool.connection() as conn:
            with conn.transaction():
                # Workpeg rotates secrets immediately, but requests already
                # in flight may still carry a short-lived token and old key.
                # Retain old derived keys only for that token's 15-minute life.
                conn.execute(
                    """UPDATE workpeg_signing_keys
                       SET retire_at = COALESCE(retire_at, now() + interval '15 minutes')
                       WHERE business_id = %s AND key_id <> %s""",
                    (business_id, key_id),
                )
                conn.execute(
                    """INSERT INTO workpeg_signing_keys
                         (business_id, key_id, derived_key) VALUES (%s, %s, %s)
                       ON CONFLICT (business_id, key_id) DO UPDATE
                         SET derived_key = EXCLUDED.derived_key,
                             created_at = now(), retire_at = NULL""",
                    (business_id, key_id, encrypt_derived_key(candidate_key)),
                )
        key = candidate_key

    if not verify_signature(key, body, signature):
        raise HTTPException(401, "Workpeg request signature is invalid.")
    try:
        data = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "Workpeg sent invalid JSON.") from None
    if not isinstance(data, dict):
        raise HTTPException(422, "Workpeg request body must be a JSON object.")
    return business_id, data


@app.get("/healthz")
def health(request: Request):
    with pool_of(request).connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/v1/workpeg/permissions/callback")
async def permission_callback(request: Request):
    """Validate and encrypt the inbound key Workpeg grants to this service."""
    body = await request.body()
    if len(body) > 16_384:
        raise HTTPException(413, "Workpeg permission callback is too large.")
    event, delivery, data = verify_callback(request.headers, body)
    pool = pool_of(request)
    if not isinstance(data, dict):
        raise HTTPException(400, "Workpeg permission callback must be a JSON object.")

    grant_id = str(data.get("grant", "")).strip()
    business_id = str(data.get("business", "")).strip()
    if not grant_id or not business_id:
        raise HTTPException(422, "Workpeg callback lacks its business or grant.")

    if event not in ("permission.granted", "permission.revoked"):
        raise HTTPException(422, "Unsupported Workpeg permission event.")

    # Keep the replay claim, permission-key change, and completion marker in
    # one transaction. A process crash rolls the whole delivery back, and
    # duplicate signed deliveries are refused for the documented 10 minutes.
    # The key confirmation is inside this transaction so replays are rejected
    # before calling whoami, in the order Workpeg requires.
    with pool.connection() as conn:
        with conn.transaction():
            conn.execute(
                "DELETE FROM workpeg_permission_deliveries WHERE received_at < now() - interval '10 minutes'"
            )
            claimed = conn.execute(
                """INSERT INTO workpeg_permission_deliveries (delivery_id)
                   VALUES (%s) ON CONFLICT DO NOTHING RETURNING delivery_id""",
                (delivery,),
            ).fetchone()
            if claimed is None:
                raise HTTPException(409, "This Workpeg permission delivery was already received.")

            if event == "permission.granted":
                try:
                    sequence = int(data.get("sequence", 0))
                except (TypeError, ValueError):
                    raise HTTPException(422, "Workpeg callback has an invalid key sequence.") from None
                key_id = str(data.get("key_id", "")).strip()
                if sequence <= 0 or not key_id:
                    raise HTTPException(422, "Workpeg callback lacks a valid sequence or key id.")
                identity, ciphertext = confirm_inbound_key(data)
                previous = conn.execute(
                    """SELECT COALESCE(MAX(sequence), 0)
                       FROM workpeg_permission_keys WHERE grant_id = %s""",
                    (grant_id,),
                ).fetchone()[0]
                if sequence <= previous:
                    raise HTTPException(409, "This permission key is not newer than the stored key.")

                # Keep a prior key during rotation. Workpeg invalidates it
                # when the new grant is accepted and sends a revoke callback.
                conn.execute(
                    """INSERT INTO workpeg_permission_keys
                         (grant_id, business_id, key_id, sequence,
                          encrypted_key, table_id)
                       VALUES (%s, %s, %s, %s, %s, %s)""",
                    (grant_id, business_id, key_id, sequence,
                     ciphertext, identity.get("table")),
                )
            else:
                key_id = str(data.get("key_id") or "").strip()
                if key_id:
                    conn.execute(
                        """UPDATE workpeg_permission_keys SET revoked_at = now()
                           WHERE grant_id = %s AND key_id = %s""",
                        (grant_id, key_id),
                    )
                else:
                    conn.execute(
                        """UPDATE workpeg_permission_keys SET revoked_at = now()
                           WHERE grant_id = %s""",
                        (grant_id,),
                    )
            conn.execute(
                "UPDATE workpeg_permission_deliveries SET completed_at = now() WHERE delivery_id = %s",
                (delivery,),
            )
    return {"ok": True}


@app.post("/v1/admin/integration-keys")
async def create_integration_key(request: Request):
    """Issue a scoped channel/room-management key; reveal it only once."""
    if not ADMIN_TOKEN or not hmac.compare_digest(bearer(request), ADMIN_TOKEN):
        raise HTTPException(401, "Service administrator token is invalid.")
    data = await json_object(request, 16_384)
    business_id = str(data.get("business_id", "")).strip()
    source = str(data.get("source", "")).strip().lower()
    if not business_id or not SOURCE_RE.fullmatch(source):
        raise HTTPException(422, "Provide a business_id and a valid source name.")
    import secrets
    raw_key = "ss_live_" + secrets.token_urlsafe(36)
    with pool_of(request).connection() as conn:
        conn.execute(
            """INSERT INTO integration_keys (key_hash, business_id, source)
               VALUES (%s, %s, %s)""",
            (key_digest(raw_key), business_id, source),
        )
    return {"source": source, "api_key": raw_key}


@app.post("/v1/admin/integration-keys/revoke")
async def revoke_integration_key(request: Request):
    """Revoke a provider key without storing or returning its plaintext value."""
    if not ADMIN_TOKEN or not hmac.compare_digest(bearer(request), ADMIN_TOKEN):
        raise HTTPException(401, "Service administrator token is invalid.")
    data = await json_object(request, 16_384)
    raw_key = data.get("api_key")
    if not isinstance(raw_key, str) or not raw_key.startswith("ss_live_"):
        raise HTTPException(422, "Provide the integration key to revoke.")
    with pool_of(request).connection() as conn:
        row = conn.execute(
            """UPDATE integration_keys SET revoked_at = now()
               WHERE key_hash = %s AND revoked_at IS NULL
               RETURNING source""",
            (key_digest(raw_key),),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Integration key was not found or was already revoked.")
    return {"revoked": True, "source": row[0]}


@app.put("/v1/rooms/{room_id}")
async def register_room(room_id: str, request: Request):
    """Create/update the stable StaySync room identity for channel mappings."""
    business_id, _ = integration(request, "room_admin")
    data = await json_object(request, 16_384)
    name = str(data.get("name", "")).strip()
    code = str(data.get("code", "")).strip()
    active_value = data.get("active", True)
    if not room_id or len(room_id) > 256:
        raise HTTPException(422, "room_id must be between 1 and 256 characters.")
    if not name or not code or len(name) > 200 or len(code) > 80:
        raise HTTPException(422, "Provide a room name and a room code of at most 80 characters.")
    if not isinstance(active_value, bool):
        raise HTTPException(422, "active must be true or false.")
    active = active_value
    try:
        with pool_of(request).connection() as conn:
            conn.execute(
                """INSERT INTO rooms (business_id, room_id, code, name, active)
                   VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (business_id, room_id) DO UPDATE SET
                     code = EXCLUDED.code, name = EXCLUDED.name,
                     active = EXCLUDED.active, updated_at = now()""",
                (business_id, room_id, code, name, active),
            )
    except errors.UniqueViolation:
        raise HTTPException(409, "Room codes must be unique within a business.") from None
    return {"room_id": room_id, "active": active}


@app.put("/v1/channel/room-mappings")
async def map_channel_room(request: Request):
    """Map an OTA's listing/room id to an individual StaySync room."""
    business_id, source = integration(request)
    data = await json_object(request, 16_384)
    target_source = str(data.get("source", source)).strip().lower()
    if source != "room_admin" and target_source != source:
        raise HTTPException(403, "A provider key may only map its own rooms.")
    external_room_id = str(data.get("external_room_id", "")).strip()
    room_id = str(data.get("room_id", "")).strip()
    if (not SOURCE_RE.fullmatch(target_source) or not external_room_id or not room_id
            or len(external_room_id) > 256 or len(room_id) > 256):
        raise HTTPException(422, "external_room_id and room_id are required.")
    try:
        with pool_of(request).connection() as conn:
            conn.execute(
                """INSERT INTO room_mappings
                     (business_id, source, external_room_id, room_id)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (business_id, source, external_room_id)
                   DO UPDATE SET room_id = EXCLUDED.room_id""",
                (business_id, target_source, external_room_id, room_id),
            )
    except errors.ForeignKeyViolation:
        raise HTTPException(422, "Register this StaySync room before mapping a provider room.") from None
    return {"source": target_source, "external_room_id": external_room_id,
            "room_id": room_id}


@app.post("/v1/channel/reservations")
async def channel_reservation(request: Request):
    """Ingest normalized create/update/cancel events from any connected source."""
    data = await json_object(request)
    source = str(data.get("source", "")).strip().lower()
    business_id, key_source = integration(request, source)
    if key_source != source:
        raise HTTPException(403, "The API key is scoped to another booking source.")
    external_id = str(data.get("external_booking_id", "")).strip()
    if not external_id:
        raise HTTPException(422, "external_booking_id is required for idempotent sync.")
    pool = pool_of(request)

    if data.get("status") == "cancelled":
        # Provider cancellations are idempotent and do not need dates or a room mapping.
        with pool.connection() as conn:
            with conn.transaction():
                with conn.cursor(row_factory=dict_row) as cursor:
                    lock_channel_booking(cursor, business_id, source, external_id)
                    cursor.execute(
                        """INSERT INTO channel_cancellations
                             (business_id, source, external_booking_id)
                           VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
                        (business_id, source, external_id),
                    )
                    row = cursor.execute(
                        """UPDATE reservations SET status = 'cancelled',
                                  updated_at = now(), revision = revision + 1
                           WHERE business_id = %s AND source = %s
                             AND external_booking_id = %s
                             AND status <> 'cancelled'
                           RETURNING id, business_id, reservation_key, room_id,
                                     check_in, check_out, guest_name, guest_phone,
                                     source, external_booking_id, status, revision""",
                        (business_id, source, external_id),
                    ).fetchone()
                    if row is not None:
                        enqueue_workpeg_row(cursor, business_id, row)
        if row is None:
            with pool.connection() as conn:
                with conn.cursor(row_factory=dict_row) as cursor:
                    row = cursor.execute(
                        """SELECT id, reservation_key, status FROM reservations
                           WHERE business_id = %s AND source = %s
                             AND external_booking_id = %s""",
                        (business_id, source, external_id),
                    ).fetchone()
            if row is None:
                return {"status": "ignored", "reason": "booking_not_seen"}
        return {"status": "cancelled", "id": row["id"],
                "reservation_key": row["reservation_key"]}

    external_room_id = str(data.get("external_room_id", "")).strip()
    if not external_room_id:
        raise HTTPException(422, "external_room_id is required for a new booking.")
    with pool.connection() as conn:
        mapping = conn.execute(
            """SELECT room_id FROM room_mappings
               WHERE business_id = %s AND source = %s AND external_room_id = %s""",
            (business_id, source, external_room_id),
        ).fetchone()
    if mapping is None:
        raise HTTPException(422, "This source room has no StaySync room mapping.")

    candidate = dict(data)
    candidate["source"] = source
    candidate["room_id"] = mapping[0]
    candidate["external_booking_id"] = external_id
    candidate["reservation_key"] = f"{source}:{external_id}"
    try:
        row = save_channel_reservation(pool, business_id, candidate)
    except errors.ExclusionViolation:
        raise HTTPException(409, "That room is already booked for those dates.") from None
    except errors.UniqueViolation:
        raise HTTPException(409, "This source booking id conflicts with another reservation.") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"status": row["status"], "reservation_key": row["reservation_key"],
            "room_id": row["room_id"]}


@app.post("/v1/workpeg/reservations")
async def workpeg_reservation(request: Request):
    """Register room state, import legacy peg rows, and save the new manual booking."""
    business_id, data = await workpeg_payload(request)
    rooms = data.get("rooms", [])
    existing_rows = data.get("existing_reservations", [])
    candidate = data.get("reservation")
    if not isinstance(rooms, list) or not isinstance(existing_rows, list) or not isinstance(candidate, dict):
        raise HTTPException(422, "A room snapshot and reservation are required.")
    candidate = dict(candidate)
    candidate["source"] = str(candidate.get("source", "phone")).strip().lower()
    try:
        row = save_workpeg_snapshot(
            pool_of(request), business_id, rooms, existing_rows, candidate,
            legacy_snapshot_complete=data.get("legacy_snapshot_complete") is True,
        )
    except LegacyImportRequired:
        raise HTTPException(428, "This business needs its existing Workpeg reservations imported once.") from None
    except errors.ExclusionViolation:
        raise HTTPException(409, "That room is already booked for those dates.") from None
    except errors.UniqueViolation:
        raise HTTPException(409, "A room code or booking source/id conflicts with an existing record.") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"status": row["status"], "reservation_key": row["reservation_key"],
            "room_id": row["room_id"]}


@app.post("/v1/workpeg/rooms")
async def workpeg_rooms(request: Request):
    """Keep room active flags in step with changes made in the Workpeg UI."""
    business_id, data = await workpeg_payload(request)
    rooms = data.get("rooms", [])
    if not isinstance(rooms, list):
        raise HTTPException(422, "A room snapshot is required.")
    try:
        save_workpeg_rooms(pool_of(request), business_id, rooms)
    except errors.UniqueViolation:
        raise HTTPException(409, "Room codes must be unique within a business.") from None
    return {"status": "updated"}
