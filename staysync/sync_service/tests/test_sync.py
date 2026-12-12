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


def test_site_booking_entered_at_desk_is_not_sent_back_to_that_site(db):
    """A booking marked as from Booking.com (the simulator, or the desk
    typing one in) blocks Airbnb but is not echoed back to Booking.com."""
    setup_room(db)
    air, _ = add_channel(db, "ch-air", "airbnb")
    bdc, _ = add_channel(db, "ch-bdc", "booking_com")
    with db.transaction() as tx:
        store.record(tx, BIZ, {
            "reservation_key": "sim:booking_com:1", "room_key": "r101",
            "check_in": "2027-02-01", "check_out": "2027-02-03",
            "status": "confirmed", "source": "booking_com"})
        _, to_airbnb = store.feed(tx, air, today=TODAY)
        _, to_booking = store.feed(tx, bdc, today=TODAY)
    assert [b["uid"] for b in to_airbnb] == ["sim:booking_com:1@staysync"]
    assert to_booking == []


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


class FakeWorkpeg:
    """Workpeg's tables as the hook routes read them back."""

    def __init__(self):
        self.tables = {"t-rooms": "staysync_rooms", "t-chan": "staysync_channels",
                       "t-res": "staysync_reservations", "t-other": "crm_contacts"}
        self.rows = {}

    def saved_row(self, business, table, row_id, token, kind):
        from app import workpeg_rows
        if business != BIZ or not token:
            raise workpeg_rows.NotConfirmed("Workpeg did not confirm this save.")
        if workpeg_rows.KINDS.get(self.tables.get(table)) != kind:
            raise workpeg_rows.NotConfirmed("That table is not StaySync's.")
        return dict(self.rows[(table, row_id)])


def test_http_flow(monkeypatch):
    from fastapi.testclient import TestClient
    from app import hook_auth, main, workpeg_rows
    monkeypatch.setattr(hook_auth, "_token_is_for", lambda business, token: True)
    wp = FakeWorkpeg()
    monkeypatch.setattr(workpeg_rows, "saved_row", wp.saved_row)
    client = TestClient(main.app)
    wp.rows[("t-rooms", "1")] = {"code": "7", "name": "Suite", "active": True}
    raw, headers = signed({"table": "t-rooms", "row_id": "1"})
    assert client.post("/v1/hooks/room", content=raw, headers=headers).status_code == 200
    monkeypatch.setattr(main, "check_url", lambda url: None)
    wp.rows[("t-chan", "5")] = {"room_key": "1", "source": "airbnb", "active": True,
                                "import_url": "https://www.airbnb.com/calendar/ical/1.ics"}
    raw, headers = signed({"table": "t-chan", "row_id": "5"})
    reply = client.post("/v1/hooks/channel", content=raw, headers=headers)
    assert reply.status_code == 200
    feed_url = reply.json()["export_url"]
    assert feed_url.startswith("https://sync.test/ical/")
    stay = {"room_key": "1", "check_in": "2099-01-01", "check_out": "2099-01-03",
            "status": "confirmed", "source": "phone", "reservation_key": None}
    wp.rows[("t-res", "21")] = stay
    wp.rows[("t-res", "22")] = stay
    raw, headers = signed({"table": "t-res", "row_id": "21"})
    reply = client.post("/v1/hooks/reservation", content=raw, headers=headers)
    assert reply.status_code == 200 and reply.json()["status"] == "confirmed"
    raw, headers = signed({"table": "t-res", "row_id": "22"})
    reply = client.post("/v1/hooks/reservation", content=raw, headers=headers)
    assert reply.status_code == 200 and reply.json()["status"] == "conflict"
    ics = client.get(feed_url[len("https://sync.test"):])
    assert ics.headers["content-type"].startswith("text/calendar")
    assert "DTSTART;VALUE=DATE:20990101" in ics.text
    # Another key for the same key id is refused once one is enrolled.
    raw, headers = signed({"table": "t-res", "row_id": "21"}, key="b" * 64)
    assert client.post("/v1/hooks/reservation", content=raw, headers=headers).status_code == 401
    raw, headers = signed({"table": "t-res", "row_id": "21"})
    headers["X-StaySync-Signature"] = "0" * 64
    assert client.post("/v1/hooks/reservation", content=raw, headers=headers).status_code == 401


