"""Availability: the one place that decides whether a room is free.

Every booking, from the front desk or from a booking site's calendar, is
recorded here per business and room. A desk save is refused when it would
overlap a stay that holds the room. A booking site's booking is never
refused (it already happened on that site), so an overlap is recorded as a
``conflict`` and reported to the front desk as a double booking.
"""
import hashlib
import json
import secrets
from datetime import date, datetime, timedelta, timezone

from app import domain
from app.domain import BookingError, OCCUPYING


class Conflict(Exception):
    """The room is already held for some of those nights."""


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today_iso():
    return datetime.now(timezone.utc).date().isoformat()


def _in(values):
    return "(" + ",".join("?" for _ in values) + ")"


# ---- Rooms and channels ------------------------------------------------

def upsert_room(tx, business, room):
    code = room["code"].strip()
    clash = tx.one(
        "SELECT room_key FROM rooms WHERE business = ? AND lower(code) = lower(?)"
        " AND room_key <> ?", (business, code, room["room_key"]))
    if clash:
        raise Conflict(f"Another room already uses the code {code}.")
    tx.execute(
        "INSERT INTO rooms (business, room_key, code, name, active, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (business, room_key) DO UPDATE SET code = excluded.code,"
        " name = excluded.name, active = excluded.active,"
        " updated_at = excluded.updated_at",
        (business, room["room_key"], code, room["name"].strip(),
         1 if room["active"] else 0, now_iso()))


def get_room(tx, business, room_key):
    return tx.one("SELECT * FROM rooms WHERE business = ? AND room_key = ?",
                  (business, room_key))


def upsert_channel(tx, business, channel):
    """Record a booking site's calendar link for a room; returns the token
    of the export feed that site should import."""
    if get_room(tx, business, channel["room_key"]) is None:
        raise BookingError("That room is not set up in StaySync yet. "
                           "Save the room again, then add the channel.")
    found = tx.one("SELECT feed_token FROM channels WHERE business = ? AND "
                   "channel_key = ?", (business, channel["channel_key"]))
    token = found["feed_token"] if found else secrets.token_urlsafe(24)
    tx.execute(
        "INSERT INTO channels (business, channel_key, room_key, source,"
        " import_url, feed_token, active, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (business, channel_key) DO UPDATE SET"
        " room_key = excluded.room_key, source = excluded.source,"
        " import_url = excluded.import_url, active = excluded.active,"
        " updated_at = excluded.updated_at",
        (business, channel["channel_key"], channel["room_key"],
         channel["source"], channel["import_url"], token,
         1 if channel["active"] else 0, now_iso()))
    return token


def active_channels(tx):
    return tx.all("SELECT * FROM channels WHERE active = 1 "
                  "ORDER BY last_sync_at IS NOT NULL, last_sync_at")


def record_sync(tx, channel, status, error):
    """Store the outcome of a sync; returns True when the status changed,
    so the front desk hears about a broken link once, not every poll."""
    changed = (channel.get("last_status") != status
               or (status == "error" and channel.get("last_error") != error))
    tx.execute("UPDATE channels SET last_sync_at = ?, last_status = ?,"
               " last_error = ? WHERE business = ? AND channel_key = ?",
               (now_iso(), status, error, channel["business"],
                channel["channel_key"]))
    return changed


# ---- Desk bookings -----------------------------------------------------

def _holding(tx, business, room_key, check_in, check_out, exclude_key):
    return tx.all(
        "SELECT * FROM reservations WHERE business = ? AND room_key = ?"
        f" AND status IN {_in(OCCUPYING)} AND check_in < ? AND check_out > ?"
        " AND reservation_key <> ? ORDER BY check_in",
        (business, room_key, *OCCUPYING, check_out, check_in, exclude_key))


def claim(tx, business, res):
    """Record a desk save, or raise Conflict / BookingError."""
    domain.check_stay(res["check_in"], res["check_out"])
    if res["status"] not in domain.STATUSES:
        raise BookingError("Unknown reservation status.")
    room = get_room(tx, business, res["room_key"])
    if room is None:
        raise BookingError("That room is not set up in StaySync. "
                           "Open Rooms and save it again.")
    tx.lock_room(business, res["room_key"])
    key = res["reservation_key"]
    before = tx.one("SELECT * FROM reservations WHERE business = ? AND "
                    "reservation_key = ?", (business, key))
    moved = (before is None or before["room_key"] != res["room_key"]
             or before["check_in"] != res["check_in"]
             or before["check_out"] != res["check_out"])
    if res["status"] in OCCUPYING:
        if moved and not room["active"]:
            raise BookingError(f"Room {room['code']} is closed for bookings.")
        # A known double booking may be saved unchanged (a note, a phone
        # number) until staff move it; anything else must be free.
        keep_conflict = (res["status"] == "conflict" and not moved)
        if not keep_conflict:
            held = _holding(tx, business, res["room_key"], res["check_in"],
                            res["check_out"], key)
            if held:
                first = held[0]
                raise Conflict(
                    f"Room {room['code']} is already booked from "
                    f"{first['check_in']} to {first['check_out']} "
                    f"({domain.source_label(first['source'])}).")
    status = res["status"]
    if status == "conflict" and moved:
        status = "confirmed"           # moved somewhere free: resolved
    tx.execute(
        "INSERT INTO reservations (business, reservation_key, room_key,"
        " check_in, check_out, status, source, channel_key, external_id,"
        " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (business, reservation_key) DO UPDATE SET"
        " room_key = excluded.room_key, check_in = excluded.check_in,"
        " check_out = excluded.check_out, status = excluded.status,"
        " updated_at = excluded.updated_at",
        (business, key, res["room_key"], res["check_in"], res["check_out"],
         status, res["source"], None, res.get("external_id") or None,
         now_iso()))
    return status


