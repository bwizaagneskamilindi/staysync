# StaySync backend features

This is an inventory of the backend code and its integration status. It is
intended as a shared reference for the project team. “Implemented” means the
code exists; it does not necessarily mean the feature is enabled in a live
Workpeg business or connected to an external booking provider.

## What the backend does

StaySync is designed to keep one canonical reservation record per booking and
one shared availability authority per business. Reception bookings and
normalized bookings from connected sources go through the same PostgreSQL
rules, so a booking from one source can block an overlapping booking from
another source.

The intended request path is:

```text
Receptionist in Workpeg
        │
        ▼
Workpeg save hook ──signed request──▶ StaySync API on Render
                                          │
                                          ▼
                                    Neon PostgreSQL

Provider adapter ──normalized event──▶ StaySync API
                                          │
                                          └──outbox──▶ Workpeg Reservations table
```

## Implemented booking behavior

- **Individual room inventory.** Rooms are identified by Workpeg row ID and
  have a display name, a room code, and an active/inactive flag. Room codes are
  unique within a business, without regard to letter case.
- **Reservation records.** The canonical record stores business, reservation
  key, room, check-in and check-out dates, guest name and phone, source,
  external booking ID, status, revision, and created/updated timestamps.
- **Date validation.** Dates must use `YYYY-MM-DD`; check-out must be after
  check-in. Check-out is exclusive, so one stay can end the same day another
  stay begins.
- **Atomic overlap protection.** PostgreSQL has a GiST exclusion constraint on
  business, room, and the half-open stay date range. Overlapping active stays
  cannot both commit, even when requests arrive concurrently.
- **Occupancy statuses.** `pending`, `confirmed`, and `checked_in` reserve the
  room. `cancelled` records remain stored but do not occupy the room.
- **Active-room check.** A new booking can only use a room registered as
  active. Deactivating a room does not delete its prior bookings.
- **Stable retries.** Reservation keys and provider external booking IDs make
  repeat events idempotent, so a retry does not normally create a duplicate.
- **Conflict response.** An overlapping booking is rejected with HTTP 409.
  Invalid dates, room IDs, source names, or fields are rejected with HTTP 422.

## Workpeg integration

- **Manual booking pre-save hook.** The Workpeg function sends a signed
  request to the API before saving a receptionist-entered booking. The API
  checks shared availability and returns the reservation data Workpeg should
  save. If the API cannot verify availability, the save fails closed.
- **Room synchronization.** Room additions and activation changes sync the
  Workpeg room ID, name, code, and active flag to the API. The Rooms table uses
  pre-save and post-save hooks; Reservations uses a pre-save hook.
- **One-time legacy import.** On the first manual booking for a business, the
  API asks the function for the pre-existing Reservations rows. It imports
  them once, then checks later saves against the shared database. Parallel
  first saves are serialized so they do not race the import.
- **Workpeg request verification.** Requests use Workpeg Vault signatures over
  the exact request body. The API validates the Workpeg business and short-lived
  token when enrolling a key, encrypts signing keys at rest, and keeps rotated
  keys briefly for in-flight requests.
- **Inbound permission handling.** The service can validate signed Workpeg
  permission callbacks, confirm an inbound key with Workpeg, check that the
  key can add rows only to the intended table, encrypt it at rest, reject
  replayed callbacks, and mark a key revoked.
- **Channel-to-Workpeg outbox.** Provider reservation changes are written to an
  outbox in the same database transaction as the booking. A worker retries
  delivery to Workpeg with an idempotency key and exponential backoff. It
  avoids logging guest details or credentials.

## Multi-source booking foundation

- **Normalized ingestion API.** Provider adapters can send create/update or
  cancellation events using a common reservation shape.
- **Provider-scoped credentials.** An administrator can create integration
  keys scoped to one business and one source. The database stores a hash of
  each key. Keys can be revoked without deleting booking history.
- **Room mappings.** A provider’s room/listing ID maps to one individual
  StaySync/Workpeg room. A provider key can only manage its own source mapping;
  a room-admin key can manage mappings for a business.
- **Provider booking updates.** Repeated events with the same source and
  external booking ID update the same canonical reservation.
- **Out-of-order cancellations.** Cancellation tombstones prevent a late
  create event from resurrecting a booking that was already cancelled. A
  genuinely new provider booking must use a new external booking ID.
