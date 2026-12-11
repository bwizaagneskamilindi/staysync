from datetime import date
import hashlib

import requests

from app.sync_client import (
    LegacyImportRequired, sync_workpeg_reservation, sync_workpeg_rooms,
)

API = "https://api.workpeg.com"
PAGE_SIZE = 100


def parse_stay_date(field_name, value):
    # Accept only the YYYY-MM-DD format used by the booking form.
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError(f"{field_name} must use YYYY-MM-DD format.")

    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field_name} must be a valid date.")

    if parsed.isoformat() != value:
        raise ValueError(f"{field_name} must use YYYY-MM-DD format.")

    return parsed


def validate_stay(candidate):
    # Read both dates and make sure the stay has a positive length.
    check_in = parse_stay_date("Check-in", candidate.get("check_in"))
    check_out = parse_stay_date("Check-out", candidate.get("check_out"))

    if check_out <= check_in:
        raise ValueError("Check-out must be after check-in.")

    # Every reservation must name a room.
    if not candidate.get("room_id"):
        raise ValueError("Choose a room before saving the reservation.")


def load_table_rows(business_id, table_id, token):
    # Read a table in pages so older reservations aren't missed.
    headers = {"Authorization": f"Bearer {token}"}
    rows = []
    offset = 0

    while True:
        response = requests.get(
            f"{API}/v1/businesses/{business_id}/tables/{table_id}/rows/",
            headers=headers,
            params={"limit": PAGE_SIZE, "offset": offset},
            timeout=5,
        )
        response.raise_for_status()

        page = response.json()
        if not isinstance(page, list):
            raise RuntimeError("Workpeg returned an unexpected rows response.")

        rows.extend(page)

        # A short page means there are no more rows.
        if len(page) < PAGE_SIZE:
            return rows

        offset += PAGE_SIZE


def load_room(business_id, room_id, token):
    # Find the Rooms table, then read only the selected row instead of loading
    # the full room list on every reservation save.
    response = requests.get(
        f"{API}/v1/businesses/{business_id}/tables/",
        headers={"Authorization": f"Bearer {token}"},
        params={"namespace": "rooms"},
        timeout=5,
    )
    response.raise_for_status()

    tables = response.json()
    if not tables:
        raise ValueError("The room list has not been set up yet.")

    response = requests.get(
        f"{API}/v1/businesses/{business_id}/tables/{tables[0]['uuid']}/rows/{room_id}/",
        headers={"Authorization": f"Bearer {token}"},
        timeout=5,
    )
    response.raise_for_status()
    row = response.json()
    if not isinstance(row, dict):
        raise RuntimeError("Workpeg returned an unexpected room response.")
    return row


def find_room(room_rows, room_id):
    # Match the selected room using its Workpeg row ID.
    for row in room_rows:
        if str(row.get("id")) == str(room_id):
            return row

    return None


def find_room_conflict(candidate, reservation_rows):
    # Convert the submitted stay dates once for the overlap comparisons.
    check_in = parse_stay_date("Check-in", candidate.get("check_in"))
    check_out = parse_stay_date("Check-out", candidate.get("check_out"))
    room_id = candidate.get("room_id")
    reservation_key = candidate.get("reservation_key")

    for row in reservation_rows:
        saved = row.get("data", {})

        # Don't compare a reservation with itself when it is edited.
        if (
            reservation_key
            and saved.get("reservation_key") == reservation_key
        ):
            continue

        # A different room can't conflict with this stay.
        if str(saved.get("room_id", "")) != str(room_id):
            continue

        # Cancelled reservations no longer block the room.
        if saved.get("status", "confirmed") == "cancelled":
            continue

        saved_check_in = parse_stay_date(
            "Saved check-in",
            saved.get("check_in"),
        )
        saved_check_out = parse_stay_date(
            "Saved check-out",
            saved.get("check_out"),
        )

        # Equal checkout and check-in dates allow same-day turnover.
        overlaps = (
            check_in < saved_check_out
            and saved_check_in < check_out
        )

        if overlaps:
            return row

    return None


