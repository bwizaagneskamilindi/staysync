"""Signed connection from Workpeg's save hook to the StaySync service."""
import json

import requests
from workpeg import vault


# Set this once the shared service has a public HTTPS address. Keeping the
# address here makes the backend route explicit without exposing a secret.
SYNC_SERVICE_URL = "https://staysync-0ikj.onrender.com"
SIGNING_LABEL = "staysync-bookings-v1"


class LegacyImportRequired(Exception):
    """The service needs the existing Workpeg rows for a one-time import."""


def sync_workpeg_reservation(
    context, business_id, rooms, existing, reservation,
    legacy_snapshot_complete=False,
):
    """Ask the central service to atomically claim or update this room stay."""
    if not SYNC_SERVICE_URL:
        raise RuntimeError(
            "StaySync booking service is not configured yet. Set its HTTPS URL in sync_client.py."
        )
    body = json.dumps({
        "rooms": rooms,
        "existing_reservations": existing,
        "reservation": reservation,
        "legacy_snapshot_complete": legacy_snapshot_complete,
    }, separators=(",", ":")).encode("utf-8")
    signature = vault.sign(context, body, label=SIGNING_LABEL)
    headers = {
        "Content-Type": "application/json",
        "X-StaySync-Business": str(business_id),
        "X-StaySync-Key-ID": vault.kid(context),
        "X-StaySync-Signature": signature,
        # The service uses this only to verify/enroll the first key or a
        # rotated Workpeg Vault key. It is short-lived and never stored.
        "Authorization": f"Bearer {context.get('token', '')}",
    }
    if context.get("vault", {}).get("secret"):
        headers["X-StaySync-Derived-Key"] = vault.derive(context, SIGNING_LABEL)
    try:
        response = requests.post(
            SYNC_SERVICE_URL.rstrip("/") + "/v1/workpeg/reservations",
            data=body,
            headers=headers,
            # Stay under Workpeg's synchronous hook deadline; retries use the
            # stable reservation key if the service commits but the response
            # is interrupted.
            timeout=12,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            "StaySync could not check shared availability. Please retry."
        ) from exc
    if response.status_code == 409:
        raise ValueError("That room is already booked for those dates.")
    if response.status_code == 428:
        raise LegacyImportRequired()
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", "")
        except ValueError:
            detail = ""
        raise RuntimeError(detail or "StaySync could not save this reservation.")
    return response.json()


def sync_workpeg_rooms(context, business_id, rooms):
    """Apply an active/inactive room edit to shared availability immediately."""
    if not SYNC_SERVICE_URL:
        raise RuntimeError(
            "StaySync booking service is not configured yet. Set its HTTPS URL in sync_client.py."
        )
    body = json.dumps({"rooms": rooms}, separators=(",", ":")).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-StaySync-Business": str(business_id),
        "X-StaySync-Key-ID": vault.kid(context),
        "X-StaySync-Signature": vault.sign(context, body, label=SIGNING_LABEL),
        "Authorization": f"Bearer {context.get('token', '')}",
    }
    if context.get("vault", {}).get("secret"):
        headers["X-StaySync-Derived-Key"] = vault.derive(context, SIGNING_LABEL)
    try:
        response = requests.post(
            SYNC_SERVICE_URL.rstrip("/") + "/v1/workpeg/rooms",
            data=body, headers=headers, timeout=6,
        )
    except requests.RequestException as exc:
        raise RuntimeError("StaySync could not update shared room availability.") from exc
    if response.status_code >= 400:
        raise RuntimeError("StaySync could not update shared room availability.")
    return response.json()
