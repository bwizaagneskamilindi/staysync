"""Set up your property: the first five minutes of a new business.

Step 1 adds rooms in groups ("six Garden Doubles, numbered 101 to 106")
instead of one at a time. Step 2 connects each room to the booking sites the
property uses, one site at a time, with where to find the site's calendar
link and StaySync's link to paste back as soon as the sync service has made
it. Step 3 says what is done and where to go next. Every step can be left
and come back to: it reads what is already there."""
from workpeg.ui import (
    App, State, Padding, Column, Row, Wrap, Spacer, Expanded, Container, Text,
    Button, Code, Divider, Input, TextInput, Select, Tag, ToggleGroup,
    ToggleButton, Wizard, Step, ConstrainedBox, biz_url, navigate,
    on_table_change, set_title, store, toast, workpeg,
)

from components import EmptyState, ErrorState, LoadingState, Notice, PageHeader

LIMIT = 300
MAX_GROUP = 50


class SetupPage(App):
    rooms_t = State("")
    chan_t = State("")
    loading = State(True)
    error = State("")
    needs_setup = State(False)
    step = State(0)
    room_rows = State([])
    chan_rows = State([])
    # Step 1: groups of rooms still to be created.
    g_name = State("")
    g_type = State("Double")
    g_count = State("1")
    g_first = State("")
    group_error = State("")
    groups = State([])
    planned = State(0)
    creating = State(False)
    # Step 2: one booking site at a time.
    site = State("airbnb")
    site_name = State("Airbnb")
    hint = State("")
    pairs = State([])
    site_connected = State(0)
    all_connected = State(0)
    connecting = State("")
    link = State("")
    link_error = State("")
    saving = State(False)

    async def on_mount(self):
        store.page_title = "Set up your property"
        set_title("Set up your property")
        on_table_change(self.changed)      # register BEFORE the first await
        await self.load()

    async def changed(self, event):
        await self.load()

    async def load(self):
        try:
            if self.rooms_t == "" or self.chan_t == "":
                rooms = await workpeg.get_tables("staysync_rooms")
                chans = await workpeg.get_tables("staysync_channels")
                self.rooms_t = rooms[0]["uuid"] if len(rooms) > 0 else ""
                self.chan_t = chans[0]["uuid"] if len(chans) > 0 else ""
            self.needs_setup = self.rooms_t == "" or self.chan_t == ""
            if not self.needs_setup:
                self.room_rows = await workpeg.get_rows(self.rooms_t, limit=LIMIT)
                self.chan_rows = await workpeg.get_rows(self.chan_t, limit=LIMIT)
                self.derive()
            self.error = ""
        except Exception as e:
            self.error = e.message
        self.loading = False

    def derive(self):
        pairs = []
        connected = 0
        for r in self.room_rows:
            room_id = f"{r['id']}"
            chan = next((c for c in self.chan_rows
                         if c["data"].get("room_key", "") == room_id
                         and c["data"].get("source", "") == self.site), None)
            if chan is not None:
                connected += 1
            pairs.append({
                "room_id": room_id,
                "label": "Room " + r["data"].get("code", "") + " · "
                         + r["data"].get("name", ""),
                "connected": chan is not None,
                "export": (chan["data"].get("export_url", "") or "")
                          if chan is not None else "",
            })
        self.pairs = pairs
        self.site_name = self.site_label(self.site)
        self.hint = self.site_hint()
        self.site_connected = connected
        self.all_connected = len(self.chan_rows)
        total = 0
        for g in self.groups:
            total += len(g["codes"])
        self.planned = total

    async def retry(self):
        self.loading = True
        await self.load()

    def go(self, path):
        navigate(biz_url(path))

    def set_step(self, value):
        # The bar only goes back; forward is the page's own buttons.
        if value < self.step:
            self.step = value

    def to_sites(self):
        self.step = 1

    def to_done(self):
        self.connecting = ""
        self.step = 2

    def back(self):
        if self.step > 0:
            self.connecting = ""
            self.step = self.step - 1

    # ---- Step 1: rooms in groups --------------------------------------------

    def set_g_name(self, value):
        self.g_name = value
        self.group_error = ""

    def set_g_type(self, value):
        self.g_type = value

    def set_g_count(self, value):
        self.g_count = value
        self.group_error = ""

    def set_g_first(self, value):
        self.g_first = value
        self.group_error = ""

    def is_number(self, text):
        return text != "" and all(text[i:i + 1] in "0123456789"
                                  for i in range(len(text)))

    def add_group(self):
        name = self.g_name.strip()
        first = self.g_first.strip()
        count_text = self.g_count.strip()
        if name == "":
            self.group_error = "Name the rooms, for example Garden Double."
            return
        if not self.is_number(count_text) or int(count_text) < 1:
            self.group_error = "Say how many rooms, from 1."
            return
        count = int(count_text)
        if count > MAX_GROUP:
            self.group_error = f"Add at most {MAX_GROUP} rooms at a time."
            return
        if first == "":
            self.group_error = "Give the first room's number, for example 101."
            return
        codes = []
        if count == 1:
            codes = [first]
        elif self.is_number(first):
            start = int(first)
            codes = [f"{start + i}" for i in range(count)]
        else:
            self.group_error = ("Use a number for the first room, like 101, so "
                                "StaySync can number the rest.")
            return
        taken = []
        for r in self.room_rows:
            taken.append(r["data"].get("code", ""))
        for g in self.groups:
            for c in g["codes"]:
                taken.append(c)
        clash = next((c for c in codes if c in taken), None)
        if clash is not None:
            self.group_error = f"Room {clash} is already there. Start from another number."
            return
        groups = [g for g in self.groups]
        groups.append({"name": name, "type": self.g_type, "codes": codes,
                       "summary": f"{count} × {name} ({self.g_type})",
                       "numbers": (codes[0] if count == 1
                                   else codes[0] + " to " + codes[count - 1])})
        self.groups = groups
        self.g_name = ""
        self.g_count = "1"
        self.g_first = ""
        self.group_error = ""
        self.derive()

    def remove_group(self, index):
        self.groups = [self.groups[i] for i in range(len(self.groups)) if i != index]
        self.derive()

    async def create_rooms(self):
        if self.creating or self.rooms_t == "" or len(self.groups) == 0:
            return
        self.creating = True
        try:
            top = self.room_rows[0]["position"] if len(self.room_rows) > 0 else 0
            rows = []
            for g in self.groups:
                for c in g["codes"]:
                    top += 1000
                    rows.append({"data": {"code": c, "name": g["name"],
                                          "room_type": g["type"], "active": True},
                                 "position": top})
            await workpeg.add_rows(self.rooms_t, rows)
            toast(f"{len(rows)} rooms added", kind="success")
            self.groups = []
            await self.load()
            self.step = 1
        except Exception as e:
            self.group_error = e.message
        self.creating = False

    # ---- Step 2: booking sites ----------------------------------------------

    def site_label(self, source):
        if source == "airbnb":
            return "Airbnb"
        elif source == "booking_com":
            return "Booking.com"
        elif source == "expedia":
            return "Expedia"
        elif source == "hotels_com":
            return "Hotels.com"
        else:
            return "Vrbo"

    def set_site(self, value):
        self.site = value
        self.connecting = ""
        self.derive()

    def start_connect(self, room_id):
        self.connecting = room_id
        self.link = ""
        self.link_error = ""

    def cancel_connect(self):
        if not self.saving:
            self.connecting = ""

    def set_link(self, value):
        self.link = value
        self.link_error = ""

    def url_problem(self, url):
        if url == "":
            return "Paste the calendar link you copied from the site."
        if url[0:8].lower() != "https://":
            return "The link must start with https://."
        if len(url) > 2000:
            return "That link is too long to be a calendar link."
        if " " in url:
            return "A link has no spaces. Copy it again from the site."
        same = next((c for c in self.chan_rows
                     if c["data"].get("import_url", "").strip() == url), None)
        if same is not None:
            return ("This calendar is already connected, to room "
                    + same["data"].get("room_code", "") + ".")
        return ""

    async def save_link(self):
        if self.saving or self.chan_t == "" or self.connecting == "":
            return
        url = self.link.strip()
        self.link_error = self.url_problem(url)
        if self.link_error != "":
            return
        room = next((r for r in self.room_rows
                     if f"{r['id']}" == self.connecting), None)
        self.saving = True
        try:
            top = self.chan_rows[0]["position"] if len(self.chan_rows) > 0 else 0
            await workpeg.add_row(self.chan_t, {
                "data": {"room_key": self.connecting,
                         "room_code": room["data"].get("code", "") if room is not None else "",
                         "source": self.site, "import_url": url, "active": True},
                "position": top + 1000,
            })
            self.connecting = ""
            toast("Connected. StaySync's link for " + self.site_label(self.site)
                  + " appears here in a moment.", kind="success")
            await self.load()
        except Exception as e:
            self.link_error = e.message
        self.saving = False

    # ---- Pieces -------------------------------------------------------------

    def build(self):
        return Padding(
            ConstrainedBox(
                Column(
                    PageHeader("Set up your property",
                               "Add your rooms once, then connect each one to "
                               "the booking sites you use.",
                               Button("Dashboard", variant="outline-gray",
                                      on_click=lambda: self.go("/"))),
                    self.body(),
                    gap=24,
                ),
                max_width=880,
            ),
            all=24,
        )

    def body(self):
        if self.loading:
            return LoadingState("Loading your property...")
        elif self.error != "":
            return ErrorState(self.error,
                              Button("Try again", variant="outline-gray",
                                     icon="refresh", on_click=self.retry))
        elif self.needs_setup:
            return EmptyState(
                "building-skyscraper", "StaySync is not set up here yet",
                "Press Set up StaySync on the dashboard first, or ask an owner "
                "if you expected to see it already.",
                Button("Go to the dashboard", on_click=lambda: self.go("/")))
        else:
            return Wizard(
                Step("Rooms", self.rooms_step()),
                Step("Booking sites", self.sites_step(), optional=True),
                Step("Done", self.done_step()),
                value=self.step, on_change=self.set_step,
            )

    def rooms_step(self):
        return Column(
            Text("Add rooms in groups of the same kind. StaySync numbers them "
                 "for you.", variant="muted"),
            Text(f"{len(self.room_rows)} rooms are already set up.",
                 variant="caption", visible=len(self.room_rows) > 0),
            Container(
                Column(
                    Text("Add a group of rooms", variant="heading"),
                    Wrap(
                        Container(Input(TextInput(value=self.g_name,
                                                  on_change=self.set_g_name,
                                                  placeholder="Garden Double"),
                                        label="Room name"),
                                  width=260, style={"@compact": {"width": "100%"}}),
                        Container(Select(options=[
                            {"value": "Single", "label": "Single"},
                            {"value": "Double", "label": "Double"},
                            {"value": "Twin", "label": "Twin"},
                            {"value": "Queen", "label": "Queen"},
                            {"value": "King", "label": "King"},
                            {"value": "Suite", "label": "Suite"},
                            {"value": "Family", "label": "Family"},
                            {"value": "Dorm", "label": "Dorm"},
                        ], value=self.g_type, on_change=self.set_g_type,
                            label="Type"),
                                  width=160, style={"@compact": {"width": "100%"}}),
                        Container(Input(TextInput(value=self.g_count,
                                                  on_change=self.set_g_count,
                                                  type="number"),
                                        label="How many"),
                                  width=120, style={"@compact": {"width": "100%"}}),
                        Container(Input(TextInput(value=self.g_first,
                                                  on_change=self.set_g_first,
                                                  placeholder="101"),
                                        label="First room number"),
                                  width=160, style={"@compact": {"width": "100%"}}),
                        spacing=16, run_spacing=16,
                    ),
                    Container(Notice("critical", "alert-circle", self.group_error),
                              visible=self.group_error != ""),
                    Row(Button("Add to the list", variant="outline-gray",
                               icon="plus", on_click=self.add_group)),
                    gap=16,
                ),
                variant="card", padding=24,
            ),
            Container(
                Column(
                    Text("Rooms to add", variant="heading"),
                    *[Row(
                        Expanded(Column(Text(self.groups[i]["summary"], weight="medium"),
                                        Text("Rooms " + self.groups[i]["numbers"],
                                             variant="muted"),
                                        gap=4)),
                        Button("", icon="x", variant="ghost-gray",
                               aria_label="Remove " + self.groups[i]["summary"],
                               on_click=lambda: self.remove_group(i)),
                        gap=16, align="center",
                    ) for i in range(len(self.groups))],
                    gap=16,
                ),
                variant="card", padding=24, visible=len(self.groups) > 0,
            ),
            Row(
                Button("My rooms are all in", variant="outline-gray",
                       on_click=self.to_sites, visible=len(self.room_rows) > 0),
                Spacer(),
                self.create_button(),
                gap=8,
            ),
            gap=24,
        )

    def create_button(self):
        if self.creating:
            return Button("Adding rooms...", disabled=True)
        elif len(self.groups) == 0:
            return Button("Add rooms", disabled=True, icon="arrow-right",
                          icon_position="right")
        else:
            return Button(f"Add {self.planned} rooms", icon="arrow-right",
                          icon_position="right", on_click=self.create_rooms)

    def sites_step(self):
        return Column(
            Text("Connect each room to every site it is listed on, one site at a "
                 "time. You can skip a site and come back later.", variant="muted"),
            ToggleGroup(
                ToggleButton(Text("Airbnb"), value="airbnb"),
                ToggleButton(Text("Booking.com"), value="booking_com"),
                ToggleButton(Text("Expedia"), value="expedia"),
                ToggleButton(Text("Hotels.com"), value="hotels_com"),
                ToggleButton(Text("Vrbo"), value="vrbo"),
                value=self.site, on_change=self.set_site, label="Booking site",
            ),
            Notice("neutral", "info-circle", self.hint),
            Text(f"{self.site_connected} of {len(self.pairs)} rooms connected to  "
                 + self.site_name + ".", weight="medium"),
            Container(
                Column(*[self.pair_row(p) for p in self.pairs], gap=16),
                variant="card", padding=24,
            ),
            Row(Button("Back", variant="outline-gray", on_click=self.back),
                Spacer(),
                Button("Continue", icon="arrow-right", icon_position="right",
                       on_click=self.to_done),
                gap=8),
            gap=24,
        )

    def site_hint(self):
        if self.site == "airbnb":
            return ("On Airbnb: Listings, choose the room, Availability, Connect "
                    "calendars. Copy Airbnb's link and paste it here; then paste "
                    "StaySync's link into Import calendar.")
        elif self.site == "booking_com":
            return ("On Booking.com: Extranet, Rates & Availability, Sync "
                    "calendars. Export Booking.com's link for the room and paste it "
                    "here; then import StaySync's link there.")
        elif self.site == "vrbo":
            return ("On Vrbo: Calendar, Import & export. Export Vrbo's link and "
                    "paste it here; then import StaySync's link there.")
        else:
            return ("In Expedia Partner Central (which also runs Hotels.com), use "
                    "calendar sync where it is offered for the room: paste the "
                    "site's link here, then import StaySync's link there.")

    def pair_row(self, p):
        if p["room_id"] == self.connecting:
            return Column(
                Text(p["label"], weight="medium"),
                self.link_input(),
                Row(Spacer(),
                    Button("Cancel", variant="outline-gray", size="sm",
                           on_click=self.cancel_connect),
                    self.save_button(), gap=8),
                gap=8,
            )
        elif p["connected"]:
            return Column(
                Row(Expanded(Text(p["label"], weight="medium")),
                    Tag("Connected", tone="success", dot=True),
                    gap=8, align="center"),
                self.export_link(p["export"]),
                gap=8,
            )
        else:
            return Row(
                Expanded(Text(p["label"], weight="medium")),
                Button("Connect", variant="outline-gray", size="sm", icon="link",
                       on_click=lambda: self.start_connect(p["room_id"])),
                gap=8, align="center",
            )

    def link_input(self):
        if self.link_error != "":
            return Input(TextInput(value=self.link, on_change=self.set_link,
                                   placeholder="https://..."),
                         label="The site's calendar link for this room",
                         message=self.link_error, status="error")
        else:
            return Input(TextInput(value=self.link, on_change=self.set_link,
                                   placeholder="https://..."),
                         label="The site's calendar link for this room",
                         hint="The export link ends in .ics on most sites.")

    def save_button(self):
        if self.saving:
            return Button("Connecting...", disabled=True, size="sm")
        else:
            return Button("Connect", size="sm", on_click=self.save_link)

    def export_link(self, url):
        if url != "":
            return Column(
                Text("Paste this into the site's import calendar:", variant="caption"),
                Code(url, copyable=True),
                gap=4,
            )
        else:
            return Text("StaySync is preparing its link for this site...",
                        variant="caption")

    def done_step(self):
        return Column(
            EmptyState(
                "circle-check", "Your property is set up",
                f"{len(self.room_rows)} rooms, with {self.all_connected} booking "
                "site calendars connected. StaySync now blocks a room on every "
                "other site as soon as it is booked on one.",
                Row(Button("Go to the dashboard", on_click=lambda: self.go("/")),
                    Button("Open the calendar", variant="outline-gray",
                           on_click=lambda: self.go("/calendar")),
                    gap=8),
            ),
            Row(Button("Back", variant="outline-gray", on_click=self.back)),
            gap=24,
        )
