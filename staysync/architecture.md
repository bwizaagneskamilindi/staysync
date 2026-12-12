# How StaySync works

StaySync stops double bookings for a property listed on several booking
sites (Airbnb, Booking.com, Expedia, Hotels.com, Vrbo and others). It also
gives the front desk one dashboard of every booking and where it came from.

## The pieces

```text
 Airbnb  Booking.com  Expedia  Vrbo ...        (each room's iCal calendar)
    │ ▲       │ ▲        │ ▲    │ ▲
    │ │       │ │        │ │    │ │   site's calendar in / StaySync's link out
    ▼ │       ▼ │        ▼ │    ▼ │
 ┌──────────────────────────────────────┐
 │ sync_service/  (outside Workpeg)     │  reads every site calendar every few
 │  availability: one record per stay   │  minutes; decides if a room is free;
 │  per-site export feeds (.ics)        │  serves each site an export feed
 └──────────────────────────────────────┘
    ▲ signed calls from the post-save hook │ inbound key (booking_sync)
    │                                      ▼ adds rows
 ┌──────────────────────────────────────┐
 │ Workpeg peg                          │
 │  function/  post-save hook           │  tells the service what was saved;
 │  ui/        dashboard + pages        │  pages check a room is free first
 │  tables: Rooms, Reservations,        │
 │          Booking sites, Sync activity│
 └──────────────────────────────────────┘
```

A Workpeg function runs only when a table row is saved (or Workpeg AI calls
an action). It has no timer and no public URL. The part that listens to the
booking sites therefore runs as its own small service. The service writes
into Workpeg through the peg's `inbound` permission.

## Why calendar links (iCal)

Every major booking site can export a room's calendar as an `.ics` link and
import other calendars, and no partner contract is needed for it. For each
room on each site:

1. **The site's link comes in.** StaySync reads it every
   `STAYSYNC_POLL_SECONDS` (default 5 minutes), so new bookings, date
   changes and cancellations on that site reach the front desk.
2. **StaySync's link goes out.** It is pasted into the site's "import
   calendar". It lists every night that room is held by a booking from
   anywhere except that site, so the site blocks them.

Limits to tell hotels about:

- **Sites read imported calendars on their own schedule**, often every one
  to three hours. Two sites can sell the same night inside that window.
  StaySync then marks both bookings **Double booked**, puts them at the top
  of the dashboard, and the desk moves one guest. Real-time, two-way sync
  (Booking.com Connectivity API, Expedia Group EQC) is only open to
  certified channel-manager partners.
- **Feeds carry dates, not guests.** Most sites send "Reserved" or "Not
  available" with no guest name, so site bookings show as "Airbnb guest"
  until staff add the name. Airbnb puts the reservation link in the
  description, which StaySync keeps in Notes.
- **Not every property type gets calendar sync.** Expedia/Hotels.com and
  Booking.com offer it to some properties only. Hotels with pooled room
  types connect to them through a channel manager instead.

## Rules

- A stay runs from check-in up to (not including) check-out, so a guest can
  leave the morning another arrives.
- `confirmed`, `checked_in` and `conflict` hold a room. `checked_out` and
  `cancelled` free it.
- **Desk bookings are saved straight into Workpeg's tables.** Before a new
  booking, a room move or a date change, the page reads the latest 500
  reservations and stops if the room is held. It names the booking that
  holds it and keeps what was typed. No hook blocks the save, so on a dev
  install saves work without a function listener.
- **The cost:** two saves in the same moment can both pass the page's check.
  The post-save hook then records both with the service, which marks the
  later one `conflict`. The hook writes that status back, and the dashboard
  shows it under "Needs attention".
- A booking-site booking is **never refused**, because it has already
  happened on that site. If it overlaps, it is stored as `conflict` and the
  dashboard flags it.
- **Echoes are ignored.** When site B re-exports nights it blocked because
  of StaySync's feed, they come back as "Not available". If those nights are
  fully covered by another source's booking, the UID is remembered and
  skipped for good. An event summarised "Reserved" is always treated as a
  real booking.
