"""One small database layer for SQLite (local, tests) and PostgreSQL (prod).

SQL is written once with ``?`` placeholders; on PostgreSQL they become
``%s``. Every write runs inside ``transaction()``. On SQLite that takes the
database's write lock at once (BEGIN IMMEDIATE), so claims are serialized;
on PostgreSQL ``lock_room`` takes a row lock on the room for the same effect.
"""
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS hook_keys (
        business TEXT NOT NULL,
        kid TEXT NOT NULL,
        key_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (business, kid))""",
    """CREATE TABLE IF NOT EXISTS rooms (
        business TEXT NOT NULL,
        room_key TEXT NOT NULL,
        code TEXT NOT NULL,
        name TEXT NOT NULL,
        active INTEGER NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (business, room_key))""",
    """CREATE TABLE IF NOT EXISTS channels (
        business TEXT NOT NULL,
        channel_key TEXT NOT NULL,
        room_key TEXT NOT NULL,
        source TEXT NOT NULL,
        import_url TEXT NOT NULL,
        feed_token TEXT NOT NULL UNIQUE,
        active INTEGER NOT NULL,
        last_sync_at TEXT,
        last_status TEXT,
        last_error TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (business, channel_key))""",
    """CREATE TABLE IF NOT EXISTS reservations (
        business TEXT NOT NULL,
        reservation_key TEXT NOT NULL,
        room_key TEXT NOT NULL,
        check_in TEXT NOT NULL,
        check_out TEXT NOT NULL,
        status TEXT NOT NULL,
        source TEXT NOT NULL,
        channel_key TEXT,
        external_id TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (business, reservation_key))""",
    """CREATE INDEX IF NOT EXISTS reservations_room
        ON reservations (business, room_key, check_out)""",
    # UIDs a channel's feed showed that were only our own block coming back.
    """CREATE TABLE IF NOT EXISTS ignored_uids (
        business TEXT NOT NULL,
        channel_key TEXT NOT NULL,
        uid TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (business, channel_key, uid))""",
    # One row per grant: each owner or admin who allows booking_sync gets
    # a grant and a key of their own. state is active, paused or revoked.
    """CREATE TABLE IF NOT EXISTS inbound_grants (
        grant_id TEXT NOT NULL PRIMARY KEY,
        business TEXT NOT NULL,
        key_id TEXT NOT NULL,
        key_enc TEXT NOT NULL,
        sequence INTEGER NOT NULL,
        state TEXT NOT NULL,
        updated_at TEXT NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS inbound_grants_business
        ON inbound_grants (business, state)""",
    # Workpeg callback deliveries seen in the last ten minutes.
    """CREATE TABLE IF NOT EXISTS callback_deliveries (
        delivery TEXT NOT NULL PRIMARY KEY,
        seen_at DOUBLE PRECISION NOT NULL)""",
    # Rows waiting to be written into the business's Workpeg tables. The id
    # is the Idempotency-Key, so a retry never adds a row twice.
    """CREATE TABLE IF NOT EXISTS outbox (
        id TEXT NOT NULL PRIMARY KEY,
        business TEXT NOT NULL,
        table_alias TEXT NOT NULL,
        data TEXT NOT NULL,
        created_at TEXT NOT NULL,
        attempts INTEGER NOT NULL,
        sent_at TEXT)""",
    """CREATE INDEX IF NOT EXISTS outbox_pending
        ON outbox (sent_at, created_at)""",
]


class Database:
    def __init__(self, url):
        self.url = url
        self.postgres = url.startswith(("postgres://", "postgresql://"))
        self._local = threading.local()
        if self.postgres:
            import psycopg  # only needed in production
            self._psycopg = psycopg
        with self.transaction() as tx:
            for statement in SCHEMA:
                tx.execute(statement)

    def _connect(self):
        if self.postgres:
            return self._psycopg.connect(self.url, autocommit=True)
        path = self.url[len("sqlite:///"):] if self.url.startswith("sqlite:///") else self.url
        conn = sqlite3.connect(path, timeout=30, isolation_level=None,
                               check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _conn(self):
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._connect()
            self._local.conn = conn
        return conn

    @contextmanager
    def transaction(self):
        conn = self._conn()
        try:
            if self.postgres:
                with conn.transaction():
                    yield Tx(conn.cursor(), True)
            else:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    yield Tx(conn.cursor(), False)
                    conn.execute("COMMIT")
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
        except Exception:
            if self.postgres and conn.closed:
                self._local.conn = None
            raise


class Tx:
    def __init__(self, cursor, postgres):
        self.cursor = cursor
        self.postgres = postgres

    def execute(self, sql, params=()):
        if self.postgres:
            sql = sql.replace("?", "%s")
        self.cursor.execute(sql, params)
        return self

    def all(self, sql, params=()):
        self.execute(sql, params)
        names = [d[0] for d in self.cursor.description]
        return [dict(zip(names, row)) for row in self.cursor.fetchall()]

    def one(self, sql, params=()):
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def lock_room(self, business, room_key):
        """Serialize claims on one room (SQLite already holds the lock)."""
        if self.postgres:
            self.execute("SELECT room_key FROM rooms WHERE business = ? "
                         "AND room_key = ? FOR UPDATE", (business, room_key))
