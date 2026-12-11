# StaySync MVP architecture

This architecture targets a usable receptionist MVP within 48 hours. Read it
alongside `AGENTS.md` (Workpeg-specific implementation rules) and
`FRONTEND_HANDOFF.md` (product requirements and the booking contract).

## Summary

StaySync is a standard Workpeg peg plus the existing shared booking service:

- The peg provides the Workpeg-compiled Python UI, two Workpeg tables, and one
  Function used by their save hooks.
- `sync_service/` is the authoritative availability service. It uses
  PostgreSQL to make room/date claims atomic.
- The Workpeg tables hold the rows the UI displays. They are not a substitute
  for the service's concurrency guarantee.

The peg already pins Workpeg SDK `0.175.0` in `workpeg.json`. Keep the generated
`ui/`, `function/`, and manifest layout, and validate against that pinned
version. The separate service is a necessary existing backend, not a feature
to rebuild during the MVP.

## Why the shared service is in scope

The frontend handoff names the shared booking service as the availability
authority. Its PostgreSQL exclusion constraint prevents overlapping active
stays even when two saves happen concurrently. A Function that only reads
Workpeg rows and checks for overlap cannot provide that guarantee: simultaneous
pre-save checks can both pass before either row is written.

The service implementation already exists. The remaining release prerequisite
is to deploy it with PostgreSQL over HTTPS and configure its URL in
`function/app/sync_client.py`. The URL is currently empty, so reservation and
room saves that require the service intentionally fail closed. Do not remove
that check, silently fall back to Workpeg-only conflict checks, or claim
availability is protected before the service is reachable.

If service deployment cannot fit the release window, defer production booking
writes rather than present an unsafe Workpeg-only version as the MVP.

## Architecture and write flow

```text
Receptionist
    │
    ▼
Workpeg UI (Python compiled by Workpeg; Scaffold sign-in/business context)
    │ workpeg.* table calls; no service credentials
    ▼
Workpeg Tables API ── Rooms and Reservations rows
    │ save hooks
    ▼
Workpeg Function (function/app/main.py)
    │ HTTPS request signed with Workpeg Vault
    ▼
StaySync service ── PostgreSQL (canonical availability and reservations)
    │
    └── outbox/inbound permission → Workpeg mirror for channel-created rows
        (future provider flow; not an MVP integration)
```

For a manual reservation, the UI submits a Workpeg row. The Reservations
pre-save Function validates it and asks the service to claim or update the
reservation. A conflict or service failure rejects the Workpeg save. Once the
hook accepts the write, Workpeg saves the row and the UI refreshes. Stable
reservation keys make a retry safe if the service committed but the Workpeg
write or response was interrupted; the service and Workpeg do not share one
database transaction.

The Function may use Workpeg's short-lived save token to read the table rows
needed for the one-time legacy import. It signs service requests with the
Workpeg Vault API. The browser never calls the service with privileged
credentials and never receives a Vault secret, provider key, or service admin
token.

## Data model

Create the tables with their columns through the existing explicit setup flow,
not automatically on page load. Use table namespaces `rooms` and
`reservations`, and permission `"760"` as currently scaffolded.

| Table | Columns |
|---|---|
| **Rooms** | `name` text, `code` text, `active` boolean (required) |
| **Reservations** | `reservation_key` text, `room_id` text, `check_in` text, `check_out` text, `guest_name` text, `guest_phone` text (optional), `source` text, `external_booking_id` text (optional), `status` text |

`room_id` is the Workpeg row ID, not the room code. Dates use `YYYY-MM-DD`;
check-out must be after check-in. The stay interval includes check-in and
excludes check-out, allowing same-day turnover. `pending`, `confirmed`, and
`checked_in` occupy a room; `cancelled` does not. Cancellation changes status
and retains the reservation record.

## Function hooks

Use the existing `custom.staysync:1` Function hook. New tables are created with
the hooks in place. For existing tables, the setup flow checks but does not
change hooks; an owner/admin must set them in Workpeg.

| Table | Phase | Purpose |
|---|---|---|
| Reservations | `pre_save_hook` | Validate date/room data, perform the one-time legacy import when requested, and make the service's atomic availability decision before Workpeg commits the row. |
| Rooms | `pre_save_hook` | Synchronize changes to an existing room before its Workpeg update is accepted. |
| Rooms | `post_save_hook` | Register a new room after Workpeg has assigned its row ID. |

