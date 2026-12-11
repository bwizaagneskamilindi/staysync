"""Optional real-Postgres test proving simultaneous claims serialize safely.

Set STAYSYNC_TEST_DATABASE_URL to a disposable PostgreSQL database to run it.
The test creates and removes its own random schema; it never alters app tables.
"""
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

TEST_DATABASE_URL = os.environ.get("STAYSYNC_TEST_DATABASE_URL", "")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import psycopg
    from psycopg.errors import ExclusionViolation
    from psycopg_pool import ConnectionPool
except ImportError:
    psycopg = None
    ExclusionViolation = Exception
    ConnectionPool = None


@unittest.skipUnless(TEST_DATABASE_URL and psycopg and ConnectionPool,
                     "set STAYSYNC_TEST_DATABASE_URL and install service requirements")
class PostgresConcurrencyTests(unittest.TestCase):
    def test_only_one_concurrent_overlapping_room_claim_commits(self):
        from app.store import (
            LegacyImportRequired, save_channel_reservation,
            save_workpeg_snapshot,
        )

        schema = "staysync_test_" + uuid4().hex
        with psycopg.connect(TEST_DATABASE_URL) as admin:
            admin.execute(f'CREATE SCHEMA "{schema}"')
        pool = ConnectionPool(
            TEST_DATABASE_URL,
            min_size=1,
            max_size=4,
            kwargs={"options": f"-csearch_path={schema},public"},
        )
        try:
            sql = Path(__file__).parents[1] / "app" / "schema.sql"
            with pool.connection() as conn:
                for statement in sql.read_text(encoding="utf-8").split(";"):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute(
                    "INSERT INTO rooms (business_id, room_id, active) VALUES (%s, %s, TRUE)",
                    ("test-business", "room-1"),
                )

            def attempt(key):
                try:
                    save_channel_reservation(pool, "test-business", {
                        "reservation_key": key, "room_id": "room-1",
                        "check_in": "2027-01-10", "check_out": "2027-01-13",
                        "source": "phone", "status": "confirmed",
                    })
                    return "saved"
                except ExclusionViolation:
                    return "overlap"

            with ThreadPoolExecutor(max_workers=2) as workers:
                outcomes = list(workers.map(attempt, ["phone:a", "airbnb:b"]))
            self.assertCountEqual(outcomes, ["saved", "overlap"])

            # A cancellation can arrive before a delayed create notification.
            # Its tombstone must keep that provider booking from reappearing.
            with pool.connection() as conn:
                conn.execute(
                    """INSERT INTO channel_cancellations
                         (business_id, source, external_booking_id)
                       VALUES (%s, %s, %s)""",
                    ("test-business", "airbnb", "late-create"),
                )
            late = save_channel_reservation(pool, "test-business", {
                "reservation_key": "airbnb:late-create", "room_id": "room-1",
                "check_in": "2027-02-10", "check_out": "2027-02-12",
                "source": "airbnb", "external_booking_id": "late-create",
            })
            self.assertEqual(late["status"], "cancelled")
            with pool.connection() as conn:
                count = conn.execute(
                    """SELECT count(*) FROM reservations
                       WHERE business_id = %s AND reservation_key = %s""",
                    ("test-business", "airbnb:late-create"),
                ).fetchone()[0]
            self.assertEqual(count, 0)

            # The first manual save asks for the old Workpeg table snapshot;
            # later saves do not need to send the full reservation history.
            bootstrap_room = [{
                "id": "boot-room",
                "data": {"code": "B1", "name": "Bootstrap room", "active": True},
            }]
            first_manual = {
                "reservation_key": "manual:first", "room_id": "boot-room",
                "check_in": "2027-03-01", "check_out": "2027-03-03",
                "source": "phone", "status": "confirmed",
            }
            with self.assertRaises(LegacyImportRequired):
                save_workpeg_snapshot(
                    pool, "bootstrap-business", bootstrap_room, [], first_manual,
                )
            save_workpeg_snapshot(
                pool, "bootstrap-business", bootstrap_room, [], first_manual,
                legacy_snapshot_complete=True,
            )
            next_manual = {
                "reservation_key": "manual:second", "room_id": "boot-room",
                "check_in": "2027-03-04", "check_out": "2027-03-06",
                "source": "phone", "status": "confirmed",
            }
            save_workpeg_snapshot(
                pool, "bootstrap-business", bootstrap_room, [], next_manual,
            )
        finally:
            pool.close()
            with psycopg.connect(TEST_DATABASE_URL) as admin:
                admin.execute(f'DROP SCHEMA "{schema}" CASCADE')


if __name__ == "__main__":
    unittest.main()
