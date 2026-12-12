"""The chrome. Scaffold draws sign-in, the rail, Search, Workpeg AI, the
business switcher, the top bar and the phone layout; this file only fills
its slots. Add a page's NavItem here when you add its Route in main.py."""
from workpeg.ui import (
    Shell, State, Outlet, Container, Row, Expanded, Text, Button, Menu,
    biz_url, color_scheme_choice, set_color_scheme, store,
)
from workpeg.ui.scaffold import Scaffold, NavItem, NavSection, NavFixed


class AppShell(Shell):
    # "light", "dark" or "system": the icon on the appearance button.
    scheme = State("system")

    async def on_mount(self):
        # Use the appearance this person chose last time on this device; with
        # none saved, follow the device's light or dark setting, live.
        # set_color_scheme takes a literal, so each choice is its own branch.
        choice = color_scheme_choice()
        if choice == "dark":
            set_color_scheme("dark")
            self.scheme = "dark"
        elif choice == "light":
            set_color_scheme("light")
            self.scheme = "light"
        else:
            set_color_scheme("system")
            self.scheme = "system"

    def use_light(self):
        set_color_scheme("light", remember=True)
        self.scheme = "light"

    def use_dark(self):
        set_color_scheme("dark", remember=True)
        self.scheme = "dark"

    def use_system(self):
        set_color_scheme("system", remember=True)
        self.scheme = "system"

    def scheme_button(self):
        # The trigger shows the current choice; the Menu opens and closes it.
        if self.scheme == "dark":
            return Button("", icon="moon", variant="ghost-gray",
                          aria_label="Appearance: dark. Change appearance")
        elif self.scheme == "light":
            return Button("", icon="sun", variant="ghost-gray",
                          aria_label="Appearance: light. Change appearance")
        else:
            return Button("", icon="device-desktop", variant="ghost-gray",
                          aria_label="Appearance: match device. Change appearance")

    def build(self):
        return Scaffold(
            NavSection(
                "Front desk",
                NavItem("Reservations", biz_url("/reservations"),
                        icon="clipboard-list"),
                NavItem("Calendar", biz_url("/calendar"),
                        icon="calendar-month"),
            ),
            NavSection(
                "Property",
                NavItem("Set up", biz_url("/setup"), icon="list-check"),
                NavItem("Rooms", biz_url("/rooms"), icon="door"),
                NavItem("Booking sites", biz_url("/channels"),
                        icon="plug-connected"),
            ),
            fixed=NavFixed(NavItem("Dashboard", biz_url("/"),
                                   icon="layout-dashboard")),
            top_nav=Row(
                Expanded(Text(store.page_title, weight="semibold")),
                Menu(
                    self.scheme_button(),
                    Button("Light", icon="sun", variant="ghost-gray",
                           on_click=self.use_light),
                    Button("Dark", icon="moon", variant="ghost-gray",
                           on_click=self.use_dark),
                    Button("Match device", icon="device-desktop",
                           variant="ghost-gray", on_click=self.use_system),
                ),
                gap=8, align="center",
            ),
            # Theme() cannot set the primary button's hover colour, and
            # Pegment's default is near-white in dark mode, which hides our
            # white button text. Use a darker teal on every page instead.
            # Dialogs and popovers open outside this box, so each page sets
            # the same value again on its dialog's content.
            main=Container(Outlet(), style={"--color-brand-primary-hover": "color-mix(in srgb, var(--color-brand-primary) 82%, var(--color-neutral-900))"}),
        )
