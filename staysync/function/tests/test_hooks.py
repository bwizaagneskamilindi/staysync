"""The save hook, with the sync service replaced by a stub."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from app import main as hook  # noqa: E402

CONTEXT = {"business": "b1", "token": "t", "table": {"namespace": "staysync_reservations"},
           "vault": {"secret": "wpv_test", "kid": "k1"}}


@pytest.fixture()
def calls(monkeypatch):
    seen = []

    def fake(context, path, body):
        seen.append((path, body))
        if path == "/v1/hooks/channel":
            return {"export_url": "https://sync.test/ical/tok.ics"}
        if path == "/v1/hooks/reservation" and body["room_key"] == "taken":
            raise ValueError("Room 101 is already booked from 2027-01-12 to 2027-01-15 (Airbnb).")
        return {"status": body.get("status", "confirmed")}

    monkeypatch.setattr(hook, "call", fake)
    return seen


def booking(**extra):
    row = {"guest_name": "Ada", "room_key": "r1", "check_in": "2027-01-12",
           "check_out": "2027-01-15"}
    row.update(extra)
    return row


def test_desk_booking_gets_key_and_is_claimed(calls):
    saved = hook.main(dict(CONTEXT), booking())
    assert saved["reservation_key"].startswith("desk:")
    assert saved["source"] == "phone" and saved["status"] == "confirmed"
    assert calls[0][0] == "/v1/hooks/reservation"


def test_taken_room_refuses_the_save(calls):
    with pytest.raises(ValueError, match="already booked"):
        hook.main(dict(CONTEXT), booking(room_key="taken"))


def test_bad_dates_never_reach_the_service(calls):
    with pytest.raises(ValueError, match="after check-in"):
        hook.main(dict(CONTEXT), booking(check_out="2027-01-12"))
    with pytest.raises(ValueError, match="date"):
        hook.main(dict(CONTEXT), booking(check_in="12/01/2027"))
    assert calls == []


def test_inbound_rows_are_checked_not_claimed(calls):
    context = dict(CONTEXT, actor="inbound")
    del context["token"]
    row = booking(reservation_key="airbnb:abc", source="airbnb", status="conflict")
    assert hook.main(context, row)["status"] == "conflict"
    assert calls == []


def test_room_gets_stable_key(calls):
    context = dict(CONTEXT, table={"namespace": "staysync_rooms"})
    saved = hook.main(context, {"code": " 101 ", "name": "Garden view"})
    assert saved["room_key"].startswith("room-") and saved["code"] == "101"
    again = hook.main(context, dict(saved, active=False))
    assert again["room_key"] == saved["room_key"] and calls[1][1]["active"] is False


def test_channel_stores_export_link(calls):
    context = dict(CONTEXT, table={"namespace": "staysync_channels"})
    saved = hook.main(context, {"room_key": "r1", "source": "airbnb",
                                "import_url": "https://www.airbnb.com/calendar/ical/1.ics"})
    assert saved["export_url"] == "https://sync.test/ical/tok.ics"
    with pytest.raises(ValueError, match="https"):
        hook.main(context, {"room_key": "r1", "source": "airbnb",
                            "import_url": "http://example.com/x.ics"})


def test_post_save_is_a_no_op(calls):
    assert hook.main(dict(CONTEXT, row={"id": 5}), booking()) == booking()
    assert calls == []
