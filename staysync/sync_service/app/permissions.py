"""Validate Workpeg permission callbacks and safely keep inbound keys."""
import hashlib
import hmac
import json
import os
import time

import requests
from cryptography.fernet import Fernet
from fastapi import HTTPException


PERMISSION_SECRET = os.environ.get("STAYSYNC_PERMISSION_SECRET", "")
ENCRYPTION_KEY = os.environ.get("STAYSYNC_ENCRYPTION_KEY", "")


def verify_callback(headers, body):
    """Check Workpeg's timestamped signature against the exact request bytes."""
    signature = headers.get("x-workpeg-signature", "")
    timestamp = headers.get("x-workpeg-timestamp", "")
    event = headers.get("x-workpeg-event", "")
    delivery = headers.get("x-workpeg-delivery", "")
    if not (PERMISSION_SECRET and signature and timestamp.isdigit()
            and len(timestamp) <= 12 and event and delivery):
        raise HTTPException(401, "Workpeg permission callback headers are incomplete.")
    if abs(time.time() - int(timestamp)) > 300:
        raise HTTPException(401, "Workpeg permission callback has expired.")
    signed = f"{timestamp}.".encode("ascii") + body
    expected = "v1=" + hmac.new(
        PERMISSION_SECRET.encode("utf-8"), signed, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(401, "Workpeg permission callback signature is invalid.")
    try:
        data = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "Workpeg permission callback JSON is invalid.") from None
    if not isinstance(data, dict):
        raise HTTPException(400, "Workpeg permission callback must be a JSON object.")
    if data.get("event") != event or data.get("delivery") != delivery:
        raise HTTPException(401, "Workpeg permission callback headers do not match its body.")
    return event, delivery, data


def confirm_inbound_key(data):
    """Confirm a delivered key with Workpeg before storing it for row sync."""
    if not ENCRYPTION_KEY:
        raise HTTPException(503, "Inbound key encryption is not configured.")
    key = data.get("key", "")
    if (not isinstance(key, str) or not key
            or data.get("kind") != "inbound"
            or data.get("name") != "booking_sync"):
        raise HTTPException(422, "This callback is not the booking_sync permission.")
    try:
        response = requests.get(
            "https://api.workpeg.com/v1/inbound/whoami/",
            headers={"Authorization": "Bearer " + key},
            allow_redirects=False,
            timeout=8,
        )
    except requests.RequestException:
        raise HTTPException(503, "Could not confirm the inbound key with Workpeg.") from None
    if response.status_code != 200:
        raise HTTPException(422, "Workpeg did not confirm the delivered inbound key.")
    try:
        identity = response.json()
    except ValueError:
        raise HTTPException(422, "Workpeg returned invalid inbound key data.") from None
    if not isinstance(identity, dict):
        raise HTTPException(422, "Workpeg returned an invalid inbound key identity.")
    for field in ("business", "table", "grant"):
        if identity.get(field) != data.get(field):
            raise HTTPException(422, "The inbound key does not match this permission grant.")
    # whoami exposes scope, while the callback carries kind at the top level.
    # Confirm the key is limited to adding rows and, for this peg, the exact
    # Reservations table. Do not expect a top-level `kind` from whoami.
    scope = identity.get("scope")
    if not isinstance(scope, dict):
        raise HTTPException(422, "Workpeg returned an invalid inbound key scope.")
    capabilities = scope.get("can")
    if (scope.get("kind") != "inbound" or not isinstance(capabilities, list)
            or "add_rows" not in capabilities):
        raise HTTPException(422, "Workpeg returned a key with the wrong permission kind.")
    if data.get("table") is not None and scope.get("tables") != data.get("table"):
        raise HTTPException(422, "The inbound key is not limited to the Reservations table.")
    try:
        ciphertext = Fernet(ENCRYPTION_KEY.encode("ascii")).encrypt(key.encode("utf-8"))
    except (ValueError, TypeError, UnicodeError):
        raise HTTPException(503, "Inbound key encryption configuration is invalid.") from None
    return identity, ciphertext.decode("ascii")
