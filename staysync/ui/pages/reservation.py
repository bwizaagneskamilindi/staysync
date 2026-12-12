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
    name_error = State("")
    phone_error = State("")
    email_error = State("")
    room_error = State("")
    dates_error = State("")
    notes_error = State("")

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
        self.name_error = ""
        self.phone_error = ""
        self.email_error = ""
        self.room_error = ""
        self.dates_error = ""
        self.notes_error = ""
        self.editing = True

    def close_edit(self):
        self.editing = False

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

    def set_check_in(self, value):
        self.check_in = value
        self.dates_error = ""

    def set_check_out(self, value):
        self.check_out = value
        self.dates_error = ""

    def set_notes(self, value):
        self.notes = value
        self.notes_error = ""

    # ---- Checks: each returns "" or what to fix ------------------------
    # The same checks are on the Reservations page; keep the two in step.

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
        if self.saving:
            return
        room = next((r for r in self.room_rows
                     if f"{r['id']}" == self.room_key), None)
        self.name_error = self.guest_name_problem(self.guest_name.strip())
        self.phone_error = self.phone_problem(self.guest_phone.strip())
        self.email_error = self.email_problem(self.guest_email.strip())
        self.notes_error = self.notes_problem(self.notes.strip())
        self.dates_error = self.dates_problem(self.check_in, self.check_out)
        # Past dates stay allowed here: a guest in the house checked in
        # earlier. Moving a guest needs a room that is open.
        if self.room_key == "" or room is None:
            self.room_error = "Choose a room."
        elif (self.room_key != self.row["data"].get("room_key", "")
              and not room["data"].get("active", True)):
            self.room_error = "That room is closed. Choose an open room."
        else:
            self.room_error = ""
        if (self.name_error != "" or self.phone_error != ""
                or self.email_error != "" or self.room_error != ""
                or self.dates_error != "" or self.notes_error != ""):
            return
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
                Modal(Container(self.edit_form(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, var(--color-neutral-900))"}), open=self.editing, on_close=self.close_edit,
                      title="Change reservation"),
                Modal(Container(self.confirm(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, var(--color-neutral-900))"}), open=self.confirming,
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
            self.notes_field(),
            Row(
                Spacer(),
                Button("Cancel", variant="outline-gray", on_click=self.close_edit),
                self.save_button(),
                gap=8,
            ),
            gap=16,
        )

    def name_field(self):
        if self.name_error != "":
            return Input(TextInput(value=self.guest_name,
                                   on_change=self.set_guest_name),
                         label="Guest name", message=self.name_error,
                         status="error")
        else:
            return Input(TextInput(value=self.guest_name,
                                   on_change=self.set_guest_name),
                         label="Guest name")

    def phone_field(self):
        if self.phone_error != "":
            return Input(TextInput(value=self.guest_phone, type="tel",
                                   on_change=self.set_guest_phone),
                         label="Phone", message=self.phone_error,
                         status="error")
        else:
            return Input(TextInput(value=self.guest_phone, type="tel",
                                   on_change=self.set_guest_phone),
                         label="Phone", hint="Optional")

    def email_field(self):
        if self.email_error != "":
            return Input(TextInput(value=self.guest_email, type="email",
                                   on_change=self.set_guest_email),
                         label="Email", message=self.email_error,
                         status="error")
        else:
            return Input(TextInput(value=self.guest_email, type="email",
                                   on_change=self.set_guest_email),
                         label="Email", hint="Optional")

    def room_field(self):
        if self.room_error != "":
            return Select(options=self.room_options, value=self.room_key,
                          on_change=self.set_room_key, label="Room",
                          search=True, message=self.room_error,
                          status="error")
        else:
            return Select(options=self.room_options, value=self.room_key,
                          on_change=self.set_room_key, label="Room",
                          search=True)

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

    def notes_field(self):
        if self.notes_error != "":
            return Input(TextArea(value=self.notes, on_change=self.set_notes,
                                  rows=3),
                         label="Notes", message=self.notes_error,
                         status="error")
        else:
            return Input(TextArea(value=self.notes, on_change=self.set_notes,
                                  rows=3),
                         label="Notes", hint="Up to 1,000 characters.")

    def save_button(self):
        if self.saving:
            return Button("Checking the room...", disabled=True)
        else:
            return Button("Save changes", icon="check", on_click=self.save)
