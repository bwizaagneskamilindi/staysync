"""Rooms: set up StaySync's tables, add rooms, deactivate and reactivate them.

Deactivating a room stops new bookings for it; its existing reservations are
left exactly as they are. The save hook (function/app/main.py) keeps the
shared availability store in step, so a change only shows as done after
Workpeg accepted it.
"""
from workpeg.ui import (
    App, State, Padding, Column, Row, Spacer, Expanded, Container, Text,
    Button, Modal, Input, TextInput, Switch, Table, TableHeader, TableRow,
    TableCell, Tag, dates, navigate, biz_url, on_table_change, set_title,
    store, toast, viewport, workpeg,
)

from components import (
    BookingStatusTag, EmptyState, ErrorState, LoadingState, PageHeader,
)

PAGE = 100
HOOK = "custom.staysync:1"


class RoomsPage(App):
    rooms_table = State("")
    reservations_table = State("")
    room_rows = State([])
    reservation_rows = State([])
    items = State([])
    active_count = State(0)
    full = State(False)

    loading = State(True)
    fetching = State(False)
    error = State("")
    setting_up = State(False)

    # Add room form
    code = State("")
    name = State("")
    code_error = State("")
    name_error = State("")
    adding = State(False)

    # Deactivate / reactivate
    confirming = State(False)
    target = State({"id": None, "code": "", "name": "", "upcoming": 0,
                    "upcoming_label": "", "active": True})
    toggling = State(False)

    async def on_mount(self):
        on_table_change(self.changed)
        store.page_title = "Rooms"
        set_title("Rooms")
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
        if self.fetching or not self.rooms_table:
            return ""
        self.fetching = True
        message = ""
        try:
            self.room_rows = await workpeg.get_rows(self.rooms_table, limit=PAGE)
            if self.reservations_table:
                self.reservation_rows = await workpeg.get_rows(
                    self.reservations_table, limit=PAGE)
            self.full = len(self.reservation_rows) >= PAGE
            self.derive()
        except Exception as e:
            message = e.message
        self.fetching = False
        return message

    async def changed(self, event):
        if self.loading or not self.rooms_table:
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
            toast("Rooms refreshed", kind="success")

    def derive(self):
        # Upcoming stays per room: active reservations that end after today.
        today = dates.today()
        counts = {}
        for row in self.reservation_rows:
            data = row.get("data", {})
            rid = str(data.get("room_id", ""))
            if (data.get("status", "confirmed") != "cancelled"
                    and data.get("check_out", "") > today):
                counts[rid] = counts.get(rid, 0) + 1
        active = []
        inactive = []
        for row in self.room_rows:
            data = row.get("data", {})
            rid = str(row.get("id"))
            upcoming = counts.get(rid, 0)
            item = {
                "id": row.get("id"),
                "code": data.get("code", ""),
                "name": data.get("name", ""),
                "active": data.get("active", False),
                "upcoming": upcoming,
                "upcoming_label": ("1 upcoming stay" if upcoming == 1
                                   else f"{upcoming} upcoming stays"),
            }
            if item["active"]:
                active.append(item)
            else:
                inactive.append(item)
        # Active rooms first, inactive ones after them.
        for item in inactive:
            active.append(item)
        self.items = active
        self.active_count = len(active) - len(inactive)

    # ---- Set-up ------------------------------------------------------

    async def set_up(self):
        if self.setting_up:
            return
        self.setting_up = True
        try:
            if not self.rooms_table:
                made = await workpeg.create_table({
                    "name": "Rooms", "namespace": "rooms", "permission": "760",
                    "pre_save_hook": HOOK, "post_save_hook": HOOK,
                    "columns": [
                        {"id": "name", "name": "Room name", "type": "text",
                         "position": 1000, "required": True},
                        {"id": "code", "name": "Room code", "type": "text",
                         "position": 2000, "required": True},
                        {"id": "active", "name": "Active", "type": "boolean",
                         "position": 3000, "required": True},
                    ],
                })
                self.rooms_table = made["uuid"]
            if not await self.hook_ready(self.rooms_table, "pre_save_hook"):
                self.setting_up = False
                return
            if not await self.hook_ready(self.rooms_table, "post_save_hook"):
                self.setting_up = False
                return
            if not self.reservations_table:
                made = await workpeg.create_table({
                    "name": "Reservations", "namespace": "reservations",
                    "permission": "760", "pre_save_hook": HOOK,
                    "columns": [
                        {"id": "reservation_key", "name": "Reservation key", "type": "text", "position": 1000, "required": True},
                        {"id": "room_id", "name": "Room ID", "type": "text", "position": 2000, "required": True},
                        {"id": "check_in", "name": "Check-in", "type": "text", "position": 3000, "required": True},
                        {"id": "check_out", "name": "Check-out", "type": "text", "position": 4000, "required": True},
                        {"id": "guest_name", "name": "Guest name", "type": "text", "position": 5000, "required": True},
                        {"id": "guest_phone", "name": "Guest phone", "type": "text", "position": 6000},
                        {"id": "source", "name": "Booking source", "type": "text", "position": 7000, "required": True},
                        {"id": "external_booking_id", "name": "External booking ID", "type": "text", "position": 8000},
                        {"id": "status", "name": "Status", "type": "text", "position": 9000, "required": True},
                    ],
                })
                self.reservations_table = made["uuid"]
            if not await self.hook_ready(self.reservations_table, "pre_save_hook"):
                self.setting_up = False
                return
            await self.load()
            toast("StaySync is set up. Add your rooms to start taking bookings.",
                  kind="success")
        except Exception as e:
            # Someone may have created a table a moment earlier: look again.
            await self.find_tables()
            toast(e.message, kind="danger")
        self.setting_up = False

    async def hook_ready(self, table_id, phase):
        # Workpeg's table read does not document hook fields, so only a
        # different hook that Workpeg does report blocks set-up. A table
        # created here carries the hook from create_table.
        table = await workpeg.get_table(table_id)
        current = table.get(phase, "")
        if current and current != HOOK:
            toast("The " + phase + " on this table is already used by another "
                  "function. StaySync needs " + HOOK + "; an owner must "
                  "resolve the hook in Workpeg.", kind="danger")
            return False
        return True

    # ---- Add room ----------------------------------------------------

    def set_code(self, value):
        self.code = value
        self.code_error = ""

    def set_name(self, value):
        self.name = value
        self.name_error = ""

    async def add_room(self):
        if self.adding or not self.rooms_table:
            return
        code = self.code.strip()
        name = self.name.strip()
        self.code_error = ""
        self.name_error = ""
        if code == "":
            self.code_error = "Enter a room code."
        elif any(it["code"].lower() == code.lower() for it in self.items):
            self.code_error = f"A room with code {code} already exists."
        if name == "":
            self.name_error = "Enter a room name."
        if self.code_error != "" or self.name_error != "":
            return
        self.adding = True
        try:
            top = self.room_rows[0].get("position", 0) if self.room_rows else 0
            await workpeg.add_row(self.rooms_table, {"data": {
                "name": name, "code": code, "active": True,
            }, "position": top + 1000})
            self.code = ""
            self.name = ""
            self.adding = False
            toast(f"Room {code} added", kind="success")
            await self.changed({})
        except Exception as e:
            # Keep what was typed; the backend is the authority on codes.
            self.code_error = e.message
            self.adding = False

    # ---- Deactivate / reactivate -------------------------------------

    async def ask_toggle(self, item):
        # Deactivating asks first; reactivating is safe and immediate.
        self.target = item
        if item["active"]:
            self.confirming = True
        else:
            await self.set_active(True)

    def keep_active(self):
        if self.toggling:
            return
        self.confirming = False

    async def confirm_deactivate(self):
        await self.set_active(False)

    async def set_active(self, active):
        if self.toggling or not self.rooms_table:
            return
        self.toggling = True
        row_id = self.target["id"]
        try:
            # Workpeg replaces data whole: copy every column, change one.
            row = await workpeg.get_row(self.rooms_table, row_id)
            data = {}
            for key in row["data"]:
                data[key] = row["data"][key]
            data["active"] = active
            await workpeg.update_row(self.rooms_table, row_id, {"data": data})
            self.confirming = False
            self.toggling = False
            if active:
                toast(f"Room {self.target['code']} is active again", kind="success")
            else:
                toast(f"Room {self.target['code']} deactivated. Its existing "
                      "reservations are unchanged.", kind="success")
            await self.changed({})
        except Exception as e:
            self.toggling = False
            toast(e.message, kind="danger")
            await self.changed({})

    def new_reservation(self):
        navigate(biz_url("/reservations?new=1"))

    # ---- Pieces ------------------------------------------------------

    def code_field(self):
        if self.code_error != "":
            return Input(TextInput(value=self.code, on_change=self.set_code,
                                   placeholder="e.g. 103",
                                   on_submit=self.add_room),
                         label="Code", message=self.code_error, status="error")
        else:
            return Input(TextInput(value=self.code, on_change=self.set_code,
                                   placeholder="e.g. 103",
                                   on_submit=self.add_room),
                         label="Code")

    def name_field(self):
        if self.name_error != "":
            return Input(TextInput(value=self.name, on_change=self.set_name,
                                   placeholder="e.g. Courtyard Double",
                                   on_submit=self.add_room),
                         label="Name", message=self.name_error, status="error")
        else:
            return Input(TextInput(value=self.name, on_change=self.set_name,
                                   placeholder="e.g. Courtyard Double",
                                   on_submit=self.add_room),
                         label="Name")

    def add_button(self):
        if self.adding:
            return Button("Adding...", disabled=True)
        else:
            return Button("Add room", icon="plus", on_click=self.add_room)

    def add_form(self):
        if viewport.compact:
            return Container(
                Column(self.code_field(), self.name_field(), self.add_button(),
                       gap=16),
                variant="card", padding=16,
            )
        else:
            return Container(
                Row(
                    Container(self.code_field(), width=160),
                    Expanded(self.name_field()),
                    # Line the button up with the inputs, under their labels.
                    Padding(self.add_button(), top=24),
                    gap=16, align="start",
                ),
                variant="card", padding=24,
            )

    def action_button(self, item):
        if item["active"]:
            return Button("Deactivate", variant="outline-gray", size="sm",
                          on_click=lambda: self.ask_toggle(item))
        else:
            return Button("Reactivate", variant="outline-color", size="sm",
                          on_click=lambda: self.ask_toggle(item))

    def table(self):
        return Table(
            TableHeader(
                TableCell(title="Code"),
                TableCell(title="Name"),
                TableCell(title="Status"),
                TableCell(title="Upcoming stays"),
                TableCell(title="Action"),
            ),
            *[TableRow(
                TableCell(Column(
                    Text(item["code"], weight="semibold", visible=item["active"]),
                    Text(item["code"], variant="muted", visible=not item["active"]),
                )),
                TableCell(Column(
                    Text(item["name"], visible=item["active"]),
                    Text(item["name"], variant="muted", visible=not item["active"]),
                )),
                TableCell(BookingStatusTag("active" if item["active"]
                                           else "inactive")),
                TableCell(Text(item["upcoming_label"], variant="muted")),
                TableCell(self.action_button(item)),
            ) for item in self.items],
        )

    def cards(self):
        return Column(
            *[Container(
                Row(
                    Expanded(Column(
                        Row(
                            Text(item["code"], weight="semibold"),
                            Text(item["name"]),
                            gap=8,
                        ),
                        Row(
                            BookingStatusTag("active" if item["active"]
                                             else "inactive"),
                            Text(item["upcoming_label"], variant="caption"),
                            gap=8, align="center",
                        ),
                        gap=8,
                    )),
                    Switch(checked=item["active"],
                           on_change=lambda value: self.ask_toggle(item),
                           label="Active"),
                    gap=16, align="center",
                ),
                variant="card", padding=16,
            ) for item in self.items],
            gap=8,
        )

    def room_list(self):
        if len(self.items) == 0:
            return EmptyState(
                "door", "No rooms yet",
                "Add your first room above to start taking reservations.",
                Text("Each room is booked on its own, so add every room "
                     "separately.", variant="caption"))
        elif viewport.compact:
            return self.cards()
        else:
            return Container(self.table(), variant="card", padding=0)

    def setup_action(self):
        if self.setting_up:
            return Button("Setting up...", disabled=True)
        else:
            return Button("Set up StaySync", icon="plus", on_click=self.set_up)

    def deactivate_button(self):
        if self.toggling:
            return Button("Deactivating...", disabled=True, error=True)
        else:
            return Button("Deactivate", error=True,
                          on_click=self.confirm_deactivate)

    def confirm_body(self):
        return Column(
            Text("Room " + self.target["code"] + " · " + self.target["name"],
                 weight="semibold"),
            Text("It won't be offered for new bookings. Existing reservations "
                 "(" + self.target["upcoming_label"] + ") are kept as they "
                 "are, and you can reactivate the room at any time."),
            Row(
                Spacer(),
                Button("Keep active", variant="outline-gray",
                       on_click=self.keep_active),
                self.deactivate_button(),
                gap=8,
            ),
            gap=24,
        )

    # ---- Page --------------------------------------------------------

    def build(self):
        if self.loading:
            return LoadingState("Loading rooms...")
        elif self.error != "":
            return Padding(ErrorState(
                self.error,
                Button("Try again", variant="outline-gray", icon="refresh",
                       on_click=self.retry)), all=24)
        elif not self.rooms_table or not self.reservations_table:
            return Padding(EmptyState(
                "door", "Set up StaySync",
                "Create this business's room list and reservations table. "
                "If they already exist but you can't see them, ask an owner "
                "for access.",
                self.setup_action()), all=24)
        else:
            return Padding(Column(
                PageHeader(
                    "Rooms",
                    f"{self.active_count} active of {len(self.items)} rooms. "
                    "Each room is booked individually.",
                    Row(
                        Button("Refresh", variant="outline-gray", icon="refresh",
                               on_click=self.refresh),
                        Button("New reservation", variant="outline-gray",
                               icon="calendar-plus",
                               on_click=self.new_reservation,
                               visible=self.active_count > 0),
                        gap=8,
                    ),
                ),
                self.add_form(),
                self.room_list(),
                Text("Upcoming stays count the most recent reservations "
                     "loaded.", variant="caption", visible=self.full),
                Modal(Container(self.confirm_body(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, black)"}), open=self.confirming,
                      on_close=self.keep_active,
                      title="Deactivate this room?",
                      width=480),
                gap=24,
            ), all=24)
