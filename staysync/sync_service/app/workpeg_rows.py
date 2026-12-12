"""What a hook call may tell this service: only what Workpeg holds.

A hook call is signed with a key any member of the business could have
enrolled (hook_auth), so its body is never trusted for data. It names the
table and the row that was saved; the service reads that row back from
Workpeg with the saving person's own short-lived token and records what
Workpeg returned. Nobody can therefore do more through this service than
they could already do in the business's tables themselves, and a row of
another business, or of a table that is not StaySync's, is refused.
"""
import re

import requests

from app import config

#: The table namespace each hook route reads, as the peg's set-up names it.
KINDS = {
    "staysync_rooms": "room",
    "staysync_channels": "channel",
    "staysync_reservations": "reservation",
}
IDENT = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TIMEOUT = 8
MAX_CACHED = 5000

# (business, table uuid) -> the table's namespace label. A table's uuid
# never moves between businesses, so the pair is safe to remember.
_namespaces = {}


class NotConfirmed(Exception):
    pass


def _get(url, token):
    try:
        response = requests.get(url, headers={"Authorization": f"Bearer {token}"},
                                timeout=TIMEOUT, allow_redirects=False)
    except requests.RequestException:
        raise NotConfirmed("Workpeg could not be reached to confirm this save.") from None
    if response.status_code != 200:
        raise NotConfirmed("Workpeg did not confirm this save.")
    try:
        body = response.json()
    except ValueError:
        raise NotConfirmed("Workpeg's answer could not be read.") from None
    if not isinstance(body, dict):
        raise NotConfirmed("Workpeg's answer could not be read.")
    return body


def _namespace(business, table, token):
    found = _namespaces.get((business, table))
    if found is None:
        found = str(_get(f"{config.WORKPEG_API}/v1/businesses/{business}/tables/"
                         f"{table}/", token).get("namespace") or "")
        if len(_namespaces) >= MAX_CACHED:
            _namespaces.clear()
        _namespaces[(business, table)] = found
    return found


def saved_row(business, table, row_id, token, kind):
    """The row's data as Workpeg holds it, read as the person who saved it.
    Raises NotConfirmed unless it is a row of this business's StaySync
    table of the given kind."""
    if not token:
        raise NotConfirmed("No Workpeg login came with this save.")
    for value in (business, table, row_id):
        if not IDENT.fullmatch(value):
            raise NotConfirmed("This save does not name a Workpeg row.")
    if KINDS.get(_namespace(business, table, token)) != kind:
        raise NotConfirmed("That table is not StaySync's.")
    row = _get(f"{config.WORKPEG_API}/v1/businesses/{business}/tables/{table}/"
               f"rows/{row_id}/", token)
    if "id" in row and str(row["id"]) != row_id:
        raise NotConfirmed("Workpeg returned a different row.")
    data = row.get("data")
    if not isinstance(data, dict):
        raise NotConfirmed("Workpeg's row has no data.")
    return data
