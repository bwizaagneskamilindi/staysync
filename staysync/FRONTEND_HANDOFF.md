# StaySync frontend handoff

This document describes the current backend contract and the product direction
for the frontend. The goal is to give receptionists one clear place to manage
individual rooms and reservations from phone calls and, as integrations are
added, connected booking sources.

## Product goal

StaySync keeps a room-by-room reservation record across booking sources and
prevents two active reservations from claiming overlapping dates in the same
room. Receptionists also need to enter bookings they take directly, such as a
phone call or WhatsApp conversation.

The shared booking service is intended to be the availability authority. The
frontend should make source, room, dates, and status easy to see, and should
make availability conflicts clear enough to resolve without losing the form.

## What the backend supports now

- Individual rooms, each represented by a Workpeg Rooms row and its Workpeg row
  ID. Room code is unique within the business (case-insensitive); rooms have an
  active flag.
- Reservation fields: stable `reservation_key`, `room_id`, `check_in`,
  `check_out`, `guest_name`, optional `guest_phone`, `source`, optional
  `external_booking_id`, and `status`.
- Dates use `YYYY-MM-DD`. Check-out must be after check-in. The stay interval
  includes check-in and excludes check-out, so same-day room turnover is
  allowed.
- An active reservation in the same room cannot overlap another active stay.
  PostgreSQL enforces this atomically, including when two saves arrive at once.
- `pending`, `confirmed`, and `checked_in` reservations occupy a room.
  `cancelled` reservations do not. Cancellation retains the reservation record
  and its history instead of deleting it.
- The receptionist UI currently creates manual reservations with source
  `phone`, allows reservation cancellation, and allows adding, deactivating,
  and reactivating rooms.
- Legacy Workpeg reservations are imported once into the shared service on its
  first manual save, then the backend checks future saves against the central
  store.
- A normalized source API exists for adapters. It uses a provider-scoped API
  key, maps the provider's room/listing ID to a StaySync room, and handles
  idempotent booking updates and cancellations. The database queues successful
  channel changes for mirroring into Workpeg.

The Workpeg page reads and writes Workpeg tables via the SDK. Its save hook
calls the shared service; the browser should not receive service admin tokens,
provider keys, Vault signing material, or inbound permission keys.

## Current frontend behavior and data shape

The existing Bookings page is a starting point, not the final booking console.
It currently loads up to 100 rooms and 100 reservations and displays simple
lists. New reservations have guest name, phone, room, check-in, check-out, and
source fields; source currently defaults to `phone`. The backend hook assigns
the stable reservation key. Room choices should include active rooms only.

Workpeg rows use this shape:

```json
{
  "id": "workpeg-row-id",
  "data": {
    "reservation_key": "phone:...",
    "room_id": "workpeg-room-row-id",
    "check_in": "2027-01-12",
    "check_out": "2027-01-15",
    "guest_name": "Guest name",
    "guest_phone": "+250...",
    "source": "phone",
    "external_booking_id": "",
    "status": "confirmed"
  }
}
```

Room rows have `data.name`, `data.code`, and `data.active`. `room_id` points to
the Workpeg room row ID, not the display code. Keep the stable key on edits and
cancellations. Do not silently turn a cancelled reservation back into a new
booking; a provider-created new booking should have a new external booking ID.

## Frontend expectations

### Manual reservation entry

- Make adding a phone/manual reservation quick: guest name, phone (optional),
  room, check-in, check-out, and source. Keep `phone` as the default for a
  reception call; allow `whatsapp` as a manual source when staff record a
  conversation that is not yet automatically integrated.
- List active rooms by code and name. Do not offer inactive rooms for new
  reservations. Existing stays in a deactivated room should remain visible.
- Validate required fields and checkout-after-checkin before submit, while
  treating the backend as authoritative.
- Disable duplicate submit while a save is in flight. On conflict or service
  error, show the message and preserve entered values so staff can change the
  room/dates and retry.
- After success, refresh the room/reservation view and clearly confirm the
  booking was saved.

### Reservation management

- Show guest, room, date range, source, and status together on each booking.
- Provide a clearly confirmed cancellation action. Cancellation should be a
  status change, not deletion. Cancelled bookings remain findable and do not
  block availability.
- Distinguish active statuses (`pending`, `confirmed`, `checked_in`) from
  `cancelled`; unknown status/source values from future connectors should still
  render safely.
- Offer refresh/retry and explicit loading, empty, and error states.
- Keep all guest-provided values as text; never interpret them as markup.

### Rooms

- Support adding a room with a required unique code and name.
- Show active/inactive state and allow deactivation/reactivation.
- Deactivation prevents future bookings, but does not cancel or erase existing
  reservations.
- If duplicate room codes are rejected by the backend, show the error near the
  room form and preserve the user's input.

## Planned product direction

These are planned capabilities and should inform component/data design, but
they are not all available from the connected vendor APIs yet:

1. **A room calendar / availability view.** Show rooms as rows and dates as
   columns or a timeline, with reservation blocks spanning check-in up to (but
   not including) check-out. Let staff navigate date ranges, inspect booking
   details, and start a manual reservation for a selected room/date range.
2. **A unified reservations list.** Filter by stay dates, room, status, and
   source; search by guest name or phone; make source and cancellation status
   easy to scan. Pagination or incremental loading will be needed as records
   grow beyond the current 100-row page.
3. **Multiple connected booking sources.** Intended sources include Booking.com,
   Airbnb, WhatsApp, and additional sources. Each will map its external room ID
   to an individual StaySync room and normalize provider events into the shared
   reservation model. Per-source connection state and last-sync/error
   information should have a place in a later integrations/settings view.
4. **Conflict feedback across sources.** If a concurrent save wins the room,
   the other save receives a conflict. The UI should refresh availability and
   offer a clear next step; it must never imply success before the backend
   accepts the write.
5. **Reservation detail and change history.** Preserve source/external booking
   reference and status so reception can recognize where a reservation came
   from. A more complete audit trail and provider-specific modification history
   can be added as the integration requirements become concrete.

The central API already accepts normalized provider events at
`POST /v1/channel/reservations`; room mappings are managed at
`PUT /v1/channel/room-mappings`. This does not mean Booking.com, Airbnb, or
WhatsApp webhooks/OAuth are live: vendor adapters, credentials, and provider
approval still need to be implemented/provisioned. Do not build UI that claims
a source is connected until that work is complete.

## Important integration and setup constraints

- The backend API URL is not configured in the peg yet. Saves that depend on
  shared availability will not work end-to-end until the service is deployed
  over HTTPS and `SYNC_SERVICE_URL` is set.
- Tables created by the setup flow receive required hooks. Existing tables are
  inspected but not modified automatically; a Workpeg owner/admin must set the
  required save hooks on pre-existing Rooms and Reservations tables.
- Provider reservations mirror back to Workpeg using an approved inbound
  permission. An owner/admin and Workpeg support/developer setup are required
  before that mirror can be enabled.
- The shared service is a separate backend, not a direct browser API. Keep
  privileged credentials and signing keys server-side.
- The interface should work at narrow widths, support keyboard use, label
  fields clearly, and announce save/conflict/error results accessibly.

## Suggested frontend delivery order

1. Finish the current room list and manual reservation form states and error
   behavior.
2. Replace the plain reservations list with filters/search and safe loading of
   more than 100 records.
3. Add the room-by-date calendar/availability view.
4. Add connection/status UI when the first provider adapter and its operational
   status contract exist.

Before releasing the calendar or integrations UI, confirm pagination and query
needs with the backend developer so the client does not try to load every
reservation into browser state.
