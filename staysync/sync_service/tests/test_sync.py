"""The rules that stop double bookings, end to end through the store and
the HTTP routes, on a throwaway SQLite database."""
import hashlib
import hmac
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["STAYSYNC_RUN_WORKER"] = "0"
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["STAYSYNC_PUBLIC_URL"] = "https://sync.test"

import pytest  # noqa: E402

from app import domain, ical, store  # noqa: E402
from app.db import Database  # noqa: E402

TODAY = "2027-01-10"
BIZ = "biz-1"


@pytest.fixture()
def db(tmp_path):
    return Database("sqlite:///" + str(tmp_path / "s.db"))


def setup_room(db, room_key="r101", code="101", active=True):
    with db.transaction() as tx:
        store.upsert_room(tx, BIZ, {"room_key": room_key, "code": code,
                                    "name": "Garden view", "active": active})


def add_channel(db, channel_key, source, room_key="r101"):
    with db.transaction() as tx:
        token = store.upsert_channel(tx, BIZ, {
            "channel_key": channel_key, "room_key": room_key, "source": source,
            "import_url": "https://example.com/x.ics", "active": True})
        return token, tx.one("SELECT * FROM channels WHERE channel_key = ?",
                             (channel_key,))


def desk(db, key, check_in, check_out, status="confirmed", room_key="r101"):
    with db.transaction() as tx:
        return store.record(tx, BIZ, {
            "reservation_key": key, "room_key": room_key, "check_in": check_in,
            "check_out": check_out, "status": status, "source": "phone"})


def event(uid, check_in, check_out, summary="Reserved"):
    return {"uid": uid, "check_in": check_in, "check_out": check_out,
            "summary": summary, "description": "", "cancelled": False}


def ingest(db, channel, events):
    with db.transaction() as tx:
        return store.ingest(tx, channel, events, today=TODAY)


def outbox(db, alias):
    with db.transaction() as tx:
        return [json.loads(r["data"]) for r in tx.all(
            "SELECT data FROM outbox WHERE table_alias = ? ORDER BY created_at",
            (alias,))]


# ---- Domain and iCal -----------------------------------------------------

def test_dates():
    with pytest.raises(domain.BookingError):
        domain.check_stay("2027-01-12", "2027-01-12")
    with pytest.raises(domain.BookingError):
        domain.check_stay("2027-02-30", "2027-03-01")
    assert domain.covered("2027-01-12", "2027-01-15",
                          [("2027-01-10", "2027-01-13"), ("2027-01-13", "2027-01-20")])
    assert not domain.covered("2027-01-12", "2027-01-15", [("2027-01-12", "2027-01-14")])


def test_parse_airbnb_and_booking_feeds():
    text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTAMP:20270101T000000Z\r\n"
            "DTSTART;VALUE=DATE:20270112\r\nDTEND;VALUE=DATE:20270115\r\n"
            "SUMMARY:Reserved\r\nUID:abc@airbnb.com\r\nDESCRIPTION:Reservation URL\r\n"
            " : https://www.airbnb.com/hosting/reservations/details/X\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20270120\r\n"
            "SUMMARY:CLOSED - Not available\r\nUID:b1\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    a, b = ical.parse(text)
    assert (a["uid"], a["check_in"], a["check_out"]) == ("abc@airbnb.com", "2027-01-12", "2027-01-15")
    assert "details/X" in a["description"]
    assert (b["check_in"], b["check_out"]) == ("2027-01-20", "2027-01-21")


def test_render_round_trips():
    out = ical.render("Room 101", [{"uid": "k@staysync", "check_in": "2027-01-12",
                                    "check_out": "2027-01-15"}])
    assert "SUMMARY:Not available" in out
    assert ical.parse(out)[0]["check_out"] == "2027-01-15"


# ---- Desk bookings -------------------------------------------------------

