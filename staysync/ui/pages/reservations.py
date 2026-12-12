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
    chans_t = State("")
    channel_rows = State([])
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
    phone_error = State("")
    email_error = State("")
    notes_error = State("")
    source_error = State("")
    today = State("")

    async def on_mount(self):
        store.page_title = "Reservations"
        set_title("Reservations")
        on_table_change(self.changed)
        await self.load()
        if (store.prefill_open or store.prefill_room != "") and not self.needs_setup:
            self.open_add()
            if store.prefill_room != "":
                self.room_key = store.prefill_room
                self.check_in = store.prefill_check_in
                self.check_out = (store.prefill_check_out
                                  if store.prefill_check_out != ""
                                  else dates.add_days(store.prefill_check_in, 1))
        store.prefill_open = False
        store.prefill_room = ""
        store.prefill_check_in = ""
        store.prefill_check_out = ""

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
                # Connected site calendars: a booking from one of them comes
                # in by itself, so the form must not add it a second time.
                if self.chans_t == "":
                    chans = await workpeg.get_tables("staysync_channels")
                    self.chans_t = chans[0]["uuid"] if len(chans) > 0 else ""
                if self.chans_t != "":
                    self.channel_rows = await workpeg.get_rows(self.chans_t,
                                                               limit=300)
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
        self.phone_error = ""
        self.email_error = ""
        self.notes_error = ""
        self.source_error = ""
        self.today = dates.today()
        self.adding = True

    def close(self):
        self.adding = False

    # Typing in a field clears its message; Save checks everything again.
    def set_guest_name(self, value):
        self.guest_name = value
        self.name_error = ""

    def set_guest_phone(self, value):
        self.guest_phone = value
        self.phone_error = ""

    def set_guest_email(self, value):
        self.guest_email = value
        self.email_error = ""

    def set_room_key(self, value):
        self.room_key = value
        self.room_error = ""
        self.source_error = ""

    def set_check_in(self, value):
        self.check_in = value
        self.dates_error = ""
        if self.check_out == "" or (value != "" and self.check_out <= value):
            self.check_out = dates.add_days(value, 1)

    def set_check_out(self, value):
        self.check_out = value
        self.dates_error = ""

    def set_source(self, value):
        self.source = value
        self.source_error = ""

    def set_notes(self, value):
        self.notes = value
        self.notes_error = ""

    # ---- Checks: each returns "" or what to fix ------------------------
    # The same checks are on the Reservation page; keep the two in step.

    def guest_name_problem(self, name):
        if name == "":
            return "Enter the guest's name."
        if len(name) < 2:
            return "The name needs at least 2 characters."
        if len(name) > 80:
            return "Keep the name to 80 characters or fewer."
        # Any script counts as letters: reject only digits and symbols.
        not_letters = "0123456789 .,'-_()+/@#!?&*%$:;"
        found = False
        for i in range(len(name)):
            if name[i:i + 1] not in not_letters:
                found = True
        if not found:
            return "A name needs letters, not only numbers or symbols."
        return ""

    def phone_problem(self, phone):
        # Optional. Digits, spaces and + ( ) - only; + only at the start;
        # 7 to 15 digits, as international numbers have.
        if phone == "":
            return ""
        digits = 0
        for i in range(len(phone)):
            ch = phone[i:i + 1]
            if ch in "0123456789":
                digits += 1
            elif ch == "+":
                if i != 0:
                    return "Put + only at the start, e.g. +250 788 123 456."
            elif ch not in " ()-":
                return "Use only numbers, spaces and + ( ) -."
        if digits < 7:
            return "The number looks too short."
        if digits > 15:
            return "The number looks too long."
        return ""

    def email_problem(self, email):
        # Optional. One @, something before it, and a domain with a dot.
        if email == "":
            return ""
        if len(email) > 254:
            return "The email address is too long."
        if " " in email:
            return "An email address has no spaces."
        at = -1
        for i in range(len(email)):
            if email[i:i + 1] == "@":
                if at != -1:
                    return "An email address has only one @."
                at = i
        if at < 1:
            return "Enter an address like name@example.com."
        domain = email[at + 1:]
        if "." not in domain or domain[0:1] == "." or domain[len(domain) - 1:] == ".":
            return "Enter an address like name@example.com."
        return ""

    def source_problem(self):
        # A booking from a site whose calendar is connected for this room
        # arrives by itself; adding it here too would hold the room twice.
        sites = {"airbnb": "Airbnb", "booking_com": "Booking.com",
                 "expedia": "Expedia", "hotels_com": "Hotels.com",
                 "vrbo": "Vrbo", "tripadvisor": "Tripadvisor",
                 "google": "Google"}
        if self.source not in sites or self.room_key == "":
            return ""
        linked = next((c for c in self.channel_rows
                       if c["data"].get("room_key", "") == self.room_key
                       and c["data"].get("source", "") == self.source
                       and c["data"].get("active", True)), None)
        if linked is None:
            return ""
        return ("This room's " + sites[self.source] + " calendar is connected, "
                "so this booking will arrive by itself at the next sync. "
                "Adding it here too would book the room twice.")

    def notes_problem(self, notes):
        if len(notes) > 1000:
            return "Keep notes to 1,000 characters or fewer."
        return ""

    def dates_problem(self, check_in, check_out):
        if check_in == "" or check_out == "":
            return "Choose both dates."
        if check_out <= check_in:
            return "Check-out must be after check-in."
        if dates.days_between(check_in, check_out) > 365:
            return "A stay can be at most 365 nights."
        return ""


    async def save(self):
        if self.saving or self.needs_setup:
            return
        self.name_error = self.guest_name_problem(self.guest_name.strip())
        self.phone_error = self.phone_problem(self.guest_phone.strip())
        self.email_error = self.email_problem(self.guest_email.strip())
        self.notes_error = self.notes_problem(self.notes.strip())
        self.source_error = self.source_problem()
        if self.room_key == "":
            self.room_error = "Choose a room."
        elif not any(o["value"] == self.room_key for o in self.room_options):
            self.room_error = "That room is closed. Choose an open room."
        else:
            self.room_error = ""
        self.dates_error = self.dates_problem(self.check_in, self.check_out)
        if self.dates_error == "" and self.check_in < dates.today():
            self.dates_error = "Check-in can't be in the past."
        if (self.name_error != "" or self.phone_error != ""
                or self.email_error != "" or self.room_error != ""
                or self.dates_error != "" or self.notes_error != ""
                or self.source_error != ""):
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
                Modal(Container(self.form(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, var(--color-neutral-900))"}), open=self.adding, on_close=self.close,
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
                Container(self.phone_field(),
                          width=220, style={"@compact": {"width": "100%"}}),
                Container(self.email_field(),
                          width=220, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            ),
            self.room_field(),
            self.date_fields(),
            self.source_field(),
            self.notes_field(),
            Row(
                Spacer(),
                Button("Cancel", variant="outline-gray", on_click=self.close),
                self.save_button(),
                gap=8,
            ),
            gap=16,
        )

    def source_field(self):
        if self.source_error != "":
            return Select(options=self.source_options(), value=self.source,
                          on_change=self.set_source, search=True,
                          label="How the guest booked",
                          message=self.source_error, status="error")
        else:
            return Select(options=self.source_options(), value=self.source,
                          on_change=self.set_source, search=True,
                          label="How the guest booked",
                          hint="Direct, or one of the booking sites.")

    def source_options(self):
        return [
            {"value": "phone", "label": "Phone call"},
            {"value": "walk_in", "label": "Walk-in"},
            {"value": "whatsapp", "label": "WhatsApp"},
            {"value": "email", "label": "Email"},
            {"value": "website", "label": "Own website"},
            {"value": "airbnb", "label": "Airbnb"},
            {"value": "booking_com", "label": "Booking.com"},
            {"value": "expedia", "label": "Expedia"},
            {"value": "hotels_com", "label": "Hotels.com"},
            {"value": "vrbo", "label": "Vrbo"},
            {"value": "tripadvisor", "label": "Tripadvisor"},
            {"value": "google", "label": "Google"},
            {"value": "other", "label": "Other booking site"},
        ]

    def phone_field(self):
        if self.phone_error != "":
            return Input(TextInput(value=self.guest_phone, type="tel",
                                   on_change=self.set_guest_phone,
                                   autocomplete="tel"),
                         label="Phone", message=self.phone_error,
                         status="error")
        else:
            return Input(TextInput(value=self.guest_phone, type="tel",
                                   on_change=self.set_guest_phone,
                                   autocomplete="tel",
                                   placeholder="+250 788 123 456"),
                         label="Phone", hint="Optional")

    def email_field(self):
        if self.email_error != "":
            return Input(TextInput(value=self.guest_email, type="email",
                                   on_change=self.set_guest_email,
                                   autocomplete="email"),
                         label="Email", message=self.email_error,
                         status="error")
        else:
            return Input(TextInput(value=self.guest_email, type="email",
                                   on_change=self.set_guest_email,
                                   autocomplete="email"),
                         label="Email", hint="Optional")

    def notes_field(self):
        if self.notes_error != "":
            return Input(TextArea(value=self.notes, on_change=self.set_notes,
                                  rows=3),
                         label="Notes", message=self.notes_error,
                         status="error")
        else:
            return Input(TextArea(value=self.notes, on_change=self.set_notes,
                                  rows=3, placeholder="Optional"),
                         label="Notes", hint="Up to 1,000 characters.")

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
                                    first_date=self.today, label="Check-in", status="error"),
                          width=220, style={"@compact": {"width": "100%"}}),
                Container(DateInput(value=self.check_out, on_change=self.set_check_out,
                                    first_date=self.today, label="Check-out", status="error",
                                    message=self.dates_error),
                          width=220, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            )
        else:
            return Wrap(
                Container(DateInput(value=self.check_in, on_change=self.set_check_in,
                                    first_date=self.today, label="Check-in"),
                          width=220, style={"@compact": {"width": "100%"}}),
                Container(DateInput(value=self.check_out, on_change=self.set_check_out,
                                    first_date=self.today, label="Check-out",
                                    hint="The guest leaves that morning."),
                          width=220, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            )

    def save_button(self):
        if self.saving:
            return Button("Checking the room...", disabled=True)
        else:
            return Button("Book", icon="check", on_click=self.save)
