"""Booking sites: connect each room's calendar on Airbnb, Booking.com,
Expedia, Hotels.com, Vrbo and the rest.

A connection is two links. The site's own calendar link comes in, so
StaySync sees every booking made there. StaySync's link goes out, pasted
into the site's "import calendar", so the site blocks the nights booked
anywhere else. The post-save hook registers the connection with the sync
service after the save and writes that outgoing link onto the row."""
from workpeg.ui import (
    App, State, Padding, Column, Row, Spacer, Container, Text, Button, Code,
    Table, TableHeader, TableRow, TableCell, Tag, Modal, Input, TextInput,
    Select, Accordion, AccordionItem, biz_url, navigate, on_table_change,
    set_title, store, toast, workpeg,
)

from components import (
    EmptyState, ErrorState, LoadingState, Notice, PageHeader, SourceTag,
)

LIMIT = 300


class ChannelsPage(App):
    table = State("")
    rooms_t = State("")
    rows = State([])
    room_rows = State([])
    room_options = State([])
    loading = State(True)
    error = State("")
    needs_setup = State(False)
    adding = State(False)
    saving = State(False)
    busy = State(False)
    room_key = State("")
    source = State("airbnb")
    import_url = State("")
    form_error = State("")
    room_error = State("")
    url_error = State("")
    new_export = State("")

    async def on_mount(self):
        store.page_title = "Booking sites"
        set_title("Booking sites")
        on_table_change(self.changed)
        await self.load()

    async def changed(self, event):
        await self.load()

    async def load(self):
        try:
            if self.table == "" or self.rooms_t == "":
                chans = await workpeg.get_tables("staysync_channels")
                rooms = await workpeg.get_tables("staysync_rooms")
                self.table = chans[0]["uuid"] if len(chans) > 0 else ""
                self.rooms_t = rooms[0]["uuid"] if len(rooms) > 0 else ""
            self.needs_setup = self.table == "" or self.rooms_t == ""
            if not self.needs_setup:
                self.rows = await workpeg.get_rows(self.table, limit=LIMIT)
                self.room_rows = await workpeg.get_rows(self.rooms_t, limit=LIMIT)
                self.room_options = [
                    {"value": f"{r['id']}",
                     "label": r["data"]["code"] + " · " + r["data"]["name"]}
                    for r in self.room_rows]
            self.error = ""
        except Exception as e:
            self.error = e.message
        self.loading = False

    async def retry(self):
        self.loading = True
        await self.load()

    def go(self, path):
        navigate(biz_url(path))

    def open_add(self):
        self.room_key = self.room_options[0]["value"] if len(self.room_options) > 0 else ""
        self.source = "airbnb"
        self.import_url = ""
        self.form_error = ""
        self.room_error = ""
        self.url_error = ""
        self.new_export = ""
        self.adding = True

    def close(self):
        self.adding = False

    # Choosing or typing clears that field's message; Save checks again.
    def set_room_key(self, value):
        self.room_key = value
        self.room_error = ""

    def set_source(self, value):
        self.source = value
        self.room_error = ""

    def set_import_url(self, value):
        self.import_url = value
        self.url_error = ""

    # ---- Checks: each returns "" or what to fix ------------------------

    def url_problem(self, url):
        if url == "":
            return "Paste the calendar link you copied from the site."
        if url[0:8].lower() != "https://":
            return "The link must start with https://."
        if len(url) > 2000:
            return "That link is too long to be a calendar link."
        if " " in url:
            return "A link has no spaces. Copy it again from the site."
        host = url[8:]
        end = len(host)
        for i in range(len(host)):
            if host[i:i + 1] in "/?#" and i < end:
                end = i
        host = host[0:end]
        if "." not in host or host[0:1] == "." or host[len(host) - 1:] == ".":
            return "That doesn't look like a web address. Copy it again from the site."
        same = next((r for r in self.rows
                     if r["data"].get("import_url", "").strip() == url), None)
        if same is not None:
            return ("This calendar is already connected, to room "
                    + same["data"].get("room_code", "") + ".")
        return ""

    def room_problem(self):
        if self.room_key == "":
            return "Choose the room this calendar belongs to."
        room = next((r for r in self.room_rows
                     if f"{r['id']}" == self.room_key), None)
        if room is None:
            return "Choose the room this calendar belongs to."
        if not room["data"].get("active", True):
            return "That room is closed. Reopen it under Rooms first."
        taken = next((r for r in self.rows
                      if r["data"].get("room_key", "") == self.room_key
                      and r["data"].get("source", "") == self.source
                      and self.source != "other"
                      and r["data"].get("active", True)), None)
        if taken is not None:
            return ("This room already has a calendar from that site. "
                    "Pause the old one first.")
        return ""

    async def save(self):
        if self.saving or self.table == "":
            return
        url = self.import_url.strip()
        self.room_error = self.room_problem()
        self.url_error = self.url_problem(url)
        if self.room_error != "" or self.url_error != "":
            return
        room = next((r for r in self.room_rows
                     if f"{r['id']}" == self.room_key), None)
        self.saving = True
        self.form_error = ""
        try:
            top = self.rows[0]["position"] if len(self.rows) > 0 else 0
            await workpeg.add_row(self.table, {
                "data": {"room_key": self.room_key,
                         "room_code": room["data"]["code"] if room is not None else "",
                         "source": self.source, "import_url": url,
                         "active": True},
                "position": top + 1000,
            })
            await self.load()
            saved = next((r for r in self.rows if r["data"].get("import_url", "") == url
                          and r["data"].get("room_key", "") == self.room_key), None)
            if saved is not None and saved["data"].get("export_url", "") != "":
                self.new_export = saved["data"]["export_url"]
            else:
                self.adding = False
                toast("Calendar connected. Copy StaySync's link from the list.",
                      kind="success")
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
            toast("Syncing resumed" if data["active"] else "Syncing paused",
                  kind="success")
        except Exception as e:
            toast(e.message, kind="danger")
        await self.load()
        self.busy = False

    def build(self):
        return Padding(
            Column(
                PageHeader("Booking sites",
                           "A booking on one site blocks the room on all the others.",
                           Button("Connect a site", icon="plus", on_click=self.open_add,
                                  visible=not self.needs_setup and len(self.rows) > 0
                                  and len(self.room_options) > 0)),
                self.body(),
                Modal(Container(self.dialog(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, var(--color-neutral-900))"}), open=self.adding, on_close=self.close,
                      title="Connect a booking site"),
                gap=24,
            ),
            all=24,
        )

    def body(self):
        if self.loading:
            return LoadingState("Loading booking sites...")
        elif self.error != "":
            return ErrorState(self.error,
                              Button("Try again", variant="outline-gray",
                                     icon="refresh", on_click=self.retry))
        elif self.needs_setup:
            return EmptyState("plug-connected", "StaySync is not set up here yet",
                              "Set it up from the Dashboard, or ask an owner.",
                              Button("Go to the Dashboard", variant="outline-gray",
                                     on_click=lambda: self.go("/")))
        elif len(self.room_options) == 0:
            return EmptyState("door", "Add your rooms first",
                              "Each booking site calendar belongs to one room.",
                              Button("Add rooms", variant="outline-gray",
                                     on_click=lambda: self.go("/rooms")))
        elif len(self.rows) == 0:
            return Column(
                EmptyState("plug-connected", "No booking site connected yet",
                           "Connect each room's calendar on every site you list it on.",
                           Button("Connect a site", icon="plus", on_click=self.open_add)),
                self.howto(),
                gap=24,
            )
        else:
            return Column(
                Table(
                    TableHeader(
                        TableCell(title="Room"),
                        TableCell(title="Site"),
                        TableCell(title="Status"),
                        TableCell(title="Paste this link into the site"),
                        TableCell(title=""),
                    ),
                    *[TableRow(
                        TableCell(Text(r["data"].get("room_code", ""), weight="semibold")),
                        TableCell(SourceTag(r["data"]["source"])),
                        TableCell(self.state_tag(r)),
                        TableCell(self.link_cell(r)),
                        TableCell(self.toggle_button(r), align="end"),
                    ) for r in self.rows],
                    search="Search booking sites",
                    sortable=True,
                    footer=Text("StaySync reads every connected calendar every few "
                                "minutes. Sites read StaySync's link on their own "
                                "schedule, usually every hour or two.",
                                variant="caption"),
                ),
                self.howto(),
                gap=24,
            )

    def link_cell(self, row):
        if row["data"].get("export_url", "") != "":
            return Code(row["data"]["export_url"], copyable=True)
        else:
            return Text("StaySync is preparing this link...", variant="muted")

    def state_tag(self, row):
        if row["data"].get("active", True):
            return Tag("Syncing", tone="success", dot=True)
        else:
            return Tag("Paused", tone="neutral", dot=True)

    def toggle_button(self, row):
        if row["data"].get("active", True):
            return Button("Pause", variant="outline-gray", size="sm",
                          on_click=lambda: self.toggle(row))
        else:
            return Button("Resume", variant="outline-gray", size="sm",
                          on_click=lambda: self.toggle(row))

    def howto(self):
        return Container(
            Column(
                Text("Where to find the calendar links", variant="heading"),
                Text("On every site, look for calendar sync, which may be called "
                     "iCal. Copy the site's export link into StaySync, then paste "
                     "StaySync's link into the site's import box. Do this for "
                     "each room.", variant="muted"),
                Accordion(
                    AccordionItem("Airbnb", Text(
                        "Listings > choose the room > Availability > Connect "
                        "calendars (Sync calendars). Copy the Airbnb calendar "
                        "link for StaySync; under Import calendar, paste "
                        "StaySync's link and name it StaySync.")),
                    AccordionItem("Booking.com", Text(
                        "Extranet > Rates & Availability > Sync calendars. "
                        "Choose the room, export the Booking.com link for "
                        "StaySync, then import StaySync's link. Booking.com "
                        "offers calendar sync to some property types only; "
                        "if it is missing, the property connects through a "
                        "channel manager instead.")),
                    AccordionItem("Vrbo", Text(
                        "Calendar > Import & export. Export the Vrbo link for "
                        "StaySync; import StaySync's link.")),
                    AccordionItem("Expedia and Hotels.com", Text(
                        "Both are run from Expedia Partner Central. Where it "
                        "offers calendar sync for a room, connect it as above. "
                        "Hotels with many rooms of one type are often connected "
                        "to Expedia Group only through a certified channel "
                        "manager, which calendar links cannot replace.")),
                    AccordionItem("Any other site", Text(
                        "Any site that exports and imports an .ics calendar "
                        "link works the same way: choose Other site.")),
                ),
                gap=16,
            ),
            variant="card", padding=24,
        )

    def dialog(self):
        if self.new_export != "":
            return Column(
                Notice("neutral", "circle-check",
                       "Connected. StaySync is reading that calendar now."),
                Text("Last step: paste this link into the site's "
                     "import calendar box, so it blocks nights booked elsewhere.",
                     weight="medium"),
                Code(self.new_export, copyable=True),
                Row(Spacer(), Button("Done", on_click=self.close), gap=8),
                gap=16,
            )
        else:
            return Column(
                Container(Notice("critical", "alert-circle", self.form_error),
                          visible=self.form_error != ""),
                self.room_field(),
                Select(options=[
                    {"value": "airbnb", "label": "Airbnb"},
                    {"value": "booking_com", "label": "Booking.com"},
                    {"value": "expedia", "label": "Expedia"},
                    {"value": "hotels_com", "label": "Hotels.com"},
                    {"value": "vrbo", "label": "Vrbo"},
                    {"value": "tripadvisor", "label": "Tripadvisor"},
                    {"value": "google", "label": "Google"},
                    {"value": "other", "label": "Other site"},
                ], value=self.source, on_change=self.set_source,
                    label="Booking site"),
                self.url_field(),
                Row(
                    Spacer(),
                    Button("Cancel", variant="outline-gray", on_click=self.close),
                    self.save_button(),
                    gap=8,
                ),
                gap=16,
            )

    def room_field(self):
        if self.room_error != "":
            return Select(options=self.room_options, value=self.room_key,
                          on_change=self.set_room_key, label="Room", search=True,
                          message=self.room_error, status="error")
        else:
            return Select(options=self.room_options, value=self.room_key,
                          on_change=self.set_room_key, label="Room", search=True)

    def url_field(self):
        if self.url_error != "":
            return Input(TextInput(value=self.import_url, type="url",
                                   on_change=self.set_import_url,
                                   placeholder="https://..."),
                         label="The site's calendar link",
                         message=self.url_error, status="error")
        else:
            return Input(TextInput(value=self.import_url, type="url",
                                   on_change=self.set_import_url,
                                   placeholder="https://..."),
                         label="The site's calendar link",
                         hint="The export link ends in .ics on most sites.")

    def save_button(self):
        if self.saving:
            return Button("Connecting...", disabled=True)
        else:
            return Button("Connect", icon="plug-connected", on_click=self.save)
