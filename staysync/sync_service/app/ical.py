"""Read and write the iCal calendars booking sites exchange.

Airbnb, Booking.com, Vrbo, Expedia and most other sites publish a room's
calendar as an .ics link and import other calendars the same way. Their
feeds carry all-day VEVENTs: DTSTART is the first night, DTEND the
check-out day. Only the subset those feeds use is handled here.
"""
from datetime import date, datetime, timedelta, timezone

MAX_EVENTS = 5000


def _unfold(text):
    # RFC 5545: a line that starts with a space or tab continues the last.
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _unescape(value):
    return (value.replace("\\n", "\n").replace("\\N", "\n")
            .replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\"))


def _to_day(value):
    """A DTSTART/DTEND value as an ISO date, or None.

    Accepts DATE (20270112) and DATE-TIME (20270112T150000[Z]); a timed
    value is reduced to its calendar day, which is how sites mean it."""
    value = value.strip()
    if len(value) < 8 or not value[:8].isdigit():
        return None
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:8])).isoformat()
    except ValueError:
        return None


def parse(text):
    """Events in a calendar as dicts: uid, check_in, check_out, summary,
    description, cancelled. Events without dates are skipped."""
    events = []
    current = None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            current = {}
            continue
        if line == "END:VEVENT":
            if current is not None:
                event = _finish(current)
                if event is not None:
                    events.append(event)
                    if len(events) >= MAX_EVENTS:
                        break
            current = None
            continue
        if current is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        name = head.split(";", 1)[0].upper()
        if name in ("UID", "DTSTART", "DTEND", "SUMMARY", "DESCRIPTION",
                    "STATUS", "DURATION"):
            current[name] = value
    return events


def _finish(raw):
    check_in = _to_day(raw.get("DTSTART", ""))
    if check_in is None:
        return None
    check_out = _to_day(raw.get("DTEND", ""))
    if check_out is None or check_out <= check_in:
        # A one-day all-day event may have no DTEND: it blocks one night.
        check_out = (date.fromisoformat(check_in) + timedelta(days=1)).isoformat()
    uid = raw.get("UID", "").strip()
    if not uid:
        # No UID: the dates are the identity, as some feeds do.
        uid = f"{check_in}/{check_out}"
    return {
        "uid": uid[:500],
        "check_in": check_in,
        "check_out": check_out,
        "summary": _unescape(raw.get("SUMMARY", "")).strip()[:200],
        "description": _unescape(raw.get("DESCRIPTION", "")).strip()[:1000],
        "cancelled": raw.get("STATUS", "").strip().upper() == "CANCELLED",
    }


def _escape(value):
    return (value.replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\n", "\\n"))


def _fold(line):
    # Lines over 75 octets are folded; our lines are ASCII.
    out = []
    while len(line) > 75:
        out.append(line[:75])
        line = " " + line[75:]
    out.append(line)
    return "\r\n".join(out)


def render(name, blocks, now=None):
    """A calendar of busy nights for booking sites to import.

    *blocks* are dicts with uid, check_in and check_out. No guest details
    are written: the feed only says the room is not available."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//StaySync//Availability//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape(name)}",
    ]
    for block in blocks:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{_escape(block['uid'])}",
            f"DTSTAMP:{stamp}",
            "DTSTART;VALUE=DATE:" + block["check_in"].replace("-", ""),
            "DTEND;VALUE=DATE:" + block["check_out"].replace("-", ""),
            "SUMMARY:Not available",
            "TRANSP:OPAQUE",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
