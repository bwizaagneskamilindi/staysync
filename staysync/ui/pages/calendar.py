"""Calendar: rooms down the side, two weeks across, every stay a block.

A night is free, held by a stay, or double booked. A free night starts a
booking for that room and date; a stay opens its reservation. Colours are
tokens chosen per status, so no data ever reaches a style."""
from workpeg.ui import (
    App, State, Padding, Column, Row, Wrap, Container, Expanded, Text,
    Button, Tag, biz_url, dates, navigate, on_table_change, set_title, store,
    workpeg,
)

from components import EmptyState, ErrorState, LoadingState, PageHeader

SPAN = 14


class CalendarPage(App):
    res_t = State("")
    rooms_t = State("")
    rows = State([])
    room_rows = State([])
    start = State("")
    range_label = State("")
    days = State([])
    grid = State([])
    loading = State(True)
    error = State("")
    needs_setup = State(False)

    async def on_mount(self):
        store.page_title = "Calendar"
        set_title("Calendar")
        on_table_change(self.changed)
        self.start = dates.add_days(dates.today(), -1)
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

    def derive(self):
        today = dates.today()
        last = dates.add_days(self.start, SPAN - 1)
        self.range_label = (dates.format(self.start, "medium") + " – "
                            + dates.format(last, "medium"))
        days = []
        for i in range(SPAN):
            d = dates.add_days(self.start, i)
            days.append({"date": d, "weekday": dates.format(d, "weekday_short"),
                         "day": dates.format(d, "day"), "today": d == today})
        self.days = days
        stays = []
        for r in self.rows:
            d = r["data"]
            if d.get("status", "confirmed") in ["confirmed", "checked_in", "conflict"]:
                stays.append({"id": r["id"], "room_key": d.get("room_key", ""),
                              "guest": d.get("guest_name", ""),
                              "check_in": d.get("check_in", ""),
                              "check_out": d.get("check_out", ""),
                              "status": d.get("status", "confirmed")})
        grid = []
        for room in self.room_rows:
            rd = room["data"]
            key = rd.get("room_key", "")
            cells = []
            prev_id = ""
            for day in days:
                d = day["date"]
                # A conflict on a night wins, so a double booking shows.
                stay = next((s for s in stays if s["room_key"] == key
                             and s["status"] == "conflict"
                             and s["check_in"] <= d and d < s["check_out"]), None)
                if stay is None:
                    stay = next((s for s in stays if s["room_key"] == key
                                 and s["check_in"] <= d and d < s["check_out"]), None)
                if stay is not None:
                    first = stay["id"] != prev_id
                    prev_id = stay["id"]
                    cells.append({"kind": "stay", "status": stay["status"],
                                  "text": stay["guest"] if first else "",
                                  "id": stay["id"], "date": d, "room_key": key,
                                  "label": stay["guest"] + ", " + dates.format(d, "medium")})
                else:
                    prev_id = ""
                    cells.append({"kind": "free" if rd.get("active", True) else "closed",
                                  "status": "", "text": "", "id": "", "date": d,
                                  "room_key": key,
                                  "label": "Book room " + rd.get("code", "") + " from "
                                           + dates.format(d, "medium")})
            grid.append({"code": rd.get("code", ""), "name": rd.get("name", ""),
                         "active": rd.get("active", True), "cells": cells})
        self.grid = grid

    async def retry(self):
        self.loading = True
        await self.load()

    def go_today(self):
        self.start = dates.add_days(dates.today(), -1)
        self.derive()

    def go_prev(self):
        self.start = dates.add_days(self.start, 0 - 7)
        self.derive()

    def go_next(self):
        self.start = dates.add_days(self.start, 7)
        self.derive()

    def open_cell(self, cell):
        if cell["kind"] == "stay":
            navigate(biz_url(f"/reservations/{cell['id']}"))
        elif cell["kind"] == "free":
            store.prefill_room = cell["room_key"]
            store.prefill_check_in = cell["date"]
            navigate(biz_url("/reservations"))

    def go(self, path):
        navigate(biz_url(path))

    def build(self):
        return Padding(
            Column(
                PageHeader("Calendar",
                           "Every room's nights, from every booking site.",
                           Button("Today", variant="outline-gray",
                                  on_click=self.go_today,
                                  visible=not self.needs_setup)),
                self.body(),
                gap=24,
            ),
            all=24,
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
                Wrap(
                    Row(
                        Button("", icon="arrow-left", variant="outline-gray",
                               size="sm", aria_label="Previous week",
                               on_click=self.go_prev),
                        Button("", icon="arrow-right", variant="outline-gray",
                               size="sm", aria_label="Next week",
                               on_click=self.go_next),
                        Text(self.range_label, weight="semibold"),
                        gap=8, align="center",
                    ),
                    Row(
                        Tag("Booked", tone="success", dot=True),
                        Tag("In house", tone="info", dot=True),
                        Tag("Double booked", tone="critical", dot=True),
                        Tag("Closed", tone="neutral", dot=True),
                        gap=8, align="center",
                    ),
                    spacing=16, run_spacing=16, cross_alignment="center",
                ),
                Container(
                    Column(
                        Row(
                            Container(Text("Room", variant="caption"), width=140,
                                      padding=8),
                            *[self.day_head(day) for day in self.days],
                            gap=0,
                        ),
                        *[Row(
                            Container(
                                Column(Text(g["code"], weight="semibold"),
                                       Text(g["name"], variant="caption"), gap=0),
                                width=140, padding=8,
                                style={"borderTop": "1px solid var(--color-border-subtle)"},
                            ),
                            *[self.cell(c) for c in g["cells"]],
                            gap=0,
                        ) for g in self.grid],
                        gap=0,
                    ),
                    variant="card", padding=0,
                    style={"overflowX": "auto"},
                ),
                Text("Choose a free night to start a booking for that room.",
                     variant="caption"),
                gap=16,
            )

    def day_head(self, day):
        if day["today"]:
            return Container(
                Column(Text(day["weekday"], variant="caption"),
                       Text(day["day"], weight="semibold"), gap=0, align="center"),
                width=56, padding=8,
                style={"background": "var(--color-brand-primary-subtle)"},
            )
        else:
            return Container(
                Column(Text(day["weekday"], variant="caption"),
                       Text(day["day"], weight="medium"), gap=0, align="center"),
                width=56, padding=8,
            )

    def cell(self, c):
        if c["kind"] == "free":
            return Container(
                Button("", icon="plus", variant="ghost-gray", size="sm",
                       aria_label=c["label"], on_click=lambda: self.open_cell(c),
                       style={"width": "100%", "height": "100%",
                              ":rest": {"opacity": "0"}, ":hover": {"opacity": "1"},
                              ":focus-visible": {"opacity": "1"}}),
                width=56, height=48,
                style={"borderTop": "1px solid var(--color-border-subtle)",
                       "borderLeft": "1px solid var(--color-border-subtle)"},
            )
        elif c["kind"] == "closed":
            return Container(
                width=56, height=48,
                style={"background": "var(--color-surface-sunken)",
                       "borderTop": "1px solid var(--color-border-subtle)",
                       "borderLeft": "1px solid var(--color-border-subtle)"},
            )
        elif c["status"] == "conflict":
            return Container(
                Button(c["text"], variant="ghost-gray", size="sm",
                       aria_label=c["label"], on_click=lambda: self.open_cell(c),
                       style={"width": "100%", "height": "100%", "borderRadius": "0",
                              "justifyContent": "flex-start", "whiteSpace": "nowrap",
                              "overflow": "visible",
                              "background": "var(--color-critical-bg)",
                              "color": "var(--color-critical-text)"}),
                width=56, height=48,
                style={"borderTop": "1px solid var(--color-critical-border)"},
            )
        elif c["status"] == "checked_in":
            return Container(
                Button(c["text"], variant="ghost-gray", size="sm",
                       aria_label=c["label"], on_click=lambda: self.open_cell(c),
                       style={"width": "100%", "height": "100%", "borderRadius": "0",
                              "justifyContent": "flex-start", "whiteSpace": "nowrap",
                              "overflow": "visible",
                              "background": "var(--color-brand-primary-subtle)",
                              "color": "var(--color-info-text)"}),
                width=56, height=48,
                style={"borderTop": "1px solid var(--color-border-subtle)"},
            )
        else:
            return Container(
                Button(c["text"], variant="ghost-gray", size="sm",
                       aria_label=c["label"], on_click=lambda: self.open_cell(c),
                       style={"width": "100%", "height": "100%", "borderRadius": "0",
                              "justifyContent": "flex-start", "whiteSpace": "nowrap",
                              "overflow": "visible",
                              "background": "var(--color-success-bg)",
                              "color": "var(--color-success-text)"}),
                width=56, height=48,
                style={"borderTop": "1px solid var(--color-success-border)"},
            )
