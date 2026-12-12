"""Writing booking-site bookings into the business's Workpeg tables.

The peg declares an ``inbound`` permission (workpeg.json, booking_sync).
Each owner or admin who allows it gets a grant of their own, and Workpeg
posts a signed ``permission.granted`` callback here carrying that grant's
``wpin_`` key. The key is checked with Workpeg (whoami), encrypted and
kept per grant; rows waiting in the outbox are then posted with any active
grant of the business. A key can only add rows: changes and cancellations
reach the front desk as Activity rows they apply themselves.

The callback is checked in the order Workpeg asks for: size, the four
X-Workpeg headers, the timestamp, the signature, event and delivery
matching the body, a delivery not seen in the last ten minutes, a callback
for this peg's own permission, the key matching its key_id, whoami agreeing,
and a sequence newer than the one held for that grant. Only then is the key
stored and the call answered 2xx, because any other answer makes Workpeg
revoke the new key.
"""
import hashlib
import hmac
import json
import time

import requests

from app import config, store

PEG = "staysync"
PERMISSION = "booking_sync"
MAX_SKEW = 300
MAX_CALLBACK = 16 * 1024
DELIVERY_MEMORY = 600
MAX_ATTEMPTS = 20
# A 403 with one of these codes is Workpeg pausing the key, not ending it:
# a permission.changed notice tells us when it is back.
PAUSED_CODES = ("paused", "peg_off", "turned_off")


class BadCallback(Exception):
    pass


def _fernet():
    if not config.ENCRYPTION_KEY:
        raise RuntimeError("STAYSYNC_ENCRYPTION_KEY is not set.")
    from cryptography.fernet import Fernet
    return Fernet(config.ENCRYPTION_KEY.encode("ascii"))


def _uuid_of(value):
    """A business or grant as Workpeg may write it: an id, or an object
    carrying one."""
    if isinstance(value, dict):
        value = value.get("uuid") or value.get("id") or ""
    return str(value or "")


# ---- The callback -----------------------------------------------------------

def verify_callback(headers, raw, now=None):
    """Return (event, delivery, body) of a genuine Workpeg callback, or raise
    BadCallback."""
    if not config.PERMISSION_SECRET:
        raise BadCallback("This service has no permission secret configured.")
    if len(raw) > MAX_CALLBACK:
        raise BadCallback("Callback too large.")
    stamp = headers.get("x-workpeg-timestamp", "")
    signature = headers.get("x-workpeg-signature", "")
    event = headers.get("x-workpeg-event", "")
    delivery = headers.get("x-workpeg-delivery", "")
    if not (stamp and signature and event and delivery):
        raise BadCallback("A Workpeg header is missing.")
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
    if body.get("event") != event or body.get("delivery") != delivery:
        raise BadCallback("The body does not match its headers.")
    return event, delivery, body


def _is_ours(body):
    peg = body.get("peg")
    if isinstance(peg, dict):
        peg = peg.get("namespace") or peg.get("name")
    return (peg == PEG and body.get("kind") == "inbound"
            and body.get("name") == PERMISSION)


def _whoami(key):
    """(status code, body) of Workpeg's whoami for a key; (0, {}) when
    Workpeg cannot be reached."""
    try:
        response = requests.get(f"{config.WORKPEG_API}/v1/inbound/whoami/",
                                headers={"Authorization": f"Bearer {key}"},
                                timeout=10, allow_redirects=False)
    except requests.RequestException:
        return 0, {}
    try:
        body = response.json()
    except ValueError:
        body = {}
    return response.status_code, body if isinstance(body, dict) else {}


def _seen(tx, delivery, now):
    tx.execute("DELETE FROM callback_deliveries WHERE seen_at < ?",
               (now - DELIVERY_MEMORY,))
    return tx.one("SELECT delivery FROM callback_deliveries WHERE delivery = ?",
                  (delivery,)) is not None


def handle_callback(db, event, delivery, body, now=None):
    now = now or time.time()
    with db.transaction() as tx:
        if _seen(tx, delivery, now):
            return "duplicate"
    if not _is_ours(body):
        raise BadCallback("This callback is not for StaySync's booking_sync.")
    business = _uuid_of(body.get("business"))
    grant = _uuid_of(body.get("grant"))
    try:
        sequence = int(body.get("sequence"))
    except (TypeError, ValueError):
        raise BadCallback("No sequence in the callback.") from None
    if not business or not grant:
        raise BadCallback("No business or grant in the callback.")
    with db.transaction() as tx:
        held = tx.one("SELECT * FROM inbound_grants WHERE grant_id = ?", (grant,))
    if held is not None and sequence <= held["sequence"]:
        raise BadCallback("An older or repeated notice for this grant.")

    if event == "permission.granted":
        result = _granted(db, body, business, grant, sequence)
    elif event == "permission.revoked":
        result = _revoked(db, body, held, grant, sequence)
    elif event == "permission.changed":
        result = _changed(db, held, grant, sequence)
    else:
        result = "ignored"            # an event this service does not know yet
    with db.transaction() as tx:
        tx.execute("INSERT INTO callback_deliveries (delivery, seen_at)"
                   " VALUES (?, ?) ON CONFLICT (delivery) DO NOTHING",
                   (delivery, now))
    return result


