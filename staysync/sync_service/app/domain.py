"""Input validation and normalized booking records shared by API paths."""
from datetime import date
import re


ACTIVE_STATUSES = {"pending", "confirmed", "checked_in"}
BOOKING_STATUSES = ACTIVE_STATUSES | {"cancelled"}
SOURCE_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")


def parse_date(field_name, value):
    """Accept one unambiguous date representation from every channel."""
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError(f"{field_name} must use YYYY-MM-DD format.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid date.") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field_name} must use YYYY-MM-DD format.")
    return parsed


def validate_booking(data):
    """Normalize and validate a booking before it reaches PostgreSQL."""
    check_in = parse_date("Check-in", data.get("check_in"))
    check_out = parse_date("Check-out", data.get("check_out"))
    if check_out <= check_in:
        raise ValueError("Check-out must be after check-in.")
    room_id = str(data.get("room_id") or "").strip()
    if not room_id or len(room_id) > 256 or any(ord(char) < 32 for char in room_id):
        raise ValueError("Choose a room before saving the reservation.")
    status = data.get("status", "confirmed")
    if status not in BOOKING_STATUSES:
        raise ValueError("Unsupported reservation status.")
    source = str(data.get("source") or "").strip().lower()
    if not SOURCE_RE.fullmatch(source):
        raise ValueError("Booking source is required.")
    reservation_key = str(data.get("reservation_key") or "").strip()
    if (not reservation_key or len(reservation_key) > 512
            or any(ord(char) < 32 for char in reservation_key)):
        raise ValueError("Reservation key is required for safe retries.")
    external_booking_id = str(data.get("external_booking_id") or "").strip() or None
    if external_booking_id and (
        len(external_booking_id) > 256
        or any(ord(char) < 32 for char in external_booking_id)
    ):
        raise ValueError("External booking id must be at most 256 printable characters.")
    return {
        "reservation_key": reservation_key,
        "room_id": room_id,
        "check_in": check_in,
        "check_out": check_out,
        "guest_name": str(data.get("guest_name") or "").strip(),
        "guest_phone": str(data.get("guest_phone") or "").strip(),
        "source": source,
        "external_booking_id": external_booking_id,
        "status": status,
    }