def main(context, payload):
    # Only the StaySync service holds the permission key that can add inbound
    # mirror rows. Their central reservation was already committed before the
    # service sent it here, and inbound calls intentionally have no user token.
    if context.get("actor") == "inbound":
        validate_stay(payload)
        if payload.get("status", "confirmed") not in ("pending", "confirmed", "checked_in", "cancelled"):
            raise ValueError("Unsupported reservation status.")
        if not payload.get("reservation_key") or not payload.get("source"):
            raise ValueError("The synced reservation is missing its source or key.")
        return payload

    # A room activation edit must reach the same availability store before
    # Workpeg completes the edit. New rooms get their Workpeg row id in the
    # post-save hook, then are registered in the shared availability store.
    table = context.get("table")
    if isinstance(table, dict) and table.get("namespace") == "rooms":
        saved_row = context.get("row")
        if isinstance(saved_row, dict) and saved_row.get("id") is not None:
            # A post-save hook has the real Workpeg row id, which does not
            # exist during pre-save on a newly added room.
            business_id = context.get("business")
            if not business_id:
                raise RuntimeError("Room availability could not be synchronized.")
            sync_workpeg_rooms(context, business_id, [{
                "id": saved_row["id"],
                "data": payload,
            }])
            return payload

        token = context.get("token")
        business_id = context.get("business")
        if not token or not business_id or not table.get("uuid"):
            raise RuntimeError("Room availability could not be synchronized.")
        rooms = load_table_rows(business_id, table["uuid"], token)
        matching_rooms = []
        for row in rooms:
            if row.get("data", {}).get("code", "") == payload.get("code", ""):
                matching_rooms.append(row)
        if len(matching_rooms) > 1:
            raise ValueError("Room codes must be unique before changing room availability.")
        if len(matching_rooms) == 1:
            matching_rooms[0]["data"] = payload
            # Sync only the room being edited. Sending the whole list could
            # overwrite a newer activation change to a different room.
            sync_workpeg_rooms(context, business_id, matching_rooms)
        return payload

    # This hook needs the short-lived token Workpeg supplies for this save.
    # Never use WORKPEG_PK here; that is for publishing from your computer.
    token = context.get("token")
    business_id = context.get("business")
    table = context.get("table")

    if not token or not business_id:
        raise RuntimeError("Availability could not be checked for this save.")

    # Save hooks receive the reservation table object and its UUID.
    if not isinstance(table, dict) or not table.get("uuid"):
        raise RuntimeError("Workpeg did not provide the reservations table.")

    # Validate dates and room_id, including when the row is being cancelled.
    validate_stay(payload)

    # Give a new manual booking a deterministic idempotency key. If Workpeg's
    # later row write fails and the receptionist retries the exact form, the
    # central reservation is updated rather than duplicated.
    if not payload.get("reservation_key"):
        identity = "|".join([
            str(business_id),
            str(payload.get("source", "phone")),
            str(payload.get("room_id", "")),
            str(payload.get("check_in", "")),
            str(payload.get("check_out", "")),
            str(payload.get("guest_name", "")).strip().casefold(),
            str(payload.get("guest_phone", "")).strip(),
        ])
        payload["reservation_key"] = "manual:" + hashlib.sha256(
            identity.encode("utf-8")
        ).hexdigest()

    status = payload.get("status", "confirmed")
    if status not in ("confirmed", "cancelled"):
        raise ValueError("Reservation status must be confirmed or cancelled.")
    is_cancellation = status == "cancelled"
    rooms = []
    if not is_cancellation:
        try:
            room = load_room(business_id, payload.get("room_id"), token)
        except requests.RequestException:
            raise RuntimeError(
                "The room list could not be checked. Please try saving again."
            ) from None
        if str(room.get("id")) != str(payload.get("room_id")):
            raise ValueError("That room could not be found. Refresh the room list.")
        if room.get("data", {}).get("active") is not True:
            raise ValueError("That room is inactive and cannot be booked.")
        rooms = [room]

    # Existing rows are loaded only when the service asks for the one-time
    # import. Normal saves send just the selected room and new reservation.
    try:
        sync_workpeg_reservation(context, business_id, rooms, [], payload)
    except LegacyImportRequired:
        try:
            legacy_rows = load_table_rows(business_id, table["uuid"], token)
        except requests.RequestException:
            raise RuntimeError(
                "Existing reservations could not be imported. Please try saving again."
            ) from None
        sync_workpeg_reservation(
            context, business_id, rooms, legacy_rows, payload,
            legacy_snapshot_complete=True,
        )

    # Workpeg saves the returned data as the reservation row.
    return payload
