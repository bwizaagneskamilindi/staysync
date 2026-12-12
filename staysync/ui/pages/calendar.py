"""Calendar: rooms down the side, days across, every stay a block.

A stay covers the nights from check-in up to (not including) check-out, so a
same-day turnover sits side by side. Choosing free nights in one room selects
them, and the banner starts a booking for exactly those nights; a stay opens
its reservation.

No widget draws a timeline, so the grid is Containers coloured only with
tokens. Each status sets its colours once as custom properties (--stay-*),
and the block's shape reads them, so data never reaches a style.
"""
from workpeg.ui import (
    App, State, Padding, Column, Row, Wrap, Container, Expanded, Spacer,
    Text, Button, Switch, Tag, ToggleGroup, ToggleButton, Popover,
    CalendarDateRangePicker, biz_url, dates,
    navigate, on_table_change, set_title, store, toast, viewport, workpeg,
)

from components import EmptyState, ErrorState, LoadingState, PageHeader

# The brand teal, faint: today's column and the chosen nights. Brand
# "subtle" is grey in Pegment, so it is mixed from the brand colour itself.
TODAY_TINT = "color-mix(in srgb, var(--color-brand-primary) 10%, transparent)"
PICK_TINT = "color-mix(in srgb, var(--color-brand-primary) 22%, transparent)"
GRID_LINE = "1px solid var(--color-border-subtle)"
MAX_DAYS = 62       # the longest custom range the grid draws


