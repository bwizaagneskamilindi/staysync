"""Reusable pieces every page draws its states with.

A group of widgets used twice becomes a Component here, so a page never
copies a style dict. Each one is built from the SDK's own widgets, variants
and tokens: change the look by changing a variant, not by adding style=.
"""
from workpeg.ui import (
    Button, Component, Center, Column, Container, Divider, Expanded, Icon,
    Row, Spacer, Spinner, Tag, Text,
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
                    Text(self.title, variant="heading"),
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


class StatusTag(Component):
    """A customer's status as a labelled, toned Tag.

    Tag(tone=) takes a literal, so each status is its own branch.
    """

    def __init__(self, status):
        self.status = status

    def build(self):
        if self.status == "active":
            return Tag("Active", tone="success", dot=True)
        elif self.status == "churned":
            return Tag("Churned", tone="neutral", dot=True)
        else:
            return Tag("Lead", tone="info", dot=True)


class BookingStatusTag(Component):
    """Booking and room states use labels specific to this workflow."""

    def __init__(self, status):
        self.status = status

    def build(self):
        if self.status == "confirmed":
            return Tag("Confirmed", tone="success", dot=True)
        elif self.status == "cancelled":
            return Tag("Cancelled", tone="neutral", dot=True)
        elif self.status == "active":
            return Tag("Active", tone="success", dot=True)
        else:
            return Tag("Inactive", tone="neutral", dot=True)


class ReservationStatusTag(Component):
    """A reservation's status. Pending, confirmed and checked in hold the
    room; cancelled does not. A status a future connector sends that we do
    not know yet is still shown, as plain neutral text."""

    def __init__(self, status):
        self.status = status

    def build(self):
        if self.status == "pending":
            return Tag("Pending", tone="warning", dot=True)
        elif self.status == "confirmed":
            return Tag("Confirmed", tone="success", dot=True)
        elif self.status == "checked_in":
            return Tag("Checked in", tone="info", dot=True)
        elif self.status == "cancelled":
            return Tag("Cancelled", tone="neutral", dot=True)
        else:
            return Tag(self.status, tone="neutral")


class SourceTag(Component):
    """Where a reservation came from. Unknown sources from future
    connectors show their own name with a neutral icon."""

    def __init__(self, source):
        self.source = source

    def build(self):
        if self.source == "phone":
            return Tag("Phone", icon="phone", fill="outline")
        elif self.source == "whatsapp":
            return Tag("WhatsApp", icon="brand-whatsapp", fill="outline")
        elif self.source == "walk_in":
            return Tag("Walk-in", icon="door", fill="outline")
        elif self.source == "booking_com":
            return Tag("Booking.com", icon="world", fill="outline")
        elif self.source == "airbnb":
            return Tag("Airbnb", icon="world", fill="outline")
        else:
            return Tag(self.source, icon="world", fill="outline")


class Notice(Component):
    """An inline message inside a form or panel, coloured only by tokens.
    tone is "critical" or "neutral". role="status" lets screen readers
    announce it."""

    def __init__(self, tone, icon, message):
        self.tone = tone
        self.icon = icon
        self.message = message

    def build(self):
        if self.tone == "neutral":
            return Container(
                Row(
                    Icon(self.icon, size=20),
                    Expanded(Text(self.message, variant="muted")),
                    gap=8, align="start",
                ),
                role="status", padding=16,
                style={
                    "background": "var(--color-surface-sunken)",
                    "border": "1px solid var(--color-border-subtle)",
                    "borderRadius": "var(--radius)",
                },
            )
        else:
            return Container(
                Row(
                    Icon(self.icon, size=20),
                    Expanded(Text(self.message)),
                    gap=8, align="start",
                ),
                role="status", padding=16,
                style={
                    "background": "var(--color-critical-bg)",
                    "border": "1px solid var(--color-critical-border)",
                    "borderRadius": "var(--radius)",
                    "color": "var(--color-critical-text)",
                },
            )


class ChannelCard(Component):
    """One booking channel and what it will do. The Connect button stays
    disabled until that channel's adapter is live."""

    def __init__(self, icon, name, status, detail):
        self.icon = icon
        self.name = name
        self.status = status
        self.detail = detail

    def build(self):
        return Container(
            Column(
                Row(
                    # The channel's icon on a small sunken tile.
                    Container(
                        Icon(self.icon, size=20),
                        padding=8,
                        style={"background": "var(--color-surface-sunken)",
                               "border": "1px solid var(--color-border-subtle)",
                               "borderRadius": "var(--radius)"},
                    ),
                    Expanded(Text(self.name, variant="heading")),
                    Tag(self.status, tone="neutral"),
                    gap=16, align="center",
                ),
                Text(self.detail, variant="muted"),
                Divider(),
                Row(
                    Spacer(),
                    Button("Connect", variant="outline-gray", size="sm",
                           disabled=True,
                           aria_label="Connect " + self.name
                           + " (not available yet)"),
                    gap=8, align="center",
                ),
                gap=16,
            ),
            variant="card", padding=24,
        )
