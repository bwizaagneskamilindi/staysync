"""PostgreSQL operations; the exclusion constraint is the final arbiter."""
import hashlib
import json

from psycopg.rows import dict_row

from .domain import validate_booking


class LegacyImportRequired(Exception):
    """Raised once so the Workpeg hook can supply pre-existing rows."""


def lock_channel_booking(cursor, business_id, source, external_booking_id):
    """Serialize creates and cancellations for one provider booking id."""
    lock_key = f"{business_id}\x1f{source}\x1f{external_booking_id}"
    cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (lock_key,),
    )


def upsert_rooms(cursor, business_id, room_rows):
    """Keep Workpeg room IDs and activation flags current in the service."""
    for row in room_rows:
        data = row.get("data", {})
        room_id = str(row.get("id", "")).strip()
        if not room_id:
            continue
        cursor.execute(
            """INSERT INTO rooms (business_id, room_id, code, name, active)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (business_id, room_id) DO UPDATE SET
                 code = EXCLUDED.code, name = EXCLUDED.name,
                 active = EXCLUDED.active, updated_at = now()""",
            (business_id, room_id, data.get("code", ""),
             data.get("name", ""), data.get("active") is True),
        )


def import_workpeg_rows(cursor, business_id, rows):
    """Import older peg rows once, without overwriting canonical channel data."""
    for row in rows:
        data = row.get("data", {})
        key = str(data.get("reservation_key", "")).strip()
        if not key:
            # Keep old rows identifiable even if they predate the key column.
            key = "legacy-workpeg-row:" + str(row.get("id", "unknown"))
        booking = validate_booking({
            "reservation_key": key,
            "room_id": data.get("room_id"),
            "check_in": data.get("check_in"),
            "check_out": data.get("check_out"),
            "guest_name": data.get("guest_name", ""),
            "guest_phone": data.get("guest_phone", ""),
            "source": data.get("source", "other"),
            "external_booking_id": data.get("external_booking_id", ""),
            "status": data.get("status", "confirmed"),
        })
        cursor.execute(
            """INSERT INTO reservations
                 (business_id, reservation_key, room_id, check_in, check_out,
                  guest_name, guest_phone, source, external_booking_id, status)
               VALUES (%(business_id)s, %(reservation_key)s, %(room_id)s,
                       %(check_in)s, %(check_out)s, %(guest_name)s,
                       %(guest_phone)s, %(source)s, %(external_booking_id)s,
                       %(status)s)
               ON CONFLICT (business_id, reservation_key) DO NOTHING""",
            {"business_id": business_id, **booking},
        )
        if booking["status"] == "cancelled" and booking["external_booking_id"]:
            cursor.execute(
                """INSERT INTO channel_cancellations
                     (business_id, source, external_booking_id)
                   VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
                (business_id, booking["source"], booking["external_booking_id"]),
            )


def save_reservation(cursor, business_id, candidate):
    """Insert or update one canonical booking inside the caller's transaction."""
    booking = validate_booking(candidate)
    if booking["external_booking_id"]:
        lock_channel_booking(
            cursor, business_id, booking["source"], booking["external_booking_id"]
        )
    if booking["status"] == "cancelled":
        # A UI cancellation may be based on a stale Workpeg mirror. Change
        # only the status so newer channel dates/contact details stay intact.
        cursor.execute(
            """UPDATE reservations SET status = 'cancelled',
                      updated_at = now(), revision = revision + 1
               WHERE business_id = %s AND reservation_key = %s
                 AND status <> 'cancelled'
               RETURNING id, business_id, reservation_key, room_id, check_in,
                         check_out, guest_name, guest_phone, source,
                         external_booking_id, status, revision""",
            (business_id, booking["reservation_key"]),
        )
        row = cursor.fetchone()
        if row is not None:
            if booking["external_booking_id"]:
                cursor.execute(
                    """INSERT INTO channel_cancellations
                         (business_id, source, external_booking_id)
                       VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
                    (business_id, booking["source"], booking["external_booking_id"]),
                )
            return row, True
        cursor.execute(
            """SELECT id, business_id, reservation_key, room_id, check_in,
                      check_out, guest_name, guest_phone, source,
                      external_booking_id, status, revision
               FROM reservations WHERE business_id = %s AND reservation_key = %s""",
            (business_id, booking["reservation_key"]),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("The reservation to cancel could not be found.")
        return row, False
    else:
        if booking["external_booking_id"]:
            cursor.execute(
                """SELECT 1 FROM channel_cancellations
                   WHERE business_id = %s AND source = %s
                     AND external_booking_id = %s""",
                (business_id, booking["source"], booking["external_booking_id"]),
            )
            if cursor.fetchone() is not None:
                raise ValueError("This provider booking was already cancelled.")
        cursor.execute(
            "SELECT active FROM rooms WHERE business_id = %s AND room_id = %s FOR SHARE",
            (business_id, booking["room_id"]),
        )
        room = cursor.fetchone()
        if room is None:
            raise ValueError("That room is not registered in StaySync yet.")
        if not room["active"]:
            raise ValueError("That room is inactive and cannot be booked.")

    # PostgreSQL checks the exclusion constraint as part of this write. Two
    # concurrent requests cannot both claim overlapping dates for one room.
    cursor.execute(
        """INSERT INTO reservations
             (business_id, reservation_key, room_id, check_in, check_out,
              guest_name, guest_phone, source, external_booking_id, status)
           VALUES (%(business_id)s, %(reservation_key)s, %(room_id)s,
                   %(check_in)s, %(check_out)s, %(guest_name)s,
                   %(guest_phone)s, %(source)s, %(external_booking_id)s,
                   %(status)s)
           ON CONFLICT (business_id, reservation_key) DO UPDATE SET
             room_id = EXCLUDED.room_id, check_in = EXCLUDED.check_in,
             check_out = EXCLUDED.check_out, guest_name = EXCLUDED.guest_name,
             guest_phone = EXCLUDED.guest_phone, source = EXCLUDED.source,
             external_booking_id = EXCLUDED.external_booking_id,
             status = EXCLUDED.status, updated_at = now(),
             revision = reservations.revision + 1
           WHERE (reservations.room_id, reservations.check_in,
                  reservations.check_out, reservations.guest_name,
                  reservations.guest_phone, reservations.source,
                  reservations.external_booking_id, reservations.status)
             IS DISTINCT FROM
                 (EXCLUDED.room_id, EXCLUDED.check_in, EXCLUDED.check_out,
                  EXCLUDED.guest_name, EXCLUDED.guest_phone, EXCLUDED.source,
                  EXCLUDED.external_booking_id, EXCLUDED.status)
           RETURNING id, business_id, reservation_key, room_id, check_in,
                     check_out, guest_name, guest_phone, source,
                     external_booking_id, status, revision""",
        {"business_id": business_id, **booking},
    )
    row = cursor.fetchone()
    if row is not None:
        return row, True
    # An exact retry made no update. Read back its canonical row and avoid
    # emitting another mirror event for the same state.
    cursor.execute(
        """SELECT id, business_id, reservation_key, room_id, check_in,
                  check_out, guest_name, guest_phone, source,
                  external_booking_id, status, revision
           FROM reservations WHERE business_id = %s AND reservation_key = %s""",
        (business_id, booking["reservation_key"]),
    )
    return cursor.fetchone(), False


def enqueue_workpeg_row(cursor, business_id, reservation):
    """Queue a channel snapshot for the Workpeg table in the same transaction."""
    row_data = {
        "reservation_key": reservation["reservation_key"],
        "room_id": reservation["room_id"],
        "check_in": reservation["check_in"].isoformat(),
        "check_out": reservation["check_out"].isoformat(),
        "guest_name": reservation["guest_name"],
        "guest_phone": reservation["guest_phone"],
        "source": reservation["source"],
        "external_booking_id": reservation["external_booking_id"] or "",
        "status": reservation["status"],
    }
    digest_input = json.dumps(row_data, sort_keys=True, separators=(",", ":"))
    event_id = hashlib.sha256(
        f"{business_id}:{reservation['reservation_key']}:{reservation['revision']}:{digest_input}".encode()
    ).hexdigest()
    cursor.execute(
        """INSERT INTO workpeg_outbox (event_id, business_id, row_data)
           VALUES (%s, %s, %s::jsonb) ON CONFLICT (event_id) DO NOTHING""",
        (event_id, business_id, digest_input),
    )


def save_workpeg_snapshot(
    pool, business_id, rooms, reservations, candidate,
    legacy_snapshot_complete=False,
):
    """Import pre-existing Workpeg rows once, then save new manual bookings."""
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cursor:
                upsert_rooms(cursor, business_id, rooms)
                # Serialize first-save imports so parallel receptionists do not
                # race to bootstrap the same business from Workpeg.
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    ("legacy-import:" + business_id,),
                )
                cursor.execute(
                    """SELECT legacy_reservations_imported_at
                       FROM workpeg_business_state WHERE business_id = %s""",
                    (business_id,),
                )
                state = cursor.fetchone()
                if state is None:
                    if not legacy_snapshot_complete:
                        raise LegacyImportRequired()
                    import_workpeg_rows(cursor, business_id, reservations)
                    cursor.execute(
                        """INSERT INTO workpeg_business_state
                             (business_id, legacy_reservations_imported_at)
                           VALUES (%s, now())""",
                        (business_id,),
                    )
                row, _ = save_reservation(cursor, business_id, candidate)
                return row


def save_workpeg_rooms(pool, business_id, rooms):
    """Synchronize a receptionist's room activation edit before it commits."""
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cursor:
                upsert_rooms(cursor, business_id, rooms)
                return {"rooms": len(rooms)}


def save_channel_reservation(pool, business_id, candidate):
    """Store an OTA/webhook event through the same atomic booking constraint."""
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cursor:
                booking = validate_booking(candidate)
                if booking["external_booking_id"]:
                    lock_channel_booking(
                        cursor, business_id, booking["source"],
                        booking["external_booking_id"],
                    )
                    cursor.execute(
                        """SELECT 1 FROM channel_cancellations
                           WHERE business_id = %s AND source = %s
                             AND external_booking_id = %s""",
                        (business_id, booking["source"], booking["external_booking_id"]),
                    )
                    if cursor.fetchone() is not None:
                        # Cancellation may arrive before the provider's create
                        # webhook. Return an ignored terminal state, not a row.
                        return {
                            "reservation_key": booking["reservation_key"],
                            "room_id": booking["room_id"],
                            "status": "cancelled",
                        }
                row, changed = save_reservation(cursor, business_id, candidate)
                if changed:
                    enqueue_workpeg_row(cursor, business_id, row)
                return row