# ---- Booking-site feeds --------------------------------------------------

BLOCK_WORDS = ("not available", "blocked", "closed", "unavailable")


def _is_block(summary):
    """Feeds write a blocked night and a booking alike; only a summary that
    says 'reserved' is surely a guest's booking."""
    text = summary.lower()
    return "reserved" not in text and (not text or any(w in text for w in BLOCK_WORDS))


def _guest_label(event, label):
    summary = event["summary"]
    if not summary:
        return f"{label} booking"
    if _is_block(summary):
        return f"Blocked on {label}"
    if summary.lower() in ("reserved", "reservation", "booked"):
        return f"{label} guest"
    return summary[:120]


def _outbox(tx, business, alias, row_id, data):
    tx.execute(
        "INSERT INTO outbox (id, business, table_alias, data, created_at,"
        " attempts) VALUES (?, ?, ?, ?, ?, 0) ON CONFLICT (id) DO NOTHING",
        (row_id, business, alias, json.dumps(data, sort_keys=True), now_iso()))


def activity(tx, business, kind, message, extra):
    data = {"kind": kind, "message": message, "happened_at": now_iso()}
    data.update(extra)
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    _outbox(tx, business, "activity", "act-" + digest[:40], data)


def reservation_key(channel, uid):
    digest = hashlib.sha256(f"{channel['channel_key']}|{uid}".encode()).hexdigest()
    return f"{channel['source']}:{digest[:24]}"


