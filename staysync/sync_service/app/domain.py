"""Booking rules shared by every path into StaySync.

A stay runs from check-in up to, not including, check-out, so one guest can
leave on the morning another arrives. Statuses that hold a room are
OCCUPYING; a cancelled or checked-out stay frees its nights.
"""
from datetime import date

STATUSES = ("confirmed", "checked_in", "checked_out", "cancelled", "conflict")
OCCUPYING = ("confirmed", "checked_in", "conflict")

# Where a booking came from. Channels are booking sites with an iCal link;
# the rest are entered by staff at the front desk.
CHANNEL_SOURCES = {
    "airbnb": "Airbnb",
    "booking_com": "Booking.com",
    "expedia": "Expedia",
    "hotels_com": "Hotels.com",
    "vrbo": "Vrbo",
    "tripadvisor": "Tripadvisor",
    "google": "Google",
    "other": "Other site",
}
DESK_SOURCES = {
    "phone": "Phone",
    "walk_in": "Walk-in",
    "whatsapp": "WhatsApp",
    "email": "Email",
    "website": "Own website",
}


class BookingError(ValueError):
    """A booking that breaks a rule; the message is shown to staff."""


def parse_day(label, value):
    if not isinstance(value, str) or len(value) != 10:
        raise BookingError(f"{label} must be a date like 2027-01-31.")
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise BookingError(f"{label} is not a real date.") from None
    return day


def check_stay(check_in, check_out):
    start = parse_day("Check-in", check_in)
    end = parse_day("Check-out", check_out)
    if end <= start:
        raise BookingError("Check-out must be after check-in.")
    if (end - start).days > 366:
        raise BookingError("A stay can be at most a year long.")
    return start, end


def overlaps(a_in, a_out, b_in, b_out):
    """Half-open ranges of ISO dates; ISO strings compare like dates."""
    return a_in < b_out and b_in < a_out


def covered(check_in, check_out, ranges):
    """True when every night of [check_in, check_out) lies inside one of
    *ranges*, a list of (in, out) ISO pairs."""
    night = date.fromisoformat(check_in)
    end = date.fromisoformat(check_out)
    while night < end:
        day = night.isoformat()
        if not any(r_in <= day < r_out for r_in, r_out in ranges):
            return False
        night = date.fromordinal(night.toordinal() + 1)
    return True


def source_label(source):
    return CHANNEL_SOURCES.get(source) or DESK_SOURCES.get(source) or source
