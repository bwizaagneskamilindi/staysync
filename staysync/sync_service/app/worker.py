"""The listener: reads every booking site's calendar on a timer, records
new, changed and cancelled bookings, and posts them to Workpeg."""
import ipaddress
import logging
import socket
import threading
from urllib.parse import urlsplit

import requests

from app import config, ical, store, workpeg_inbound

log = logging.getLogger("staysync.worker")
MAX_FEED_BYTES = 5 * 1024 * 1024


class FeedError(Exception):
    pass


def check_url(url):
    """Only public https addresses: a feed link must not reach this
    service's own network."""
    parts = urlsplit(url)
    if parts.scheme != "https" and not config.ALLOW_PRIVATE_FEEDS:
        raise FeedError("The calendar link must start with https://.")
    if not parts.hostname:
        raise FeedError("The calendar link has no host.")
    if config.ALLOW_PRIVATE_FEEDS:
        return
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443)
    except OSError:
        raise FeedError(f"Could not find {parts.hostname}.") from None
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise FeedError("The calendar link points at a private address.")


def fetch(url, hops=0):
    check_url(url)
    if hops > 3:
        raise FeedError("The calendar link redirects too many times.")
    try:
        with requests.get(url, timeout=(10, 30), stream=True,
                          allow_redirects=False,
                          headers={"User-Agent": "StaySync-Calendar-Sync/1.0",
                                   "Accept": "text/calendar"}) as response:
            if response.is_redirect:
                target = response.headers.get("location", "")
                check_url(target)
                return fetch(target, hops + 1)
            if response.status_code != 200:
                raise FeedError(f"The site answered {response.status_code}.")
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > MAX_FEED_BYTES:
                    raise FeedError("The calendar is larger than 5 MB.")
                chunks.append(chunk)
    except requests.RequestException as exc:
        raise FeedError(f"Could not read the calendar: {type(exc).__name__}.") from None
    text = b"".join(chunks).decode("utf-8", "replace")
    if "BEGIN:VCALENDAR" not in text:
        raise FeedError("The link did not return an iCal calendar.")
    return text


def sync_channel(db, channel):
    label = store.domain.source_label(channel["source"])
    try:
        events = ical.parse(fetch(channel["import_url"]))
    except FeedError as exc:
        with db.transaction() as tx:
            if store.record_sync(tx, channel, "error", str(exc)):
                room = store.get_room(tx, channel["business"], channel["room_key"])
                code = room["code"] if room else "?"
                store.activity(tx, channel["business"], "sync_error",
                               f"Could not read the {label} calendar for Room "
                               f"{code}: {exc}",
                               {"room_key": channel["room_key"],
                                "source": channel["source"]})
        return None
    with db.transaction() as tx:
        counts = store.ingest(tx, channel, events)
        if store.record_sync(tx, channel, "ok", None) and channel.get("last_status") == "error":
            room = store.get_room(tx, channel["business"], channel["room_key"])
            store.activity(tx, channel["business"], "sync_ok",
                           f"The {label} calendar for Room "
                           f"{room['code'] if room else '?'} is syncing again.",
                           {"room_key": channel["room_key"],
                            "source": channel["source"]})
    return counts


def run_once(db):
    with db.transaction() as tx:
        channels = store.active_channels(tx)
    for channel in channels:
        try:
            sync_channel(db, channel)
        except Exception:
            log.exception("Channel sync failed")
    try:
        workpeg_inbound.push(db)
    except Exception:
        log.exception("Posting to Workpeg failed")


class Worker:
    def __init__(self, db):
        self.db = db
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self.thread.start()

    def _loop(self):
        while True:
            run_once(self.db)
            self.wake.wait(config.POLL_SECONDS)
            self.wake.clear()
