# StaySync shared booking service

This service is the single availability authority for receptionist, Booking.com,
Airbnb, WhatsApp and other normalized booking events. It uses PostgreSQL's
GiST exclusion constraint on `(business, room, [check_in, check_out))`; the
database rejects intersecting stays even when two callers arrive together.
Checkout day is exclusive, so one guest may check out the day another checks in.

## Local / hosted setup

1. Copy `.env.example` to `.env`, set a long random `STAYSYNC_ADMIN_TOKEN`, a
   strong `POSTGRES_PASSWORD`, and a valid Fernet `STAYSYNC_ENCRYPTION_KEY`.
   `STAYSYNC_PERMISSION_SECRET` can stay empty during local development; Workpeg
   supplies it when its callback is configured.
2. Run `docker compose up --build`. The API applies `app/schema.sql` before it
   starts and answers `GET /healthz` only while PostgreSQL is reachable.
   Compose exposes the local database only on `127.0.0.1:55432` for tests.
3. For production, deploy this folder with PostgreSQL and a public HTTPS URL.
   Set `DATABASE_URL`, `STAYSYNC_ADMIN_TOKEN`, and `PORT` as service secrets.
   Keep the database private and expose only the API over HTTPS.
4. Put that HTTPS service URL in `function/app/sync_client.py`. Workpeg Vault
   signs peg saves; no shared password is placed in the peg or this service.

Generate `STAYSYNC_ENCRYPTION_KEY` with `Fernet.generate_key()` from the
service's installed `cryptography` package. Generate both admin/database
passwords with a password manager or a cryptographically secure random source.
Do not use the example values in `.env.example`. Keep the Fernet key stable:
the database uses it to encrypt Workpeg signing and inbound permission keys.

PostgreSQL must allow `CREATE EXTENSION btree_gist` during first migration.
The schema and app are safe to start on multiple API instances after migration.
The migration takes a PostgreSQL advisory lock so simultaneous first starts do
not race each other's schema changes.

## Tests

Run the offline tests from the project root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s staysync\function\tests -v
.\.venv\Scripts\python.exe -m unittest discover -s staysync\sync_service\tests -v
```

The real race test needs Docker/PostgreSQL and the service dependencies. Start
Compose, then set a disposable test URL and run the service tests:

```powershell
$env:STAYSYNC_TEST_DATABASE_URL = "postgresql://staysync:YOUR_PASSWORD@127.0.0.1:55432/staysync"
python -m venv staysync\sync_service\.venv
.\staysync\sync_service\.venv\Scripts\python.exe -m pip install -r staysync\sync_service\requirements.txt
.\staysync\sync_service\.venv\Scripts\python.exe -m unittest discover -s staysync\sync_service\tests -v
```

The race test creates and removes its own random schema; it never truncates the
application tables.

## Provision a business and channel keys

Generate one-time integration keys with the service admin token:

```powershell
$headers = @{ Authorization = "Bearer $env:STAYSYNC_ADMIN_TOKEN" }
Invoke-RestMethod -Method Post -Uri https://YOUR-SERVICE/v1/admin/integration-keys `
  -Headers $headers -ContentType application/json `
  -Body '{"business_id":"WORKPEG_BUSINESS_UUID","source":"room_admin"}'
```

Create a separate key for each provider with `source` set to `booking_com`,
`airbnb`, or `whatsapp`. The returned `api_key` is shown once; save it in that
provider's secret store and never commit it. Use the `room_admin` key to register
one record per individual Workpeg room at `PUT /v1/rooms/{workpeg_room_id}` when
you are importing rooms that are not yet synchronized from the Peg. New rooms
created in the Peg synchronize through their save hooks. Map each provider's
external room/listing id with `PUT /v1/channel/room-mappings`.

To revoke a leaked or replaced provider key, call
`POST /v1/admin/integration-keys/revoke` with the admin bearer token and
`{"api_key":"ss_live_..."}`. The service stores only a hash of the key.

## Normalized provider event

Each vendor adapter turns its webhook/API event into this common request:

```json
{
  "source": "booking_com",
  "external_booking_id": "vendor-booking-reference",
  "external_room_id": "vendor-listing-or-room-id",
  "check_in": "2027-01-12",
  "check_out": "2027-01-15",
  "guest_name": "Guest name",
  "guest_phone": "+250...",
  "status": "confirmed"
}
```

Send it to `POST /v1/channel/reservations` with that provider's API key as a
Bearer token. The key fixes both business and source, so the body cannot claim
another source. Repeated events for the same source and booking id update the
same reservation. A collision gets HTTP 409; providers should retry only
transient errors, not a 409. Send a cancellation with `status: "cancelled"` and
the external booking id; cancellation is idempotent.
Cancellation tombstones prevent a delayed create webhook from resurrecting an
already-cancelled provider booking. A provider must use a new external booking
id if it creates a new reservation after cancellation.

This is the shared ingestion contract. Booking.com, Airbnb and WhatsApp still
need their individual webhook/OAuth adapters and credentials. They must verify
their vendor signatures before calling this API.

The normalized service endpoint is intentionally provider-neutral. A webhook
adapter must verify the provider's signature, map the vendor room id to a
StaySync room, and then call this endpoint. Provider API access and official
webhook subscriptions are provisioned with each vendor; they are not created
by this peg.

## Existing Workpeg hook

The pre-save function sends the selected room and any one-time legacy snapshot
to `/v1/workpeg/reservations`, signed with that business's Workpeg Vault key.
The first call enrolls the derived key only after this service confirms the
short-lived Workpeg token against Workpeg's Tables API. On the first manual
save, the service asks the hook for a one-time snapshot of existing
reservations; later saves send only the selected room. The service imports old
rows without overwriting already-canonical channel events, then atomically
claims the new manual reservation. Keep this hook fail-closed: if the service
is unavailable, Workpeg must refuse the save rather than bypass shared
availability.

The service becomes authoritative once deployed. Until the API URL is set in
`sync_client.py`, a manual save intentionally fails with a configuration
message; do not point it at an unencrypted URL or put credentials in UI code.
New tables created by the Bookings setup include the required hooks. If a
Rooms or Reservations table already existed before that setup, set its hook in
Workpeg's table settings to `custom.staysync:1` (`pre_save_hook` on both
tables, plus `post_save_hook` on Rooms). The page checks these hooks but leaves
existing tables untouched; an owner/admin must make that one-time change.

## Workpeg inbound mirror

The peg manifest requests the `booking_sync` inbound permission for the
Reservations table. An owner/admin must approve it, and Workpeg must be
configured to send signed permission callbacks to
`https://YOUR-SERVICE/v1/workpeg/permissions/callback`. Set the callback
verification secret Workpeg provides as `STAYSYNC_PERMISSION_SECRET`. The
service confirms every delivered inbound key against Workpeg's `whoami` API
and encrypts it with `STAYSYNC_ENCRYPTION_KEY`; the outbox uses that key to
append provider bookings to Workpeg. Never put an inbound key in the peg or a
provider adapter.

Until the service has a public HTTPS endpoint, callback secret and approved
permission, provider bookings can be stored in PostgreSQL but will remain in
the outbox for retry rather than appearing in the Workpeg table. Check
`workpeg_outbox.last_error_code` when diagnosing mirror delivery.