def test_desk_overlap_is_recorded_as_conflict(db):
    setup_room(db)
    assert desk(db, "a", "2027-01-12", "2027-01-15") == "confirmed"
    assert desk(db, "b", "2027-01-14", "2027-01-16") == "conflict"
    assert desk(db, "c", "2027-01-15", "2027-01-17") == "conflict"   # overlaps b
    desk(db, "b", "2027-01-14", "2027-01-16", status="cancelled")
    # Saved again once the clash is gone, a conflict resolves itself.
    assert desk(db, "c", "2027-01-15", "2027-01-17", status="conflict") == "confirmed"


def test_unknown_room_is_registered_from_the_booking(db):
    with db.transaction() as tx:
        status = store.record(tx, BIZ, {
            "reservation_key": "k", "room_key": "77", "check_in": "2027-01-12",
            "check_out": "2027-01-13", "status": "confirmed", "source": "phone"},
            {"code": "201", "name": "Loft", "active": True})
        assert status == "confirmed" and store.get_room(tx, BIZ, "77")["code"] == "201"


# ---- Booking-site feeds ----------------------------------------------------

def test_site_booking_blocks_other_sites_and_desk(db):
    setup_room(db)
    airbnb_token, airbnb = add_channel(db, "ch-air", "airbnb")
    booking_token, _ = add_channel(db, "ch-bdc", "booking_com")
    counts = ingest(db, airbnb, [event("u1", "2027-01-12", "2027-01-15")])
    assert counts["new"] == 1
    # Booking.com's feed now blocks those nights; Airbnb's own feed does not
    # repeat its own booking back to it.
    with db.transaction() as tx:
        _, blocks = store.feed(tx, booking_token, today=TODAY)
        _, own = store.feed(tx, airbnb_token, today=TODAY)
    assert [(b["check_in"], b["check_out"]) for b in blocks] == [("2027-01-12", "2027-01-15")]
    assert own == []
    assert desk(db, "walkin", "2027-01-13", "2027-01-14") == "conflict"
    rows = outbox(db, "reservations")
    assert rows[0]["source"] == "airbnb" and rows[0]["guest_name"] == "Airbnb guest"


def test_desk_booking_reaches_every_site_feed(db):
    setup_room(db)
    token, _ = add_channel(db, "ch-air", "airbnb")
    desk(db, "phone-1", "2027-02-01", "2027-02-03")
    with db.transaction() as tx:
        _, blocks = store.feed(tx, token, today=TODAY)
    assert blocks[0]["uid"] == "phone-1@staysync"


def test_double_booking_is_flagged_not_dropped(db):
    setup_room(db)
    desk(db, "phone-1", "2027-01-12", "2027-01-15")
    _, bdc = add_channel(db, "ch-bdc", "booking_com")
    counts = ingest(db, bdc, [event("x9", "2027-01-14", "2027-01-16")])
    assert counts["conflicts"] == 1
    assert outbox(db, "reservations")[0]["status"] == "conflict"
    assert outbox(db, "activity")[0]["kind"] == "conflict"


def test_echo_of_our_own_block_is_ignored(db):
    setup_room(db)
    desk(db, "phone-1", "2027-01-12", "2027-01-15")
    _, bdc = add_channel(db, "ch-bdc", "booking_com")
    counts = ingest(db, bdc, [event("echo", "2027-01-12", "2027-01-15",
                                    summary="CLOSED - Not available")])
    assert counts["new"] == 0 and outbox(db, "reservations") == []
    # Still ignored after the desk booking is cancelled.
    desk(db, "phone-1", "2027-01-12", "2027-01-15", status="cancelled")
    assert ingest(db, bdc, [event("echo", "2027-01-12", "2027-01-15",
                                  summary="CLOSED - Not available")])["new"] == 0


def test_cancellation_and_date_change_on_site(db):
    setup_room(db)
    token, air = add_channel(db, "ch-air", "airbnb")
    ingest(db, air, [event("u1", "2027-01-12", "2027-01-15"),
                     event("u2", "2027-01-20", "2027-01-22")])
    counts = ingest(db, air, [event("u1", "2027-01-12", "2027-01-16")])
    assert counts == {"new": 0, "conflicts": 0, "cancelled": 1, "changed": 1}
    kinds = [a["kind"] for a in outbox(db, "activity")]
    assert "cancelled" in kinds and "changed" in kinds
    desk(db, "phone-2", "2027-01-20", "2027-01-22")    # u2's nights are free
    # A cancelled booking that reappears is not booked again.
    assert ingest(db, air, [event("u1", "2027-01-12", "2027-01-16"),
                            event("u2", "2027-01-20", "2027-01-22")])["new"] == 0


