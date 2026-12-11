"""Reusable pieces every StaySync page draws with.

Each one is built from the SDK's own widgets, variants and tokens: change
the look by changing a variant, not by adding style=. Tag(tone=) takes a
literal, so every status and source is its own branch.
"""
from workpeg.ui import (
    Button, Component, Center, Column, Container, Expanded, Icon, Row,
    Spinner, Tag, Text,
)


class PageHeader(Component):
    """A page's title, one line under it, and its single action."""

    def __init__(self, title, subtitle, action):
        self.title = title
        self.subtitle = subtitle
        self.action = action

    def build(self):
        return Row(
            Expanded(
                Column(
                    Text(self.title, variant="title", heading=1),
                    Text(self.subtitle, variant="muted"),
                    gap=4,
                ),
            ),
            self.action,
            align="center", gap=16,
        )


class LoadingState(Component):
    """While a page waits for its first answer."""

    def __init__(self, label):
        self.label = label

    def build(self):
        return Center(
            Column(
                Spinner(size=24),
                Text(self.label, variant="muted"),
                gap=16, align="center",
            ),
        )


class EmptyState(Component):
    """Nothing here yet: an icon, a line, a hint and one action."""

    def __init__(self, icon, title, detail, action):
        self.icon = icon
        self.title = title
        self.detail = detail
        self.action = action

    def build(self):
        return Container(
            Column(
                Icon(self.icon, size=32),
                Text(self.title, weight="semibold"),
                Text(self.detail, variant="muted"),
                self.action,
                gap=8, align="center",
            ),
            variant="card", padding=40,
        )


class ErrorState(Component):
    """A read failed: say what the server said and offer a way on."""

    def __init__(self, message, action):
        self.message = message
        self.action = action

    def build(self):
        return Container(
            Column(
                Icon("alert-triangle", size=32),
                Text("Something went wrong", weight="semibold"),
                Text(self.message, tone="danger"),
                self.action,
                gap=8, align="center",
            ),
            variant="card", padding=40,
        )


class StatCard(Component):
    """One number for the front desk, with what it counts."""

    def __init__(self, icon, value, label):
        self.icon = icon
        self.value = value
        self.label = label

    def build(self):
        return Container(
            Row(
                Icon(self.icon, size=24),
                Column(
                    Text(self.value, variant="title"),
                    Text(self.label, variant="muted"),
                    gap=0,
                ),
                gap=16, align="center",
            ),
            variant="card", padding=24, width=220,
            style={"@compact": {"width": "100%"}},
        )


class StatusTag(Component):
    """A reservation's status. Confirmed, checked in and conflict hold the
    room; checked out and cancelled do not."""

    def __init__(self, status):
        self.status = status

    def build(self):
        if self.status == "confirmed":
            return Tag("Confirmed", tone="success", dot=True)
        elif self.status == "checked_in":
            return Tag("Checked in", tone="info", dot=True)
        elif self.status == "checked_out":
            return Tag("Checked out", tone="neutral", dot=True)
        elif self.status == "cancelled":
            return Tag("Cancelled", tone="neutral", fill="outline")
        elif self.status == "conflict":
            return Tag("Double booked", tone="critical", dot=True)
        else:
            return Tag(self.status, tone="neutral")


class SourceTag(Component):
    """Where a booking came from: a booking site or the front desk."""

    def __init__(self, source):
        self.source = source

    def build(self):
        if self.source == "airbnb":
            return Tag("Airbnb", icon="brand-airbnb", fill="outline", tone="rose")
        elif self.source == "booking_com":
            return Tag("Booking.com", icon="world", fill="outline", tone="info")
        elif self.source == "expedia":
            return Tag("Expedia", icon="plane", fill="outline", tone="orange")
        elif self.source == "hotels_com":
            return Tag("Hotels.com", icon="building", fill="outline", tone="critical")
        elif self.source == "vrbo":
            return Tag("Vrbo", icon="home", fill="outline", tone="accent")
        elif self.source == "tripadvisor":
            return Tag("Tripadvisor", icon="world", fill="outline", tone="success")
        elif self.source == "google":
            return Tag("Google", icon="brand-google", fill="outline", tone="purple")
        elif self.source == "phone":
            return Tag("Phone", icon="phone", fill="outline")
        elif self.source == "walk_in":
            return Tag("Walk-in", icon="walk", fill="outline")
        elif self.source == "whatsapp":
            return Tag("WhatsApp", icon="brand-whatsapp", fill="outline")
        elif self.source == "email":
            return Tag("Email", icon="mail", fill="outline")
        elif self.source == "website":
            return Tag("Own website", icon="world-www", fill="outline")
        else:
            return Tag(self.source, icon="world", fill="outline")


class Notice(Component):
    """An inline message in a dialog or panel, announced to screen readers.
    tone is "critical" or "neutral"."""

    def __init__(self, tone, icon, message):
        self.tone = tone
        self.icon = icon
        self.message = message

    def build(self):
        if self.tone == "critical":
            return Container(
                Row(Icon(self.icon, size=20), Expanded(Text(self.message)),
                    gap=8, align="start"),
                role="status", padding=16,
                style={"background": "var(--color-critical-bg)",
                       "border": "1px solid var(--color-critical-border)",
                       "borderRadius": "var(--radius)",
                       "color": "var(--color-critical-text)"},
            )
        else:
            return Container(
                Row(Icon(self.icon, size=20),
                    Expanded(Text(self.message, variant="muted")),
                    gap=8, align="start"),
                role="status", padding=16,
                style={"background": "var(--color-surface-sunken)",
                       "border": "1px solid var(--color-border-subtle)",
                       "borderRadius": "var(--radius)"},
            )
