"""StaySync's save hook: one pre_save function for every StaySync table.

Rooms        give each room a stable room_key, register it with the service
Channels     check a booking site's calendar link, register it, and store
             the export link that site should import back
Reservations check the stay and claim the room with the service; refuse the
             save when the room is taken. Rows the service itself adds
             (actor "inbound", from a booking site) are only checked
Activity     passed through

Raising an exception refuses the save and shows its message to staff.
"""
import uuid
from datetime import date

from app.service import call

STATUSES = ("confirmed", "checked_in", "checked_out", "cancelled", "conflict")
CHANNEL_SOURCES = ("airbnb", "booking_com", "expedia", "hotels_com", "vrbo",
                   "tripadvisor", "google", "other")


def text(payload, name, limit, label, required=True):
    value = payload.get(name, "")
    value = value.strip() if isinstance(value, str) else ""
    if required and not value:
        raise ValueError(f"{label} is required.")
    if len(value) > limit:
        raise ValueError(f"{label} is too long (at most {limit} characters).")
    return value


def day(payload, name, label):
    value = payload.get(name, "")
    try:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{label} must be a date.") from None
    return value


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


def save_room(context, payload):
    payload["room_key"] = (text(payload, "room_key", 60, "Room key", required=False)
                           or "room-" + uuid.uuid4().hex[:20])
    payload["code"] = text(payload, "code", 20, "Room number")
    payload["name"] = text(payload, "name", 120, "Room name")
    payload["active"] = payload.get("active") is not False
    call(context, "/v1/hooks/room", {
        "room_key": payload["room_key"], "code": payload["code"],
        "name": payload["name"], "active": payload["active"]})
    return payload


def save_channel(context, payload):
    payload["channel_key"] = (text(payload, "channel_key", 60, "Channel key", required=False)
                              or "ch-" + uuid.uuid4().hex[:20])
    payload["room_key"] = text(payload, "room_key", 60, "Room")
    source = text(payload, "source", 40, "Booking site")
    if source not in CHANNEL_SOURCES:
        raise ValueError("Choose which booking site this calendar comes from.")
    url = text(payload, "import_url", 2000, "Calendar link")
    if not url.startswith("https://"):
        raise ValueError("The calendar link must start with https://.")
    payload["active"] = payload.get("active") is not False
    reply = call(context, "/v1/hooks/channel", {
        "channel_key": payload["channel_key"], "room_key": payload["room_key"],
        "source": source, "import_url": url, "active": payload["active"]})
    payload["export_url"] = reply.get("export_url", "")
    return payload


def check_reservation(payload):
    text(payload, "guest_name", 200, "Guest name")
    text(payload, "room_key", 60, "Room")
    check_in = day(payload, "check_in", "Check-in")
    check_out = day(payload, "check_out", "Check-out")
    if check_out <= check_in:
        raise ValueError("Check-out must be after check-in.")
    status = payload.get("status") or "confirmed"
    if status not in STATUSES:
        raise ValueError("Unknown reservation status.")
    payload["status"] = status
    return payload


def save_reservation(context, payload):
    check_reservation(payload)
    if context.get("actor") == "inbound":
        # Written by the sync service from a booking site's calendar: the
        # service has already recorded it, and a site booking is never
        # refused, only flagged as a conflict.
        text(payload, "reservation_key", 120, "Reservation key")
        return payload
    payload["reservation_key"] = (
        text(payload, "reservation_key", 120, "Reservation key", required=False)
        or "desk:" + uuid.uuid4().hex)
    payload["source"] = text(payload, "source", 40, "Source", required=False) or "phone"
    reply = call(context, "/v1/hooks/reservation", {
        "reservation_key": payload["reservation_key"],
        "room_key": payload["room_key"],
        "check_in": payload["check_in"], "check_out": payload["check_out"],
        "status": payload["status"], "source": payload["source"],
        "external_id": payload.get("external_id", "") or ""})
    payload["status"] = reply.get("status", payload["status"])
    return payload


def main(context, payload):
    if not isinstance(payload, dict):
        raise ValueError("Nothing to save.")
    if isinstance(context.get("row"), dict):
        return payload                 # a post-save call: nothing to do
    table = which_table(context, payload)
    if table == "rooms":
        return save_room(context, payload)
    if table == "channels":
        return save_channel(context, payload)
    if table == "reservations":
        return save_reservation(context, payload)
    return payload