- **Race-safe concurrent writes.** Provider events and receptionist saves
  compete against the same database constraint. Only one overlapping active
  stay for a given room can win.

## HTTP API routes

| Route | Purpose | Authentication |
| --- | --- | --- |
| `GET /healthz` | Check that the API can reach its PostgreSQL database | None |
| `POST /v1/workpeg/reservations` | Validate/import Workpeg reservation state and save a manual booking | Signed Workpeg request |
| `POST /v1/workpeg/rooms` | Sync changed room state from Workpeg | Signed Workpeg request |
| `POST /v1/workpeg/permissions/callback` | Receive a Workpeg inbound-permission grant or revocation | Workpeg callback signature and timestamp |
| `POST /v1/admin/integration-keys` | Create a business/source-scoped integration key | Service admin token |
| `POST /v1/admin/integration-keys/revoke` | Revoke an integration key | Service admin token |
| `PUT /v1/rooms/{room_id}` | Register/update an individual room for source mappings | `room_admin` integration key |
| `PUT /v1/channel/room-mappings` | Map one source room/listing ID to one StaySync room | Source-scoped or `room_admin` key |
| `POST /v1/channel/reservations` | Ingest a normalized booking or cancellation event | Matching source-scoped key |

Example normalized provider event:

```json
{
  "source": "booking_com",
  "external_booking_id": "provider-booking-reference",
  "external_room_id": "provider-room-or-listing-id",
  "check_in": "2027-01-12",
  "check_out": "2027-01-15",
  "guest_name": "Guest name",
  "guest_phone": "+250...",
  "status": "confirmed"
}
```

## Data and reliability details

The PostgreSQL schema includes tables for rooms, reservations, room mappings,
integration keys, Workpeg signing keys, Workpeg inbound permission keys,
permission callback deliveries, one-time legacy import state, cancellation
tombstones, and the Workpeg delivery outbox.

The service applies its schema automatically at startup. Its startup requires a
reachable database, a sufficiently long service admin token, and a valid
Fernet encryption key. Request bodies are size-limited and validated as JSON
objects. Database migrations use an advisory transaction lock to serialize
first startup across service instances.

## Not implemented yet

- **Vendor adapters are not included.** There is no Booking.com, Airbnb, or
  WhatsApp API/webhook/OAuth client yet. The normalized endpoint is the shared
  destination those adapters will call after verifying and translating each
  vendor’s events.
- **Provider credentials and approvals are not configured.** Those require
  access to the provider accounts and any applicable partner/developer
  programs.
- **No canonical reservation read/search API exists for the frontend yet.**
  The current Workpeg page reads rows from the Workpeg Reservations table and
  currently loads up to 100 rows at a time.
- **No availability calendar/query API exists yet.** The database safely
  decides a save, but it does not yet expose a calendar or free-room search
  endpoint.
- **No date-specific room maintenance blocks, audit-history feed, or automated
  provider sync-status UI/API exists yet.**
- **The current backend does not automatically send confirmations, reminders,
  or other guest messages.**

## Deployment and enablement status

Status at the time of writing:

- The API is deployed as a Render Docker web service at
  `https://staysync-0ikj.onrender.com` and is connected to the Neon PostgreSQL
  database. The startup log reported that the schema was ready.
- `GET /healthz` should return `{"status":"ok"}` when the service and
  database are reachable.
- The Workpeg peg package `main:0.1.1` was submitted successfully and is
  waiting for Workpeg to build and review it. The new function connection to
  the Render service becomes active in Workpeg only after that release is
  approved and enabled.
- The Render service is on a free instance. An uptime monitor is configured,
  but a free instance is not a production availability guarantee.
- If the business already had Rooms or Reservations tables, an owner/admin
  must set the required hooks in Workpeg table settings. The app reads existing
  hook settings and does not overwrite table configuration automatically.
- External booking rows will be mirrored into Workpeg only after the
  `booking_sync` inbound permission is approved and Workpeg is configured to
  send signed callbacks to this service.

## Checks run so far

- Seven Workpeg function unit tests pass.
- Three service unit tests pass.
- The real PostgreSQL concurrency test is present but has not run yet; it
  requires the service test dependencies and a test PostgreSQL database.
- Python compilation, the Workpeg UI build, offline doctor, and the Workpeg
  project dry run passed during development.
