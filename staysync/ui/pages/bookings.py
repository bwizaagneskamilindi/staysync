"""Room inventory and receptionist-entered reservations."""
from workpeg.ui import (
    App, State, Padding, Column, Row, Spacer, Text, Button, Modal, Form,
    Field, Input, TextInput, DateInput, Select, toast, workpeg, store,
    set_title, required,
)

from components import (
    BookingStatusTag, EmptyState, ErrorState, LoadingState, PageHeader,
    ReservationStatusTag,
)


class BookingsPage(App):
    # Table ids are page state because each business has its own tables.
    rooms_table = State("")
    reservations_table = State("")
    room_rows = State([])
    room_options = State([])
    reservation_rows = State([])
    loading = State(True)
    setting_up = State(False)
    saving = State(False)
    error = State("")
    adding_room = State(False)
    adding_reservation = State(False)
    room_name = State("")
    room_code = State("")
    guest_name = State("")
    guest_phone = State("")
    room_id = State("")
    check_in = State(None)
    check_out = State(None)
    source = State("phone")
    cancelling_id = State(0)
    cancelling = State(False)

    async def on_mount(self):
        store.page_title = "Bookings"
        set_title("Bookings")
        await self.load()

    async def find_tables(self):
        # Look up table ids by namespace in the current business.
        room_tables = await workpeg.get_tables("rooms")
        reservation_tables = await workpeg.get_tables("reservations")
        self.rooms_table = room_tables[0]["uuid"] if room_tables else ""
        self.reservations_table = (
            reservation_tables[0]["uuid"] if reservation_tables else ""
        )

    async def load(self):
        self.loading = True
        try:
            await self.find_tables()
            if self.rooms_table:
                self.room_rows = await workpeg.get_rows(
                    self.rooms_table, limit=100
                )
            if self.reservations_table:
                self.reservation_rows = await workpeg.get_rows(
                    self.reservations_table, limit=100
                )
            self.error = ""
            self.choose_active_room()
        except Exception as e:
            self.error = e.message
        self.loading = False

    def choose_active_room(self):
        # Preserve a still-active selection; otherwise choose the first active room.
        selected = False
        self.room_options = []
        for row in self.room_rows:
            data = row.get("data", {})
            if data.get("active", False):
                self.room_options.append({
                    "value": str(row.get("id")),
                    "label": data.get("code", "") + " · " + data.get("name", ""),
                })
            if (str(row.get("id")) == str(self.room_id)
                    and data.get("active", False)):
                selected = True
        if not selected:
            self.room_id = ""
            for row in self.room_rows:
                if row.get("data", {}).get("active", False):
                    self.room_id = str(row.get("id"))
                    return

    async def set_up(self):
        if self.setting_up:
            return
        self.setting_up = True
        try:
            # Create a room catalog only when this business has none.
            if not self.rooms_table:
                made = await workpeg.create_table({
                    "name": "Rooms", "namespace": "rooms", "permission": "760",
                    "pre_save_hook": "custom.staysync:1",
                    "post_save_hook": "custom.staysync:1",
                    "columns": [
                        {"id": "name", "name": "Room name", "type": "text", "position": 1000, "required": True},
                        {"id": "code", "name": "Room code", "type": "text", "position": 2000, "required": True},
                        {"id": "active", "name": "Active", "type": "boolean", "position": 3000, "required": True},
                    ],
                })
                self.rooms_table = made["uuid"]
            # Existing tables may already contain business data. Inspect their
            # hooks, but leave table changes to an owner/admin.
            if not await self.hook_ready(self.rooms_table, "pre_save_hook"):
                self.setting_up = False
                return
            if not await self.hook_ready(self.rooms_table, "post_save_hook"):
                self.setting_up = False
                return
            # The pre-save hook checks dates, active rooms and overlaps.
            if not self.reservations_table:
                made = await workpeg.create_table({
                    "name": "Reservations", "namespace": "reservations", "permission": "760",
                    "pre_save_hook": "custom.staysync:1",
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
        except Exception as e:
            # If a second receptionist created the table at the same time, find it again.
            await self.find_tables()
            toast(str(e), kind="danger")
        self.setting_up = False

    async def hook_ready(self, table_id, phase):
        # Read the existing hook without changing a table that may hold data.
        table = await workpeg.get_table(table_id)
        current = table.get(phase, "")
        required_hook = "custom.staysync:1"
        if current and current != required_hook:
            toast(
                "The " + phase + " on this table is already used by another function. "
                "StaySync needs " + required_hook + "; an owner must resolve the hook in Workpeg.",
                kind="danger",
            )
            return False
        if current != required_hook:
            toast(
                "This existing table needs " + phase + " set to " + required_hook
                + " in Workpeg before StaySync can save bookings.",
                kind="danger",
            )
            return False
        return True

    def set_room_name(self, value):
        self.room_name = value

    def set_room_code(self, value):
        self.room_code = value

    def set_guest_name(self, value):
        self.guest_name = value

    def set_guest_phone(self, value):
        self.guest_phone = value

    def set_room_id(self, value):
        self.room_id = value

    def set_check_in(self, value):
        self.check_in = value

    def set_check_out(self, value):
        self.check_out = value

    def set_source(self, value):
        self.source = value

    async def save_room(self, values):
        if self.saving or not self.rooms_table:
            return
        self.saving = True
        try:
            # Prevent duplicate room labels/codes within the list currently loaded.
            for row in self.room_rows:
                data = row.get("data", {})
                if data.get("code", "").lower() == values["code"].strip().lower():
                    toast("That room code is already in use.", kind="danger")
                    self.saving = False
                    return
            top = self.room_rows[0].get("position", 0) if self.room_rows else 0
            await workpeg.add_row(self.rooms_table, {"data": {
                "name": values["name"].strip(), "code": values["code"].strip(), "active": True,
            }, "position": top + 1000})
            self.adding_room = False
            self.room_name = ""
            self.room_code = ""
            await self.load()
            toast("Room added", kind="success")
        except Exception as e:
            toast(e.message, kind="danger")
        self.saving = False

    async def save_reservation(self, values):
        if self.saving or not self.reservations_table or not self.room_id:
            return
        self.saving = True
        try:
            top = self.reservation_rows[0].get("position", 0) if self.reservation_rows else 0
            await workpeg.add_row(self.reservations_table, {"data": {
                "reservation_key": "", "room_id": self.room_id,
                "check_in": values["check_in"], "check_out": values["check_out"],
                "guest_name": values["guest_name"].strip(),
                "guest_phone": self.guest_phone.strip(), "source": self.source,
                "external_booking_id": "", "status": "confirmed",
            }, "position": top + 1000})
            # The backend hook validates and writes the stable reservation key.
            self.adding_reservation = False
            self.guest_name = ""
            self.guest_phone = ""
            self.check_in = None
            self.check_out = None
            await self.load()
            toast("Reservation added", kind="success")
        except Exception as e:
            toast(e.message, kind="danger")
        self.saving = False

    def ask_cancel(self, row_id):
        self.cancelling_id = row_id
        self.cancelling = True

    def close_cancel(self):
        self.cancelling = False

    async def cancel_reservation(self):
        if self.saving or not self.reservations_table:
            return
        self.saving = True
        try:
            row = await workpeg.get_row(self.reservations_table, self.cancelling_id)
            data = {}
            for key in row["data"]:
                data[key] = row["data"][key]
            if not data.get("reservation_key"):
                # The service uses this same fallback when importing a legacy
                # Workpeg row that predates stable reservation keys.
                data["reservation_key"] = "legacy-workpeg-row:" + str(self.cancelling_id)
            data["status"] = "cancelled"
            await workpeg.update_row(self.reservations_table, self.cancelling_id, {"data": data})
            self.cancelling = False
            await self.load()
            toast("Reservation cancelled", kind="success")
        except Exception as e:
            toast(e.message, kind="danger")
            await self.load()
        self.saving = False

    async def set_room_active(self, row_id, active):
        if self.saving or not self.rooms_table:
            return
        self.saving = True
        try:
            # Workpeg replaces all row data on update, so preserve every column.
            row = await workpeg.get_row(self.rooms_table, row_id)
            data = {}
            for key in row["data"]:
                data[key] = row["data"][key]
            data["active"] = active
            await workpeg.update_row(self.rooms_table, row_id, {"data": data})
            await self.load()
            toast("Room updated", kind="success")
        except Exception as e:
            toast(e.message, kind="danger")
            await self.load()
        self.saving = False

    def room_action(self, row):
        if row.get("data", {}).get("active", False):
            return Button("Deactivate", variant="outline-gray", disabled=self.saving, on_click=lambda: self.set_room_active(row.get("id"), False))
        else:
            return Button("Reactivate", variant="outline-gray", disabled=self.saving, on_click=lambda: self.set_room_active(row.get("id"), True))

    def room_label(self, room_id):
        for row in self.room_rows:
            if str(row.get("id")) == str(room_id):
                data = row.get("data", {})
                return data.get("code", "") + " · " + data.get("name", "")
        return "Room unavailable"

    def setup_action(self):
        if self.setting_up:
            return Button("Setting up...", disabled=True)
        return Button("Set up booking tables", icon="plus", on_click=self.set_up)

    def room_form(self):
        return Form(
            Field("name", TextInput(value=self.room_name, on_change=self.set_room_name), label="Room name", validators=[required]),
            Field("code", TextInput(value=self.room_code, on_change=self.set_room_code), label="Room code", validators=[required]),
            Row(Spacer(), Button("Cancel", variant="outline-gray", on_click=self.close_room), Button("Adding..." if self.saving else "Add room", kind="submit", disabled=self.saving), gap=8),
            on_submit=self.save_room,
        )

    def reservation_form(self):
        return Form(
            Field("guest_name", TextInput(value=self.guest_name, on_change=self.set_guest_name), label="Guest name", validators=[required]),
            Field("check_in", DateInput(value=self.check_in, on_change=self.set_check_in), label="Check-in", validators=[required]),
            Field("check_out", DateInput(value=self.check_out, on_change=self.set_check_out), label="Check-out", validators=[required]),
            Input(TextInput(value=self.guest_phone, on_change=self.set_guest_phone, type="tel"), label="Guest phone"),
            Select(options=self.room_options, value=self.room_id, on_change=self.set_room_id, label="Room"),
            Select(options=[{"value": "phone", "label": "Phone"}, {"value": "walk_in", "label": "Walk-in"}, {"value": "whatsapp", "label": "WhatsApp"}, {"value": "other", "label": "Other"}], value=self.source, on_change=self.set_source, label="Booking source"),
            Row(Spacer(), Button("Cancel", variant="outline-gray", on_click=self.close_reservation), Button("Saving..." if self.saving else "Add reservation", kind="submit", disabled=self.saving), gap=8),
            on_submit=self.save_reservation,
        )

    def close_room(self):
        self.adding_room = False

    def close_reservation(self):
        self.adding_reservation = False

    def build(self):
        if self.loading:
            return LoadingState("Loading bookings...")
        elif self.error != "":
            return Padding(ErrorState(self.error, Button("Try again", variant="outline-gray", icon="refresh", on_click=self.load)), all=24)
        elif not self.rooms_table or not self.reservations_table:
            return Padding(EmptyState("calendar", "Set up bookings", "Create this business's room list and reservation table.", self.setup_action()), all=24)
        else:
            return Padding(Column(
                PageHeader("Bookings", "Manage rooms and record reservations made by phone or other sources.", Button("New reservation", icon="plus", on_click=self.open_reservation, visible=len(self.room_rows) > 0)),
                Row(Text("Rooms", variant="heading"), Spacer(), Button("Add room", variant="outline-gray", icon="plus", on_click=self.open_room), align="center"),
                *[Row(Text(row.get("data", {}).get("code", ""), weight="semibold"), Text(row.get("data", {}).get("name", "")), Spacer(), BookingStatusTag("active" if row.get("data", {}).get("active", False) else "inactive"), self.room_action(row), gap=12) for row in self.room_rows],
                Text("Reservations", variant="heading"),
                EmptyState("calendar", "No reservations yet", "Add a manual reservation when a guest books by phone.", Button("New reservation", icon="plus", on_click=self.open_reservation)) if not self.reservation_rows else Column(*[
                    Row(Column(Text(row.get("data", {}).get("guest_name", ""), weight="semibold"), Text(self.room_label(row.get("data", {}).get("room_id", "")), variant="muted"), Text(row.get("data", {}).get("check_in", "") + " → " + row.get("data", {}).get("check_out", ""), variant="caption")), Spacer(), ReservationStatusTag(row.get("data", {}).get("status", "confirmed")), Button("Cancel", variant="outline-gray", on_click=lambda: self.ask_cancel(row.get("id")), visible=row.get("data", {}).get("status", "confirmed") != "cancelled"), gap=12)
                    for row in self.reservation_rows], gap=12),
                Modal(self.room_form(), open=self.adding_room, on_close=self.close_room, title="Add room"),
                Modal(self.reservation_form(), open=self.adding_reservation, on_close=self.close_reservation, title="New reservation"),
                Modal(Column(Text("Cancel this reservation?"), Row(Spacer(), Button("Keep booking", variant="outline-gray", on_click=self.close_cancel), Button("Cancel reservation", error=True, on_click=self.cancel_reservation), gap=8)), open=self.cancelling, on_close=self.close_cancel, title="Cancel reservation"),
                gap=24,
            ), all=24)

    def open_room(self):
        self.room_name = ""
        self.room_code = ""
        self.adding_room = True

    def open_reservation(self):
        self.guest_name = ""
        self.guest_phone = ""
        self.check_in = None
        self.check_out = None
        self.adding_reservation = True
