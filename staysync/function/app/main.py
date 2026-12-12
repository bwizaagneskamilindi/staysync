"""StaySync's post-save hook: tell the sync service what the front desk saved.

Workpeg has already saved the row when this runs, so nothing here refuses a
save. (The Reservations page checks a room is free before it saves.)

Rooms        register the room with the service; its key is the row id
Booking sites register the site's calendar link, and write StaySync's own
             link for that site back onto the row
Reservations record the stay with the service; when it overlaps another
             stay, write status "conflict" back so the dashboard flags it
Activity     nothing

Rows the service added itself (actor "inbound") are already known to it.
On a dev install a post-save hook with no listener running is skipped,
so saves work there without one.
"""
from datetime import date

import requests

from app.service import call

API = "https://api.workpeg.com"
STATUSES = ("confirmed", "checked_in", "checked_out", "cancelled", "conflict")
CHANNEL_SOURCES = ("airbnb", "booking_com", "expedia", "hotels_com", "vrbo",
                   "tripadvisor", "google", "other")


def saved_row_id(context):
    """The saved row's id, or None on a pre-save call. An ordinary save
    gives the row as an object; a Workpeg AI save may give its bare id."""
    row = context.get("row")
    if isinstance(row, dict):
        return row.get("id")
    if isinstance(row, bool):
        return None
    if isinstance(row, int) or (isinstance(row, str) and row.strip()):
        return row
    return None


def which_table(context, payload):
    table = context.get("table")
    if isinstance(table, dict):
        namespace = table.get("namespace") or ""
        for name in ("rooms", "channels", "reservations", "activity"):
            if namespace == "staysync_" + name:
                return name
    # Some callers give only the table's uuid: tell by the row's shape.
    if "check_in" in payload:
        return "reservations"
    if "import_url" in payload:
        return "channels"
    if "kind" in payload and "message" in payload:
        return "activity"
    return "rooms"


def table_uuid(context):
    table = context.get("table")
    if isinstance(table, dict):
        return table.get("uuid") or ""
    return table if isinstance(table, str) else ""


def write_back(context, row_id, data):
    """Update the saved row. This runs the hook again; the second run finds
    nothing to change, so it stops there."""
    token = context.get("token")
    business = context.get("business")
    table = table_uuid(context)
    if not token or not business or not table:
        return False
    response = requests.patch(
        f"{API}/v1/businesses/{business}/tables/{table}/rows/{row_id}/",
        json={"data": data}, headers={"Authorization": f"Bearer {token}"},
        timeout=8)
    response.raise_for_status()
    return True


def saved_ref(context, row_id):
    """Which row was saved. The service reads the row itself from Workpeg
    with this save's token and records only what Workpeg holds; the other
    fields sent beside it are for reading the logs."""
    return {"table": table_uuid(context), "row_id": str(row_id)}


def is_day(value):
    try:
        return isinstance(value, str) and len(value) == 10 and bool(date.fromisoformat(value))
    except ValueError:
        return False


def sync_room(context, row_id, data):
    if not data.get("code") or not data.get("name"):
        return {"skipped": "room has no number or name"}
    call(context, "/v1/hooks/room", {
        **saved_ref(context, row_id),
        "room_key": str(row_id), "code": str(data["code"]).strip(),
        "name": str(data["name"]).strip(), "active": data.get("active") is not False})
    return {"synced": "room"}


def sync_channel(context, row_id, data):
    url = str(data.get("import_url") or "").strip()
    if (data.get("source") not in CHANNEL_SOURCES or not data.get("room_key")
            or not url.startswith("https://")):
        return {"skipped": "channel is incomplete"}
    reply = call(context, "/v1/hooks/channel", {
        **saved_ref(context, row_id),
        "channel_key": str(row_id), "room_key": str(data["room_key"]),
        "source": data["source"], "import_url": url,
        "active": data.get("active") is not False})
    export_url = reply.get("export_url", "")
    if export_url and data.get("export_url") != export_url:
        write_back(context, row_id, dict(data, export_url=export_url))
    return {"synced": "channel"}


def sync_reservation(context, row_id, data):
    status = data.get("status") or "confirmed"
    if (not data.get("room_key") or status not in STATUSES
            or not is_day(data.get("check_in")) or not is_day(data.get("check_out"))
            or data["check_out"] <= data["check_in"]):
        return {"skipped": "reservation is incomplete"}
    key = data.get("reservation_key") or f"desk:{row_id}"
    reply = call(context, "/v1/hooks/reservation", {
        **saved_ref(context, row_id),
        "reservation_key": key, "room_key": str(data["room_key"]),
        "room_code": str(data.get("room_code") or ""),
        "room_name": str(data.get("room_name") or ""),
        "check_in": data["check_in"], "check_out": data["check_out"],
        "status": status, "source": data.get("source") or "phone",
        "external_id": str(data.get("external_id") or "")})
    recorded = reply.get("status", status)
    if recorded != status or data.get("reservation_key") != key:
        write_back(context, row_id, dict(data, status=recorded, reservation_key=key))
    return {"synced": "reservation", "status": recorded}


def main(context, payload):
    if not isinstance(payload, dict):
        return {}
    row_id = saved_row_id(context)
    if row_id is None:
        # A pre-save call, from a table set up before StaySync stopped
        # using one: let the save through unchanged.
        return payload
    if context.get("actor") == "inbound":
        return {"skipped": "added by the sync service"}
    table = which_table(context, payload)
    if table == "rooms":
        return sync_room(context, row_id, payload)
    if table == "channels":
        return sync_channel(context, row_id, payload)
    if table == "reservations":
        return sync_reservation(context, row_id, payload)
    return {"skipped": "nothing to sync"}