def ingest(tx, channel, events, today=None):
    """Bring one channel's feed into availability. Returns counts."""
    today = today or today_iso()
    business = channel["business"]
    room = get_room(tx, business, channel["room_key"])
    if room is None:
        return {"new": 0, "conflicts": 0, "cancelled": 0, "changed": 0}
    tx.lock_room(business, channel["room_key"])
    label = domain.source_label(channel["source"])
    room_label = f"Room {room['code']}"
    known = {r["external_id"]: r for r in tx.all(
        "SELECT * FROM reservations WHERE business = ? AND channel_key = ?",
        (business, channel["channel_key"]))}
    ignored = {r["uid"] for r in tx.all(
        "SELECT uid FROM ignored_uids WHERE business = ? AND channel_key = ?",
        (business, channel["channel_key"]))}
    counts = {"new": 0, "conflicts": 0, "cancelled": 0, "changed": 0}
    seen = set()

    for ev in sorted(events, key=lambda e: e["check_in"]):
        if ev["cancelled"] or ev["check_out"] <= today:
            continue
        uid = ev["uid"]
        seen.add(uid)
        if uid in ignored:
            continue
        mine = known.get(uid)
        if mine is not None:
            if mine["status"] in ("cancelled", "checked_out"):
                continue               # a closed booking never comes back
            if (mine["check_in"], mine["check_out"]) != (ev["check_in"], ev["check_out"]):
                held = _holding(tx, business, room["room_key"], ev["check_in"],
                                ev["check_out"], mine["reservation_key"])
                status = "conflict" if held else mine["status"]
                tx.execute("UPDATE reservations SET check_in = ?, check_out = ?,"
                           " status = ?, updated_at = ? WHERE business = ? AND"
                           " reservation_key = ?",
                           (ev["check_in"], ev["check_out"], status, now_iso(),
                            business, mine["reservation_key"]))
                counts["changed"] += 1
                activity(tx, business, "changed",
                         f"{label} changed a booking in {room_label} to "
                         f"{ev['check_in']} – {ev['check_out']}.",
                         {"reservation_key": mine["reservation_key"],
                          "room_key": room["room_key"], "source": channel["source"],
                          "check_in": ev["check_in"], "check_out": ev["check_out"],
                          "status": status})
            continue

        held = _holding(tx, business, room["room_key"], ev["check_in"],
                        ev["check_out"], "")
        others = [h for h in held if h["channel_key"] != channel["channel_key"]]
        if (others and _is_block(ev["summary"])
                and domain.covered(ev["check_in"], ev["check_out"],
                                   [(h["check_in"], h["check_out"]) for h in others])):
            # Our own export coming back: the site is showing the nights
            # StaySync told it to block. Remember it and move on.
            tx.execute("INSERT INTO ignored_uids (business, channel_key, uid,"
                       " created_at) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                       (business, channel["channel_key"], uid, now_iso()))
            continue

        key = reservation_key(channel, uid)
        status = "conflict" if held else "confirmed"
        tx.execute(
            "INSERT INTO reservations (business, reservation_key, room_key,"
            " check_in, check_out, status, source, channel_key, external_id,"
            " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (business, reservation_key) DO NOTHING",
            (business, key, room["room_key"], ev["check_in"], ev["check_out"],
             status, channel["source"], channel["channel_key"], uid, now_iso()))
        _outbox(tx, business, "reservations", "res-" + key, {
            "reservation_key": key,
            "room_key": room["room_key"],
            "room_code": room["code"],
            "room_name": room["name"],
            "guest_name": _guest_label(ev, label),
            "check_in": ev["check_in"],
            "check_out": ev["check_out"],
            "source": channel["source"],
            "external_id": uid,
            "status": status,
            "notes": ev["description"],
        })
        counts["new"] += 1
        if held:
            counts["conflicts"] += 1
            first = held[0]
            activity(tx, business, "conflict",
                     f"Double booking: {label} sold {room_label} for "
                     f"{ev['check_in']} – {ev['check_out']}, which overlaps a "
                     f"{domain.source_label(first['source'])} booking.",
                     {"reservation_key": key, "room_key": room["room_key"],
                      "source": channel["source"], "check_in": ev["check_in"],
                      "check_out": ev["check_out"], "status": "conflict"})
        else:
            activity(tx, business, "new",
                     f"New {label} booking in {room_label}: "
                     f"{ev['check_in']} – {ev['check_out']}.",
                     {"reservation_key": key, "room_key": room["room_key"],
                      "source": channel["source"], "check_in": ev["check_in"],
                      "check_out": ev["check_out"], "status": "confirmed"})

    # A future booking that left the feed was cancelled on that site.
    for uid, mine in known.items():
        if (uid not in seen and mine["status"] in OCCUPYING
                and mine["check_out"] > today):
            tx.execute("UPDATE reservations SET status = 'cancelled',"
                       " updated_at = ? WHERE business = ? AND reservation_key = ?",
                       (now_iso(), business, mine["reservation_key"]))
            counts["cancelled"] += 1
            activity(tx, business, "cancelled",
                     f"{label} cancelled a booking in {room_label} "
                     f"({mine['check_in']} – {mine['check_out']}).",
                     {"reservation_key": mine["reservation_key"],
                      "room_key": room["room_key"], "source": channel["source"],
                      "check_in": mine["check_in"], "check_out": mine["check_out"],
                      "status": "cancelled"})
    return counts


def feed(tx, feed_token, today=None):
    """The busy nights one booking site should block for one room: every
    stay that holds the room, except the ones that came from that site."""
    channel = tx.one("SELECT * FROM channels WHERE feed_token = ?", (feed_token,))
    if channel is None:
        return None
    room = get_room(tx, channel["business"], channel["room_key"])
    if room is None:
        return None
    since = (date.fromisoformat(today or today_iso()) - timedelta(days=1)).isoformat()
    name = f"StaySync {room['code']} for {domain.source_label(channel['source'])}"
    if not room["active"]:
        # A closed room is closed everywhere, for the next year.
        start = date.fromisoformat(today or today_iso())
        return name, [{"uid": f"closed-{room['room_key']}@staysync",
                       "check_in": start.isoformat(),
                       "check_out": (start + timedelta(days=365)).isoformat()}]
    rows = tx.all(
        "SELECT reservation_key, check_in, check_out FROM reservations"
        f" WHERE business = ? AND room_key = ? AND status IN {_in(OCCUPYING)}"
        " AND check_out >= ? AND (channel_key IS NULL OR channel_key <> ?)"
        " ORDER BY check_in",
        (channel["business"], channel["room_key"], *OCCUPYING, since,
         channel["channel_key"]))
    return name, [{"uid": f"{r['reservation_key']}@staysync",
                   "check_in": r["check_in"], "check_out": r["check_out"]}
                  for r in rows]


# ---- Outbox ------------------------------------------------------------

def pending(tx, limit):
    return tx.all("SELECT * FROM outbox WHERE sent_at IS NULL"
                  " ORDER BY created_at LIMIT ?", (limit,))


def mark_sent(tx, row_id):
    tx.execute("UPDATE outbox SET sent_at = ? WHERE id = ?", (now_iso(), row_id))


def mark_failed(tx, row_id):
    tx.execute("UPDATE outbox SET attempts = attempts + 1 WHERE id = ?", (row_id,))
