"""At-least-once delivery of channel booking snapshots into Workpeg."""
import json
import os

import requests
from cryptography.fernet import Fernet
from psycopg.rows import dict_row


WORKPEG_INBOUND_ROWS = "https://api.workpeg.com/v1/inbound/rows/"
ENCRYPTION_KEY = os.environ.get("STAYSYNC_ENCRYPTION_KEY", "")


def deliver_batch(pool, limit=20):
    """Claim due events, then retry them using Workpeg's idempotency key."""
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """SELECT event.id, event.event_id, event.business_id,
                              event.row_data
                       FROM workpeg_outbox AS event
                       WHERE event.delivered_at IS NULL
                         AND event.next_attempt_at <= now()
                         AND NOT EXISTS (
                           SELECT 1 FROM workpeg_outbox AS earlier
                           WHERE earlier.business_id = event.business_id
                             AND earlier.row_data->>'reservation_key' =
                                 event.row_data->>'reservation_key'
                             AND earlier.delivered_at IS NULL
                             AND earlier.id < event.id
                         )
                       ORDER BY event.id
                       LIMIT %s FOR UPDATE SKIP LOCKED""",
                    (limit,),
                )
                events = cursor.fetchall()
                for event in events:
                    # Claim briefly; a later worker will see a future retry time.
                    cursor.execute(
                        """UPDATE workpeg_outbox
                           SET attempts = attempts + 1,
                               next_attempt_at = now() + interval '30 seconds'
                           WHERE id = %s""",
                        (event["id"],),
                    )

    for event in events:
        deliver_one(pool, event)
    return len(events)


def deliver_one(pool, event):
    """Use one current permission key; retries never add duplicate Workpeg rows."""
    if not ENCRYPTION_KEY:
        record_failure(pool, event["id"], "encryption_unconfigured")
        return
    with pool.connection() as conn:
        keys = conn.execute(
            """SELECT encrypted_key FROM workpeg_permission_keys
               WHERE business_id = %s AND revoked_at IS NULL
               ORDER BY received_at DESC""",
            (event["business_id"],),
        ).fetchall()
    if not keys:
        record_failure(pool, event["id"], "permission_not_allowed_yet")
        return

    status = "no_usable_permission_key"
    for key_row in keys:
        try:
            key = Fernet(ENCRYPTION_KEY.encode("ascii")).decrypt(
                key_row[0].encode("ascii")
            ).decode("utf-8")
        except (ValueError, TypeError):
            status = "permission_key_decryption_failed"
            break
        try:
            response = requests.post(
                WORKPEG_INBOUND_ROWS,
                headers={
                    "Authorization": "Bearer " + key,
                    "Content-Type": "application/json",
                    "Idempotency-Key": event["event_id"],
                },
                data=json.dumps({"data": event["row_data"]}, separators=(",", ":")),
                allow_redirects=False,
                timeout=8,
            )
        except requests.RequestException:
            status = "workpeg_unreachable"
            continue
        if 200 <= response.status_code < 300:
            with pool.connection() as conn:
                conn.execute(
                    """UPDATE workpeg_outbox
                       SET delivered_at = now(), last_error_code = NULL
                       WHERE id = %s""",
                    (event["id"],),
                )
            return
        status = "workpeg_http_" + str(response.status_code)
        # A bad key may belong to a member who lost access; try another grant.
        if response.status_code not in (401, 403):
            break
    record_failure(pool, event["id"], status)


def record_failure(pool, event_id, code):
    """Back off longer after repeated failures without logging guest data."""
    with pool.connection() as conn:
        conn.execute(
            """UPDATE workpeg_outbox
               SET last_error_code = %s,
                   next_attempt_at = now() + LEAST(
                     interval '1 hour',
                     interval '30 seconds' * power(2, LEAST(attempts, 7))
                   )
               WHERE id = %s AND delivered_at IS NULL""",
            (code, event_id),
        )
