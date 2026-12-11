"""Who may call the /v1/hooks routes: the peg's own save hook.

The hook signs each body with a key derived from the business's Workpeg
Vault secret (workpeg.vault.derive) and sends that key alongside. The first
time a business's key id is seen, the save's short-lived Workpeg token is
checked against the Workpeg API for that business; after that only the
key's hash is compared. A rotated Vault secret (new key id) enrolls again.
"""
import hashlib
import hmac
import re

import requests

from app import config
from app.store import now_iso

HEX64 = re.compile(r"^[0-9a-f]{64}$")


class Unauthorized(Exception):
    pass


def _hash(key):
    return hashlib.sha256(key.encode("ascii")).hexdigest()


def _token_is_for(business, token):
    if not token:
        return False
    try:
        response = requests.get(
            f"{config.WORKPEG_API}/v1/businesses/{business}/tables/",
            headers={"Authorization": f"Bearer {token}"},
            params={"limit": 1}, timeout=8)
    except requests.RequestException:
        return False
    return response.status_code == 200


def verify(db, headers, body):
    """Return the business id the request is for, or raise Unauthorized."""
    business = headers.get("x-staysync-business", "")
    kid = headers.get("x-staysync-key-id", "")
    key = headers.get("x-staysync-derived-key", "")
    signature = headers.get("x-staysync-signature", "")
    if not business or len(business) > 64 or not kid or len(kid) > 128:
        raise Unauthorized("Missing business or key id.")
    if not HEX64.fullmatch(key):
        raise Unauthorized("Missing signing key.")
    expected = hmac.new(key.encode("ascii"), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise Unauthorized("Bad signature.")
    with db.transaction() as tx:
        found = tx.one("SELECT key_hash FROM hook_keys WHERE business = ?"
                       " AND kid = ?", (business, kid))
    if found is not None:
        if not hmac.compare_digest(found["key_hash"], _hash(key)):
            raise Unauthorized("Unknown signing key.")
        return business
    token = headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not _token_is_for(business, token):
        raise Unauthorized("Could not confirm this business with Workpeg.")
    with db.transaction() as tx:
        tx.execute("INSERT INTO hook_keys (business, kid, key_hash, created_at)"
                   " VALUES (?, ?, ?, ?) ON CONFLICT (business, kid) DO NOTHING",
                   (business, kid, _hash(key), now_iso()))
        found = tx.one("SELECT key_hash FROM hook_keys WHERE business = ?"
                       " AND kid = ?", (business, kid))
    if not hmac.compare_digest(found["key_hash"], _hash(key)):
        raise Unauthorized("Unknown signing key.")
    return business
