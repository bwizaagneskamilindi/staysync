"""The chrome. Scaffold draws sign-in, the rail, Search, Workpeg AI, the
business switcher, the top bar and the phone layout; this file only fills
its slots. Add a page's NavItem here when you add its Route in main.py."""
from workpeg.ui import Shell, Outlet, Text, biz_url, set_color_scheme, store
from workpeg.ui.scaffold import Scaffold, NavItem, NavSection, NavFixed


class AppShell(Shell):

    async def on_mount(self):
        # Follow the device's light or dark setting, live.
        set_color_scheme("system")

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
                NavItem("Rooms", biz_url("/rooms"), icon="door"),
                NavItem("Booking sites", biz_url("/channels"),
                        icon="plug-connected"),
            ),
            fixed=NavFixed(NavItem("Dashboard", biz_url("/"),
                                   icon="layout-dashboard")),
            top_nav=Text(store.page_title, weight="semibold"),
            main=Outlet(),
        )
