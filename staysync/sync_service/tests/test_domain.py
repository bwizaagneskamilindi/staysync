"""Fast, offline tests for the normalized booking contract."""
import hashlib
import hmac
import sys
import unittest
from pathlib import Path

# Add the service package root so tests run from either the repo or this folder.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.auth import verify_signature
from app.domain import parse_date, validate_booking


class BookingDomainTests(unittest.TestCase):
    def test_requires_iso_dates_and_positive_length(self):
        with self.assertRaises(ValueError):
            parse_date("Check-in", "12/10/2026")
        with self.assertRaisesRegex(ValueError, "after check-in"):
            validate_booking({
                "reservation_key": "r1", "room_id": "12",
                "check_in": "2026-12-10", "check_out": "2026-12-10",
                "source": "phone",
            })

    def test_normalizes_provider_id_and_booking_fields(self):
        booking = validate_booking({
            "reservation_key": "airbnb:abc", "room_id": 12,
            "check_in": "2026-12-10", "check_out": "2026-12-12",
            "source": " AirBnB ", "guest_name": " Guest ",
            "external_booking_id": " abc ",
        })
        self.assertEqual(booking["room_id"], "12")
        self.assertEqual(booking["source"], "airbnb")
        self.assertEqual(booking["guest_name"], "Guest")
        self.assertEqual(booking["external_booking_id"], "abc")

    def test_signature_checks_exact_bytes_and_constant_time_value(self):
        key = "a" * 64
        body = b'{"room_id":"12"}'
        signature = hmac.new(key.encode(), body, hashlib.sha256).hexdigest()
        self.assertTrue(verify_signature(key, body, signature))
        self.assertFalse(verify_signature(key, body + b" ", signature))
        self.assertFalse(verify_signature("bad-key", body, signature))


if __name__ == "__main__":
    unittest.main()