- A future booking that disappears from its site's feed is marked cancelled.
  Changed dates are applied in the service at once.
- A closed room (Rooms > Close) is blocked on every site for a year.
- If the service cannot be reached, desk saves still succeed. The failed
  post-save is only logged, and that booking reaches the booking sites'
  feeds the next time its row is saved.

## Workpeg tables

Each table is created from the Dashboard's "Set up StaySync" button with a
table namespace (how pages find it), an alias (how the inbound key names it)
and, except Sync activity, the post-save hook `custom.staysync:1`. A room's
id everywhere (`room_key` on reservations and booking sites) is its Workpeg
row id.

| Table | Namespace / alias | Notable columns |
|---|---|---|
| Rooms | `staysync_rooms` / `rooms` | `code` (unique, checked by the page), `name`, `room_type`, `active` |
| Reservations | `staysync_reservations` / `reservations` | guest, `room_key`, `room_code`, `check_in`, `check_out` (YYYY-MM-DD), `source`, `status`, `external_id`, `notes`, `reservation_key` (`desk:<row id>` for desk bookings, set by the hook) |
| Booking sites | `staysync_channels` / `channels` | `room_key`, `source`, `import_url` (the site's link), `export_url` (StaySync's link, set by the hook), `active` |
| Sync activity | `staysync_activity` / `activity` | `kind` (new, changed, cancelled, conflict, sync_error, sync_ok), `message`, `reservation_key`, dates |

An inbound key can only add rows, so the service cannot edit a reservation
after it has written it. A change or cancellation made on a booking site
arrives as an Activity row instead. The dashboard lists every reservation
that still differs from its latest activity, and **Apply** updates it in
one click.

## The post-save hook (`function/app/main.py`)

One function serves the tables and picks its branch from the table
namespace. It runs after Workpeg has saved the row, so it never refuses
anything:

- **Rooms**: registers the room (keyed by row id) with the service.
- **Booking sites**: registers the site's link, then writes StaySync's
  export link back onto the row as `export_url`.
- **Reservations**: records the stay with the service. If the service
  answers `conflict`, or the row has no `reservation_key` yet, it writes
  those back onto the row. Rows the service itself added
  (`actor == "inbound"`) are skipped.

A write-back saves the row again, so the hook runs a second time. That run
finds nothing to change and stops. A pre-save call, from a table created
before this change, passes the row through unchanged.

Calls are signed with a key derived from the business's Workpeg Vault
secret. The first call from a business is also checked with that save's
short-lived Workpeg token. After that the service compares only the key's
hash.

The signature only says the call came from someone in that business, and
any member could enroll a key of their own. So the service never trusts the
call's body for data. The body names the saved table and row; the service
reads that row back from Workpeg with the saving person's token, checks the
table is that business's StaySync table of the right kind, and records only
what Workpeg returned (`sync_service/app/workpeg_rows.py`). Nobody can do
more through the service than they can already do in the tables. A save with
no Workpeg token (none comes with a row added through an inbound key) is
refused, and those rows are skipped by the hook anyway.

### booking_sync grants

Each owner or admin who allows `booking_sync` gets a grant and a key of
their own, so the service keeps keys per grant, not per business, and uses
the most recently confirmed active one. The callback is checked in the
order Workpeg's guide gives: size (16 KiB), the four `X-Workpeg-*` headers,
the timestamp, the signature, event and delivery matching the body, a
delivery not seen in ten minutes, a callback for this peg's own permission,
the key matching its `key_id`, `whoami` naming the same business and grant,
and a sequence newer than the one held. Any other answer than 2xx makes
Workpeg revoke the new key, so the key is stored before the reply.

- `permission.revoked` ends one grant; a revoke naming an older, replaced
  key leaves the current key alone.
- `permission.changed` is a hint: the service asks `whoami` and marks the
  grant active or paused.
- When adding rows, `409`, `429` and `503` wait for the next round without
  counting against the row; `403` pauses the grant until a change notice
  says otherwise; `401` ends it.

## Status and what is left to do

See `README.md` for the release checklist.
