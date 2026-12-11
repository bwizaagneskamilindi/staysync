"""Reservations: the receptionist's list of every stay, with filters, a quick
manual-booking form and a detail panel that can cancel.

The save hook (function/app/main.py) is the authority on availability: this
page checks the obvious mistakes before sending, but only says "saved" after
Workpeg accepted the row. Cancelling changes the status; nothing is deleted.
"""
from workpeg.ui import (
    App, State, Padding, Column, Row, Wrap, Spacer, Expanded, Container,
    Divider, Text, Button, Menu, Modal, Input, TextInput, DateInput, Select,
    ToggleGroup, ToggleButton, Table, TableHeader, TableRow, TableCell, Tag,
    dates, navigate, biz_url, on_table_change, query, set_title, store,
    toast, viewport, workpeg,
)

from components import (
    EmptyState, ErrorState, LoadingState, Notice, PageHeader,
    ReservationStatusTag, SourceTag,
)

PAGE = 100                     # reservations read per window
CONFLICT = "already booked"    # words in the hook's room-conflict message


class ReservationsPage(App):
    # Table ids are per-page state: each business has its own tables.
    rooms_table = State("")
    reservations_table = State("")
    room_rows = State([])
    reservation_rows = State([])
    limit = State(100)
    full = State(False)

    # Every reservation, flattened once for the list; and the filtered view.
    items = State([])
    shown = State([])
    room_options = State([])          # active rooms only, for new bookings
    room_filter_options = State([])   # every room, for the filter

    loading = State(True)
    fetching = State(False)
    loading_more = State(False)
    error = State("")

    # Filters
    search_text = State("")
    status_filter = State("all")
    source_filter = State("all")
    room_filter = State("all")
    from_date = State(None)
    to_date = State(None)
    filtered = State(False)

    # New reservation form
    adding = State(False)
    saving = State(False)
    guest_name = State("")
    guest_phone = State("")
    room_id = State("")
    check_in = State(None)
    check_out = State(None)
    source = State("phone")
    name_error = State("")
    room_error = State("")
    dates_error = State("")
    form_error = State("")
    conflict = State(False)

    # Detail panel
    detail_open = State(False)
    # Every key derive() writes, so build() can read by subscript.
    detail = State({
        "id": None, "guest": "", "phone": "", "phone_label": "",
        "room_id": "", "room_code": "", "room_name": "", "room_label": "",
        "room_inactive": False, "check_in": "", "check_out": "",
        "check_in_label": "", "check_out_label": "", "stay_label": "",
        "nights_label": "", "source": "", "status": "", "active": True,
        "external_id": "", "key": "", "added_label": "", "search": "",
    })
    nights_text = State("")
    open_new = State(False)
    prefill_room = State("")
    prefill_check_in = State("")
    open_id = State("")
    confirming = State(False)
    cancelling = State(False)

    async def on_mount(self):
        # Listen before the first await, so a page left mid-load stops it.
        on_table_change(self.changed)
        # Read the URL before any await: Rooms and Calendar link here with ?new=1
        # to open the form straight away.
        self.open_new = query.new == "1"
        # A hand-off from Calendar: the room and day to book, or a stay to
        # open. Read once, then cleared so it never applies twice.
        self.prefill_room = store.prefill_room
        self.prefill_check_in = store.prefill_check_in
        self.open_id = store.open_reservation
        store.prefill_room = ""
        store.prefill_check_in = ""
        store.open_reservation = ""
        store.page_title = "Reservations"
        set_title("Reservations")
        await self.load()
        if self.reservations_table and self.error == "":
            if self.open_new:
                self.open_new = False
                self.open_form()
                self.apply_prefill()
            elif self.open_id != "":
                item = next((it for it in self.items
                             if str(it["id"]) == self.open_id), None)
                if item is not None:
                    self.open_detail(item)
                else:
                    toast("That reservation isn't in the loaded list. Use "
                          "Load more or search for the guest.", kind="info")

    def apply_prefill(self):
        if (self.prefill_room != ""
                and any(o["value"] == self.prefill_room
                        for o in self.room_options)):
            self.room_id = self.prefill_room
        if self.prefill_check_in != "":
            self.check_in = self.prefill_check_in
            self.check_out = dates.add_days(self.prefill_check_in, 1)
            self.update_nights()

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
        # Reads rooms and the current window of reservations. Returns ""
        # or the server's message, so each caller decides how to show it.
        if self.fetching or not self.rooms_table or not self.reservations_table:
            return ""
        self.fetching = True
        message = ""
        try:
            self.room_rows = await workpeg.get_rows(self.rooms_table, limit=PAGE)
            self.reservation_rows = await workpeg.get_rows(
                self.reservations_table, limit=self.limit)
            self.full = len(self.reservation_rows) >= self.limit
            self.derive()
        except Exception as e:
            message = e.message
        self.fetching = False
        return message

    async def changed(self, event):
        # Another receptionist, a provider, or our own save changed a table.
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
            toast("Reservations refreshed", kind="success")

    async def load_more(self):
        if self.loading_more:
            return
        self.loading_more = True
        self.limit = self.limit + PAGE
        message = await self.fetch()
        if message != "":
            toast(message, kind="danger")
        self.loading_more = False

    def derive(self):
        # Rooms by id, and the two room lists the page offers.
        rooms = {}
        active_options = []
        filter_options = [{"value": "all", "label": "All rooms"}]
        for row in self.room_rows:
            data = row.get("data", {})
            rid = str(row.get("id"))
            label = data.get("code", "") + " · " + data.get("name", "")
            rooms[rid] = data
            if data.get("active", False):
                active_options.append({"value": rid, "label": label})
                filter_options.append({"value": rid, "label": label})
            else:
                filter_options.append({"value": rid, "label": label + " (inactive)"})
        self.room_options = active_options
        self.room_filter_options = filter_options

        items = []
        for row in self.reservation_rows:
            data = row.get("data", {})
            rid = str(data.get("room_id", ""))
            room = rooms.get(rid, None)
            check_in = data.get("check_in", "")
            check_out = data.get("check_out", "")
            nights = dates.days_between(check_in, check_out)
            status = data.get("status", "confirmed")
            guest = data.get("guest_name", "")
            phone = data.get("guest_phone", "")
            created = row.get("created_at", "")
            room_code = room.get("code", "") if room is not None else ""
            room_name = (room.get("name", "") if room is not None
                         else "Room no longer listed")
            in_label = self.day_label(check_in)
            out_label = self.day_label(check_out)
            items.append({
                "id": row.get("id"),
                "guest": guest,
                "phone": phone,
                "phone_label": phone if phone else "Not given",
                "room_id": rid,
                "room_code": room_code,
                "room_name": room_name,
                "room_label": (room_code + " · " + room_name if room_code
                               else room_name),
                "room_inactive": (room is not None
                                  and not room.get("active", False)),
                "check_in": check_in,
                "check_out": check_out,
                "check_in_label": in_label,
                "check_out_label": out_label,
                "stay_label": in_label + " – " + out_label,
                "nights_label": self.nights_label(nights),
                "source": data.get("source", ""),
                "status": status,
                "active": status != "cancelled",
                "external_id": data.get("external_booking_id", ""),
                "key": data.get("reservation_key", ""),
                "added_label": (dates.format(dates.to_epoch(created[:19], "UTC"),
                                             "medium") if created else ""),
                "search": (guest + " " + phone).lower(),
            })
        self.items = items
        self.apply_filters()
        # Keep an open detail panel in step with what the server holds.
        if self.detail_open:
            self.detail = next(
                (it for it in self.items if it["id"] == self.detail.get("id")),
                self.detail)

    def day_label(self, value):
        if not value:
            return "Not set"
        label = dates.format(value, "medium")
        return label if label else value

    def nights_label(self, nights):
        if nights is None:
            return ""
        elif nights == 1:
            return "1 night"
        else:
            return f"{nights} nights"

    # ---- Filters -----------------------------------------------------

    def matches(self, item, q):
        if q != "" and q not in item["search"]:
            return False
        if self.status_filter == "active" and not item["active"]:
            return False
        if (self.status_filter != "all" and self.status_filter != "active"
                and item["status"] != self.status_filter):
            return False
        if self.source_filter != "all" and item["source"] != self.source_filter:
            return False
        if self.room_filter != "all" and item["room_id"] != self.room_filter:
            return False
        # A stay overlaps [from, to] when it ends after "from" and starts on
        # or before "to". ISO dates compare correctly as text.
        if self.from_date and item["check_out"] <= self.from_date:
            return False
        if self.to_date and item["check_in"] > self.to_date:
            return False
        return True

    def apply_filters(self):
        q = self.search_text.strip().lower()
        self.shown = [it for it in self.items if self.matches(it, q)]
        self.filtered = (q != "" or self.status_filter != "all"
                         or self.source_filter != "all"
                         or self.room_filter != "all"
                         or (self.from_date is not None and self.from_date != "")
                         or (self.to_date is not None and self.to_date != ""))

    def set_query(self, value):
        self.search_text = value
        self.apply_filters()

    def set_status_filter(self, value):
        self.status_filter = value
        self.apply_filters()

    def set_source_filter(self, value):
        self.source_filter = value
        self.apply_filters()

    def set_room_filter(self, value):
        self.room_filter = value
        self.apply_filters()

    def set_from_date(self, value):
        self.from_date = value
        self.apply_filters()

    def set_to_date(self, value):
        self.to_date = value
        self.apply_filters()

    def clear_filters(self):
        self.search_text = ""
        self.status_filter = "all"
        self.source_filter = "all"
        self.room_filter = "all"
        self.from_date = None
        self.to_date = None
        self.apply_filters()

    # ---- New reservation ---------------------------------------------

    def open_form(self):
        # A fresh form each time; a failed save keeps its values instead.
        self.guest_name = ""
        self.guest_phone = ""
        self.check_in = None
        self.check_out = None
        self.source = "phone"
        self.room_id = self.room_options[0]["value"] if self.room_options else ""
        self.nights_text = ""
        self.clear_errors()
        self.adding = True

    def close_form(self):
        if self.saving:
            return
        self.adding = False

    def clear_errors(self):
        self.name_error = ""
        self.room_error = ""
        self.dates_error = ""
        self.form_error = ""
        self.conflict = False

    def set_guest_name(self, value):
        self.guest_name = value
        self.name_error = ""

    def set_guest_phone(self, value):
        self.guest_phone = value

    def set_room_id(self, value):
        self.room_id = value
        self.room_error = ""
        self.conflict = False

    def set_check_in(self, value):
        self.check_in = value
        self.dates_error = ""
        self.conflict = False
        self.update_nights()

    def set_check_out(self, value):
        self.check_out = value
        self.dates_error = ""
        self.conflict = False
        self.update_nights()

    def update_nights(self):
        if not self.check_in or not self.check_out or self.check_out <= self.check_in:
            self.nights_text = ""
        else:
            self.nights_text = self.nights_label(
                dates.days_between(self.check_in, self.check_out))

    def set_source(self, value):
        if value:
            self.source = value

    def validate(self):
        self.clear_errors()
        if self.guest_name.strip() == "":
            self.name_error = "Enter the guest's name."
        if not self.room_id:
            self.room_error = "Choose a room."
        elif not any(o["value"] == self.room_id for o in self.room_options):
            self.room_error = "That room is no longer active. Choose another."
        if not self.check_in or not self.check_out:
            self.dates_error = "Enter both check-in and check-out."
        elif self.check_out <= self.check_in:
            self.dates_error = "Check-out must be after check-in."
        return (self.name_error == "" and self.room_error == ""
                and self.dates_error == "")

    async def save(self):
        if self.saving or not self.reservations_table:
            return
        if not self.validate():
            return
        self.saving = True
        name = self.guest_name.strip()
        room = next((o for o in self.room_options if o["value"] == self.room_id),
                    None)
        room_label = room["label"] if room is not None else "the room"
        stay = self.day_label(self.check_in) + " – " + self.day_label(self.check_out)
        try:
            top = (self.reservation_rows[0].get("position", 0)
                   if self.reservation_rows else 0)
            # The hook assigns the stable reservation key and checks the room.
            await workpeg.add_row(self.reservations_table, {"data": {
                "reservation_key": "",
                "room_id": self.room_id,
                "check_in": self.check_in,
                "check_out": self.check_out,
                "guest_name": name,
                "guest_phone": self.guest_phone.strip(),
                "source": self.source,
                "external_booking_id": "",
                "status": "confirmed",
            }, "position": top + 1000})
            self.saving = False
            self.adding = False
            toast(f"Reservation saved: {name}, {room_label}, {stay}",
                  kind="success")
            await self.changed({})
        except Exception as e:
            # Keep every value so the receptionist can change room or dates.
            self.form_error = e.message
            self.conflict = CONFLICT in e.message.lower()
            self.saving = False
            await self.changed({})

    # ---- Detail and cancel -------------------------------------------

    def open_detail(self, item):
        self.detail = item
        self.confirming = False
        self.detail_open = True

    def close_detail(self):
        if self.cancelling:
            return
        self.detail_open = False
        self.confirming = False

    def ask_cancel(self):
        self.confirming = True

    def keep(self):
        self.confirming = False

    def cancel_from_list(self, item):
        self.open_detail(item)
        self.confirming = True

    async def cancel_reservation(self):
        if self.cancelling or not self.reservations_table:
            return
        self.cancelling = True
        row_id = self.detail.get("id")
        try:
            # Workpeg replaces data whole: copy every column, change status.
            row = await workpeg.get_row(self.reservations_table, row_id)
            data = {}
            for key in row["data"]:
                data[key] = row["data"][key]
            if not data.get("reservation_key"):
                # Same fallback the service uses for pre-key legacy rows.
                data["reservation_key"] = "legacy-workpeg-row:" + str(row_id)
            data["status"] = "cancelled"
            await workpeg.update_row(self.reservations_table, row_id,
                                     {"data": data})
            self.confirming = False
            self.cancelling = False
            toast("Reservation cancelled. " + self.detail["room_label"]
                  + " is free for those dates.", kind="success")
            await self.changed({})
        except Exception as e:
            self.cancelling = False
            toast(e.message, kind="danger")
            await self.changed({})

    def go_setup(self):
        navigate(biz_url("/rooms"))

    # ---- Pieces ------------------------------------------------------
    # Widget helpers are inlined by the compiler, so they take only plain
    # values (names, attributes, subscripts), never the result of a call.

    def filters(self):
        return Wrap(
            Container(
                Input(TextInput(value=self.search_text, on_change=self.set_query,
                                type="search",
                                placeholder="Guest name or phone",
                                aria_label="Search reservations"),
                      label="Search"),
                width=260, style={"@compact": {"width": "100%"}},
            ),
            Container(
                Select(options=[
                    {"value": "all", "label": "All statuses"},
                    {"value": "active", "label": "Active (holds the room)"},
                    {"value": "pending", "label": "Pending"},
                    {"value": "confirmed", "label": "Confirmed"},
                    {"value": "checked_in", "label": "Checked in"},
                    {"value": "cancelled", "label": "Cancelled"},
                ], value=self.status_filter, on_change=self.set_status_filter,
                    label="Status"),
                width=200, style={"@compact": {"width": "100%"}},
            ),
            Container(
                Select(options=[
                    {"value": "all", "label": "All sources"},
                    {"value": "phone", "label": "Phone", "icon": "phone"},
                    {"value": "whatsapp", "label": "WhatsApp",
                     "icon": "brand-whatsapp"},
                    {"value": "walk_in", "label": "Walk-in", "icon": "door"},
                    {"value": "booking_com", "label": "Booking.com",
                     "icon": "world"},
                    {"value": "airbnb", "label": "Airbnb", "icon": "world"},
                ], value=self.source_filter, on_change=self.set_source_filter,
                    label="Source"),
                width=180, style={"@compact": {"width": "100%"}},
            ),
            Container(
                Select(options=self.room_filter_options, value=self.room_filter,
                       on_change=self.set_room_filter, label="Room",
                       search=True),
                width=220, style={"@compact": {"width": "100%"}},
            ),
            Container(
                DateInput(value=self.from_date, on_change=self.set_from_date,
                          label="Staying from"),
                width=170, style={"@compact": {"width": "100%"}},
            ),
            Container(
                DateInput(value=self.to_date, on_change=self.set_to_date,
                          label="Until"),
                width=170, style={"@compact": {"width": "100%"}},
            ),
            spacing=16, run_spacing=16, cross_alignment="end",
        )

    def summary(self):
        return Row(
            Text(f"Showing {len(self.shown)} of {len(self.items)} reservations",
                 variant="muted"),
            Spacer(),
            Button("Clear filters", variant="link-gray", icon="filter-off",
                   on_click=self.clear_filters, visible=self.filtered),
            align="center", gap=8,
        )

    def table(self):
        return Table(
            TableHeader(
                TableCell(title="Guest"),
                TableCell(title="Room"),
                TableCell(title="Stay"),
                TableCell(title="Source"),
                TableCell(title="Status"),
                TableCell(title="Actions"),
            ),
            *[TableRow(
                TableCell(Column(
                    # A cancelled stay reads muted, but stays readable.
                    Text(item["guest"], weight="semibold",
                         visible=item["active"]),
                    Text(item["guest"], variant="muted",
                         visible=not item["active"]),
                    Text(item["phone"], variant="caption",
                         visible=item["phone"] != ""),
                    gap=4,
                )),
                TableCell(Column(
                    Text(item["room_code"], weight="semibold"),
                    Text(item["room_name"], variant="caption"),
                    gap=4,
                )),
                TableCell(Column(
                    Text(item["stay_label"]),
                    Text(item["nights_label"], variant="caption"),
                    gap=4,
                )),
                TableCell(SourceTag(item["source"])),
                TableCell(ReservationStatusTag(item["status"])),
                TableCell(Menu(
                    Button("", icon="dots", variant="ghost-gray",
                           aria_label="Actions for " + item["guest"]),
                    Button("View details", icon="eye", variant="ghost-gray",
                           on_click=lambda: self.open_detail(item)),
                    Button("Cancel reservation", icon="x", variant="ghost-gray",
                           error=True, visible=item["active"],
                           on_click=lambda: self.cancel_from_list(item)),
                )),
            ) for item in self.shown],
        )

    def cards(self):
        return Column(
            *[Container(
                Column(
                    Row(
                        Expanded(Column(
                            Text(item["guest"], weight="semibold",
                                 visible=item["active"]),
                            Text(item["guest"], variant="muted",
                                 visible=not item["active"]),
                            Text(item["phone"], variant="caption",
                                 visible=item["phone"] != ""),
                            gap=4,
                        )),
                        ReservationStatusTag(item["status"]),
                        gap=8, align="start",
                    ),
                    Text(item["room_label"], variant="muted"),
                    Text(item["stay_label"] + " · " + item["nights_label"]),
                    Row(
                        SourceTag(item["source"]),
                        Spacer(),
                        Button("View", variant="outline-gray", size="sm",
                               on_click=lambda: self.open_detail(item)),
                        align="center", gap=8,
                    ),
                    gap=8,
                ),
                variant="card", padding=16,
            ) for item in self.shown],
            gap=8,
        )

    def results(self):
        if len(self.shown) == 0:
            return EmptyState(
                "filter-off", "No reservations match these filters",
                "Try a different name, room or date range.",
                Button("Clear filters", variant="outline-gray",
                       on_click=self.clear_filters))
        elif viewport.compact:
            return self.cards()
        else:
            return Container(self.table(), variant="card", padding=0)

    def footer(self):
        if self.loading_more:
            return Row(Spacer(), Button("Loading more...", variant="outline-gray",
                                        disabled=True), Spacer())
        else:
            return Column(
                Text("Search and filters cover the reservations loaded so far.",
                     variant="caption", visible=self.full),
                Button("Load more", variant="outline-gray", icon="chevron-down",
                       on_click=self.load_more, visible=self.full),
                gap=8, align="center",
            )

    def list_view(self):
        if len(self.items) == 0:
            return EmptyState(
                "calendar-plus", "No reservations yet",
                "Record a booking when a guest calls or messages you.",
                Button("New reservation", icon="plus", on_click=self.open_form))
        else:
            return Column(
                self.filters(),
                self.summary(),
                self.results(),
                self.footer(),
                gap=16,
            )

    # ---- New reservation form ----------------------------------------

    def name_field(self):
        if self.name_error != "":
            return Input(TextInput(value=self.guest_name,
                                   on_change=self.set_guest_name,
                                   autocomplete="name"),
                         label="Guest name", message=self.name_error,
                         status="error")
        else:
            return Input(TextInput(value=self.guest_name,
                                   on_change=self.set_guest_name,
                                   autocomplete="name"),
                         label="Guest name")

    def room_field(self):
        if self.room_error != "":
            return Select(options=self.room_options, value=self.room_id,
                          on_change=self.set_room_id, label="Room", search=True,
                          placeholder="Choose a room", message=self.room_error,
                          status="error")
        elif self.conflict:
            return Select(options=self.room_options, value=self.room_id,
                          on_change=self.set_room_id, label="Room", search=True,
                          placeholder="Choose a room",
                          message="Booked for part of these dates.",
                          status="error")
        elif len(self.room_options) == 0:
            return Select(options=self.room_options, value=self.room_id,
                          on_change=self.set_room_id, label="Room",
                          placeholder="No active rooms",
                          hint="Add or reactivate a room under Rooms first.")
        else:
            return Select(options=self.room_options, value=self.room_id,
                          on_change=self.set_room_id, label="Room", search=True,
                          placeholder="Choose a room",
                          hint="Active rooms only.")

    def date_fields(self):
        if self.dates_error != "":
            return Wrap(
                Container(DateInput(value=self.check_in,
                                    on_change=self.set_check_in,
                                    label="Check-in", status="error"),
                          width=180, style={"@compact": {"width": "100%"}}),
                Container(DateInput(value=self.check_out,
                                    on_change=self.set_check_out,
                                    label="Check-out", status="error",
                                    message=self.dates_error),
                          width=180, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            )
        elif self.conflict:
            return Wrap(
                Container(DateInput(value=self.check_in,
                                    on_change=self.set_check_in,
                                    label="Check-in", status="error"),
                          width=180, style={"@compact": {"width": "100%"}}),
                Container(DateInput(value=self.check_out,
                                    on_change=self.set_check_out,
                                    label="Check-out", status="error"),
                          width=180, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            )
        else:
            return Wrap(
                Container(DateInput(value=self.check_in,
                                    on_change=self.set_check_in,
                                    label="Check-in"),
                          width=180, style={"@compact": {"width": "100%"}}),
                Container(DateInput(value=self.check_out,
                                    on_change=self.set_check_out,
                                    label="Check-out",
                                    hint="The guest leaves that morning."),
                          width=180, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            )

    def form_notice(self):
        if self.conflict:
            return Notice("critical", "alert-circle",
                          "That room is already booked for part of these dates. "
                          "Choose another room or change the dates, then save "
                          "again. Everything else you entered is kept.")
        else:
            return Notice("critical", "alert-circle",
                          "Couldn't save the reservation: " + self.form_error
                          + " Your details are kept, so you can try again.")

    def save_button(self):
        if self.saving:
            return Button("Saving...", disabled=True)
        else:
            return Button("Save reservation", icon="check", on_click=self.save)

    def phone_field(self):
        return Input(TextInput(value=self.guest_phone,
                               on_change=self.set_guest_phone, type="tel",
                               placeholder="+250 …", autocomplete="tel"),
                     label="Guest phone", hint="Optional")

    def source_field(self):
        return Column(
            Text("Source", variant="label"),
            ToggleGroup(
                ToggleButton(Text("Phone"), value="phone"),
                ToggleButton(Text("WhatsApp"), value="whatsapp"),
                value=self.source, on_change=self.set_source,
                label="Booking source",
            ),
            gap=8,
        )

    def form_footer(self):
        return Row(
            Spacer(),
            Button("Cancel", variant="outline-gray", on_click=self.close_form),
            self.save_button(),
            gap=8,
        )

    def form(self):
        if viewport.compact:
            # Phone: one column, in the order a receptionist asks on a call.
            return Column(
                Column(self.form_notice(), visible=self.form_error != ""),
                self.name_field(),
                self.phone_field(),
                self.room_field(),
                self.date_fields(),
                Text(self.nights_text, variant="caption",
                     visible=self.nights_text != ""),
                self.source_field(),
                Divider(),
                self.form_footer(),
                gap=16,
            )
        else:
            # Tablet and desktop: the guest on the left, the stay on the right.
            return Column(
                Column(self.form_notice(), visible=self.form_error != ""),
                Row(
                    Expanded(Column(
                        Text("Guest", variant="label"),
                        self.name_field(),
                        self.phone_field(),
                        self.source_field(),
                        gap=16,
                    )),
                    Divider(vertical=True),
                    Expanded(Column(
                        Text("Stay", variant="label"),
                        self.room_field(),
                        self.date_fields(),
                        Text(self.nights_text, variant="caption",
                             visible=self.nights_text != ""),
                        gap=16,
                    )),
                    gap=24, align="start",
                ),
                Divider(),
                self.form_footer(),
                gap=16,
            )

    # ---- Detail panel ------------------------------------------------

    def detail_view(self):
        return Column(
            Row(
                Expanded(Text(self.detail["guest"], variant="heading")),
                ReservationStatusTag(self.detail["status"]),
                SourceTag(self.detail["source"]),
                gap=8, align="center",
            ),
            Column(
                Notice("neutral", "circle-off",
                       "This reservation is cancelled. It no longer holds the "
                       "room and stays here for your records."),
                visible=not self.detail["active"],
            ),
            Column(
                Row(
                    Container(Text("Room", variant="muted"), width=140),
                    Expanded(Row(
                        Text(self.detail["room_label"]),
                        Tag("Inactive room", tone="neutral", size="sm",
                            visible=self.detail["room_inactive"]),
                        gap=8, align="center",
                    )),
                    gap=16, align="start",
                ),
                Row(
                    Container(Text("Check-in", variant="muted"), width=140),
                    Expanded(Text(self.detail["check_in_label"])),
                    gap=16, align="start",
                ),
                Row(
                    Container(Text("Check-out", variant="muted"), width=140),
                    Expanded(Text(self.detail["check_out_label"])),
                    gap=16, align="start",
                ),
                Row(
                    Container(Text("Nights", variant="muted"), width=140),
                    Expanded(Text(self.detail["nights_label"])),
                    gap=16, align="start",
                ),
                Row(
                    Container(Text("Phone", variant="muted"), width=140),
                    Expanded(Text(self.detail["phone_label"])),
                    gap=16, align="start",
                ),
                Row(
                    Container(Text("Booking ref.", variant="muted"), width=140),
                    Expanded(Text(self.detail["external_id"], variant="code")),
                    gap=16, align="start",
                    visible=self.detail["external_id"] != "",
                ),
                gap=12,
            ),
            Divider(),
            Column(
                Text("History", variant="label"),
                Text("Added " + self.detail["added_label"],
                     visible=self.detail["added_label"] != ""),
                Text("Cancelled", visible=not self.detail["active"]),
                Text("A full change history will appear here later.",
                     variant="caption"),
                gap=8,
            ),
            Divider(),
            Row(
                Button("Cancel reservation", variant="outline-gray", error=True,
                       icon="x", on_click=self.ask_cancel,
                       visible=self.detail["active"]),
                Spacer(),
                Button("Close", variant="outline-gray", on_click=self.close_detail),
                gap=8,
            ),
            gap=16,
        )

    def cancel_button(self):
        if self.cancelling:
            return Button("Cancelling...", disabled=True, error=True)
        else:
            return Button("Cancel reservation", error=True,
                          on_click=self.cancel_reservation)

    def confirm_view(self):
        return Column(
            Text("Cancel this reservation?", variant="heading"),
            Text(self.detail["guest"] + ", " + self.detail["room_label"] + ", "
                 + self.detail["stay_label"]),
            Text("The room becomes available for those dates. The booking "
                 "stays in your records as cancelled.", variant="muted"),
            Row(
                Spacer(),
                Button("Keep reservation", variant="outline-gray",
                       on_click=self.keep),
                self.cancel_button(),
                gap=8,
            ),
            gap=16,
        )

    def detail_body(self):
        if self.confirming:
            return self.confirm_view()
        else:
            return self.detail_view()

    # ---- Page --------------------------------------------------------

    def build(self):
        if self.loading:
            return LoadingState("Loading reservations...")
        elif self.error != "":
            return Padding(ErrorState(
                self.error,
                Button("Try again", variant="outline-gray", icon="refresh",
                       on_click=self.retry)), all=24)
        elif not self.rooms_table or not self.reservations_table:
            return Padding(EmptyState(
                "calendar", "Reservations aren't set up here yet",
                "Set up StaySync under Rooms, or ask an owner for access.",
                Button("Go to Rooms", icon="arrow-right",
                       on_click=self.go_setup)), all=24)
        else:
            return Padding(Column(
                PageHeader(
                    "Reservations",
                    "Every stay, from phone calls and connected sources.",
                    Row(
                        Button("Refresh", variant="outline-gray", icon="refresh",
                               on_click=self.refresh),
                        # While the list is empty, the empty state carries
                        # the one primary action instead.
                        Button("New reservation", icon="plus",
                               on_click=self.open_form,
                               visible=len(self.items) > 0),
                        gap=8,
                    ),
                ),
                self.list_view(),
                Modal(Container(self.form(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, black)"}), open=self.adding, on_close=self.close_form,
                      title="New reservation", width=880),
                Modal(Container(self.detail_body(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, black)"}), open=self.detail_open,
                      on_close=self.close_detail, title="Reservation",
                      width=560),
                gap=24,
            ), all=24)
