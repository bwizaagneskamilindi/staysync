"""The signed call from the post-save hook to the StaySync sync service.

The service keeps every booking from every site, to build the calendars
booking sites import. A failure here never undoes a save: Workpeg logs it,
and the row is sent again the next time it is saved.
"""
import json

import requests
from workpeg import vault

# The deployed sync_service (see sync_service/README.md). Not a secret.
SERVICE_URL = "https://staysync-0ikj.onrender.com"
LABEL = "staysync-hooks-v1"
TIMEOUT = 12           # stay inside Workpeg's synchronous hook deadline


def call(context, path, body):
    business = context.get("business")
    if not business:
        raise RuntimeError("Workpeg did not say which business this save is for.")
    try:
        key = vault.derive(context, LABEL)
        raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-StaySync-Business": str(business),
            "X-StaySync-Key-ID": vault.kid(context),
            "X-StaySync-Derived-Key": key,
            "X-StaySync-Signature": vault.sign(context, raw, label=LABEL),
            # Checked once by the service to enroll this business's key;
            # short-lived and never stored.
            "Authorization": f"Bearer {context.get('token', '')}",
        }
    except vault.VaultUnavailable:
        raise RuntimeError("Workpeg Vault is off for this business, so StaySync "
                           "cannot reach its sync service. Ask an owner to turn it on.") from None
    try:
        response = requests.post(SERVICE_URL + path, data=raw, headers=headers,
                                 timeout=TIMEOUT)
    except requests.RequestException:
        raise RuntimeError("The StaySync sync service did not answer.") from None
    try:
        reply = response.json()
    except ValueError:
        reply = {}
    detail = reply.get("detail", "") if isinstance(reply, dict) else ""
    if response.status_code in (409, 422):
        raise ValueError(detail or "StaySync refused this change.")
    if response.status_code == 401:
        raise RuntimeError("StaySync could not confirm this business with Workpeg.")
    if response.status_code == 403:
        raise RuntimeError(detail or "StaySync could not confirm this save with Workpeg.")
    if response.status_code >= 400:
        raise RuntimeError("The StaySync sync service failed.")
    return reply
