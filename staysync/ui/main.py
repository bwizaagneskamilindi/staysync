"""The peg's Router: every route, the app-wide Store and the brand.

The bare "/" sends the person into a business; every real page sits under
the /b/[business_id] shell, so it renders inside the Scaffold. Read AGENTS.md
(beside this file, or one folder up in a peg with a function) before changing
anything.
"""
from workpeg.ui import (
    App, Router, Route, Shell, State, Store, Padding, Button, Authenticated,
    Theme, cookie, navigate, reload, workpeg,
)

from app_shell import AppShell
from components import EmptyState, ErrorState, LoadingState
from pages.home import HomePage
from pages.customers import CustomersPage
from pages.customer import CustomerPage
from pages.not_found import NotFoundPage
from pages.rooms import RoomsPage
from pages.calendar import CalendarPage
from pages.integrations import IntegrationsPage
from pages.reservations import ReservationsPage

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
    # page_title is written by each page and shown in the Scaffold's top bar. The prefill_* and open_reservation
    # values carry a hand-off from Calendar/Rooms to the Reservations page;
    # Reservations reads and clears them on arrival.
    store = Store(business="", page_title="", prefill_room="",
                  prefill_check_in="", open_reservation="")
    # StaySync brand, from the Stitch design. A Theme value is used in light
    # and dark alike, so only brand values are set here: teal with white text
    # passes contrast on both. Page, surface and border colours stay
    # Pegment's own, which already follow dark mode.
    fonts = ["https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap"]
    theme = Theme(primary="#0F766E", primary_fg="#FFFFFF", radius="8px",
                  font="'Inter', sans-serif")
    routes = [
        Route("/", Landing),
        Shell(AppShell, "/b/[business_id]", [
            Route("/", HomePage),
            Route("/reservations", ReservationsPage),
            Route("/calendar", CalendarPage),
            Route("/rooms", RoomsPage),
            Route("/integrations", IntegrationsPage),
            # Old links to the former Bookings page land on Rooms.
            Route("/bookings", RoomsPage),
            Route("/customers", CustomersPage),
            Route("/customers/[customer_id]", CustomerPage),
        ]),
    ]
    not_found = NotFoundPage