def test_past_stays_are_not_imported(db):
    setup_room(db)
    _, air = add_channel(db, "ch-air", "airbnb")
    assert ingest(db, air, [event("old", "2027-01-01", "2027-01-05")])["new"] == 0


def test_closed_room_blocks_every_site(db):
    setup_room(db)
    token, _ = add_channel(db, "ch-air", "airbnb")
    setup_room(db, active=False)
    with db.transaction() as tx:
        _, blocks = store.feed(tx, token, today=TODAY)
    assert blocks[0]["check_in"] == TODAY


# ---- HTTP: signed hooks and feeds ------------------------------------------

def signed(body, key="a" * 64, kid="k1"):
    raw = json.dumps(body).encode()
    return raw, {"Content-Type": "application/json", "X-StaySync-Business": BIZ,
                 "X-StaySync-Key-ID": kid, "X-StaySync-Derived-Key": key,
                 "X-StaySync-Signature": hmac.new(key.encode(), raw, hashlib.sha256).hexdigest(),
                 "Authorization": "Bearer t"}


def test_http_flow(monkeypatch):
    from fastapi.testclient import TestClient
    from app import hook_auth, main
    monkeypatch.setattr(hook_auth, "_token_is_for", lambda business, token: True)
    client = TestClient(main.app)
    raw, headers = signed({"room_key": "r1", "code": "7", "name": "Suite", "active": True})
    assert client.post("/v1/hooks/room", content=raw, headers=headers).status_code == 200
    monkeypatch.setattr(main, "check_url", lambda url: None)
    raw, headers = signed({"channel_key": "c1", "room_key": "r1", "source": "airbnb",
                           "import_url": "https://www.airbnb.com/calendar/ical/1.ics",
                           "active": True})
    reply = client.post("/v1/hooks/channel", content=raw, headers=headers)
    assert reply.status_code == 200
    feed_url = reply.json()["export_url"]
    assert feed_url.startswith("https://sync.test/ical/")
    body = {"reservation_key": "phone:1", "room_key": "r1", "check_in": "2099-01-01",
            "check_out": "2099-01-03", "status": "confirmed", "source": "phone"}
    raw, headers = signed(body)
    assert client.post("/v1/hooks/reservation", content=raw, headers=headers).status_code == 200
    raw, headers = signed(dict(body, reservation_key="phone:2"))
    reply = client.post("/v1/hooks/reservation", content=raw, headers=headers)
    assert reply.status_code == 200 and reply.json()["status"] == "conflict"
    ics = client.get(feed_url[len("https://sync.test"):])
    assert ics.headers["content-type"].startswith("text/calendar")
    assert "DTSTART;VALUE=DATE:20990101" in ics.text
    # Another key for the same key id is refused once one is enrolled.
    raw, headers = signed(body, key="b" * 64)
    assert client.post("/v1/hooks/reservation", content=raw, headers=headers).status_code == 401
    raw, headers = signed(body)
    headers["X-StaySync-Signature"] = "0" * 64
    assert client.post("/v1/hooks/reservation", content=raw, headers=headers).status_code == 401


def test_permission_callback_signature(monkeypatch):
    from app import config, workpeg_inbound
    monkeypatch.setattr(config, "PERMISSION_SECRET", "s3cret")
    raw = b'{"business": "b"}'
    sig = "v1=" + hmac.new(b"s3cret", b"1000." + raw, hashlib.sha256).hexdigest()
    headers = {"x-workpeg-timestamp": "1000", "x-workpeg-signature": sig,
               "x-workpeg-event": "permission.granted"}
    event, body = workpeg_inbound.verify_callback(headers, raw, now=1010)
    assert event == "permission.granted" and body["business"] == "b"
    with pytest.raises(workpeg_inbound.BadCallback):
        workpeg_inbound.verify_callback(headers, raw, now=5000)