def test_hook_body_cannot_say_what_was_saved(monkeypatch):
    """Only Workpeg's copy of the row counts: fields sent in the body are
    ignored, and a table that is not StaySync's, or no login, is refused."""
    from fastapi.testclient import TestClient
    from app import hook_auth, main, workpeg_rows
    monkeypatch.setattr(hook_auth, "_token_is_for", lambda business, token: True)
    wp = FakeWorkpeg()
    monkeypatch.setattr(workpeg_rows, "saved_row", wp.saved_row)
    client = TestClient(main.app)
    wp.rows[("t-rooms", "9")] = {"code": "9", "name": "Real name", "active": True}
    raw, headers = signed({"table": "t-rooms", "row_id": "9", "code": "666",
                           "name": "Forged", "active": False}, kid="k9")
    assert client.post("/v1/hooks/room", content=raw, headers=headers).status_code == 200
    with main.db.transaction() as tx:
        room = store.get_room(tx, BIZ, "9")
    assert room["code"] == "9" and room["name"] == "Real name" and room["active"]
    wp.rows[("t-other", "9")] = {"code": "1", "name": "x"}
    raw, headers = signed({"table": "t-other", "row_id": "9"}, kid="k9")
    assert client.post("/v1/hooks/room", content=raw, headers=headers).status_code == 403
    raw, headers = signed({"table": "t-res", "row_id": "21"}, kid="k9")
    headers["Authorization"] = ""
    assert client.post("/v1/hooks/reservation", content=raw, headers=headers).status_code == 403
    raw, headers = signed({"code": "1"}, kid="k9")
    assert client.post("/v1/hooks/room", content=raw, headers=headers).status_code == 422


def test_saved_row_reads_workpeg(monkeypatch):
    from app import workpeg_rows
    workpeg_rows._namespaces.clear()
    asked = []

    class Answer:
        def __init__(self, body, status=200):
            self.body, self.status_code = body, status

        def json(self):
            return self.body

    def fake_get(url, headers, timeout, allow_redirects):
        asked.append(url)
        if url.endswith("/tables/tbl/"):
            return Answer({"uuid": "tbl", "namespace": "staysync_rooms"})
        if url.endswith("/rows/4/"):
            return Answer({"id": 4, "data": {"code": "4", "name": "Four"}})
        return Answer({}, 404)

    monkeypatch.setattr(workpeg_rows.requests, "get", fake_get)
    assert workpeg_rows.saved_row("b1", "tbl", "4", "tok", "room")["name"] == "Four"
    with pytest.raises(workpeg_rows.NotConfirmed):
        workpeg_rows.saved_row("b1", "tbl", "4", "tok", "reservation")
    with pytest.raises(workpeg_rows.NotConfirmed):
        workpeg_rows.saved_row("b1", "tbl", "5", "tok", "room")
    with pytest.raises(workpeg_rows.NotConfirmed):
        workpeg_rows.saved_row("b1", "../x", "4", "tok", "room")
    with pytest.raises(workpeg_rows.NotConfirmed):
        workpeg_rows.saved_row("b1", "tbl", "4", "", "room")
    # The table's namespace was asked for once and remembered.
    assert sum(1 for u in asked if u.endswith("/tables/tbl/")) == 1


# ---- booking_sync: Workpeg's permission callback ----------------------------

SECRET = "s3cret"


def callback(event, body, delivery="d-1", stamp="1000"):
    body = dict(body, event=event, delivery=delivery)
    raw = json.dumps(body).encode()
    sig = "v1=" + hmac.new(SECRET.encode(), stamp.encode() + b"." + raw,
                           hashlib.sha256).hexdigest()
    return raw, {"x-workpeg-timestamp": stamp, "x-workpeg-signature": sig,
                 "x-workpeg-event": event, "x-workpeg-delivery": delivery}


def grant_body(grant="g1", sequence=1, key_id="a" * 32, business="biz-1"):
    return {"peg": "staysync", "kind": "inbound", "name": "booking_sync",
            "business": business, "grant": grant, "sequence": sequence,
            "key": f"wpin_{key_id}_{'s' * 43}", "key_id": key_id}


@pytest.fixture()
def inbound(monkeypatch, db):
    from cryptography.fernet import Fernet
    from app import config, workpeg_inbound
    monkeypatch.setattr(config, "PERMISSION_SECRET", SECRET)
    monkeypatch.setattr(config, "ENCRYPTION_KEY", Fernet.generate_key().decode())
    whoami = {"status": 200, "business": "biz-1"}
    monkeypatch.setattr(workpeg_inbound, "_whoami",
                        lambda key: (whoami["status"], {"business": whoami["business"]}))

    def deliver(event, body, delivery="d-1", now=1010):
        raw, headers = callback(event, body, delivery)
        ev, dl, parsed = workpeg_inbound.verify_callback(headers, raw, now=now)
        return workpeg_inbound.handle_callback(db, ev, dl, parsed, now=now)

    return workpeg_inbound, deliver, whoami


def grants(db):
    with db.transaction() as tx:
        return {g["grant_id"]: g["state"] for g in tx.all("SELECT * FROM inbound_grants")}


