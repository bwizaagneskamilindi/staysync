"""The front desk's dashboard: today's arrivals and departures, who is in
house, where bookings come from, and what needs someone's attention
(double bookings, and changes a booking site made that the desk has not
applied yet). It also sets StaySync up in a business: one button creates
the four tables, three of them with the post-save hook that tells the sync
service what changed."""
from workpeg.ui import (
    App, State, Padding, Column, Row, Wrap, Container, Expanded, Spacer,
    Text, Button, Icon, ListTile, Progress, Divider, Modal, Select, DateInput,
    Link, biz_url, dates, navigate,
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
    seeding = State(False)
    room_rows = State([])
    chan_rows = State([])
    room_options = State([])
    # The booking simulator: a site booking made now, through the real path.
    simulating = State(False)
    sim_busy = State(False)
    sim_done = State(False)
    sim_room = State("")
    sim_site = State("booking_com")
    sim_in = State("")
    sim_out = State("")
    sim_error = State("")
    sim_message = State("")
    sim_links = State([])
    sim_unlinked = State(False)
    # TEMPORARY reset (see reset_panel): remove once the dev tables are
    # recreated without the old pre-save hook.
    counting = State(False)
    resetting = State(False)
    confirming_reset = State(False)
    reset_ids = State([])
    reset_summary = State("")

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
                self.room_rows = rooms
                self.chan_rows = chans
                self.room_options = [
                    {"value": f"{r['id']}",
                     "label": "Room " + r["data"].get("code", "") + " · "
                              + r["data"].get("name", "")}
                    for r in rooms]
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

    # ---- Booking simulator ---------------------------------------------------
    # Booking sites read StaySync's calendars only every few hours, too slow
    # to watch in a demo. This adds a booking as if it had just come from a
    # site, through the same path a real one takes: the row is saved, the
    # post-save hook tells the sync service, and the room's calendars for
    # its other booking sites block those nights at once.

    def site_label(self, source):
        if source == "airbnb":
            return "Airbnb"
        elif source == "booking_com":
            return "Booking.com"
        elif source == "expedia":
            return "Expedia"
        elif source == "hotels_com":
            return "Hotels.com"
        elif source == "vrbo":
            return "Vrbo"
        elif source == "tripadvisor":
            return "Tripadvisor"
        elif source == "google":
            return "Google"
        else:
            return "another site"

    def open_sim(self):
        if self.room_count == 0 or len(self.room_options) == 0:
            return
        today = dates.today()
        if self.sim_room == "":
            self.sim_room = self.room_options[0]["value"]
        self.sim_in = dates.add_days(today, 1)
        self.sim_out = dates.add_days(today, 3)
        self.sim_error = ""
        self.sim_done = False
        self.simulating = True

    def close_sim(self):
        if not self.sim_busy:
            self.simulating = False

    def set_sim_room(self, value):
        self.sim_room = value

    def set_sim_site(self, value):
        self.sim_site = value

    def set_sim_in(self, value):
        self.sim_in = value

    def set_sim_out(self, value):
        self.sim_out = value

    async def run_sim(self):
        if self.sim_busy or self.needs_setup:
            return
        today = dates.today()
        if self.sim_in == "" or self.sim_out == "" or self.sim_out <= self.sim_in:
            self.sim_error = "Check-out must be after check-in."
            return
        if self.sim_in < today:
            self.sim_error = "Choose a check-in from today on."
            return
        room = next((r for r in self.room_rows if f"{r['id']}" == self.sim_room), None)
        if room is None:
            self.sim_error = "Choose a room."
            return
        self.sim_busy = True
        self.sim_error = ""
        try:
            fresh = await workpeg.get_rows(self.res_t, limit=500)
            clash = next((r for r in fresh
                          if r["data"].get("room_key", "") == self.sim_room
                          and r["data"].get("status", "confirmed")
                          in ["confirmed", "checked_in", "conflict"]
                          and r["data"].get("check_in", "") < self.sim_out
                          and self.sim_in < r["data"].get("check_out", "")),
                         None)
            guests = ["Aisha Bello", "Tom Becker", "Priya Nair", "Diego Alvarez",
                      "Nomvula Zulu", "Hiro Sato", "Sarah O'Brien", "Kofi Asante"]
            guest = guests[len(fresh) % len(guests)]
            stamp = dates.now("UTC", True)
            ref = f"SIM-{len(fresh) + 1001}"
            site = self.site_label(self.sim_site)
            code = room["data"].get("code", "")
            top = fresh[0]["position"] if len(fresh) > 0 else 0
            stay = (dates.format(self.sim_in, "medium") + " – "
                    + dates.format(self.sim_out, "medium"))
            await workpeg.add_row(self.res_t, {
                "data": {
                    "guest_name": guest, "guest_phone": "", "guest_email": "",
                    "room_key": self.sim_room, "room_code": code,
                    "room_name": room["data"].get("name", ""),
                    "check_in": self.sim_in, "check_out": self.sim_out,
                    "source": self.sim_site,
                    "status": "conflict" if clash is not None else "confirmed",
                    "external_id": ref, "notes": "Simulated booking",
                    "reservation_key": f"sim:{self.sim_site}:{stamp}",
                },
                "position": top + 1000,
            })
            try:
                acts = await workpeg.get_rows(self.act_t, limit=1)
                await workpeg.add_row(self.act_t, {
                    "data": {
                        "kind": "conflict" if clash is not None else "new",
                        "happened_at": stamp, "source": self.sim_site,
                        "room_key": self.sim_room,
                        "reservation_key": f"sim:{self.sim_site}:{stamp}",
                        "message": (f"New {site} booking in Room {code}: "
                                    + self.sim_in + " – " + self.sim_out + "."),
                    },
                    "position": (acts[0]["position"] if len(acts) > 0 else 0) + 1000,
                })
            except Exception as e:
                toast("Booked, but the activity feed was not updated: " + e.message,
                      kind="warning")
            if clash is not None:
                self.sim_message = (
                    f"{guest} booked Room {code} on {site} for {stay}. That overlaps "
                    + clash["data"].get("guest_name", "another guest")
                    + "'s stay, so StaySync marks it as a double booking on the "
                    "dashboard.")
            else:
                self.sim_message = (
                    f"{guest} booked Room {code} on {site} for {stay}. StaySync "
                    "now blocks these nights in this room's calendar for its other "
                    "booking sites.")
            links = []
            for c in self.chan_rows:
                d = c["data"]
                url = d.get("export_url", "") or ""
                if (d.get("room_key", "") == self.sim_room
                        and d.get("source", "") != self.sim_site
                        and d.get("active", True) and url[:8] == "https://"):
                    links.append({"label": "What " + self.site_label(d.get("source", ""))
                                           + " sees", "url": url})
            self.sim_links = links
            self.sim_unlinked = len(links) == 0
            self.sim_done = True
        except Exception as e:
            self.sim_error = e.message
        self.sim_busy = False
        await self.load()

    # ---- Demo hotel ---------------------------------------------------------
    # One click fills an empty StaySync with a small hotel: eight rooms and a
    # fortnight of bookings from booking sites and the desk, dated from today,
    # with one double booking, one cancellation and one date change waiting,
    # so every part of the dashboard has something to show. Offered only
    # while there are no rooms, so it never mixes with a real hotel.

    async def load_demo(self):
        if (self.seeding or self.needs_setup or self.room_count > 0
                or len(self.res_rows) > 0):
            return
        self.seeding = True
        try:
            today = dates.today()
            rooms = [
                ["101", "Garden Double", "Double"],
                ["102", "Garden Double", "Double"],
                ["103", "Garden Twin", "Twin"],
                ["201", "Sea View King", "King"],
                ["202", "Sea View King", "King"],
                ["203", "Family Suite", "Suite"],
                ["301", "Penthouse Suite", "Suite"],
                ["302", "Cosy Single", "Single"],
            ]
            await workpeg.add_rows(self.rooms_t, [
                {"data": {"code": rooms[i][0], "name": rooms[i][1],
                          "room_type": rooms[i][2], "active": True},
                 "position": (i + 1) * 1000}
                for i in range(len(rooms))
            ])
            saved = await workpeg.get_rows(self.rooms_t, limit=LIMIT)
            ids = {}
            for r in saved:
                ids[r["data"].get("code", "")] = f"{r['id']}"
            names = {}
            for r in rooms:
                names[r[0]] = r[1]
            # guest, room, first night (days from today), nights, source,
            # status, the booking site's reference
            stays = [
                ["Peter Otieno", "101", -6, 3, "booking_com", "checked_out", "BK-480211"],
                ["Nadia Rahman", "102", -7, 3, "phone", "checked_out", ""],
                ["Lina Haddad", "201", -5, 3, "airbnb", "checked_out", "HM8XQ2KD"],
                ["Ben Carter", "301", -4, 2, "expedia", "checked_out", "EX-7731904"],
                ["Amara Okafor", "101", -2, 3, "booking_com", "checked_in", "BK-481377"],
                ["Lukas Weber", "102", -3, 3, "airbnb", "checked_in", "HM4TZ9PL"],
                ["Sofia Rossi", "201", -1, 4, "expedia", "checked_in", "EX-7734410"],
                ["Thabo Nkosi", "203", -4, 4, "walk_in", "checked_in", ""],
                ["Ali Hassan", "301", -1, 1, "whatsapp", "checked_in", ""],
                ["Mei Chen", "103", 0, 2, "hotels_com", "confirmed", "HC-5520193"],
                ["James Mwangi", "202", 0, 3, "phone", "confirmed", ""],
                ["Fatima Diallo", "302", 0, 1, "booking_com", "confirmed", "BK-482004"],
                ["Noah Smith", "301", 1, 5, "booking_com", "confirmed", "BK-482019"],
                ["Chloe Martin", "101", 2, 2, "airbnb", "confirmed", "HM2RW7JN"],
                ["Kwame Mensah", "102", 3, 4, "expedia", "confirmed", "EX-7740025"],
                ["Omar Haddad", "302", 3, 2, "booking_com", "confirmed", "BK-482230"],
                ["Yuki Tanaka", "103", 4, 2, "vrbo", "confirmed", "VR-3391827"],
                ["Ana Silva", "201", 5, 3, "booking_com", "confirmed", "BK-482411"],
                ["Daniel Kim", "203", 6, 3, "website", "confirmed", ""],
                ["Ivan Petrov", "103", 6, 3, "booking_com", "confirmed", "BK-482590"],
                ["Emily Clark", "103", 7, 2, "walk_in", "conflict", ""],
                ["Grace Achieng", "202", 7, 2, "email", "confirmed", ""],
                ["Lerato Dlamini", "301", 8, 3, "hotels_com", "confirmed", "HC-5523380"],
                ["Pierre Dubois", "102", 9, 2, "airbnb", "confirmed", "HM9KD3VB"],
                ["Zanele Khumalo", "201", 10, 2, "phone", "confirmed", ""],
                ["Sara Ahmed", "302", 11, 2, "airbnb", "confirmed", "HM5YC8QE"],
                ["Carlos Ruiz", "202", 12, 3, "booking_com", "confirmed", "BK-483102"],
                ["Hannah Muller", "203", 12, 2, "expedia", "cancelled", "EX-7751180"],
            ]
            sites = ["airbnb", "booking_com", "expedia", "hotels_com", "vrbo",
                     "tripadvisor", "google"]
            rows = []
            for i in range(len(stays)):
                st = stays[i]
                key = f"demo:{st[6]}" if st[4] in sites else ""
                rows.append({
                    "data": {
                        "guest_name": st[0], "guest_phone": "", "guest_email": "",
                        "room_key": ids.get(st[1], ""), "room_code": st[1],
                        "room_name": names.get(st[1], ""),
                        "check_in": dates.add_days(today, st[2]),
                        "check_out": dates.add_days(today, st[2] + st[3]),
                        "source": st[4], "status": st[5],
                        "external_id": st[6], "notes": "",
                        "reservation_key": key,
                    },
                    "position": (i + 1) * 1000,
                })
            await workpeg.add_rows(self.res_t, rows)
            stamp = dates.now("UTC", True)
            d12 = dates.add_days(today, 12)
            d13 = dates.add_days(today, 13)
            d14 = dates.add_days(today, 14)
            d15 = dates.add_days(today, 15)
            await workpeg.add_rows(self.act_t, [
                {"data": {"kind": "new", "happened_at": stamp,
                          "source": "booking_com", "room_key": ids.get("301", ""),
                          "reservation_key": "demo:BK-482019",
                          "message": "New Booking.com booking in Room 301: "
                                     + dates.add_days(today, 1) + " – "
                                     + dates.add_days(today, 6) + "."},
                 "position": 1000},
                {"data": {"kind": "new", "happened_at": stamp,
                          "source": "airbnb", "room_key": ids.get("101", ""),
                          "reservation_key": "demo:HM2RW7JN",
                          "message": "New Airbnb booking in Room 101: "
                                     + dates.add_days(today, 2) + " – "
                                     + dates.add_days(today, 4) + "."},
                 "position": 2000},
                {"data": {"kind": "conflict", "happened_at": stamp,
                          "source": "booking_com", "room_key": ids.get("103", ""),
                          "reservation_key": "demo:BK-482590",
                          "message": "Double booking: Booking.com sold Room 103 for "
                                     + dates.add_days(today, 6) + " – "
                                     + dates.add_days(today, 9)
                                     + ", which overlaps a walk-in booking."},
                 "position": 3000},
                {"data": {"kind": "changed", "happened_at": stamp,
                          "source": "airbnb", "room_key": ids.get("302", ""),
                          "reservation_key": "demo:HM5YC8QE",
                          "check_in": d12, "check_out": d14, "status": "confirmed",
                          "message": "Airbnb changed a booking in Room 302 to "
                                     + d12 + " – " + d14 + "."},
                 "position": 4000},
                {"data": {"kind": "cancelled", "happened_at": stamp,
                          "source": "booking_com", "room_key": ids.get("202", ""),
                          "reservation_key": "demo:BK-483102",
                          "check_in": d12, "check_out": d15, "status": "cancelled",
                          "message": "Booking.com cancelled a booking in Room 202 ("
                                     + d12 + " – " + d15 + ")."},
                 "position": 5000},
            ])
            toast("Demo hotel loaded: 8 rooms and 28 bookings.", kind="success")
        except Exception as e:
            toast(e.message, kind="danger")
        self.seeding = False
        await self.load()

    # ---- TEMPORARY: reset the tables ------------------------------------
    # Tables set up before the switch to a post-save hook still carry the old
    # pre-save hook, which refuses every save on a dev install. Workpeg does
    # not document how to clear a hook, so this deletes Rooms, Reservations
    # and Booking sites (never Sync activity) and sets them up again, after
    # showing how many rows would go. Remove it once the tables are recreated.

    async def open_reset(self):
        if self.counting or self.resetting:
            return
        self.counting = True
        try:
            ids = []
            rows = 0
            full = False
            for label in ["staysync_rooms", "staysync_reservations",
                          "staysync_channels"]:
                tables = await workpeg.get_tables(label)
                for t in tables:
                    ids.append(t["uuid"])
                    found = await workpeg.get_rows(t["uuid"], limit=LIMIT)
                    rows += len(found)
                    if len(found) >= LIMIT:
                        full = True
            self.reset_ids = ids
            if rows == 0:
                self.reset_summary = (
                    f"This deletes {len(ids)} tables: Rooms, Reservations and "
                    "Booking sites. They hold no rows, so nothing is lost. "
                    "Sync activity is kept. StaySync then sets them up again "
                    "without the old hook.")
            else:
                more = "at least " if full else ""
                self.reset_summary = (
                    f"This deletes {len(ids)} tables: Rooms, Reservations and "
                    f"Booking sites, and the {more}{rows} rows in them, which "
                    "cannot be undone. Sync activity is kept. StaySync then "
                    "sets them up again without the old hook.")
            self.confirming_reset = True
        except Exception as e:
            toast(e.message, kind="danger")
        self.counting = False

    def close_reset(self):
        if not self.resetting:
            self.confirming_reset = False

    async def do_reset(self):
        if self.resetting or len(self.reset_ids) == 0:
            return
        self.resetting = True
        try:
            for table_id in self.reset_ids:
                await workpeg.delete_table(table_id)
            self.reset_ids = []
            self.confirming_reset = False
            await self.find_tables()
            self.resetting = False
            await self.set_up()
        except Exception as e:
            toast(e.message, kind="danger")
            self.reset_ids = []
            self.confirming_reset = False
            self.resetting = False
            await self.load()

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
                self.reset_panel(),
                Modal(Container(self.sim_body(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, var(--color-neutral-900))"}), open=self.simulating, on_close=self.close_sim,
                      title="Simulate a booking from a booking site"),
                Modal(Container(self.reset_confirm(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, var(--color-neutral-900))"}), open=self.confirming_reset,
                      on_close=self.close_reset,
                      title="Reset StaySync tables?"),
                gap=24,
            ),
            all=24,
        )

    def reset_panel(self):
        return Container(
            Column(
                Text("Reset StaySync tables", variant="heading"),
                Text("Temporary. Use this once if saving a room or booking "
                     "fails: it recreates Rooms, Reservations and Booking "
                     "sites without the old hook that blocks saves.",
                     variant="muted"),
                Row(self.reset_open_button(), gap=8),
                gap=8,
            ),
            variant="card", padding=24,
            visible=not self.needs_setup and not self.loading
            and self.error == "",
        )

    def reset_open_button(self):
        if self.counting:
            return Button("Checking the tables...", disabled=True,
                          variant="outline-gray")
        else:
            return Button("Reset tables", variant="outline-gray", error=True,
                          icon="refresh", on_click=self.open_reset)

    def reset_confirm(self):
        return Column(
            Text(self.reset_summary),
            Row(
                Spacer(),
                Button("Keep them", variant="outline-gray",
                       on_click=self.close_reset),
                self.reset_button(),
                gap=8,
            ),
            gap=16,
        )

    def reset_button(self):
        if self.resetting:
            return Button("Resetting...", disabled=True)
        else:
            return Button("Delete and set up again", error=True,
                          on_click=self.do_reset)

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
            return self.rooms_empty()
        else:
            return Column(
                self.attention_panel(),
                self.channels_hint(),
                Container(
                    Row(
                        Expanded(Column(
                            Text("See it sync", variant="heading"),
                            Text("Booking sites re-read StaySync every few hours. "
                                 "Simulate a booking to watch a room get blocked "
                                 "everywhere else straight away.", variant="muted"),
                            gap=4)),
                        Button("Simulate a booking", variant="outline-gray",
                               icon="player-play", on_click=self.open_sim),
                        gap=16, align="center",
                    ),
                    variant="card", padding=24,
                ),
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

    def rooms_empty(self):
        if self.seeding:
            return EmptyState(
                "building-skyscraper", "Loading the demo hotel",
                "Adding eight rooms and two weeks of bookings.",
                Button("Loading...", disabled=True))
        else:
            return EmptyState(
                "door", "Set up your property",
                "Add your rooms in a few groups, then connect each one to the "
                "booking sites you use. Or load a demo hotel to see StaySync "
                "full of bookings.",
                Row(
                    Button("Set up your property", icon="arrow-right",
                           icon_position="right",
                           on_click=lambda: self.go("/setup")),
                    Button("Load a demo hotel", variant="outline-gray",
                           icon="sparkles", on_click=self.load_demo),
                    gap=8,
                ))

    def sim_body(self):
        if self.sim_done:
            return Column(
                Text(self.sim_message),
                Text("Open a calendar to see the nights blocked:", variant="label",
                     visible=len(self.sim_links) > 0),
                *[Link(link["label"], href=link["url"], icon="calendar-event")
                  for link in self.sim_links],
                Text("This room is not connected to other booking sites yet, so "
                     "there is no other calendar to show. Connect it under Booking "
                     "sites. The sync service fills in each link once it has seen "
                     "the connection.", variant="muted", visible=self.sim_unlinked),
                Row(Spacer(), Button("Done", on_click=self.close_sim)),
                gap=16,
            )
        else:
            return Column(
                Text("Adds a booking as if a guest had just booked on that site. "
                     "It is saved like a real one and marked as simulated.",
                     variant="muted"),
                Select(options=self.room_options, value=self.sim_room,
                       on_change=self.set_sim_room, label="Room"),
                Select(options=[
                    {"value": "booking_com", "label": "Booking.com"},
                    {"value": "airbnb", "label": "Airbnb"},
                    {"value": "expedia", "label": "Expedia"},
                    {"value": "hotels_com", "label": "Hotels.com"},
                    {"value": "vrbo", "label": "Vrbo"},
                ], value=self.sim_site, on_change=self.set_sim_site,
                    label="Booked on"),
                Wrap(
                    Container(DateInput(value=self.sim_in, on_change=self.set_sim_in,
                                        label="Check-in"),
                              width=220, style={"@compact": {"width": "100%"}}),
                    Container(DateInput(value=self.sim_out, on_change=self.set_sim_out,
                                        label="Check-out"),
                              width=220, style={"@compact": {"width": "100%"}}),
                    spacing=16, run_spacing=16,
                ),
                Container(Notice("critical", "alert-circle", self.sim_error),
                          visible=self.sim_error != ""),
                Row(Spacer(),
                    Button("Cancel", variant="outline-gray", on_click=self.close_sim),
                    self.sim_button(), gap=8),
                gap=16,
            )

    def sim_button(self):
        if self.sim_busy:
            return Button("Booking...", disabled=True)
        else:
            return Button("Simulate booking", icon="player-play", on_click=self.run_sim)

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
