"""One reservation: who, which room, which nights, where it came from, and
the front desk's actions on it: check in, check out, change, cancel.

Every save sends every column back (Workpeg replaces data whole). Moving
a guest to another room or dates first checks the room is free. A failed
save puts back what the server holds."""
from workpeg.ui import (
    App, State, Padding, Column, Row, Wrap, Spacer, Container, Expanded,
    Text, Button, Divider, Modal, Input, TextInput, TextArea, DateInput,
    Select, biz_url, dates, navigate, route, set_title, store, toast,
    workpeg,
)

from components import (
    EmptyState, ErrorState, LoadingState, Notice, SourceTag, StatusTag,
)


CHECK_LIMIT = 500           # bookings read to check a room is free


class ReservationPage(App):
    row_id = State("")
    table = State("")
    rooms_t = State("")
    row = State(None)
    room_rows = State([])
    room_options = State([])
    loading = State(True)
    error = State("")
    missing = State(False)
    busy = State(False)
    confirming = State(False)
    editing = State(False)
    saving = State(False)
    from_site = State(False)
    site_label = State("")
    stay_label = State("")
    nights_label = State("")
    today = State("")
    status = State("confirmed")
    notes_label = State("")
    facts = State([])
    guest_name = State("")
    guest_phone = State("")
    guest_email = State("")
    room_key = State("")
    check_in = State("")
    check_out = State("")
    notes = State("")
    form_error = State("")

    async def on_mount(self):
        self.row_id = route.reservation_id     # BEFORE the first await
        store.page_title = "Reservation"
        set_title("Reservation")
        await self.load()

    async def load(self):
        try:
            if self.table == "" or self.rooms_t == "":
                res = await workpeg.get_tables("staysync_reservations")
                rooms = await workpeg.get_tables("staysync_rooms")
                self.table = res[0]["uuid"] if len(res) > 0 else ""
                self.rooms_t = rooms[0]["uuid"] if len(rooms) > 0 else ""
            if self.table == "":
                self.missing = True
            else:
                self.show(await workpeg.get_row(self.table, self.row_id))
                if self.rooms_t != "":
                    self.room_rows = await workpeg.get_rows(self.rooms_t, limit=300)
                    self.room_options = [
                        {"value": f"{r['id']}",
                         "label": r["data"]["code"] + " · " + r["data"]["name"]}
                        for r in self.room_rows]
            self.error = ""
        except Exception as e:
            if e.status == 404:
                self.missing = True
            else:
                self.error = e.message
        self.loading = False

    def show(self, row):
        self.row = row
        d = row["data"]
        guest = d.get("guest_name", "")
        store.page_title = guest
        set_title(guest)
        self.today = dates.today()
        source = d.get("source", "")
        self.from_site = source in ["airbnb", "booking_com", "expedia",
                                    "hotels_com", "vrbo", "tripadvisor",
                                    "google", "other"]
        labels = {"airbnb": "Airbnb", "booking_com": "Booking.com",
                  "expedia": "Expedia", "hotels_com": "Hotels.com",
                  "vrbo": "Vrbo", "tripadvisor": "Tripadvisor",
                  "google": "Google", "other": "the booking site"}
        self.site_label = labels.get(source, source)
        self.stay_label = (dates.format(d.get("check_in", ""), "medium") + " – "
                           + dates.format(d.get("check_out", ""), "medium"))
        nights = dates.days_between(d.get("check_in", ""), d.get("check_out", ""))
        self.nights_label = "1 night" if nights == 1 else f"{nights} nights"
        self.status = d.get("status", "confirmed")
        self.notes_label = d.get("notes", "") or "No notes."
        self.facts = [
            {"label": "Room", "value": "Room " + d.get("room_code", "") + " · "
                                       + d.get("room_name", "")},
            {"label": "Stay", "value": self.stay_label},
            {"label": "Nights", "value": self.nights_label},
            {"label": "Phone", "value": d.get("guest_phone", "") or "Not given"},
            {"label": "Email", "value": d.get("guest_email", "") or "Not given"},
            {"label": "Booking site reference",
             "value": d.get("external_id", "") or "None"},
        ]

    async def retry(self):
        self.loading = True
        await self.load()

    def back(self):
        navigate(biz_url("/reservations"))

    async def write(self, data, done):
        """Send the whole row; on failure, show what the server holds."""
        if self.busy:
            return
        self.busy = True
        try:
            await workpeg.update_row(self.table, self.row_id, {"data": data})
            self.show(await workpeg.get_row(self.table, self.row_id))
            toast(done, kind="success")
            self.confirming = False
        except Exception as e:
            toast(e.message, kind="danger")
            await self.load()
        self.busy = False

    async def set_status(self, status, done):
        data = {}
        for k in self.row["data"]:
            data[k] = self.row["data"][k]
        data["status"] = status
        await self.write(data, done)

    async def check_in_guest(self):
        await self.set_status("checked_in", "Checked in")

    async def check_out_guest(self):
        await self.set_status("checked_out", "Checked out. The room is free again.")

    async def cancel(self):
        await self.set_status("cancelled", "Cancelled. Booking sites will free these nights.")

    def ask_cancel(self):
        self.confirming = True

    def close_cancel(self):
        self.confirming = False

    # ---- Edit ----------------------------------------------------------

    def open_edit(self):
        d = self.row["data"]
        self.guest_name = d.get("guest_name", "")
        self.guest_phone = d.get("guest_phone", "")
        self.guest_email = d.get("guest_email", "")
        self.room_key = d.get("room_key", "")
        self.check_in = d.get("check_in", "")
        self.check_out = d.get("check_out", "")
        self.notes = d.get("notes", "")
        self.form_error = ""
        self.editing = True

    def close_edit(self):
        self.editing = False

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

    def set_check_out(self, value):
        self.check_out = value

    def set_notes(self, value):
        self.notes = value

    async def save(self):
        if self.saving:
            return
        if self.guest_name.strip() == "":
            self.form_error = "Enter the guest's name."
            return
        if self.check_in == "" or self.check_out == "" or self.check_out <= self.check_in:
            self.form_error = "Check-out must be after check-in."
            return
        room = next((r for r in self.room_rows
                     if f"{r['id']}" == self.room_key), None)
        data = {}
        for k in self.row["data"]:
            data[k] = self.row["data"][k]
        data["guest_name"] = self.guest_name.strip()
        data["guest_phone"] = self.guest_phone.strip()
        data["guest_email"] = self.guest_email.strip()
        data["room_key"] = self.room_key
        if room is not None:
            data["room_code"] = room["data"]["code"]
            data["room_name"] = room["data"]["name"]
        data["check_in"] = self.check_in
        data["check_out"] = self.check_out
        data["notes"] = self.notes.strip()
        self.saving = True
        self.form_error = ""
        try:
            moved = (self.room_key != self.row["data"].get("room_key", "")
                     or self.check_in != self.row["data"].get("check_in", "")
                     or self.check_out != self.row["data"].get("check_out", ""))
            if moved and data["status"] in ["confirmed", "checked_in", "conflict"]:
                # The room must be free: read the latest bookings now, not the
                # list loaded earlier, so a booking made meanwhile is seen.
                fresh = await workpeg.get_rows(self.table, limit=CHECK_LIMIT)
                clash = next((r for r in fresh if f"{r['id']}" != self.row_id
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
                        + "). Choose another room or other dates. Your changes are kept.")
                    self.saving = False
                    return
            await workpeg.update_row(self.table, self.row_id, {"data": data})
            self.show(await workpeg.get_row(self.table, self.row_id))
            self.editing = False
            toast("Saved", kind="success")
        except Exception as e:
            self.form_error = e.message     # keep the form as typed
        self.saving = False

    # ---- Pieces ------------------------------------------------------

    def build(self):
        return Padding(
            Column(
                Button("All reservations", variant="link-gray", icon="arrow-left",
                       on_click=self.back),
                self.body(),
                Modal(self.edit_form(), open=self.editing, on_close=self.close_edit,
                      title="Change reservation"),
                Modal(self.confirm(), open=self.confirming,
                      on_close=self.close_cancel, title="Cancel this reservation?"),
                gap=24, align="start",
            ),
            all=24,
        )

    def body(self):
        if self.loading:
            return LoadingState("Loading the reservation...")
        elif self.error != "":
            return ErrorState(self.error,
                              Button("Try again", variant="outline-gray",
                                     icon="refresh", on_click=self.retry))
        elif self.missing:
            return EmptyState("clipboard-x", "Reservation not found",
                              "It may be in another business, or you cannot see it.",
                              Button("All reservations", variant="outline-gray",
                                     on_click=self.back))
        else:
            return Container(
                Column(
                    Row(
                        Expanded(Text(self.row["data"].get("guest_name", ""),
                                      variant="title", heading=1)),
                        StatusTag(self.status),
                        SourceTag(self.row["data"].get("source", "")),
                        gap=8, align="center",
                    ),
                    self.notices(),
                    Wrap(
                        *[Column(Text(f["label"], variant="caption"),
                                 Text(f["value"], weight="medium"), gap=4)
                          for f in self.facts],
                        spacing=40, run_spacing=16,
                    ),
                    Column(Text("Notes", variant="label"), Text(self.notes_label),
                           gap=4),
                    Divider(),
                    self.actions(),
                    gap=24,
                ),
                variant="card", padding=24, width=760,
                style={"@compact": {"width": "100%"}},
            )

    def notices(self):
        if self.status == "conflict":
            return Notice("critical", "alert-triangle",
                          "Double booked: another booking holds this room for "
                          "some of these nights. Move this guest to a free room "
                          "with Change, or cancel one of the bookings on its site.")
        elif self.from_site:
            return Notice("neutral", "info-circle",
                          "Booked on " + self.site_label + ". StaySync follows "
                          "changes made there. If you cancel or move it here, "
                          "do the same on " + self.site_label + ".")
        else:
            return Notice("neutral", "info-circle",
                          "Taken at the front desk. Every connected booking "
                          "site blocks these nights.")

    def actions(self):
        if self.status in ["confirmed", "conflict"]:
            return Wrap(
                self.check_in_button(),
                Button("Change", variant="outline-gray", icon="pencil",
                       on_click=self.open_edit),
                Button("Cancel reservation", variant="outline-gray", error=True,
                       icon="x", on_click=self.ask_cancel),
                spacing=8, run_spacing=8,
            )
        elif self.status == "checked_in":
            return Wrap(
                self.check_out_button(),
                Button("Change", variant="outline-gray", icon="pencil",
                       on_click=self.open_edit),
                spacing=8, run_spacing=8,
            )
        else:
            return Text("This reservation is closed.", variant="muted")

    def check_in_button(self):
        if self.busy:
            return Button("Saving...", disabled=True)
        else:
            return Button("Check in", icon="login", on_click=self.check_in_guest)

    def check_out_button(self):
        if self.busy:
            return Button("Saving...", disabled=True)
        else:
            return Button("Check out", icon="logout", on_click=self.check_out_guest)

    def confirm(self):
        return Column(
            Text("The nights become free on every connected booking site. The "
                 "reservation stays in the list as cancelled."),
            Text("Cancel it on " + self.site_label + " as well, so the guest "
                 "is told.", weight="medium", visible=self.from_site),
            Row(
                Spacer(),
                Button("Keep it", variant="outline-gray", on_click=self.close_cancel),
                self.cancel_button(),
                gap=8,
            ),
            gap=16,
        )

    def cancel_button(self):
        if self.busy:
            return Button("Cancelling...", disabled=True)
        else:
            return Button("Cancel reservation", error=True, on_click=self.cancel)

    def edit_form(self):
        return Column(
            Container(Notice("critical", "alert-circle", self.form_error),
                      visible=self.form_error != ""),
            Input(TextInput(value=self.guest_name, on_change=self.set_guest_name),
                  label="Guest name"),
            Wrap(
                Container(Input(TextInput(value=self.guest_phone, type="tel",
                                          on_change=self.set_guest_phone),
                                label="Phone"),
                          width=220, style={"@compact": {"width": "100%"}}),
                Container(Input(TextInput(value=self.guest_email, type="email",
                                          on_change=self.set_guest_email),
                                label="Email"),
                          width=220, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            ),
            Select(options=self.room_options, value=self.room_key,
                   on_change=self.set_room_key, label="Room", search=True),
            Wrap(
                Container(DateInput(value=self.check_in, on_change=self.set_check_in,
                                    label="Check-in"),
                          width=220, style={"@compact": {"width": "100%"}}),
                Container(DateInput(value=self.check_out, on_change=self.set_check_out,
                                    label="Check-out"),
                          width=220, style={"@compact": {"width": "100%"}}),
                spacing=16, run_spacing=16,
            ),
            TextArea(value=self.notes, on_change=self.set_notes, rows=3, label="Notes"),
            Row(
                Spacer(),
                Button("Cancel", variant="outline-gray", on_click=self.close_edit),
                self.save_button(),
                gap=8,
            ),
            gap=16,
        )

    def save_button(self):
        if self.saving:
            return Button("Checking the room...", disabled=True)
        else:
            return Button("Save changes", icon="check", on_click=self.save)