def test_permission_callback_signature(inbound):
    workpeg_inbound, deliver, _ = inbound
    raw, headers = callback("permission.granted", {"business": "b"})
    event, delivery, body = workpeg_inbound.verify_callback(headers, raw, now=1010)
    assert event == "permission.granted" and delivery == "d-1"
    with pytest.raises(workpeg_inbound.BadCallback):
        workpeg_inbound.verify_callback(headers, raw, now=5000)
    bad = dict(headers, **{"x-workpeg-delivery": "d-2"})
    with pytest.raises(workpeg_inbound.BadCallback):
        workpeg_inbound.verify_callback(bad, raw, now=1010)
    missing = {k: v for k, v in headers.items() if k != "x-workpeg-delivery"}
    with pytest.raises(workpeg_inbound.BadCallback):
        workpeg_inbound.verify_callback(missing, raw, now=1010)
    with pytest.raises(workpeg_inbound.BadCallback):
        workpeg_inbound.verify_callback(headers, raw + b" " * 17000, now=1010)


def test_each_admin_grant_is_kept_apart(inbound, db):
    _, deliver, _ = inbound
    assert deliver("permission.granted", grant_body("g1"), "d-1") == "stored"
    assert deliver("permission.granted", grant_body("g2", key_id="b" * 32), "d-2") == "stored"
    revoked = {"peg": "staysync", "kind": "inbound", "name": "booking_sync",
               "business": "biz-1", "grant": "g1", "sequence": 2, "key_id": "a" * 32}
    assert deliver("permission.revoked", revoked, "d-3") == "revoked"
    assert grants(db) == {"g1": "revoked", "g2": "active"}


def test_callback_refusals(inbound, db):
    workpeg_inbound, deliver, whoami = inbound
    with pytest.raises(workpeg_inbound.BadCallback):        # another peg's
        deliver("permission.granted", dict(grant_body(), peg="other"), "d-1")
    with pytest.raises(workpeg_inbound.BadCallback):        # key and key_id differ
        deliver("permission.granted", dict(grant_body(), key_id="c" * 32), "d-2")
    whoami["business"] = "someone-else"
    with pytest.raises(workpeg_inbound.BadCallback):        # whoami disagrees
        deliver("permission.granted", grant_body(), "d-3")
    whoami["business"] = "biz-1"
    assert deliver("permission.granted", grant_body(sequence=5), "d-4") == "stored"
    assert deliver("permission.granted", grant_body(sequence=5), "d-4") == "duplicate"
    with pytest.raises(workpeg_inbound.BadCallback):        # older sequence
        deliver("permission.granted", grant_body(sequence=4), "d-5")
    assert grants(db) == {"g1": "active"}


def test_pause_and_resume_follow_whoami(inbound, db):
    _, deliver, whoami = inbound
    deliver("permission.granted", grant_body(sequence=1), "d-1")
    changed = {"peg": "staysync", "kind": "inbound", "name": "booking_sync",
               "business": "biz-1", "grant": "g1"}
    whoami["status"] = 403
    assert deliver("permission.changed", dict(changed, sequence=2), "d-2") == "paused"
    whoami["status"] = 200
    assert deliver("permission.changed", dict(changed, sequence=3), "d-3") == "active"
    # A revoke naming an older, replaced key leaves the current one alone.
    old = dict(changed, sequence=4, key_id="f" * 32)
    assert deliver("permission.revoked", old, "d-4") == "ignored"
    assert grants(db) == {"g1": "active"}


def test_push_pauses_waits_and_revokes(inbound, db, monkeypatch):
    workpeg_inbound, deliver, _ = inbound
    deliver("permission.granted", grant_body(), "d-1")
    with db.transaction() as tx:
        store._outbox(tx, BIZ, "reservations", "row-1", {"guest_name": "Ada"})
    answers = []

    class Answer:
        def __init__(self, status, code=""):
            self.status_code, self.code = status, code

        def json(self):
            return {"code": self.code}

    monkeypatch.setattr(workpeg_inbound.requests, "post",
                        lambda *a, **k: answers.pop(0))
    answers.append(Answer(503))
    assert workpeg_inbound.push(db) == 0
    assert outbox_rows(db)[0]["attempts"] == 0 and grants(db) == {"g1": "active"}
    answers.append(Answer(403, "paused"))
    workpeg_inbound.push(db)
    assert grants(db) == {"g1": "paused"}
    with db.transaction() as tx:              # a resume, then a revoked key
        tx.execute("UPDATE inbound_grants SET state = 'active'")
    answers.append(Answer(401))
    workpeg_inbound.push(db)
    assert grants(db) == {"g1": "revoked"} and outbox_rows(db)[0]["sent_at"] is None


def outbox_rows(db):
    with db.transaction() as tx:
        return tx.all("SELECT * FROM outbox ORDER BY created_at")