Important hook behavior: only pre-save can refuse a write. The Rooms
post-save hook runs after the room is committed; its failure cannot be shown
as a rejected room save. Keep this limitation visible in operations and provide
a service-side/manual recovery path for an unsynchronized new room. Do not
describe post-save sync as transactional.

The existing Function validates dates, active-room eligibility, and
reservation status. The service remains the final authority for overlaps,
including concurrent saves. Preserve its one-time import behavior so existing
Workpeg reservations are checked before the first manual save.

## UI scope

Keep the Scaffold and the generated `ui/` structure. For the MVP, evolve the
existing `pages/bookings.py` into the receptionist console rather than adding
several routes and a calendar:

- Add and activate/deactivate rooms; offer only active rooms for new bookings.
- Create manual bookings with guest name, optional phone, room, check-in,
  check-out, and `phone` or `whatsapp` source.
- Show guest, room, dates, source, and status together.
- Confirm cancellation, update status rather than deleting, and keep cancelled
  rows visible.
- Preserve form values after save errors, prevent duplicate submits, and show
  explicit loading, empty, error, and success states.
- Subscribe with `on_table_change` and refresh after writes. Window row reads
  (initially 100) and provide a clear way to load more; don't imply that local
  table search or sorting covers rows that were not loaded.

Use supported Workpeg widgets and the existing shared components. Keep
business-specific table UUIDs in page `State`, register table-change
listeners before the first await, and render guest-provided values as text.
Do not add JavaScript, custom HTML, a separate login/business picker, or a new
frontend framework.

## Dependencies and security

The UI uses Workpeg's `workpeg.*` APIs for Workpeg tables and does not need a
third-party client library. The Function communicates with the non-Workpeg
HTTPS service from server-side code. `function/app/sync_client.py` currently
imports `requests`, while `function/requirements.txt` is empty. Before release,
verify the dependency in the Workpeg function base image; if it is not
provided, pin it in `requirements.txt` and vendor its wheels using the
documented offline build process, or use the standard library. Workpeg builds
Function images without network access.

Keep the service URL HTTPS-only. Keep database credentials, admin tokens,
encryption keys, provider API keys, and Workpeg Vault material out of the UI.
The Function uses `workpeg.vault`; it must not use `WORKPEG_PK`, which is for
publishing from a developer environment.

The manifest's `booking_sync` inbound permission does not mean a channel
integration is live. Provider adapters, their credentials and verified
webhooks, owner approval, and the service callback configuration are separate
work. Retain or remove the permission deliberately based on whether
channel-to-Workpeg mirroring is being enabled; do not make a connection UI
that claims providers are connected.

## Out of scope for the 48-hour MVP

- Booking.com, Airbnb, WhatsApp provider APIs/webhooks or OAuth.
- Room-by-date calendar and integrations/settings pages.
- Audit history and provider-specific change history.
- Replacing or bypassing the existing PostgreSQL availability authority.

## 48-hour delivery plan

| Window | Work |
|---|---|
| 0–6 hours | Confirm the HTTPS service URL, PostgreSQL, required secrets, and `btree_gist` availability. Deploy/health-check the service and set its URL in `sync_client.py`. Check Function dependency packaging and Workpeg hook setup. |
| 6–22 hours | Finish the existing bookings console: room management, manual reservation form, list/status display, cancellation confirmation, busy/error/success states, and preserve-on-error behavior. |
| 22–32 hours | Add table-change refresh and windowed loading. Test a valid booking, invalid dates, inactive room, overlap conflict, cancellation, same-day turnover, and retry behavior. |
| 32–42 hours | Run Function and service tests; build the UI; run `workpeg doctor <ui> --offline`; verify the Function build with Workpeg's offline constraints. |
| 42–48 hours | Run an end-to-end dev-install walkthrough with a development business account, verify service outage fails closed, resolve hook/deployment issues, and run the project's release checks. |

## Release blockers and open risks

- A reachable HTTPS `SYNC_SERVICE_URL` is mandatory for booking saves. The
  current empty value is a known blocker, not a supported local-only mode.
- Pre-existing Rooms and Reservations tables need the required hooks set by an
  owner/admin; the peg does not rewrite existing tables.
- A new room is registered in the service by post-save, which cannot refuse
  Workpeg's already-committed write if synchronization fails.
- Service and Workpeg writes are not a distributed transaction. Stable keys
  support safe retries, but operational monitoring/recovery remains necessary.
- Channel-to-Workpeg mirroring requires inbound permission approval and the
  configured service callback; channel integrations are not part of this MVP.
