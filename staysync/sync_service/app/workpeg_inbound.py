"""Writing booking-site bookings into the business's Workpeg tables.

The peg declares an ``inbound`` permission (workpeg.json, booking_sync).
When an owner allows it, Workpeg posts a signed ``permission.granted``
callback here carrying a ``wpin_`` key that may add rows to the peg's
tables. The key is checked with Workpeg, encrypted and kept; rows waiting
in the outbox are then posted with it. A key can only add rows: changes and
cancellations reach the front desk as Activity rows they apply themselves.
"""
import hashlib
import hmac
import json
import time

import requests

from app import config, store

MAX_SKEW = 300
MAX_ATTEMPTS = 20


class BadCallback(Exception):
    pass


def _fernet():
    if not config.ENCRYPTION_KEY:
        raise RuntimeError("STAYSYNC_ENCRYPTION_KEY is not set.")
    from cryptography.fernet import Fernet
    return Fernet(config.ENCRYPTION_KEY.encode("ascii"))


def verify_callback(headers, raw, now=None):
    if not config.PERMISSION_SECRET:
        raise BadCallback("This service has no permission secret configured.")
    stamp = headers.get("x-workpeg-timestamp", "")
    signature = headers.get("x-workpeg-signature", "")
    if not stamp.isdigit() or abs((now or time.time()) - int(stamp)) > MAX_SKEW:
        raise BadCallback("Stale or missing timestamp.")
    expected = "v1=" + hmac.new(config.PERMISSION_SECRET.encode("utf-8"),
                                stamp.encode("ascii") + b"." + raw,
                                hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise BadCallback("Bad signature.")
    try:
        body = json.loads(raw)
    except ValueError:
        raise BadCallback("Body is not JSON.") from None
    if not isinstance(body, dict):
        raise BadCallback("Body is not an object.")
    return headers.get("x-workpeg-event", "") or body.get("event", ""), body


def _whoami(key):
    try:
        response = requests.get(f"{config.WORKPEG_API}/v1/inbound/whoami/",
                                headers={"Authorization": f"Bearer {key}"},
                                timeout=10)
    except requests.RequestException:
        return None
    return response.json() if response.status_code == 200 else None


def handle_callback(db, event, body):
    business = str(body.get("business", ""))
    sequence = int(body.get("sequence", 0) or 0)
    if not business:
        raise BadCallback("No business in the callback.")
    with db.transaction() as tx:
        current = tx.one("SELECT sequence FROM inbound_keys WHERE business = ?",
                         (business,))
    if current is not None and sequence and sequence <= current["sequence"]:
        return "ignored"               # an older or repeated delivery
    if event.endswith("granted") or event.endswith("rotated"):
        key = body.get("key", "")
        if not isinstance(key, str) or not key.startswith("wpin_"):
            raise BadCallback("No inbound key in the callback.")
        if _whoami(key) is None:
            raise BadCallback("Workpeg did not confirm the key.")
        encrypted = _fernet().encrypt(key.encode("ascii")).decode("ascii")
        with db.transaction() as tx:
            tx.execute(
                "INSERT INTO inbound_keys (business, key_id, key_enc, sequence,"
                " active, updated_at) VALUES (?, ?, ?, ?, 1, ?)"
                " ON CONFLICT (business) DO UPDATE SET key_id = excluded.key_id,"
                " key_enc = excluded.key_enc, sequence = excluded.sequence,"
                " active = 1, updated_at = excluded.updated_at",
                (business, str(body.get("key_id", "")), encrypted, sequence,
                 store.now_iso()))
        return "stored"
    if event.endswith("revoked") or event.endswith("denied"):
        with db.transaction() as tx:
            tx.execute("UPDATE inbound_keys SET active = 0, sequence = ?,"
                       " updated_at = ? WHERE business = ?",
                       (sequence, store.now_iso(), business))
        return "revoked"
    return "ignored"


def push(db, limit=100):
    """Post waiting rows to Workpeg. Returns how many were written."""
    with db.transaction() as tx:
        rows = [r for r in store.pending(tx, limit) if r["attempts"] < MAX_ATTEMPTS]
        keys = {k["business"]: k for k in tx.all(
            "SELECT * FROM inbound_keys WHERE active = 1")}
    sent = 0
    throttled = set()
    for row in rows:
        key_row = keys.get(row["business"])
        if key_row is None or row["business"] in throttled:
            continue                   # not allowed yet: keep it waiting
        key = _fernet().decrypt(key_row["key_enc"].encode("ascii")).decode("ascii")
        try:
            response = requests.post(
                f"{config.WORKPEG_API}/v1/inbound/rows/",
                headers={"Authorization": f"Bearer {key}",
                         "Idempotency-Key": row["id"][:100],
                         "Content-Type": "application/json"},
                data=json.dumps({"table": row["table_alias"],
                                 "data": json.loads(row["data"])}),
                timeout=15)
        except requests.RequestException:
            continue
        with db.transaction() as tx:
            if response.status_code in (200, 201):
                store.mark_sent(tx, row["id"])
                sent += 1
            elif response.status_code in (409, 429):
                throttled.add(row["business"])
            elif response.status_code in (401, 403):
                tx.execute("UPDATE inbound_keys SET active = 0 WHERE business = ?",
                           (row["business"],))
                throttled.add(row["business"])
            else:
                store.mark_failed(tx, row["id"])
    return sent
