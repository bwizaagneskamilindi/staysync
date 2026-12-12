"""Reservations: every booking from every site and from the front desk, in
one list, and the form for a booking taken by phone, walk-in or message.

Before it saves, the page reads the latest bookings and checks the room is
free; when it is not, it says which booking holds it and keeps everything
typed. Two saves in the same moment can still cross; the post-save hook
then marks the later one "Double booked" and the dashboard flags it."""
from workpeg.ui import (
    App, State, Padding, Column, Row, Wrap, Spacer, Container, Text, Button,
    Table, TableHeader, TableRow, TableCell, Modal, Input, TextInput,
    TextArea, DateInput, Select, ToggleGroup, ToggleButton, biz_url, dates,
    navigate, on_table_change, set_title, store, toast, workpeg,
)

from components import (
    EmptyState, ErrorState, LoadingState, Notice, PageHeader, SourceTag,
    StatusTag,
)

PAGE = 200
CHECK_LIMIT = 500           # bookings read to check a room is free


class ReservationsPage(App):
    table = State("")
    rooms_t = State("")
    rows = State([])
    room_rows = State([])
    room_options = State([])
    shown = State([])
    limit = State(200)
    more = State(False)
    loading = State(True)
    error = State("")
    needs_setup = State(False)
    view = State("upcoming")
    source_filter = State("all")
    adding = State(False)
    saving = State(False)
    guest_name = State("")
    guest_phone = State("")
    guest_email = State("")
    room_key = State("")
    check_in = State("")
    check_out = State("")
    source = State("phone")
    notes = State("")
    form_error = State("")
    name_error = State("")
    room_error = State("")
    dates_error = State("")

    async def on_mount(self):
        store.page_title = "Reservations"
        set_title("Reservations")
        on_table_change(self.changed)
        await self.load()
        if store.prefill_room != "" and not self.needs_setup:
            self.open_add()
            self.room_key = store.prefill_room
            self.check_in = store.prefill_check_in
            self.check_out = dates.add_days(store.prefill_check_in, 1)
            store.prefill_room = ""
            store.prefill_check_in = ""

    async def changed(self, event):
        await self.load()

    async def load(self):
        try:
            if self.table == "" or self.rooms_t == "":
                res = await workpeg.get_tables("staysync_reservations")
                rooms = await workpeg.get_tables("staysync_rooms")
                self.table = res[0]["uuid"] if len(res) > 0 else ""
                self.rooms_t = rooms[0]["uuid"] if len(rooms) > 0 else ""
            self.needs_setup = self.table == "" or self.rooms_t == ""
            if not self.needs_setup:
                rows = await workpeg.get_rows(self.table, limit=self.limit)
                self.rows = rows
                self.more = len(rows) == self.limit
                self.room_rows = await workpeg.get_rows(self.rooms_t, limit=300)
                self.room_options = [
                    {"value": f"{r['id']}",
                     "label": r["data"]["code"] + " · " + r["data"]["name"]}
                    for r in self.room_rows if r["data"].get("active", True)]
                self.filter()
            self.error = ""
        except Exception as e:
            self.error = e.message
        self.loading = False

    def filter(self):
        today = dates.today()
        shown = []
        for r in self.rows:
            d = r["data"]
            status = d.get("status", "confirmed")
            live = status in ["confirmed", "checked_in", "conflict"]
            keep = False
            if self.view == "upcoming":
                keep = live and d.get("check_out", "") >= today
            elif self.view == "in_house":
                keep = status == "checked_in"
            elif self.view == "past":
                keep = status == "checked_out" or (live and d.get("check_out", "") < today)
            elif self.view == "cancelled":
                keep = status == "cancelled"
            else:
                keep = True
            if keep and (self.source_filter == "all"
                         or d.get("source", "") == self.source_filter):
                nights = dates.days_between(d.get("check_in", ""), d.get("check_out", ""))
                shown.append({
                    "id": r["id"],
                    "guest": d.get("guest_name", ""),
                    "phone": d.get("guest_phone", ""),
                    "room": d.get("room_code", ""),
                    "check_in": d.get("check_in", ""),
                    "arrive": dates.format(d.get("check_in", ""), "medium"),
                    "leave": dates.format(d.get("check_out", ""), "medium"),
                    "nights": "1 night" if nights == 1 else f"{nights} nights",
                    "source": d.get("source", ""),
                    "status": status,
                })
        self.shown = shown

    def set_view(self, value):
        self.view = value
        self.filter()

    def set_source_filter(self, value):
        self.source_filter = value
        self.filter()

    async def retry(self):
        self.loading = True
        await self.load()

    async def show_more(self):
        self.limit += PAGE
        await self.load()

    def go(self, path):
        navigate(biz_url(path))

    def open_reservation(self, row_id):
        navigate(biz_url(f"/reservations/{row_id}"))

    # ---- New booking ---------------------------------------------------

    def open_add(self):
        self.guest_name = ""
        self.guest_phone = ""
        self.guest_email = ""
        self.room_key = ""
        self.check_in = dates.today()
        self.check_out = dates.add_days(dates.today(), 1)
        self.source = "phone"
        self.notes = ""
        self.form_error = ""
        self.name_error = ""
        self.room_error = ""
        self.dates_error = ""
        self.adding = True

    def close(self):
        self.adding = False

    def set_guest_name(self, value):
        self.guest_name = value

    def set_guest_phone(self, value):
        self.guest_phone = value

    def set_guest_email(self, value):
        self.guest_email = value

    def set_room_key(self, value):
        self.room_key = value

    def set_check_in(self, value):
        self.check_in = value
        if self.check_out == "" or (value != "" and self.check_out <= value):
            self.check_out = dates.add_days(value, 1)

    def set_check_out(self, value):
        self.check_out = value

    def set_source(self, value):
        self.source = value

    def set_notes(self, value):
        self.notes = value

    async def save(self):
        if self.saving or self.needs_setup:
            return
        self.name_error = "Enter the guest's name." if self.guest_name.strip() == "" else ""
        self.room_error = "Choose a room." if self.room_key == "" else ""
        if self.check_in == "" or self.check_out == "":
            self.dates_error = "Choose both dates."
        elif self.check_out <= self.check_in:
            self.dates_error = "Check-out must be after check-in."
        else:
            self.dates_error = ""
        if self.name_error != "" or self.room_error != "" or self.dates_error != "":
            return
        room = next((r for r in self.room_rows
                     if f"{r['id']}" == self.room_key), None)
        self.saving = True
        self.form_error = ""
        try:
            # The room must be free: read the latest bookings now, not the
            # list loaded earlier, so a booking made meanwhile is seen.
            fresh = await workpeg.get_rows(self.table, limit=CHECK_LIMIT)
            clash = next((r for r in fresh if f"{r['id']}" != ""
                          and r["data"].get("room_key", "") == self.room_key
                          and r["data"].get("status", "confirmed")
                          in ["confirmed", "checked_in", "conflict"]
                          and r["data"].get("check_in", "") < self.check_out
                          and self.check_in < r["data"].get("check_out", "")),
                         None)
            if clash is not None:
                self.form_error = (
                    "That room is already booked from "
                    + dates.format(clash["data"].get("check_in", ""), "medium")
                    + " to " + dates.format(clash["data"].get("check_out", ""), "medium")
                    + " (" + clash["data"].get("guest_name", "")
                    + "). Choose another room or other dates. Everything you typed is kept.")
                self.saving = False
                return
            top = self.rows[0]["position"] if len(self.rows) > 0 else 0
            await workpeg.add_row(self.table, {
                "data": {
                    "guest_name": self.guest_name.strip(),
                    "guest_phone": self.guest_phone.strip(),
                    "guest_email": self.guest_email.strip(),
                    "room_key": self.room_key,
                    "room_code": room["data"]["code"] if room is not None else "",
                    "room_name": room["data"]["name"] if room is not None else "",
                    "check_in": self.check_in,
                    "check_out": self.check_out,
                    "source": self.source,
                    "status": "confirmed",
                    "notes": self.notes.strip(),
                },
                "position": top + 1000,
            })
            self.adding = False
            toast("Booked. Connected booking sites will block these nights.",
                  kind="success")
            await self.load()
        except Exception as e:
            # Keep everything typed: change the room or dates and save again.
            self.form_error = e.message
        self.saving = False

    # ---- Pieces ------------------------------------------------------

    def build(self):
        return Padding(
            Column(
                PageHeader("Reservations",
                           "Every booking from every site and the front desk.",
                           Button("New booking", icon="plus", on_click=self.open_add,
                                  visible=not self.needs_setup and len(self.rows) > 0
                                  and len(self.room_options) > 0)),
                self.body(),
                Modal(self.form(), open=self.adding, on_close=self.close,
                      title="New booking"),
                gap=24,
            ),
            all=24,
        )

    def body(self):
        if self.loading:
            return LoadingState("Loading reservations...")
        elif self.error != "":
            return ErrorState(self.error,
                              Button("Try again", variant="outline-gray",
                                     icon="refresh", on_click=self.retry))
        elif self.needs_setup:
            return EmptyState("clipboard-list", "StaySync is not set up here yet",
                              "Set it up from the Dashboard, or ask an owner.",
                              Button("Go to the Dashboard", variant="outline-gray",
                                     on_click=lambda: self.go("/")))
        elif len(self.room_options) == 0 and len(self.rows) == 0:
            return EmptyState("door", "Add your rooms first",
                              "A booking always belongs to a room.",
                              Button("Add rooms", variant="outline-gray",
                                     on_click=lambda: self.go("/rooms")))
        elif len(self.rows) == 0:
            return EmptyState("clipboard-list", "No reservations yet",
                              "Bookings from connected sites appear here by "
                              "themselves. Add one taken by phone or at the desk.",
                              Button("New booking", icon="plus", on_click=self.open_add))
        else:
            return Column(self.filters(), self.results(), gap=16)

    def filters(self):
        return Wrap(
            ToggleGroup(
                ToggleButton(Text("Upcoming"), value="upcoming"),
                ToggleButton(Text("In house"), value="in_house"),
                ToggleButton(Text("Past"), value="past"),
                ToggleButton(Text("Cancelled"), value="cancelled"),
                ToggleButton(Text("All"), value="all"),
                value=self.view, on_change=self.set_view, label="Show",
                size="sm",
            ),
            Container(
                Select(options=[
                    {"value": "all", "label": "Every source"},
                    {"value": "airbnb", "label": "Airbnb"},
                    {"value": "booking_com", "label": "Booking.com"},
                    {"value": "expedia", "label": "Expedia"},
                    {"value": "hotels_com", "label": "Hotels.com"},
                    {"value": "vrbo", "label": "Vrbo"},
                    {"value": "tripadvisor", "label": "Tripadvisor"},
                    {"value": "google", "label": "Google"},
                    {"value": "other", "label": "Other site"},
                    {"value": "phone", "label": "Phone"},
                    {"value": "walk_in", "label": "Walk-in"},
                    {"value": "whatsapp", "label": "WhatsApp"},
                    {"value": "email", "label": "Email"},
                    {"value": "website", "label": "Own website"},
                ], value=self.source_filter, on_change=self.set_source_filter),
                width=200,
            ),
            spacing=16, run_spacing=16, cross_alignment="center",
        )

    def results(self):
        if len(self.shown) == 0:
            return EmptyState("filter-off", "Nothing matches",
                              "Try another view or source.",
                              Button("Show all", variant="outline-gray",
                                     on_click=lambda: self.set_view("all")))
        else:
            return Table(
                TableHeader(
                    TableCell(title="Guest"),
                    TableCell(title="Room"),
                    TableCell(title="Arrives"),
                    TableCell(title="Leaves"),
                    TableCell(title="Source"),
                    TableCell(title="Status"),
                    TableCell(title=""),
                ),
                *[TableRow(
                    TableCell(Text(s["guest"], weight="medium"), subtext=s["phone"]),
                    TableCell(Text(s["room"])),
                    TableCell(Text(s["arrive"]), subtext=s["nights"]),
                    TableCell(Text(s["leave"])),
                    TableCell(SourceTag(s["source"])),
                    TableCell(StatusTag(s["status"])),
                    TableCell(
                        Button("", icon="chevron-right", variant="ghost-gray",
                               aria_label="Open reservation",
                               on_click=lambda: self.open_reservation(s["id"])),
                        align="end",
                    ),
                ) for s in self.shown],
                search="Search guests, rooms or phone numbers",
                sortable=True,
                page_size=50,
                footer=self.footer(),
            )

    def footer(self):
        if self.more:
            return Row(
                Text(f"Search covers the {len(self.rows)} most recent "
                     "reservations loaded.", variant="caption"),
                Spacer(),
                Button("Load more", variant="outline-gray", size="sm",
                       on_click=self.show_more),
                align="center",
            )
        else:
            return Text(f"{len(self.shown)} of {len(self.rows)} reservations",
                        variant="caption")

    def form(self):
        return Column(
            Container(Notice("critical", "alert-circle", self.form_error),
                      visible=self.form_error != ""),
            self.name_field(),
            Wrap(
                Container(Input(TextInput(value=self.guest_phone, type="tel",
                                          on_change=self.set_guest_phone,
                                          autocomplete="tel"),
                                label="Phone", hint="Optional"),
                          width=220, style={"@compact": {"width": "100%"}}),
                Container(Input(TextInput(value=self.guest_email, type="email",
                                          on_change=self.set_guest_email,
                                          autocomplete="email"),
                                label="Email", hint="Optional"),
                          width=220, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            ),
            self.room_field(),
            self.date_fields(),
            Select(options=[
                {"value": "phone", "label": "Phone call"},
                {"value": "walk_in", "label": "Walk-in"},
                {"value": "whatsapp", "label": "WhatsApp"},
                {"value": "email", "label": "Email"},
                {"value": "website", "label": "Own website"},
            ], value=self.source, on_change=self.set_source,
                label="How the guest booked"),
            TextArea(value=self.notes, on_change=self.set_notes, rows=3,
                     label="Notes", placeholder="Optional"),
            Row(
                Spacer(),
                Button("Cancel", variant="outline-gray", on_click=self.close),
                self.save_button(),
                gap=8,
            ),
            gap=16,
        )

    def name_field(self):
        if self.name_error != "":
            return Input(TextInput(value=self.guest_name, autofocus=True,
                                   on_change=self.set_guest_name,
                                   autocomplete="name"),
                         label="Guest name", message=self.name_error,
                         status="error")
        else:
            return Input(TextInput(value=self.guest_name, autofocus=True,
                                   on_change=self.set_guest_name,
                                   autocomplete="name"),
                         label="Guest name")

    def room_field(self):
        if self.room_error != "":
            return Select(options=self.room_options, value=self.room_key,
                          on_change=self.set_room_key, label="Room", search=True,
                          placeholder="Choose a room", message=self.room_error,
                          status="error")
        else:
            return Select(options=self.room_options, value=self.room_key,
                          on_change=self.set_room_key, label="Room", search=True,
                          placeholder="Choose a room",
                          hint="Rooms open for bookings.")

    def date_fields(self):
        if self.dates_error != "":
            return Wrap(
                Container(DateInput(value=self.check_in, on_change=self.set_check_in,
                                    label="Check-in", status="error"),
                          width=220, style={"@compact": {"width": "100%"}}),
                Container(DateInput(value=self.check_out, on_change=self.set_check_out,
                                    label="Check-out", status="error",
                                    message=self.dates_error),
                          width=220, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            )
        else:
            return Wrap(
                Container(DateInput(value=self.check_in, on_change=self.set_check_in,
                                    label="Check-in"),
                          width=220, style={"@compact": {"width": "100%"}}),
                Container(DateInput(value=self.check_out, on_change=self.set_check_out,
                                    label="Check-out",
                                    hint="The guest leaves that morning."),
                          width=220, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            )

    def save_button(self):
        if self.saving:
            return Button("Checking the room...", disabled=True)
        else:
            return Button("Book", icon="check", on_click=self.save)
