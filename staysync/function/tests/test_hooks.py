"""The post-save hook, with the sync service and the row write replaced."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from app import main as hook  # noqa: E402


def context(table, row_id=7):
    return {"business": "b1", "token": "t", "row": {"id": row_id},
            "table": {"namespace": "staysync_" + table, "uuid": "tbl"},
            "vault": {"secret": "wpv_test", "kid": "k1"}}


@pytest.fixture()
def calls(monkeypatch):
    seen = {"service": [], "writes": []}

    def fake_call(ctx, path, body):
        seen["service"].append((path, body))
        if path == "/v1/hooks/channel":
            return {"export_url": "https://sync.test/ical/tok.ics"}
        if path == "/v1/hooks/reservation" and body["room_key"] == "busy":
            return {"status": "conflict"}
        return {"status": body.get("status", "confirmed")}

    monkeypatch.setattr(hook, "call", fake_call)
    monkeypatch.setattr(hook, "write_back",
                        lambda ctx, row_id, data: seen["writes"].append((row_id, data)))
    return seen


def booking(**extra):
    row = {"guest_name": "Ada", "room_key": "3", "room_code": "101",
           "check_in": "2027-01-12", "check_out": "2027-01-15", "status": "confirmed"}
    row.update(extra)
    return row


def test_pre_save_never_blocks(calls):
    ctx = context("reservations")
    del ctx["row"]
    assert hook.main(ctx, {"anything": 1}) == {"anything": 1}
    assert calls["service"] == []


def test_desk_booking_recorded_and_keyed(calls):
    hook.main(context("reservations", 9), booking())
    path, body = calls["service"][0]
    assert path == "/v1/hooks/reservation" and body["reservation_key"] == "desk:9"
    assert calls["writes"][0][1]["reservation_key"] == "desk:9"


def test_unchanged_booking_writes_nothing_back(calls):
    hook.main(context("reservations", 9), booking(reservation_key="desk:9"))
    assert calls["writes"] == []


def test_overlap_written_back_as_conflict(calls):
    hook.main(context("reservations"), booking(room_key="busy", reservation_key="desk:7"))
    assert calls["writes"][0][1]["status"] == "conflict"


def test_bad_rows_are_skipped_not_raised(calls):
    assert "skipped" in hook.main(context("reservations"), booking(check_out="2027-01-12"))
    assert calls["service"] == []


def test_inbound_rows_are_left_alone(calls):
    ctx = dict(context("reservations"), actor="inbound")
    assert "skipped" in hook.main(ctx, booking(reservation_key="airbnb:x"))
    assert calls["service"] == []


def test_room_keyed_by_row_id(calls):
    hook.main(context("rooms", 42), {"code": "101", "name": "Garden", "active": False})
    assert calls["service"][0][1] == {"table": "tbl", "row_id": "42",
                                      "room_key": "42", "code": "101",
                                      "name": "Garden", "active": False}


def test_channel_link_written_back_once(calls):
    row = {"room_key": "42", "source": "airbnb",
           "import_url": "https://www.airbnb.com/calendar/ical/1.ics"}
    hook.main(context("channels", 5), row)
    assert calls["writes"][0][1]["export_url"] == "https://sync.test/ical/tok.ics"
    hook.main(context("channels", 5), calls["writes"][0][1])
    assert len(calls["writes"]) == 1


def test_workpeg_ai_save_with_bare_row_id_is_synced(calls):
    # Workpeg AI's writes may carry flat identifiers: the row as its id and
    # the table as its uuid.
    ctx = {"business": "b1", "token": "t", "row": 12, "table": "tbl",
           "actor": "agent", "vault": {"secret": "wpv_test", "kid": "k1"}}
    hook.main(ctx, booking())
    path, body = calls["service"][0]
    assert path == "/v1/hooks/reservation" and body["reservation_key"] == "desk:12"
