"""StaySync's Router: every route, the app-wide Store and the brand.

The bare "/" sends the person into a business; every real page sits under
the /b/[business_id] shell, so it renders inside the Scaffold. Read AGENTS.md
(one folder up) before changing anything.
"""
from workpeg.ui import (
    App, Router, Route, Shell, State, Store, Padding, Button, Authenticated,
    Theme, cookie, navigate, reload, workpeg,
)

from app_shell import AppShell
from components import EmptyState, ErrorState, LoadingState
from pages.dashboard import DashboardPage
from pages.reservations import ReservationsPage
from pages.reservation import ReservationPage
from pages.calendar import CalendarPage
from pages.rooms import RoomsPage
from pages.channels import ChannelsPage
from pages.setup import SetupPage
from pages.not_found import NotFoundPage


class Landing(App):
    """The bare "/": open the person's last business, or their first."""

    no_business = State(False)
    error = State("")

    async def on_mount(self):
        cached = cookie.get("cachedBusiness")
        if cached:
            navigate("/b/" + cached)
        else:
            try:
                biz = await workpeg.first_business()
                if biz:
                    navigate("/b/" + biz)
                else:
                    self.no_business = True
            except Exception as e:
                self.error = e.message

    def again(self):
        reload()

    def build(self):
        return Authenticated(self.body())

    def body(self):
        if self.error != "":
            return Padding(
                ErrorState(self.error,
                           Button("Try again", variant="outline-gray",
                                  icon="refresh", on_click=self.again)),
                all=24,
            )
        elif self.no_business:
            return Padding(
                EmptyState("building", "You are not in a business yet",
                           "Ask an owner to add you, then check again.",
                           Button("Check again", variant="outline-gray",
                                  icon="refresh", on_click=self.again)),
                all=24,
            )
        else:
            return LoadingState("Opening your workspace...")


class Main(Router):
    # page_title feeds the Scaffold's top bar; every page writes it.
    # prefill_* carry a booking started on the Calendar: prefill_open asks
    # the Reservations page to open its form, with the chosen room and nights.
    store = Store(business="", page_title="", prefill_open=False,
                  prefill_room="", prefill_check_in="", prefill_check_out="")
    # The StaySync teal, with white text: contrast holds in light and dark.
    theme = Theme(primary="#0F766E", primary_fg="#FFFFFF", radius="8px")
    routes = [
        Route("/", Landing),
        Shell(AppShell, "/b/[business_id]", [
            Route("/", DashboardPage),
            Route("/reservations", ReservationsPage),
            Route("/reservations/[reservation_id]", ReservationPage),
            Route("/calendar", CalendarPage),
            Route("/rooms", RoomsPage),
            Route("/channels", ChannelsPage),
            Route("/setup", SetupPage),
        ]),
    ]
    not_found = NotFoundPage
