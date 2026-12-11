"""Rooms: every room the property rents, each with its own calendar on the
booking sites. A room is never deleted, so its booking history stays;
closing it blocks it on every connected site until it is reopened."""
from workpeg.ui import (
    App, State, Padding, Column, Row, Spacer, Container, Text, Button, Table,
    TableHeader, TableRow, TableCell, Tag, Modal, Input, TextInput, biz_url,
    navigate, on_table_change, set_title, store, toast, workpeg,
)

from components import EmptyState, ErrorState, LoadingState, Notice, PageHeader

LIMIT = 300


class RoomsPage(App):
    table = State("")
    rows = State([])
    loading = State(True)
    error = State("")
    needs_setup = State(False)
    editing = State(False)
    edit_id = State("")
    saving = State(False)
    busy = State(False)
    code = State("")
    name = State("")
    room_type = State("")
    form_error = State("")
    code_error = State("")
    name_error = State("")

    async def on_mount(self):
        store.page_title = "Rooms"
        set_title("Rooms")
        on_table_change(self.changed)
        await self.load()

    async def changed(self, event):
        await self.load()

    async def load(self):
        try:
            if self.table == "":
                tables = await workpeg.get_tables("staysync_rooms")
                self.table = tables[0]["uuid"] if len(tables) > 0 else ""
            self.needs_setup = self.table == ""
            if self.table != "":
                self.rows = await workpeg.get_rows(self.table, limit=LIMIT)
            self.error = ""
        except Exception as e:
            self.error = e.message
        self.loading = False

    async def retry(self):
        self.loading = True
        await self.load()

    def go_setup(self):
        navigate(biz_url("/"))

    def open_add(self):
        self.edit_id = ""
        self.code = ""
        self.name = ""
        self.room_type = ""
        self.form_error = ""
        self.code_error = ""
        self.name_error = ""
        self.editing = True

    def open_edit(self, row):
        self.edit_id = row["id"]
        self.code = row["data"].get("code", "")
        self.name = row["data"].get("name", "")
        self.room_type = row["data"].get("room_type", "")
        self.form_error = ""
        self.code_error = ""
        self.name_error = ""
        self.editing = True

    def close(self):
        self.editing = False

    def set_code(self, value):
        self.code = value

    def set_name(self, value):
        self.name = value

    def set_room_type(self, value):
        self.room_type = value

    async def save(self):
        if self.saving or self.table == "":
            return
        self.code_error = "Give the room its number or code." if self.code.strip() == "" else ""
        self.name_error = "Give the room a name guests will recognise." if self.name.strip() == "" else ""
        clash = next((r for r in self.rows if r["id"] != self.edit_id
                      and r["data"].get("code", "").lower() == self.code.strip().lower()),
                     None)
        if clash is not None:
            self.code_error = "Another room already uses this number."
        if self.code_error != "" or self.name_error != "":
            return
        self.saving = True
        self.form_error = ""
        try:
            if self.edit_id == "":
                top = self.rows[0]["position"] if len(self.rows) > 0 else 0
                await workpeg.add_row(self.table, {
                    "data": {"code": self.code.strip(), "name": self.name.strip(),
                             "room_type": self.room_type.strip(), "active": True},
                    "position": top + 1000,
                })
                toast("Room added", kind="success")
            else:
                row = next((r for r in self.rows if r["id"] == self.edit_id), None)
                data = {}
                for k in row["data"]:
                    data[k] = row["data"][k]
                data["code"] = self.code.strip()
                data["name"] = self.name.strip()
                data["room_type"] = self.room_type.strip()
                await workpeg.update_row(self.table, self.edit_id, {"data": data})
                toast("Room saved", kind="success")
            self.editing = False
            await self.load()
        except Exception as e:
            self.form_error = e.message
        self.saving = False

    async def toggle(self, row):
        if self.busy:
            return
        self.busy = True
        data = {}
        for k in row["data"]:
            data[k] = row["data"][k]
        data["active"] = not row["data"].get("active", True)
        try:
            await workpeg.update_row(self.table, row["id"], {"data": data})
            if data["active"]:
                toast("Room reopened on every booking site", kind="success")
            else:
                toast("Room closed: booking sites will block it", kind="success")
            await self.load()
        except Exception as e:
            toast(e.message, kind="danger")
            await self.load()          # show what the server holds
        self.busy = False

    def build(self):
        return Padding(
            Column(
                PageHeader("Rooms",
                           "Each room has its own calendar on every booking site.",
                           Button("Add room", icon="plus", on_click=self.open_add,
                                  visible=not self.needs_setup and len(self.rows) > 0)),
                self.body(),
                Modal(self.form(), open=self.editing, on_close=self.close,
                      title="Room details"),
                gap=24,
            ),
            all=24,
        )

    def body(self):
        if self.loading:
            return LoadingState("Loading rooms...")
        elif self.error != "":
            return ErrorState(self.error,
                              Button("Try again", variant="outline-gray",
                                     icon="refresh", on_click=self.retry))
        elif self.needs_setup:
            return EmptyState("door", "StaySync is not set up here yet",
                              "Set it up from the Dashboard, or ask an owner "
                              "if you expected to see rooms.",
                              Button("Go to the Dashboard", variant="outline-gray",
                                     on_click=self.go_setup))
        elif len(self.rows) == 0:
            return EmptyState("door", "No rooms yet",
                              "Add every room you rent, with the number your "
                              "staff use for it.",
                              Button("Add room", icon="plus", on_click=self.open_add))
        else:
            return Table(
                TableHeader(
                    TableCell(title="Room"),
                    TableCell(title="Name"),
                    TableCell(title="Type"),
                    TableCell(title="Bookings"),
                    TableCell(title=""),
                ),
                *[TableRow(
                    TableCell(Text(r["data"]["code"], weight="semibold")),
                    TableCell(Text(r["data"]["name"])),
                    TableCell(Text(r["data"].get("room_type", ""), variant="muted")),
                    TableCell(self.state_tag(r)),
                    TableCell(
                        Row(
                            Button("Edit", variant="ghost-gray", size="sm",
                                   on_click=lambda: self.open_edit(r)),
                            self.toggle_button(r),
                            gap=8,
                        ),
                        align="end",
                    ),
                ) for r in self.rows],
                search="Search rooms",
                sortable=True,
                footer=Text(f"{len(self.rows)} rooms", variant="caption"),
            )

    def state_tag(self, row):
        if row["data"].get("active", True):
            return Tag("Open", tone="success", dot=True)
        else:
            return Tag("Closed", tone="neutral", dot=True)

    def toggle_button(self, row):
        if row["data"].get("active", True):
            return Button("Close", variant="outline-gray", size="sm",
                          on_click=lambda: self.toggle(row))
        else:
            return Button("Reopen", variant="outline-gray", size="sm",
                          on_click=lambda: self.toggle(row))

    def form(self):
        return Column(
            Container(Notice("critical", "alert-circle", self.form_error),
                      visible=self.form_error != ""),
            self.code_field(),
            self.name_field(),
            Input(TextInput(value=self.room_type, on_change=self.set_room_type,
                            placeholder="Double, Twin, Suite..."),
                  label="Room type", hint="Optional"),
            Row(
                Spacer(),
                Button("Cancel", variant="outline-gray", on_click=self.close),
                self.save_button(),
                gap=8,
            ),
            gap=16,
        )

    def code_field(self):
        if self.code_error != "":
            return Input(TextInput(value=self.code, on_change=self.set_code,
                                   autofocus=True),
                         label="Room number", message=self.code_error,
                         status="error")
        else:
            return Input(TextInput(value=self.code, on_change=self.set_code,
                                   autofocus=True),
                         label="Room number", hint="As your staff say it, e.g. 101.")

    def name_field(self):
        if self.name_error != "":
            return Input(TextInput(value=self.name, on_change=self.set_name),
                         label="Room name", message=self.name_error,
                         status="error")
        else:
            return Input(TextInput(value=self.name, on_change=self.set_name),
                         label="Room name", hint="e.g. Garden view double.")

    def save_button(self):
        if self.saving:
            return Button("Saving...", disabled=True)
        else:
            return Button("Save room", icon="check", on_click=self.save)
