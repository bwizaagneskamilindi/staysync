"""Integrations: an honest roadmap of booking channels.

No channel adapter is live yet (FRONTEND_HANDOFF.md: vendor adapters,
credentials and provider approval are still to come), so nothing here may
claim a connection, a sync time or activity. When the first adapter and its
status contract exist, each card gains a real state, last sync and errors,
and a room mapping (provider listing -> StaySync room).
"""
from workpeg.ui import (
    App, Padding, Column, Row, Expanded, Container, Icon, Text, Button,
    navigate, biz_url, set_title, store, viewport,
)

from components import ChannelCard, PageHeader


class IntegrationsPage(App):

    async def on_mount(self):
        store.page_title = "Integrations"
        set_title("Integrations")

    def new_reservation(self):
        navigate(biz_url("/reservations?new=1"))

    def booking_com(self):
        return ChannelCard("world", "Booking.com", "Not connected",
                           "Bookings from Booking.com will sync into your "
                           "rooms automatically.")

    def airbnb(self):
        return ChannelCard("home", "Airbnb", "Not connected",
                           "Bookings from Airbnb will sync into your rooms "
                           "automatically.")

    def whatsapp(self):
        return ChannelCard("brand-whatsapp", "WhatsApp", "Coming soon",
                           "WhatsApp guest inquiries will appear as "
                           "reservation drafts for your front desk.")

    def more_sources(self):
        return ChannelCard("puzzle", "More sources", "Coming soon",
                           "Additional booking channels and iCal feeds will "
                           "appear here as they become available.")

    def channels(self):
        # Two equal columns from tablet up; one column on a phone.
        if viewport.compact:
            return Column(self.booking_com(), self.airbnb(), self.whatsapp(),
                          self.more_sources(), gap=16)
        else:
            return Column(
                Row(Expanded(self.booking_com()), Expanded(self.airbnb()),
                    gap=16, align="stretch"),
                Row(Expanded(self.whatsapp()), Expanded(self.more_sources()),
                    gap=16, align="stretch"),
                gap=16,
            )

    def build(self):
        return Padding(Column(
            PageHeader(
                "Integrations",
                "Booking channels that will feed reservations into your rooms.",
                Button("New reservation", icon="plus",
                       on_click=self.new_reservation),
            ),
            Container(
                Row(
                    Icon("info-circle", size=20),
                    Expanded(Column(
                        Text("External channels are not connected yet",
                             weight="semibold"),
                        Text("No booking channels are active in this "
                             "workspace. For now, record phone and WhatsApp "
                             "bookings with New reservation.",
                             variant="muted"),
                        gap=4,
                    )),
                    gap=16, align="start",
                ),
                variant="card", padding=16, role="status",
            ),
            self.channels(),
            gap=24,
        ), all=24)
