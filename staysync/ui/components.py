"""Reusable pieces every page draws its states with.

A group of widgets used twice becomes a Component here, so a page never
copies a style dict. Each one is built from the SDK's own widgets, variants
and tokens: change the look by changing a variant, not by adding style=.
"""
from workpeg.ui import (
    Component, Center, Column, Container, Expanded, Icon, Row, Spinner, Tag,
    Text,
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
