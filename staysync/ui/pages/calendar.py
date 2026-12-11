"""Calendar: rooms as rows, days as columns, stays as blocks.

A block covers the nights a room is occupied, from check-in up to (not
including) check-out, so a same-day turnover sits side by side. Clicking an
empty day starts a reservation for that room and date; clicking a stay shows
its details. No CSS grid widget exists, so the timeline is fixed-width
Containers coloured only with tokens, inside a horizontally scrolling card.
"""
from workpeg.ui import (
    App, State, Padding, Column, Row, Wrap, Spacer, Expanded, Container,
    Divider, Text, Button, Modal, Select, Switch, ToggleGroup, ToggleButton,
    Tag, dates, navigate, biz_url, on_table_change, set_title, store, toast,
    viewport, workpeg,
)

from components import (
    EmptyState, ErrorState, LoadingState, PageHeader, ReservationStatusTag,
    SourceTag,
)

PAGE = 200          # reservations read per window


class CalendarPage(App):
    rooms_table = State("")
    reservations_table = State("")
    room_rows = State([])
    reservation_rows = State([])
    limit = State(200)
    full = State(False)

    loading = State(True)
    fetching = State(False)
    error = State("")

    # View
    start = State("")
    span = State(14)
    span_value = State("14")
    show_cancelled = State(False)
    range_label = State("")
    days = State([])
    grid = State([])            # one entry per room, with its segments
    room_options = State([])
    selected_room = State("")
    agenda = State([])          # phone: the selected room's stays in range
    has_active_rooms = State(False)

    # Stay detail
    stay_open = State(False)
    stay = State({"id": None, "guest": "", "room_label": "", "stay_label": "",
                  "nights_label": "", "status": "", "source": "",
                  "phone_label": ""})

    async def on_mount(self):
        on_table_change(self.changed)
        store.page_title = "Calendar"
        set_title("Calendar")
        self.start = dates.add_days(dates.today(), -2)
        await self.load()

    # ---- Reading -----------------------------------------------------

    async def load(self):
        self.loading = True
        try:
            await self.find_tables()
            self.error = await self.fetch()
        except Exception as e:
            self.error = e.message
        self.loading = False

    async def find_tables(self):
        room_tables = await workpeg.get_tables("rooms")
        reservation_tables = await workpeg.get_tables("reservations")
        self.rooms_table = room_tables[0]["uuid"] if room_tables else ""
        self.reservations_table = (
            reservation_tables[0]["uuid"] if reservation_tables else ""
        )

    async def fetch(self):
        if self.fetching or not self.rooms_table or not self.reservations_table:
            return ""
        self.fetching = True
        message = ""
        try:
            self.room_rows = await workpeg.get_rows(self.rooms_table, limit=100)
            self.reservation_rows = await workpeg.get_rows(
                self.reservations_table, limit=self.limit)
            self.full = len(self.reservation_rows) >= self.limit
            self.derive()
        except Exception as e:
            message = e.message
        self.fetching = False
        return message

    async def changed(self, event):
        if self.loading or not self.reservations_table:
            return
        message = await self.fetch()
        if message != "":
            toast(message, kind="danger")

    async def retry(self):
        await self.load()

    async def refresh(self):
        message = await self.fetch()
        if message != "":
            toast(message, kind="danger")
        else:
            toast("Calendar refreshed", kind="success")

    async def load_more(self):
        self.limit = self.limit + PAGE
        message = await self.fetch()
        if message != "":
            toast(message, kind="danger")

    # ---- Building the timeline ---------------------------------------

    def derive(self):
        today = dates.today()
        span = self.span
        last = dates.add_days(self.start, span - 1)
        self.range_label = (dates.format(self.start, "medium") + " – "
                            + dates.format(last, "medium"))

        days = []
        for i in range(span):
            d = dates.add_days(self.start, i)
            days.append({
                "date": d,
                "weekday": dates.format(d, "weekday_short"),
                "day": dates.format(d, "day"),
                "today": d == today,
            })
        self.days = days

        # Rooms by id, active ones first.
        rooms = {}
        ordered = []
        inactive = []
        for row in self.room_rows:
            data = row.get("data", {})
            room = {
                "id": str(row.get("id")),
                "code": data.get("code", ""),
                "name": data.get("name", ""),
                "active": data.get("active", False),
            }
            rooms[room["id"]] = room
            if room["active"]:
                ordered.append(room)
            else:
                inactive.append(room)
        for room in inactive:
            ordered.append(room)
        self.has_active_rooms = len(ordered) > len(inactive)

        # Stays per room, as the detail panel will show them.
        stays = {}
        for row in self.reservation_rows:
            data = row.get("data", {})
            rid = str(data.get("room_id", ""))
            room = rooms.get(rid, None)
            status = data.get("status", "confirmed")
            check_in = data.get("check_in", "")
            check_out = data.get("check_out", "")
            phone = data.get("guest_phone", "")
            nights = dates.days_between(check_in, check_out)
            item = {
                "id": row.get("id"),
                "guest": data.get("guest_name", ""),
                "room_label": (room["code"] + " · " + room["name"]
                               if room is not None else "Room no longer listed"),
                "check_in": check_in,
                "check_out": check_out,
                "stay_label": (dates.format(check_in, "medium") + " – "
                               + dates.format(check_out, "medium")),
                "nights_label": ("1 night" if nights == 1
                                 else f"{nights} nights"),
                "status": status,
                "active": status != "cancelled",
                "source": data.get("source", ""),
                "phone_label": phone if phone else "Not given",
            }
            if rid not in stays:
                stays[rid] = []
            stays[rid].append(item)

        # One row per room: walk the days, merge consecutive nights of the
        # same stay into one block. An active stay wins over a cancelled one
        # on the same night, so cancelled stays never hide a real booking.
        grid = []
        for room in ordered:
            room_stays = stays.get(room["id"], [])
            segments = []
            for day in days:
                d = day["date"]
                stay = next((s for s in room_stays if s["active"]
                             and s["check_in"] <= d and d < s["check_out"]),
                            None)
                if stay is None and self.show_cancelled:
                    stay = next((s for s in room_stays if not s["active"]
                                 and s["check_in"] <= d and d < s["check_out"]),
                                None)
                prev = segments[len(segments) - 1] if segments else None
                if stay is not None:
                    # The first night shown carries the name; later nights
                    # of the same stay join on without a gap.
                    first = (prev is None or prev["kind"] != "stay"
                             or prev["item"]["id"] != stay["id"])
                    segments.append({
                        "kind": "stay", "status": stay["status"],
                        "first": first,
                        "text": stay["guest"] if first else "",
                        "item": stay, "date": d,
                        "label": stay["guest"] + ", " + stay["stay_label"],
                    })
                else:
                    segments.append({
                        "kind": "free", "status": "", "first": False,
                        "text": "", "item": None, "date": d,
                        "label": ("New reservation for room " + room["code"]
                                  + " from " + dates.format(d, "medium")),
                    })
            grid.append({"room": room, "segments": segments})
        self.grid = grid

        # Phone view: one room at a time, its stays in day order.
        options = [{"value": r["id"], "label": r["code"] + " · " + r["name"]}
                   for r in ordered]
        self.room_options = options
        if not any(o["value"] == self.selected_room for o in options):
            self.selected_room = options[0]["value"] if options else ""
        agenda = []
        seen = []
        for day in days:
            d = day["date"]
            for s in stays.get(self.selected_room, []):
                if (s["check_in"] <= d and d < s["check_out"]
                        and s["id"] not in seen
                        and (s["active"] or self.show_cancelled)):
                    seen.append(s["id"])
                    agenda.append(s)
        self.agenda = agenda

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

    def set_show_cancelled(self, value):
        self.show_cancelled = value
        self.derive()

    def set_selected_room(self, value):
        self.selected_room = value
        self.derive()

    def start_booking(self, room, seg):
        # The Reservations page owns the form; hand it the room and day.
        store.prefill_room = room["id"]
        store.prefill_check_in = seg["date"]
        navigate(biz_url("/reservations?new=1"))

    def new_reservation(self):
        navigate(biz_url("/reservations?new=1"))

    def open_stay(self, item):
        self.stay = item
        self.stay_open = True

    def close_stay(self):
        self.stay_open = False

    def manage_stay(self):
        store.open_reservation = str(self.stay["id"])
        navigate(biz_url("/reservations"))

    def go_rooms(self):
        navigate(biz_url("/rooms"))

    # ---- Pieces ------------------------------------------------------

    def toolbar(self):
        return Container(
            Wrap(
                Row(
                    Button("Today", variant="outline-gray", size="sm",
                           on_click=self.go_today),
                    Button("", icon="arrow-left", variant="outline-gray",
                           size="sm", aria_label="Previous period",
                           on_click=self.go_prev),
                    Button("", icon="arrow-right", variant="outline-gray",
                           size="sm", aria_label="Next period",
                           on_click=self.go_next),
                    Text(self.range_label, weight="semibold"),
                    gap=8, align="center",
                ),
                Row(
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
                ),
                spacing=16, run_spacing=16, cross_alignment="center",
            ),
            variant="card", padding=16,
        )

    # Sizes must be literal numbers for the compiler, so each size-dependent
    # piece branches on the span: 7 days are 120 px wide, 14 are 64, 30 are 44.
    # The room column is 200 px.

    def header_cell(self, day):
        if self.span == 7:
            return Container(self.header_body(day), width=120)
        elif self.span == 30:
            return Container(self.header_body(day), width=44)
        else:
            return Container(self.header_body(day), width=64)

    def header_body(self, day):
        if day["today"]:
            return Container(
                Column(Text(day["weekday"], variant="caption"),
                       Text(day["day"], weight="semibold"),
                       gap=0, align="center"),
                padding=8,
                style={"background": "var(--color-brand-primary-subtle)",
                       "borderBottom": "2px solid var(--color-brand-primary)",
                       "borderLeft": "1px solid var(--color-border-subtle)"},
            )
        else:
            return Container(
                Column(Text(day["weekday"], variant="caption"),
                       Text(day["day"], weight="medium"),
                       gap=0, align="center"),
                padding=8,
                style={"borderLeft": "1px solid var(--color-border-subtle)"},
            )

    def room_cell(self, room):
        if room["active"]:
            return Container(
                Column(Text(room["code"], weight="semibold"),
                       Text(room["name"], variant="caption"), gap=0),
                width=200, padding=12,
                style={"position": "sticky", "left": "0", "zIndex": "3",
                       "background": "var(--color-surface-default)",
                       "borderRight": "1px solid var(--color-border-subtle)"},
            )
        else:
            return Container(
                Row(Expanded(Column(Text(room["code"], variant="muted"),
                                    Text(room["name"], variant="caption"),
                                    gap=0)),
                    Tag("Inactive", tone="neutral", size="sm"),
                    gap=8, align="center"),
                width=200, padding=12,
                style={"position": "sticky", "left": "0", "zIndex": "3",
                       "background": "var(--color-surface-sunken)",
                       "borderRight": "1px solid var(--color-border-subtle)"},
            )

    def cell(self, seg, room):
        if self.span == 7:
            return Container(self.cell_frame(seg, room), width=120, height=52)
        elif self.span == 30:
            return Container(self.cell_frame(seg, room), width=44, height=52)
        else:
            return Container(self.cell_frame(seg, room), width=64, height=52)

    def cell_frame(self, seg, room):
        # The first night of a stay starts after a small gap and sits above
        # the nights that follow, so its name can run across them. Later
        # nights touch their neighbour, so a stay reads as one block.
        if seg["kind"] == "stay" and seg["first"]:
            return Container(
                Padding(self.cell_body(seg, room), top=6, bottom=6, left=3),
                style={"position": "relative", "zIndex": "2",
                       "height": "100%"},
            )
        elif seg["kind"] == "stay":
            return Padding(self.cell_body(seg, room), top=6, bottom=6)
        else:
            return Container(
                self.cell_body(seg, room),
                style={"height": "100%",
                       "borderLeft": "1px solid var(--color-border-subtle)"},
            )

    def cell_body(self, seg, room):
        # Colours are literal tokens per status: data never reaches a style.
        if seg["kind"] == "free" and room["active"]:
            return Padding(
                Button("", icon="plus", variant="ghost-gray", size="sm",
                       aria_label=seg["label"],
                       on_click=lambda: self.start_booking(room, seg),
                       style={"width": "100%", "height": "100%",
                              ":rest": {"opacity": "0"},
                              ":hover": {"opacity": "1"},
                              ":focus-visible": {"opacity": "1"}}),
                all=4,
            )
        elif seg["kind"] == "free":
            return Container(
                style={"height": "100%",
                       "background": "var(--color-surface-sunken)"},
            )
        elif seg["status"] == "pending":
            return Button(seg["text"], variant="ghost-gray", size="sm",
                          aria_label=seg["label"],
                          on_click=lambda: self.open_stay(seg["item"]),
                          style={"width": "100%", "height": "100%",
                                 "justifyContent": "flex-start",
                                 "overflow": "visible", "whiteSpace": "nowrap",
                                 "borderRadius": "0",
                                 "background": "var(--color-warning-bg)",
                                 "color": "var(--color-warning-text)"})
        elif seg["status"] == "checked_in":
            return Button(seg["text"], variant="ghost-gray", size="sm",
                          aria_label=seg["label"],
                          on_click=lambda: self.open_stay(seg["item"]),
                          style={"width": "100%", "height": "100%",
                                 "justifyContent": "flex-start",
                                 "overflow": "visible", "whiteSpace": "nowrap",
                                 "borderRadius": "0",
                                 "background": "var(--color-surface-raised)",
                                 "boxShadow": "inset 0 0 0 1px var(--color-info-text)",
                                 "color": "var(--color-info-text)"})
        elif seg["status"] == "cancelled":
            return Button(seg["text"], variant="ghost-gray", size="sm",
                          aria_label=seg["label"] + " (cancelled)",
                          on_click=lambda: self.open_stay(seg["item"]),
                          style={"width": "100%", "height": "100%",
                                 "justifyContent": "flex-start",
                                 "overflow": "visible", "whiteSpace": "nowrap",
                                 "borderRadius": "0",
                                 "textDecoration": "line-through",
                                 "background": "var(--color-surface-sunken)",
                                 "color": "var(--color-text-tertiary)"})
        else:
            # Confirmed, and any status a future connector sends.
            return Button(seg["text"], variant="ghost-gray", size="sm",
                          aria_label=seg["label"],
                          on_click=lambda: self.open_stay(seg["item"]),
                          style={"width": "100%", "height": "100%",
                                 "justifyContent": "flex-start",
                                 "overflow": "visible", "whiteSpace": "nowrap",
                                 "borderRadius": "0",
                                 "background": "var(--color-brand-primary-subtle)",
                                 "color": "var(--color-text-primary)"})

    def timeline_rows(self):
        return Column(
            Container(
                Row(
                    Container(Text("Room", variant="label"),
                              width=200, padding=12,
                              style={"position": "sticky", "left": "0",
                                     "zIndex": "3",
                                     "background": "var(--color-surface-sunken)",
                                     "borderRight": "1px solid var(--color-border-subtle)"}),
                    *[self.header_cell(day) for day in self.days],
                    gap=0, align="center",
                ),
                style={"background": "var(--color-surface-sunken)"},
            ),
            *[Container(
                Row(
                    self.room_cell(row["room"]),
                    *[self.cell(seg, row["room"]) for seg in row["segments"]],
                    gap=0, align="center",
                ),
                style={"borderTop": "1px solid var(--color-border-subtle)"},
            ) for row in self.grid],
            gap=0,
        )

    def timeline(self):
        # The inner width is the room column plus every day, so the card
        # scrolls sideways instead of squeezing the days.
        if self.span == 7:
            return Container(
                Container(self.timeline_rows(), width=1040),
                variant="card", padding=0, role="region",
                aria_label="Room availability timeline",
                style={"overflowX": "auto"},
            )
        elif self.span == 30:
            return Container(
                Container(self.timeline_rows(), width=1520),
                variant="card", padding=0, role="region",
                aria_label="Room availability timeline",
                style={"overflowX": "auto"},
            )
        else:
            return Container(
                Container(self.timeline_rows(), width=1096),
                variant="card", padding=0, role="region",
                aria_label="Room availability timeline",
                style={"overflowX": "auto"},
            )

    def legend(self):
        return Wrap(
            Row(Container(width=12, height=12,
                          style={"background": "var(--color-warning-bg)",
                                 "border": "1px solid var(--color-warning-border)",
                                 "borderRadius": "var(--radius-sm)"}),
                Text("Pending", variant="caption"), gap=8, align="center"),
            Row(Container(width=12, height=12,
                          style={"background": "var(--color-brand-primary-subtle)",
                                 "border": "1px solid var(--color-brand-primary)",
                                 "borderRadius": "var(--radius-sm)"}),
                Text("Confirmed", variant="caption"), gap=8, align="center"),
            Row(Container(width=12, height=12,
                          style={"background": "var(--color-surface-raised)",
                                 "border": "1px solid var(--color-info-text)",
                                 "borderRadius": "var(--radius-sm)"}),
                Text("Checked in", variant="caption"), gap=8, align="center"),
            Row(Container(width=12, height=12,
                          style={"background": "var(--color-surface-sunken)",
                                 "border": "1px dashed var(--color-border-default)",
                                 "borderRadius": "var(--radius-sm)"}),
                Text("Cancelled", variant="caption"), gap=8, align="center"),
            Text("Blocks cover the nights a room is occupied. Hover an empty "
                 "day and press + to book it.", variant="caption"),
            spacing=24, run_spacing=8, cross_alignment="center",
        )

    def phone_view(self):
        return Column(
            Select(options=self.room_options, value=self.selected_room,
                   on_change=self.set_selected_room, label="Room", search=True),
            EmptyState("calendar", "No stays in these dates",
                       "This room is free for the whole period shown.",
                       Button("New reservation", icon="plus",
                              on_click=self.new_reservation))
            if len(self.agenda) == 0 else Column(
                *[Container(
                    Column(
                        Row(Expanded(Text(s["guest"], weight="semibold")),
                            ReservationStatusTag(s["status"]),
                            gap=8, align="center"),
                        Text(s["stay_label"] + " · " + s["nights_label"],
                             variant="muted"),
                        Row(SourceTag(s["source"]), Spacer(),
                            Button("View", variant="outline-gray", size="sm",
                                   on_click=lambda: self.open_stay(s)),
                            gap=8, align="center"),
                        gap=8,
                    ),
                    variant="card", padding=16,
                ) for s in self.agenda],
                gap=8,
            ),
            gap=16,
        )

    def footer(self):
        return Column(
            Text("The calendar shows stays from the most recent reservations "
                 "loaded.", variant="caption"),
            Button("Load more reservations", variant="outline-gray",
                   icon="chevron-down", on_click=self.load_more),
            gap=8, align="center", visible=self.full,
        )

    def stay_view(self):
        return Column(
            Row(Expanded(Text(self.stay["guest"], variant="heading")),
                ReservationStatusTag(self.stay["status"]),
                SourceTag(self.stay["source"]),
                gap=8, align="center"),
            Row(Container(Text("Room", variant="muted"), width=120),
                Expanded(Text(self.stay["room_label"])), gap=16),
            Row(Container(Text("Stay", variant="muted"), width=120),
                Expanded(Text(self.stay["stay_label"])), gap=16),
            Row(Container(Text("Nights", variant="muted"), width=120),
                Expanded(Text(self.stay["nights_label"])), gap=16),
            Row(Container(Text("Phone", variant="muted"), width=120),
                Expanded(Text(self.stay["phone_label"])), gap=16),
            Divider(),
            Row(Spacer(),
                Button("Close", variant="outline-gray", on_click=self.close_stay),
                Button("Manage in Reservations", icon="arrow-right",
                       on_click=self.manage_stay),
                gap=8),
            gap=16,
        )

    def body(self):
        if len(self.grid) == 0:
            return EmptyState("door", "No rooms yet",
                              "Add rooms to see them on the calendar.",
                              Button("Go to Rooms", icon="arrow-right",
                                     on_click=self.go_rooms))
        elif viewport.compact:
            return Column(self.toolbar(), self.phone_view(), self.footer(),
                          gap=16)
        else:
            return Column(self.toolbar(), self.timeline(), self.legend(),
                          self.footer(), gap=16)

    # ---- Page --------------------------------------------------------

    def build(self):
        if self.loading:
            return LoadingState("Loading calendar...")
        elif self.error != "":
            return Padding(ErrorState(
                self.error,
                Button("Try again", variant="outline-gray", icon="refresh",
                       on_click=self.retry)), all=24)
        elif not self.rooms_table or not self.reservations_table:
            return Padding(EmptyState(
                "calendar", "The calendar isn't set up here yet",
                "Set up StaySync under Rooms, or ask an owner for access.",
                Button("Go to Rooms", icon="arrow-right",
                       on_click=self.go_rooms)), all=24)
        else:
            return Padding(Column(
                PageHeader(
                    "Calendar",
                    "Which rooms are free, and who is staying when.",
                    Row(
                        Button("Refresh", variant="outline-gray", icon="refresh",
                               on_click=self.refresh),
                        Button("New reservation", icon="plus",
                               on_click=self.new_reservation,
                               visible=self.has_active_rooms),
                        gap=8,
                    ),
                ),
                self.body(),
                Modal(Container(self.stay_view(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, black)"}), open=self.stay_open,
                      on_close=self.close_stay, title="Reservation", width=520),
                gap=24,
            ), all=24)