class CalendarPage(App):
    res_t = State("")
    rooms_t = State("")
    rows = State([])
    room_rows = State([])
    loading = State(True)
    error = State("")
    needs_setup = State(False)

    # View
    start = State("")
    span = State(14)
    span_value = State("14")
    show_cancelled = State(False)
    # Which stays and rooms the grid shows; all of them to start with.
    shown = State(["confirmed", "checked_in", "checked_out", "closed"])
    range_open = State(False)
    range_value = State(None)   # the picker's {"start", "end"} while choosing
    range_label = State("")
    days = State([])
    grid = State([])
    has_active_rooms = State(False)

    # Chosen free nights: one room, check-in to check-out.
    pick_room = State("")
    pick_start = State("")
    pick_end = State("")
    pick_label = State("")

    async def on_mount(self):
        store.page_title = "Calendar"
        set_title("Calendar")
        on_table_change(self.changed)
        self.start = dates.add_days(dates.today(), -2)
        await self.load()

    async def changed(self, event):
        await self.load()

    async def load(self):
        try:
            if self.res_t == "" or self.rooms_t == "":
                res = await workpeg.get_tables("staysync_reservations")
                rooms = await workpeg.get_tables("staysync_rooms")
                self.res_t = res[0]["uuid"] if len(res) > 0 else ""
                self.rooms_t = rooms[0]["uuid"] if len(rooms) > 0 else ""
            self.needs_setup = self.res_t == "" or self.rooms_t == ""
            if not self.needs_setup:
                self.rows = await workpeg.get_rows(self.res_t, limit=500)
                self.room_rows = await workpeg.get_rows(self.rooms_t, limit=300)
                self.derive()
            self.error = ""
        except Exception as e:
            self.error = e.message
        self.loading = False

    async def retry(self):
        self.loading = True
        await self.load()

    async def refresh(self):
        await self.load()
        if self.error == "":
            toast("Calendar refreshed", kind="success")

    # ---- Building the grid -------------------------------------------

    def derive(self):
        today = dates.today()
        last = dates.add_days(self.start, self.span - 1)
        self.range_label = (dates.format(self.start, "medium") + " – "
                            + dates.format(last, "medium"))
        days = []
        for i in range(self.span):
            d = dates.add_days(self.start, i)
            days.append({"date": d, "weekday": dates.format(d, "weekday_short"),
                         "day": dates.format(d, "day"), "today": d == today})
        self.days = days

        # Stays grouped by room, so each cell looks only at its own room.
        by_room = {}
        for r in self.rows:
            d = r["data"]
            status = d.get("status", "confirmed")
            # StaySync never lets a room be booked twice for a night, so an
            # old "conflict" row is drawn as the confirmed stay it is.
            if status == "conflict":
                status = "confirmed"
            if status != "cancelled" or self.show_cancelled:
                key = d.get("room_key", "")
                if key not in by_room:
                    by_room[key] = []
                by_room[key].append({
                    "id": r["id"], "guest": d.get("guest_name", ""),
                    "check_in": d.get("check_in", ""),
                    "check_out": d.get("check_out", ""),
                    "status": status,
                    "icon": self.source_icon(d.get("source", "")),
                })

        # Open rooms first, closed ones after, each in the table's order.
        rooms = []
        closed = []
        for room in self.room_rows:
            rd = room["data"]
            # A room's colour comes from its row id, which Workpeg assigns
            # when the room is added: it never changes, needs no column, and
            # rooms added one after another get different colours.
            entry = {"key": f"{room['id']}", "code": rd.get("code", ""),
                     "name": rd.get("name", ""), "active": rd.get("active", True),
                     "tone": int(f"{room['id']}") % 8}
            if entry["active"]:
                rooms.append(entry)
            else:
                closed.append(entry)
        self.has_active_rooms = len(rooms) > 0
        if "closed" in self.shown:
            for entry in closed:
                rooms.append(entry)

        grid = []
        for room in rooms:
            stays = by_room.get(room["key"], [])
            cells = []
            for day in days:
                d = day["date"]
                # A live stay wins a night over a finished or cancelled one,
                # so nothing real is hidden.
                stay = next((s for s in stays
                             if s["status"] in ["confirmed", "checked_in"]
                             and s["check_in"] <= d and d < s["check_out"]), None)
                if stay is None:
                    stay = next((s for s in stays
                                 if s["check_in"] <= d and d < s["check_out"]), None)
                if (stay is not None and stay["status"] != "cancelled"
                        and stay["status"] not in self.shown):
                    # Filtered out: the night is still taken, so it is drawn
                    # empty but cannot be chosen for a new booking.
                    cells.append({"kind": "hidden", "status": "", "id": "",
                                  "icon": "", "text": "", "first": False,
                                  "last": False, "today": day["today"],
                                  "picked": False, "date": d,
                                  "room": room["key"], "label": "",
                                  "guest": ""})
                elif stay is not None:
                    cells.append({"kind": "stay", "status": stay["status"],
                                  "id": stay["id"], "icon": stay["icon"],
                                  "text": "", "first": False, "last": True,
                                  "today": day["today"], "picked": False,
                                  "date": d, "room": room["key"],
                                  "label": stay["guest"] + ", "
                                           + dates.format(stay["check_in"], "medium")
                                           + " – "
                                           + dates.format(stay["check_out"], "medium"),
                                  "guest": stay["guest"]})
                else:
                    picked = (room["key"] == self.pick_room
                              and self.pick_start <= d and d < self.pick_end)
                    # A past night cannot be booked, so it offers no button.
                    kind = "free"
                    if not room["active"]:
                        kind = "closed"
                    elif d < today:
                        kind = "past"
                    cells.append({"kind": kind,
                                  "status": "", "id": "", "icon": "", "text": "",
                                  "first": False, "last": False,
                                  "today": day["today"], "picked": picked,
                                  "date": d, "room": room["key"],
                                  "label": "Choose room " + room["code"] + " on "
                                           + dates.format(d, "medium"),
                                  "guest": ""})
            # Mark where each block starts and ends, so it gets round ends
            # and its name is written once.
            for i in range(len(cells)):
                c = cells[i]
                if c["kind"] == "stay":
                    before = cells[i - 1] if i > 0 else None
                    after = cells[i + 1] if i < len(cells) - 1 else None
                    c["first"] = before is None or before["id"] != c["id"]
                    c["last"] = after is None or after["id"] != c["id"]
                    c["text"] = c["guest"] if c["first"] else ""
            grid.append({"key": room["key"], "code": room["code"],
                         "name": room["name"], "active": room["active"],
                         "tone": room["tone"], "cells": cells})
        self.grid = grid
        self.pick_summary()

    def source_icon(self, source):
        if source == "airbnb":
            return "brand-airbnb"
        elif source == "phone":
            return "phone"
        elif source == "whatsapp":
            return "brand-whatsapp"
        elif source == "walk_in":
            return "walk"
        elif source == "email":
            return "mail"
        elif source == "google":
            return "brand-google"
        elif source == "expedia":
            return "plane"
        elif source == "hotels_com":
            return "building"
        elif source == "vrbo":
            return "home"
        elif source == "website":
            return "world-www"
        else:
            return "world"

    def pick_summary(self):
        if self.pick_room == "":
            self.pick_label = ""
            return
        room = next((g for g in self.grid if g["key"] == self.pick_room), None)
        nights = dates.days_between(self.pick_start, self.pick_end)
        name = room["code"] + " " + room["name"] if room is not None else ""
        self.pick_label = ("Selected: " + name + " · "
                           + dates.format(self.pick_start, "medium") + " → "
                           + dates.format(self.pick_end, "medium") + " ("
                           + ("1 night" if nights == 1 else f"{nights} nights")
                           + ")")

    # ---- Controls ----------------------------------------------------

    def go_today(self):
        self.start = dates.add_days(dates.today(), -2)
        self.derive()

    def go_prev(self):
        self.start = dates.add_days(self.start, 0 - self.span)
        self.derive()

    def go_next(self):
        self.start = dates.add_days(self.start, self.span)
        self.derive()

    def set_span(self, value):
        if not value:
            return
        self.span_value = value
        if value == "7":
            self.span = 7
        elif value == "30":
            self.span = 30
        else:
            self.span = 14
        self.derive()

    def open_range(self):
        self.range_value = {"start": self.start,
                            "end": dates.add_days(self.start, self.span - 1)}
        self.range_open = True

    def close_range(self):
        self.range_open = False

    def set_range(self, value):
        # The first press starts a range and leaves its end open; the second
        # ends it. Only a whole range changes the calendar.
        self.range_value = value
        if value is None or value["end"] is None:
            return
        days = dates.days_between(value["start"], value["end"]) + 1
        if days > MAX_DAYS:
            days = MAX_DAYS
            toast(f"The calendar shows up to {MAX_DAYS} days at a time.",
                  kind="warning")
        self.start = value["start"]
        self.span = days
        if days == 7:
            self.span_value = "7"
        elif days == 14:
            self.span_value = "14"
        elif days == 30:
            self.span_value = "30"
        else:
            self.span_value = "custom"
        self.range_open = False
        self.derive()

    def set_shown(self, value):
        self.shown = value if value is not None else []
        self.derive()

    def set_show_cancelled(self, value):
        self.show_cancelled = value
        self.derive()

    def pick(self, c):
        # The first free night starts a selection; a later free night in the
        # same room stretches it, as long as every night between is free.
        # Choosing a one-night selection again clears it.
        d = c["date"]
        if (c["room"] == self.pick_room and d == self.pick_start
                and self.pick_end == dates.add_days(d, 1)):
            self.clear_pick()
            return
        stretch = False
        if c["room"] == self.pick_room and d >= self.pick_start:
            row = next((g for g in self.grid if g["key"] == c["room"]), None)
            if row is not None:
                stretch = all(x["kind"] == "free" for x in row["cells"]
                              if self.pick_start <= x["date"] and x["date"] <= d)
        if stretch:
            self.pick_end = dates.add_days(d, 1)
        else:
            self.pick_room = c["room"]
            self.pick_start = d
            self.pick_end = dates.add_days(d, 1)
        self.derive()

    def clear_pick(self):
        self.pick_room = ""
        self.pick_start = ""
        self.pick_end = ""
        self.derive()

    def book_pick(self):
        # The Reservations page owns the form; hand it the room and nights.
        store.prefill_room = self.pick_room
        store.prefill_check_in = self.pick_start
        store.prefill_check_out = self.pick_end
        store.prefill_open = True
        navigate(biz_url("/reservations"))

    def new_booking(self):
        store.prefill_open = True
        navigate(biz_url("/reservations"))

    def open_stay(self, c):
        navigate(biz_url(f"/reservations/{c['id']}"))

    def go(self, path):
        navigate(biz_url(path))

    # ---- Page --------------------------------------------------------

    def build(self):
        return Padding(
            Column(
                PageHeader("Calendar",
                           "Which rooms are free, and who is staying when.",
                           self.actions()),
                self.body(),
                gap=24,
            ),
            all=24,
        )

    def actions(self):
        # One primary per view: while nights are chosen, the banner's button
        # is the primary one.
        if self.needs_setup or self.loading or self.error != "":
            return Spacer()
        elif self.pick_room != "" or not self.has_active_rooms:
            return Row(
                Button("Refresh", icon="refresh", variant="outline-gray",
                       on_click=self.refresh),
                Button("New reservation", icon="plus", variant="outline-gray",
                       on_click=self.new_booking, visible=self.has_active_rooms),
                gap=8,
            )
        else:
            return Row(
                Button("Refresh", icon="refresh", variant="outline-gray",
                       on_click=self.refresh),
                Button("New reservation", icon="plus", on_click=self.new_booking),
                gap=8,
            )

    def body(self):
        if self.loading:
            return LoadingState("Loading the calendar...")
        elif self.error != "":
            return ErrorState(self.error,
                              Button("Try again", variant="outline-gray",
                                     icon="refresh", on_click=self.retry))
        elif self.needs_setup:
            return EmptyState("calendar-month", "StaySync is not set up here yet",
                              "Set it up from the Dashboard, or ask an owner.",
                              Button("Go to the Dashboard", variant="outline-gray",
                                     on_click=lambda: self.go("/")))
        elif len(self.grid) == 0:
            return EmptyState("door", "No rooms yet",
                              "The calendar shows a row for every room.",
                              Button("Add rooms", variant="outline-gray",
                                     on_click=lambda: self.go("/rooms")))
        else:
            return Column(
                self.toolbar(),
                self.filters(),
                self.banner(),
                self.timeline(),
                self.legend(),
                gap=16,
            )

    def toolbar(self):
        # Side by side on a wide window; stacked on a phone.
        if viewport.compact:
            return Container(
                Column(self.period_controls(), self.view_controls(), gap=16),
                variant="card", padding=16,
            )
        else:
            return Container(
                Row(Expanded(self.period_controls()), self.view_controls(),
                    gap=16, align="center"),
                variant="card", padding=16,
            )

    def period_controls(self):
        return Row(
            Button("Today", variant="outline-gray", size="sm",
                   on_click=self.go_today),
            Button("", icon="arrow-left", variant="outline-gray",
                   size="sm", aria_label="Earlier dates",
                   on_click=self.go_prev),
            Button("", icon="arrow-right", variant="outline-gray",
                   size="sm", aria_label="Later dates",
                   on_click=self.go_next),
            Popover(
                Button(self.range_label, icon="calendar-event",
                       variant="ghost-gray", aria_label="Choose the dates shown: "
                       + self.range_label, on_click=self.open_range),
                content=Container(CalendarDateRangePicker(
                    value=self.range_value, on_change=self.set_range,
                    months=2, label="Dates shown"),
                    style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, var(--color-neutral-900))"}),
                open=self.range_open, on_close=self.close_range,
            ),
            gap=8, align="center",
        )

    def view_controls(self):
        return Row(
            Switch(checked=self.show_cancelled,
                   on_change=self.set_show_cancelled,
                   label="Show cancelled"),
            ToggleGroup(
                ToggleButton(Text("7 days"), value="7"),
                ToggleButton(Text("14 days"), value="14"),
                ToggleButton(Text("30 days"), value="30"),
                value=self.span_value, on_change=self.set_span,
                label="Days shown", size="sm",
            ),
            gap=16, align="center",
        )

    def banner(self):
        return Container(
            Row(
                Expanded(Text(self.pick_label, weight="medium")),
                Button("Clear", variant="ghost-gray", size="sm",
                       on_click=self.clear_pick),
                Button("Book these nights", icon="plus", size="sm",
                       on_click=self.book_pick),
                gap=8, align="center",
            ),
            role="status", padding=16, visible=self.pick_room != "",
            style={"background": TODAY_TINT,
                   "border": "1px solid var(--color-brand-primary)",
                   "borderRadius": "var(--radius)"},
        )

    # ---- The timeline ------------------------------------------------
    # Widths must be literal numbers, so the minimum width branches on the
    # span: up to 7, 14, 31 or 62 days. Day columns share what is left after
    # the 200 px room column, and the card scrolls sideways once a day would
    # get narrower than about 64, 56 or 44 px.

    def timeline(self):
        if self.span <= 7:
            return Container(
                Container(self.grid_rows(), style={"minWidth": "648px"}),
                variant="card", padding=0, role="region",
                aria_label="Room availability",
                style={"overflowX": "auto"},
            )
        elif self.span <= 14:
            return Container(
                Container(self.grid_rows(), style={"minWidth": "984px"}),
                variant="card", padding=0, role="region",
                aria_label="Room availability",
                style={"overflowX": "auto"},
            )
        elif self.span <= 31:
            return Container(
                Container(self.grid_rows(), style={"minWidth": "1564px"}),
                variant="card", padding=0, role="region",
                aria_label="Room availability",
                style={"overflowX": "auto"},
            )
        else:
            return Container(
                Container(self.grid_rows(), style={"minWidth": "2928px"}),
                variant="card", padding=0, role="region",
                aria_label="Room availability",
                style={"overflowX": "auto"},
            )

    def grid_rows(self):
        return Column(
            Container(
                Row(
                    Container(Text("Room", variant="label"), width=200,
                              padding=12,
                              style={"position": "sticky", "left": "0",
                                     "zIndex": "3",
                                     "background": "var(--color-surface-sunken)",
                                     "borderRight": GRID_LINE}),
                    *[Expanded(self.day_head(day)) for day in self.days],
                    gap=0, align="stretch",
                ),
                style={"background": "var(--color-surface-sunken)"},
            ),
            *[self.room_row(g) for g in self.grid],
            gap=0,
        )

    def day_head(self, day):
        if day["today"]:
            return Container(
                Column(Text(day["weekday"], variant="caption", tone="info"),
                       Text(day["day"], weight="bold"),
                       gap=0, align="center"),
                padding=8,
                style={"background": TODAY_TINT, "borderLeft": GRID_LINE,
                       "borderBottom": "2px solid var(--color-brand-primary)"},
            )
        else:
            return Container(
                Column(Text(day["weekday"], variant="caption"),
                       Text(day["day"], weight="medium"),
                       gap=0, align="center"),
                padding=8,
                style={"borderLeft": GRID_LINE,
                       "borderBottom": "2px solid transparent"},
            )

    def room_row(self, g):
        # Each row sets --room to its room's colour once; the room's dot and
        # the edge of each of its stays read it. Every colour is a Pegment
        # token with its own light and dark value.
        if g["tone"] == 1:
            return Container(self.row_body(g),
                             style={"--room": "var(--color-tag-purple-text)",
                                    "borderTop": GRID_LINE})
        elif g["tone"] == 2:
            return Container(self.row_body(g),
                             style={"--room": "var(--color-tag-orange-text)",
                                    "borderTop": GRID_LINE})
        elif g["tone"] == 3:
            return Container(self.row_body(g),
                             style={"--room": "var(--color-info-text)",
                                    "borderTop": GRID_LINE})
        elif g["tone"] == 4:
            return Container(self.row_body(g),
                             style={"--room": "var(--color-tag-pink-text)",
                                    "borderTop": GRID_LINE})
        elif g["tone"] == 5:
            return Container(self.row_body(g),
                             style={"--room": "var(--color-success-icon)",
                                    "borderTop": GRID_LINE})
        elif g["tone"] == 6:
            return Container(self.row_body(g),
                             style={"--room": "var(--color-tag-rose-text)",
                                    "borderTop": GRID_LINE})
        elif g["tone"] == 7:
            return Container(self.row_body(g),
                             style={"--room": "var(--color-warning-icon)",
                                    "borderTop": GRID_LINE})
        else:
            return Container(self.row_body(g),
                             style={"--room": "var(--color-brand-primary)",
                                    "borderTop": GRID_LINE})

    def row_body(self, g):
        return Row(
            self.room_cell(g),
            *[Expanded(self.cell(c)) for c in g["cells"]],
            gap=0, align="stretch",
        )

    def room_dot(self):
        return Container(width=10, height=10,
                         style={"background": "var(--room)",
                                "borderRadius": "999px", "flexShrink": "0"})

    def room_cell(self, g):
        if g["active"]:
            return Container(
                Row(self.room_dot(), Text(g["code"], weight="semibold"),
                    Expanded(Text(g["name"], variant="muted",
                                  style={"overflow": "hidden",
                                         "textOverflow": "ellipsis",
                                         "whiteSpace": "nowrap"})),
                    gap=8, align="center"),
                width=200, padding=12,
                style={"position": "sticky", "left": "0", "zIndex": "3",
                       "background": "var(--color-surface-default)",
                       "borderRight": GRID_LINE},
            )
        else:
            return Container(
                Row(self.room_dot(), Text(g["code"], variant="muted"),
                    Expanded(Text(g["name"], variant="muted",
                                  style={"overflow": "hidden",
                                         "textOverflow": "ellipsis",
                                         "whiteSpace": "nowrap"})),
                    Tag("Closed", tone="neutral", size="sm"),
                    gap=8, align="center"),
                width=200, padding=12,
                style={"position": "sticky", "left": "0", "zIndex": "3",
                       "background": "var(--color-surface-sunken)",
                       "borderRight": GRID_LINE},
            )

    def cell(self, c):
        if c["kind"] == "stay":
            return self.stay_colours(c)
        elif c["kind"] == "hidden" or c["kind"] == "past":
            return Container(
                height=56,
                style={"borderLeft": GRID_LINE},
            )
        elif c["kind"] == "closed":
            return Container(
                height=56,
                style={"background": "var(--color-surface-sunken)",
                       "borderLeft": GRID_LINE},
            )
        elif c["picked"]:
            return Container(
                self.pick_button(c), height=56,
                style={"background": PICK_TINT, "borderLeft": GRID_LINE},
            )
        elif c["today"]:
            return Container(
                self.free_button(c), height=56,
                style={"background": TODAY_TINT, "borderLeft": GRID_LINE},
            )
        else:
            return Container(
                self.free_button(c), height=56,
                style={"borderLeft": GRID_LINE},
            )

    def free_button(self, c):
        # Shown on hover or keyboard focus, so the grid stays quiet.
        return Button("", icon="plus", variant="ghost-gray", size="sm",
                      aria_label=c["label"], on_click=lambda: self.pick(c),
                      style={"width": "100%", "height": "100%",
                             "borderRadius": "0",
                             ":rest": {"opacity": "0"},
                             ":hover": {"opacity": "1"},
                             ":focus-visible": {"opacity": "1"}})

    def pick_button(self, c):
        return Button("", icon="check", variant="ghost-gray", size="sm",
                      aria_label=c["label"] + ", selected",
                      on_click=lambda: self.pick(c),
                      style={"width": "100%", "height": "100%",
                             "borderRadius": "0",
                             "color": "var(--color-brand-primary)"})

    # A stay card is coloured by its room (--room, set on the room's row),
    # so each room's guests are easy to follow across the grid. Its status is
    # the thick edge on the left.

    def stay_colours(self, c):
        if c["status"] == "checked_in":
            return Container(
                self.stay_frame(c), height=56,
                style={"--stay-bg": "color-mix(in srgb, var(--room) 24%, var(--color-surface-default))",
                       "--stay-fg": "var(--color-text-primary)",
                       "--stay-line": "1px solid color-mix(in srgb, var(--room) 60%, transparent)",
                       "--stay-edge": "var(--color-info-text)",
                       "--stay-deco": "none"},
            )
        elif c["status"] == "checked_out":
            return Container(
                self.stay_frame(c), height=56,
                style={"--stay-bg": "color-mix(in srgb, var(--room) 10%, var(--color-surface-default))",
                       "--stay-fg": "var(--color-text-secondary)",
                       "--stay-line": "1px solid color-mix(in srgb, var(--room) 30%, transparent)",
                       "--stay-edge": "var(--color-border-strong)",
                       "--stay-deco": "none"},
            )
        elif c["status"] == "cancelled":
            return Container(
                self.stay_frame(c), height=56,
                style={"--stay-bg": "transparent",
                       "--stay-fg": "var(--color-text-tertiary)",
                       "--stay-line": "1px dashed color-mix(in srgb, var(--room) 60%, transparent)",
                       "--stay-edge": "var(--color-border-strong)",
                       "--stay-deco": "line-through"},
            )
        else:
            return Container(
                self.stay_frame(c), height=56,
                style={"--stay-bg": "color-mix(in srgb, var(--room) 24%, var(--color-surface-default))",
                       "--stay-fg": "var(--color-text-primary)",
                       "--stay-line": "1px solid color-mix(in srgb, var(--room) 60%, transparent)",
                       "--stay-edge": "var(--color-success-icon)",
                       "--stay-deco": "none"},
            )

    def stay_frame(self, c):
        # A card is inset from its row and rounded only at its ends; the
        # nights between join without a seam. The first night sits above the
        # rest, so the guest's name can run across a longer stay.
        if c["first"] and c["last"]:
            return Container(
                Padding(self.stay_shape_single(c), top=8, bottom=8, left=3,
                        right=3),
                style={"height": "100%", "position": "relative", "zIndex": "2"},
            )
        elif c["first"]:
            return Container(
                Padding(self.stay_shape_start(c), top=8, bottom=8, left=3),
                style={"height": "100%", "position": "relative", "zIndex": "2"},
            )
        elif c["last"]:
            return Padding(self.stay_shape_end(c), top=8, bottom=8, right=3)
        else:
            return Padding(self.stay_shape_middle(c), top=8, bottom=8)

    def stay_shape_single(self, c):
        # One night: the name is cut to the card; the full name is in the
        # button's label.
        return Container(
            self.stay_button(c),
            style={"height": "100%", "boxSizing": "border-box",
                   "overflow": "hidden",
                   "background": "var(--stay-bg)",
                   "border": "var(--stay-line)",
                   "borderLeft": "4px solid var(--stay-edge)",
                   "borderRadius": "var(--radius-sm)"},
        )

    def stay_shape_start(self, c):
        return Container(
            self.stay_button(c),
            style={"height": "100%", "boxSizing": "border-box",
                   "background": "var(--stay-bg)",
                   "borderTop": "var(--stay-line)",
                   "borderBottom": "var(--stay-line)",
                   "borderLeft": "4px solid var(--stay-edge)",
                   "borderRadius": "var(--radius-sm) 0 0 var(--radius-sm)"},
        )

    def stay_shape_end(self, c):
        return Container(
            self.stay_button(c),
            style={"height": "100%", "boxSizing": "border-box",
                   "background": "var(--stay-bg)",
                   "borderTop": "var(--stay-line)",
                   "borderBottom": "var(--stay-line)",
                   "borderRight": "var(--stay-line)",
                   "borderRadius": "0 var(--radius-sm) var(--radius-sm) 0"},
        )

    def stay_shape_middle(self, c):
        return Container(
            self.stay_button(c),
            style={"height": "100%", "boxSizing": "border-box",
                   "background": "var(--stay-bg)",
                   "borderTop": "var(--stay-line)",
                   "borderBottom": "var(--stay-line)"},
        )

    def stay_button(self, c):
        # minHeight and border are reset so the button fits the card exactly
        # and every night of a stay lines up.
        if c["first"]:
            return Button(c["text"], icon=c["icon"], variant="ghost-gray",
                          size="sm", aria_label=c["label"],
                          on_click=lambda: self.open_stay(c),
                          style={"width": "100%", "height": "100%",
                                 "minHeight": "0", "border": "0",
                                 "justifyContent": "flex-start",
                                 "whiteSpace": "nowrap", "overflow": "visible",
                                 "borderRadius": "0", "background": "transparent",
                                 "color": "var(--stay-fg)",
                                 "textDecoration": "var(--stay-deco)",
                                 ":hover": {"opacity": "0.8"}})
        else:
            return Button("", variant="ghost-gray", size="sm",
                          aria_label=c["label"],
                          on_click=lambda: self.open_stay(c),
                          style={"width": "100%", "height": "100%",
                                 "minHeight": "0", "border": "0",
                                 "borderRadius": "0", "background": "transparent",
                                 ":hover": {"opacity": "0.8"}})

    def filters(self):
        # The status filters double as the legend: each carries the mark
        # its stays have on their left edge.
        return Wrap(
            Text("Show", variant="label"),
            ToggleGroup(
                ToggleButton(self.mark_confirmed(), value="confirmed"),
                ToggleButton(self.mark_checked_in(), value="checked_in"),
                ToggleButton(self.mark_checked_out(), value="checked_out"),
                ToggleButton(self.mark_closed(), value="closed"),
                value=self.shown, on_change=self.set_shown, multiple=True,
                allow_empty=True, spaced=True, size="sm",
                label="Show stays and rooms",
            ),
            spacing=8, run_spacing=8, cross_alignment="center",
        )

    def legend(self):
        return Text("Each room has its own card colour; the left edge shows "
                    "the status. Choose free nights in one room to book them.",
                    variant="caption")

    def mark_confirmed(self):
        return Row(Container(width=4, height=14,
                             style={"background": "var(--color-success-icon)",
                                    "borderRadius": "2px"}),
                   Text("Confirmed"), gap=8, align="center")

    def mark_checked_in(self):
        return Row(Container(width=4, height=14,
                             style={"background": "var(--color-info-text)",
                                    "borderRadius": "2px"}),
                   Text("Checked in"), gap=8, align="center")

    def mark_checked_out(self):
        return Row(Container(width=4, height=14,
                             style={"background": "var(--color-border-strong)",
                                    "borderRadius": "2px"}),
                   Text("Checked out"), gap=8, align="center")

    def mark_closed(self):
        return Row(Container(width=12, height=12,
                             style={"background": "var(--color-surface-sunken)",
                                    "border": "1px solid var(--color-border-default)",
                                    "borderRadius": "2px"}),
                   Text("Closed rooms"), gap=8, align="center")
