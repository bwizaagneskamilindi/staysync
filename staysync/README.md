# StaySync

A Workpeg peg that keeps a property's rooms in step across booking sites
(Airbnb, Booking.com, Expedia, Hotels.com, Vrbo and others). A booking on
one site blocks the room on all the others. The front desk sees every
booking, and where it came from, on one dashboard. `architecture.md`
explains how it works and what calendar sync cannot do.

```text
AGENTS.md        Workpeg's rules for building the peg (CLAUDE.md imports it)
architecture.md  how StaySync works, its rules and its limits
workpeg.json     the manifest: namespace, function, inbound permission
ui/              the front desk: Dashboard, Reservations, Calendar, Rooms, Booking sites
function/        the post-save hook that tells the sync service what was saved
sync_service/    the listener outside Workpeg: reads site calendars, serves feeds
```

## Working on it

```bash
workpeg ui build ui/                    # compile the UI into ui/dist/ (run it last)
workpeg doctor ui/ --offline            # check the project
workpeg ui serve ui/ --fake-cloud       # the real page, signed in (run it yourself)
cd function && python -m pytest tests   # hook tests
cd sync_service && pip install -r requirements-dev.txt && python -m pytest tests
```

## Release checklist

1. **Deploy `sync_service/`** (see its README) at an https address. Set that
   address in `function/app/service.py` (`SERVICE_URL`) and in the
   service's `STAYSYNC_PUBLIC_URL`.
2. **Ask Workpeg** to point the `booking_sync` permission callback at
   `https://<service>/v1/workpeg/permission`, and put the secret they give
   you in `STAYSYNC_PERMISSION_SECRET`.
3. **Check the hook name.** `HOOK` in `ui/pages/dashboard.py` is
   `custom.staysync:1`. It must match the function version Workpeg
   installed for the peg.
4. `workpeg project submit main:<version> --dry-run`, then submit.
5. In a business: Dashboard > Set up StaySync > add rooms > Booking sites >
   connect each room on each site > allow the booking_sync permission.
