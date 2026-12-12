# StaySync sync service

The listener that runs outside Workpeg. It:

- reads every connected booking site's iCal calendar on a timer, and
  records new, changed and cancelled bookings;
- records every room, booking site and desk booking the peg's post-save
  hook sends it, and marks an overlapping booking as a double booking;
- serves each site a calendar feed of the nights booked elsewhere,
  `GET /ical/<token>.ics`;
- adds site bookings and activity to the business's Workpeg tables through
  the peg's `booking_sync` inbound permission.

`../architecture.md` has the rules and the reasons.

## Run it locally

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env            # then fill it in
.venv/bin/uvicorn app.main:app --port 8080
.venv/bin/python -m pytest tests
```

With no `DATABASE_URL` it uses a local SQLite file.

## Deploy

Any host that runs a Docker image and keeps one process alive works. The
background reader runs in the web process, so run **one** instance. Render
free instances sleep when idle, which stops the reader, so use a paid
instance or keep it awake.

| Variable | |
|---|---|
| `DATABASE_URL` | PostgreSQL in production, e.g. Neon: `postgresql://...` |
| `STAYSYNC_PUBLIC_URL` | this service's https address, no trailing slash |
| `STAYSYNC_PERMISSION_SECRET` | from Workpeg, for the permission callback |
| `STAYSYNC_ENCRYPTION_KEY` | a Fernet key; encrypts the Workpeg inbound key at rest |
| `STAYSYNC_POLL_SECONDS` | how often site calendars are read (default 300, at least 60) |

The tables are created on start. This schema is new: point it at a fresh
database, not the one the previous version of the service used.

## Routes

| Route | Who calls it |
|---|---|
| `GET /healthz` | your host's health check |
| `POST /v1/hooks/room`, `/v1/hooks/channel`, `/v1/hooks/reservation` | the peg's save hook, signed with a Workpeg Vault key; names the saved row, which the service reads back from Workpeg |
| `POST /v1/workpeg/permission` | Workpeg, signed, when an owner or admin allows, changes or revokes `booking_sync` (one key per grant) |
| `GET /ical/<token>.ics` | booking sites importing StaySync's calendar |