def _granted(db, body, business, grant, sequence):
    key = body.get("key")
    key_id = str(body.get("key_id") or "")
    if not isinstance(key, str) or not key.startswith("wpin_") or len(key) > 200:
        raise BadCallback("No inbound key in the callback.")
    if not key_id or not key.startswith(f"wpin_{key_id}_"):
        raise BadCallback("The key does not match its key_id.")
    status, who = _whoami(key)
    if status != 200:
        raise BadCallback("Workpeg did not confirm the key.")
    if _uuid_of(who.get("business")) != business:
        raise BadCallback("Workpeg says the key is for another business.")
    if "grant" in who and _uuid_of(who.get("grant")) != grant:
        raise BadCallback("Workpeg says the key belongs to another grant.")
    encrypted = _fernet().encrypt(key.encode("ascii")).decode("ascii")
    with db.transaction() as tx:
        tx.execute(
            "INSERT INTO inbound_grants (grant_id, business, key_id, key_enc,"
            " sequence, state, updated_at) VALUES (?, ?, ?, ?, ?, 'active', ?)"
            " ON CONFLICT (grant_id) DO UPDATE SET business = excluded.business,"
            " key_id = excluded.key_id, key_enc = excluded.key_enc,"
            " sequence = excluded.sequence, state = 'active',"
            " updated_at = excluded.updated_at",
            (grant, business, key_id, encrypted, sequence, store.now_iso()))
    return "stored"


def _revoked(db, body, held, grant, sequence):
    if held is None:
        return "ignored"
    key_id = str(body.get("key_id") or "")
    with db.transaction() as tx:
        if key_id and key_id != held["key_id"]:
            # An older key of this grant, already replaced: keep the new one.
            tx.execute("UPDATE inbound_grants SET sequence = ? WHERE grant_id = ?",
                       (sequence, grant))
            return "ignored"
        tx.execute("UPDATE inbound_grants SET state = 'revoked', key_enc = '',"
                   " sequence = ?, updated_at = ? WHERE grant_id = ?",
                   (sequence, store.now_iso(), grant))
    return "revoked"


def _changed(db, held, grant, sequence):
    """Only a hint: ask Workpeg what the key may do now."""
    if held is None or held["state"] == "revoked" or not held["key_enc"]:
        return "ignored"
    key = _fernet().decrypt(held["key_enc"].encode("ascii")).decode("ascii")
    status, _ = _whoami(key)
    if status == 0:
        # Workpeg could not be reached: answer 5xx-free but keep the state;
        # the next push or notice tells us more.
        state = held["state"]
    else:
        state = "active" if status == 200 else "paused"
    with db.transaction() as tx:
        tx.execute("UPDATE inbound_grants SET state = ?, sequence = ?,"
                   " updated_at = ? WHERE grant_id = ?",
                   (state, sequence, store.now_iso(), grant))
    return state


# ---- Adding rows -------------------------------------------------------------

def _problem_code(response):
    try:
        body = response.json()
    except ValueError:
        return ""
    return str(body.get("code", "")) if isinstance(body, dict) else ""


def push(db, limit=100):
    """Post waiting rows to Workpeg. Returns how many were written."""
    with db.transaction() as tx:
        rows = [r for r in store.pending(tx, limit) if r["attempts"] < MAX_ATTEMPTS]
        grants = {}
        # Newest first, so each business uses its most recently confirmed key.
        for g in tx.all("SELECT * FROM inbound_grants WHERE state = 'active'"
                        " ORDER BY updated_at DESC"):
            grants.setdefault(g["business"], g)
    sent = 0
    waiting = set()
    for row in rows:
        grant = grants.get(row["business"])
        if grant is None or row["business"] in waiting:
            continue                   # not allowed yet: keep it waiting
        key = _fernet().decrypt(grant["key_enc"].encode("ascii")).decode("ascii")
        try:
            response = requests.post(
                f"{config.WORKPEG_API}/v1/inbound/rows/",
                headers={"Authorization": f"Bearer {key}",
                         "Idempotency-Key": row["id"][:100],
                         "Content-Type": "application/json"},
                data=json.dumps({"table": row["table_alias"],
                                 "data": json.loads(row["data"])}),
                timeout=15, allow_redirects=False)
        except requests.RequestException:
            continue
        status = response.status_code
        with db.transaction() as tx:
            if status in (200, 201):
                store.mark_sent(tx, row["id"])
                sent += 1
            elif status in (409, 429, 503):
                # still_writing, too many, not_now: try again later, and do
                # not count it against the row.
                waiting.add(row["business"])
            elif status in (401, 403):
                state = ("paused" if status == 403
                         and _problem_code(response) in PAUSED_CODES else
                         "revoked" if status == 401 else "paused")
                tx.execute("UPDATE inbound_grants SET state = ?, updated_at = ?"
                           " WHERE grant_id = ?",
                           (state, store.now_iso(), grant["grant_id"]))
                waiting.add(row["business"])
            else:
                store.mark_failed(tx, row["id"])
    return sent
