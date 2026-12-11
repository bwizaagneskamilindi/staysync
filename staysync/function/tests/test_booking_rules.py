"""Offline tests for reservation validation and room availability."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

# Import the deployed function module from the peg's function directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import main as booking  # noqa: E402


class Response:
    """Small requests.Response stand-in for deterministic API fixtures."""

    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


class BookingRulesTests(unittest.TestCase):
    @patch.object(booking, "sync_workpeg_rooms")
    def test_post_save_room_registers_its_new_workpeg_row_id(self, mock_sync):
        context = {
            "business": "test-business",
            "table": {"namespace": "rooms"},
            "row": {"id": 42},
        }
        payload = {"name": "Room 42", "code": "R42", "active": True}

        result = booking.main(context, payload)

        self.assertEqual(result, payload)
        mock_sync.assert_called_once_with(
            context,
            "test-business",
            [{"id": 42, "data": payload}],
        )

    @patch.object(booking, "sync_workpeg_reservation")
    @patch.object(booking.requests, "get")
    def test_new_reservation_reads_only_the_selected_active_room(self, mock_get, mock_sync):
        room = {"id": 42, "data": {"name": "Room 42", "code": "R42", "active": True}}

        def fake_get(url, **kwargs):
            if url.endswith("/tables/"):
                return Response([{"uuid": "rooms-table"}])
            return Response(room)

        mock_get.side_effect = fake_get
        context = {
            "token": "test-token", "business": "test-business",
            "table": {"uuid": "reservations-table"},
        }
        payload = {
            "room_id": "42", "check_in": "2026-12-10",
            "check_out": "2026-12-12", "guest_name": "Guest",
            "guest_phone": "+250700000000", "source": "phone",
        }

        result = booking.main(context, payload)

        self.assertTrue(result["reservation_key"].startswith("manual:"))
        mock_sync.assert_called_once_with(
            context, "test-business", [room], [], result,
        )

    def test_adjacent_stays_allow_same_day_turnover(self):
        candidate = {"room_id": "room-1", "check_in": "2026-12-10", "check_out": "2026-12-12"}
        saved = [{"data": {"room_id": "room-1", "check_in": "2026-12-08", "check_out": "2026-12-10", "status": "confirmed"}}]
        self.assertIsNone(booking.find_room_conflict(candidate, saved))

    def test_overlapping_stay_in_same_room_is_rejected(self):
        candidate = {"room_id": "room-1", "check_in": "2026-12-10", "check_out": "2026-12-12"}
        saved = [{"id": 8, "data": {"room_id": "room-1", "check_in": "2026-12-11", "check_out": "2026-12-13", "status": "confirmed"}}]
        self.assertEqual(booking.find_room_conflict(candidate, saved)["id"], 8)

    def test_other_rooms_and_cancelled_rows_do_not_conflict(self):
        candidate = {"room_id": "room-1", "check_in": "2026-12-10", "check_out": "2026-12-12"}
        saved = [
            {"data": {"room_id": "room-1", "check_in": "2026-12-11", "check_out": "2026-12-13", "status": "cancelled"}},
            {"data": {"room_id": "room-2", "check_in": "2026-12-11", "check_out": "2026-12-13", "status": "confirmed"}},
        ]
        self.assertIsNone(booking.find_room_conflict(candidate, saved))

    @patch.object(booking, "sync_workpeg_reservation")
    @patch.object(booking.requests, "get")
    def test_cancellation_does_not_need_to_read_the_room_catalog(self, mock_get, mock_sync):
        result = booking.main(
            {"token": "test-token", "business": "test-business", "table": {"uuid": "reservations-table"}},
            {"reservation_key": "key-1", "room_id": "room-1", "check_in": "2026-12-10", "check_out": "2026-12-12", "status": "cancelled"},
        )
        self.assertEqual(result["status"], "cancelled")
        mock_sync.assert_called_once()
        mock_get.assert_not_called()

    def test_invalid_or_nonpositive_stay_is_rejected(self):
        with self.assertRaises(ValueError):
            booking.validate_stay({"room_id": "room-1", "check_in": "2026-12-12", "check_out": "2026-12-12"})
        with self.assertRaises(ValueError):
            booking.validate_stay({"room_id": "room-1", "check_in": "12/10/2026", "check_out": "2026-12-12"})


if __name__ == "__main__":
    unittest.main()
