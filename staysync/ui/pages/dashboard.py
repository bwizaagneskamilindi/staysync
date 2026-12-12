"""The front desk's dashboard: today's arrivals and departures, who is in
house, where bookings come from, and what needs someone's attention
(double bookings, and changes a booking site made that the desk has not
applied yet). It also sets StaySync up in a business: one button creates
the four tables, three of them with the post-save hook that tells the sync
service what changed."""
from workpeg.ui import (
    App, State, Padding, Column, Row, Wrap, Container, Expanded, Spacer,
    Text, Button, Icon, ListTile, Progress, Divider, biz_url, dates, navigate,
    on_table_change, set_title, store, toast, workpeg,
)

from components import (
    EmptyState, ErrorState, LoadingState, Notice, PageHeader, SourceTag,
    StatCard, StatusTag,
)

# The function in function/app/main.py, as Workpeg names a peg's hook:
# custom.<namespace>:<version>. It must match the version Workpeg installed.
# It runs after a save (post-save), so it never blocks one: the pages check
# a room is free before they save.
HOOK = "custom.staysync:1"
LIMIT = 300


class DashboardPage(App):
    rooms_t = State("")
    res_t = State("")
    chan_t = State("")
    act_t = State("")
    loading = State(True)
    error = State("")
    needs_setup = State(False)
    setting_up = State(False)
    busy = State(False)
    res_rows = State([])
    act_rows = State([])
    room_count = State(0)
    channel_count = State(0)
    today_label = State("")
    subtitle = State("Every booking, from every site, in one place.")
    arrivals = State([])
    departures = State([])
    in_house = State(0)
    upcoming = State(0)
    by_source = State([])
    attention = State([])
    recent = State([])

    async def on_mount(self):
        store.page_title = "Dashboard"
        set_title("Dashboard")
        on_table_change(self.changed)      # register BEFORE the first await
        await self.load()

    async def changed(self, event):
        await self.load()

    async def find_tables(self):
        rooms = await workpeg.get_tables("staysync_rooms")
        res = await workpeg.get_tables("staysync_reservations")
        chan = await workpeg.get_tables("staysync_channels")
        act = await workpeg.get_tables("staysync_activity")
        self.rooms_t = rooms[0]["uuid"] if len(rooms) > 0 else ""
        self.res_t = res[0]["uuid"] if len(res) > 0 else ""
        self.chan_t = chan[0]["uuid"] if len(chan) > 0 else ""
        self.act_t = act[0]["uuid"] if len(act) > 0 else ""
        self.needs_setup = (self.rooms_t == "" or self.res_t == ""
                            or self.chan_t == "" or self.act_t == "")

    async def load(self):
        try:
            await self.find_tables()
            if not self.needs_setup:
                rooms = await workpeg.get_rows(self.rooms_t, limit=LIMIT)
                chans = await workpeg.get_rows(self.chan_t, limit=LIMIT)
                self.res_rows = await workpeg.get_rows(self.res_t, limit=LIMIT)
                self.act_rows = await workpeg.get_rows(self.act_t, limit=100)
                self.room_count = len(rooms)
                self.channel_count = len(
                    [c for c in chans if c["data"].get("active", True)])
                self.derive()
            self.error = ""
        except Exception as e:
            self.error = e.message
        self.loading = False

    def derive(self):
        today = dates.today()
        self.today_label = dates.format(today, "medium")
        self.subtitle = "Today is " + self.today_label + "."
        arrivals = []
        departures = []
        in_house = 0
        upcoming = 0
        counts = {}
        total = 0
        attention = []
        for r in self.res_rows:
            d = r["data"]
            status = d.get("status", "confirmed")
            item = {
                "id": r["id"],
                "guest": d.get("guest_name", ""),
                "room": "Room " + d.get("room_code", ""),
                "source": d.get("source", ""),
                "status": status,
                "stay": (dates.format(d.get("check_in", ""), "medium") + " – "
                         + dates.format(d.get("check_out", ""), "medium")),
            }
            live = status in ["confirmed", "checked_in", "conflict"]
            if live and d.get("check_in", "") == today and status != "checked_in":
                arrivals.append(item)
            if status == "checked_in" and d.get("check_out", "") <= today:
                departures.append(item)
            if status == "checked_in":
                in_house += 1
            if live and d.get("check_in", "") > today:
                upcoming += 1
            if live and d.get("check_out", "") >= today:
                source = d.get("source", "other")
                counts[source] = counts.get(source, 0) + 1
                total += 1
            if status == "conflict":
                attention.append({
                    "kind": "conflict", "id": r["id"], "activity": None,
                    "title": "Double booking: " + item["guest"],
                    "detail": item["room"] + ", " + item["stay"]
                              + ". Move one guest to a free room or cancel "
                              "one booking on its site.",
                })
        # A site's change or cancellation reaches the desk as an Activity
        # row; it needs applying while the reservation still differs.
        seen = []
        for a in self.act_rows:
            d = a["data"]
            kind = d.get("kind", "")
            key = d.get("reservation_key", "")
            if kind in ["cancelled", "changed"] and key != "" and key not in seen:
                seen.append(key)
                res = next((r for r in self.res_rows
                            if r["data"].get("reservation_key", "") == key), None)
                if res is not None:
                    rd = res["data"]
                    open_cancel = (kind == "cancelled" and rd.get("status", "")
                                   not in ["cancelled", "checked_out"])
                    open_change = (kind == "changed"
                                   and rd.get("status", "") != "cancelled"
                                   and (rd.get("check_in", "") != d.get("check_in", "")
                                        or rd.get("check_out", "") != d.get("check_out", "")))
                    if open_cancel or open_change:
                        attention.append({
                            "kind": kind, "id": res["id"], "activity": a,
                            "title": ("Cancelled on the booking site: "
                                      if open_cancel else
                                      "Dates changed on the booking site: ")
                                     + rd.get("guest_name", ""),
                            "detail": d.get("message", ""),
                        })
            source_key = d.get("room_key", "") + "/" + d.get("source", "")
            if kind in ["sync_error", "sync_ok"] and source_key not in seen:
                seen.append(source_key)
                if kind == "sync_error":
                    attention.append({
                        "kind": "sync_error", "id": "", "activity": a,
                        "title": "A booking site's calendar cannot be read",
                        "detail": d.get("message", ""),
                    })
        shares = []
        for source in counts:
            shares.append({"source": source, "count": counts[source],
                           "share": counts[source] / total if total > 0 else 0})
        self.arrivals = arrivals
        self.departures = departures
        self.in_house = in_house
        self.upcoming = upcoming
        self.by_source = shares
        self.attention = attention
        recent = []
        for a in self.act_rows[0:8]:
            stamp = a["data"].get("happened_at", "")
            recent.append({
                "message": a["data"].get("message", ""),
                "when": (dates.format(dates.to_epoch(stamp[:19], "UTC"), "medium")
                         if stamp != "" else ""),
            })
        self.recent = recent

    async def retry(self):
        self.loading = True
        await self.load()

    async def set_up(self):
        if self.setting_up or not self.needs_setup:
            return
        self.setting_up = True
        try:
            if self.rooms_t == "":
                await workpeg.create_table({
                    "name": "Rooms", "namespace": "staysync_rooms",
                    "alias": "rooms", "permission": "760",
                    "post_save_hook": HOOK,
                    "columns": [
                        {"id": "code", "name": "Room number", "type": "text",
                         "position": 1000, "required": True},
                        {"id": "name", "name": "Room name", "type": "text",
                         "position": 2000, "required": True},
                        {"id": "room_type", "name": "Room type", "type": "text",
                         "position": 3000},
                        {"id": "active", "name": "Open for bookings",
                         "type": "boolean", "position": 4000},
                    ],
                })
            if self.res_t == "":
                await workpeg.create_table({
                    "name": "Reservations", "namespace": "staysync_reservations",
                    "alias": "reservations", "permission": "760",
                    "post_save_hook": HOOK,
                    "columns": [
                        {"id": "guest_name", "name": "Guest", "type": "text",
                         "position": 1000, "required": True},
                        {"id": "guest_phone", "name": "Phone", "type": "text",
                         "position": 2000},
                        {"id": "guest_email", "name": "Email", "type": "text",
                         "position": 3000},
                        {"id": "room_key", "name": "Room ID", "type": "text",
                         "position": 4000, "required": True},
                        {"id": "room_code", "name": "Room", "type": "text",
                         "position": 5000},
                        {"id": "room_name", "name": "Room name", "type": "text",
                         "position": 6000},
                        {"id": "check_in", "name": "Check-in", "type": "text",
                         "position": 7000, "required": True},
                        {"id": "check_out", "name": "Check-out", "type": "text",
                         "position": 8000, "required": True},
                        {"id": "source", "name": "Source", "type": "text",
                         "position": 9000},
                        {"id": "status", "name": "Status", "type": "text",
                         "position": 10000},
                        {"id": "external_id", "name": "Booking site reference",
                         "type": "text", "position": 11000},
                        {"id": "notes", "name": "Notes", "type": "text",
                         "position": 12000},
                        {"id": "reservation_key", "name": "Reservation key",
                         "type": "text", "position": 13000},
                    ],
                })
            if self.chan_t == "":
                await workpeg.create_table({
                    "name": "Booking sites", "namespace": "staysync_channels",
                    "alias": "channels", "permission": "760",
                    "post_save_hook": HOOK,
                    "columns": [
                        {"id": "room_key", "name": "Room key", "type": "text",
                         "position": 1000, "required": True},
                        {"id": "room_code", "name": "Room", "type": "text",
                         "position": 2000},
                        {"id": "source", "name": "Booking site", "type": "text",
                         "position": 3000, "required": True},
                        {"id": "import_url", "name": "Calendar link from the site",
                         "type": "text", "position": 4000, "required": True},
                        {"id": "export_url", "name": "StaySync link for the site",
                         "type": "text", "position": 5000},
                        {"id": "active", "name": "Syncing", "type": "boolean",
                         "position": 6000},
                        {"id": "channel_key", "name": "Channel key", "type": "text",
                         "position": 7000},
                    ],
                })
            if self.act_t == "":
                await workpeg.create_table({
                    "name": "Sync activity", "namespace": "staysync_activity",
                    "alias": "activity", "permission": "740",
                    "columns": [
                        {"id": "kind", "name": "Kind", "type": "text",
                         "position": 1000, "required": True},
                        {"id": "message", "name": "What happened", "type": "text",
                         "position": 2000, "required": True},
                        {"id": "happened_at", "name": "When", "type": "text",
                         "position": 3000},
                        {"id": "source", "name": "Booking site", "type": "text",
                         "position": 4000},
                        {"id": "room_key", "name": "Room key", "type": "text",
                         "position": 5000},
                        {"id": "reservation_key", "name": "Reservation key",
                         "type": "text", "position": 6000},
                        {"id": "check_in", "name": "Check-in", "type": "text",
                         "position": 7000},
                        {"id": "check_out", "name": "Check-out", "type": "text",
                         "position": 8000},
                        {"id": "status", "name": "Status", "type": "text",
                         "position": 9000},
                    ],
                })
            toast("StaySync is set up. Add your rooms next.", kind="success")
        except Exception as e:
            await self.find_tables()       # someone else may have made them
            if self.needs_setup:
                toast(e.message, kind="danger")
        self.setting_up = False
        await self.load()

    async def apply(self, item):
        if self.busy:
            return
        self.busy = True
        res = next((r for r in self.res_rows if r["id"] == item["id"]), None)
        if res is not None:
            act = item["activity"]["data"]
            data = {}
            for k in res["data"]:
                data[k] = res["data"][k]
            if item["kind"] == "cancelled":
                data["status"] = "cancelled"
            else:
                data["check_in"] = act.get("check_in", data.get("check_in", ""))
                data["check_out"] = act.get("check_out", data.get("check_out", ""))
                data["status"] = act.get("status", data.get("status", "confirmed"))
            try:
                await workpeg.update_row(self.res_t, res["id"], {"data": data})
                toast("Reservation updated", kind="success")
                await self.load()
            except Exception as e:
                toast(e.message, kind="danger")
        self.busy = False

    def open_reservation(self, row_id):
        navigate(biz_url(f"/reservations/{row_id}"))

    def go(self, path):
        navigate(biz_url(path))

    # ---- Pieces ------------------------------------------------------

    def build(self):
        return Padding(
            Column(
                PageHeader("Dashboard", self.subtitle,
                           Button("New booking", icon="plus",
                                  on_click=lambda: self.go("/reservations"),
                                  visible=not self.needs_setup and not self.loading
                                  and self.error == "" and self.room_count > 0)),
                self.body(),
                gap=24,
            ),
            all=24,
        )

    def body(self):
        if self.loading:
            return LoadingState("Loading the front desk...")
        elif self.error != "":
            return ErrorState(self.error,
                              Button("Try again", variant="outline-gray",
                                     icon="refresh", on_click=self.retry))
        elif self.needs_setup and self.setting_up:
            return EmptyState("building-skyscraper", "Setting up StaySync",
                              "Creating rooms, reservations and booking sites.",
                              Button("Setting up...", disabled=True))
        elif self.needs_setup:
            return EmptyState(
                "building-skyscraper", "StaySync is not set up here yet",
                "Set it up to keep every booking site in step, or ask an "
                "owner if you expected to see it already.",
                Button("Set up StaySync", on_click=self.set_up))
        elif self.room_count == 0:
            return EmptyState(
                "door", "Add your rooms first",
                "Each room you rent gets its own calendar on every booking site.",
                Button("Add rooms", icon="plus",
                       on_click=lambda: self.go("/rooms")))
        else:
            return Column(
                self.attention_panel(),
                self.channels_hint(),
                Wrap(
                    StatCard("login", f"{len(self.arrivals)}", "Arriving today"),
                    StatCard("logout", f"{len(self.departures)}", "Leaving today"),
                    StatCard("bed", f"{self.in_house}", "Guests in house"),
                    StatCard("calendar-event", f"{self.upcoming}",
                             "Upcoming bookings"),
                    spacing=16, run_spacing=16,
                ),
                Wrap(
                    Container(self.today_panel(), variant="card", padding=24,
                              width=460, style={"@compact": {"width": "100%"}}),
                    Container(self.sources_panel(), variant="card", padding=24,
                              width=360, style={"@compact": {"width": "100%"}}),
                    spacing=24, run_spacing=24,
                ),
                Container(self.activity_panel(), variant="card", padding=24),
                gap=24,
            )

    def channels_hint(self):
        if self.channel_count == 0:
            return Notice("neutral", "plug-connected",
                          "No booking site is connected yet. Connect Airbnb, "
                          "Booking.com, Expedia and the others under Booking "
                          "sites, so a booking on one blocks the room on all.")
        else:
            return Text(f"{self.channel_count} booking site calendars are "
                        "syncing.", variant="caption")

    def attention_panel(self):
        if len(self.attention) == 0:
            return Notice("neutral", "circle-check",
                          "Nothing needs attention: no double bookings, and "
                          "every booking site change is applied.")
        else:
            return Container(
                Column(
                    Row(Icon("alert-triangle", size=20),
                        Text("Needs attention", variant="heading"),
                        gap=8, align="center"),
                    *[self.attention_row(item) for item in self.attention],
                    gap=16,
                ),
                variant="card", padding=24,
            )

    def attention_row(self, item):
        if item["kind"] == "conflict":
            return Row(
                Expanded(Column(Text(item["title"], weight="semibold"),
                                Text(item["detail"], variant="muted"), gap=4)),
                Button("Resolve", variant="outline-gray", size="sm",
                       on_click=lambda: self.open_reservation(item["id"])),
                gap=16, align="center",
            )
        elif item["kind"] == "sync_error":
            return Row(
                Expanded(Column(Text(item["title"], weight="semibold"),
                                Text(item["detail"], variant="muted"), gap=4)),
                Button("Check link", variant="outline-gray", size="sm",
                       on_click=lambda: self.go("/channels")),
                gap=16, align="center",
            )
        else:
            return Row(
                Expanded(Column(Text(item["title"], weight="semibold"),
                                Text(item["detail"], variant="muted"), gap=4)),
                Button("Apply", variant="outline-gray", size="sm",
                       on_click=lambda: self.apply(item)),
                gap=16, align="center",
            )

    def today_panel(self):
        return Column(
            Text("Today", variant="heading"),
            Text("Arriving", variant="label"),
            Text("No arrivals today.", variant="muted",
                 visible=len(self.arrivals) == 0),
            *[ListTile(title=a["guest"], subtitle=a["room"] + " · " + a["stay"],
                       leading=Icon("login"), trailing=SourceTag(a["source"]),
                       on_click=lambda: self.open_reservation(a["id"]))
              for a in self.arrivals],
            Divider(),
            Text("Leaving", variant="label"),
            Text("No departures today.", variant="muted",
                 visible=len(self.departures) == 0),
            *[ListTile(title=a["guest"], subtitle=a["room"] + " · " + a["stay"],
                       leading=Icon("logout"), trailing=StatusTag(a["status"]),
                       on_click=lambda: self.open_reservation(a["id"]))
              for a in self.departures],
            gap=8,
        )

    def sources_panel(self):
        return Column(
            Text("Where bookings come from", variant="heading"),
            Text("Current and upcoming stays.", variant="muted"),
            Text("No current or upcoming bookings yet.", variant="muted",
                 visible=len(self.by_source) == 0),
            *[Column(
                Row(SourceTag(s["source"]), Spacer(),
                    Text(f"{s['count']}", weight="semibold"),
                    gap=8, align="center"),
                Progress(value=s["share"],
                         aria_label=f"{s['count']} bookings"),
                gap=4,
            ) for s in self.by_source],
            gap=16,
        )

    def activity_panel(self):
        return Column(
            Row(Expanded(Text("Booking site activity", variant="heading")),
                Button("All reservations", variant="link-gray",
                       icon="chevron-right", icon_position="right",
                       on_click=lambda: self.go("/reservations")),
                align="center"),
            Text("New bookings, changes and cancellations StaySync picked up "
                 "from booking sites appear here.", variant="muted",
                 visible=len(self.recent) == 0),
            *[ListTile(title=a["message"], subtitle=a["when"],
                       leading=Icon("refresh"))
              for a in self.recent],
            gap=8,
        )
