"""The runs that the receiver shows to everyone at /live.json, for bootstrap/scripts/lost.py: which GitHub has and it does not.

The database takes only Azure's own addresses, so a runner of GitHub's cannot read all of it. The public list holds the 50 newest
runs by the moment they were made, then by number, and never one of a fork's pull request (webhook-platform, db/live.sql). An older
run cannot be told from here: it is "not seen", which is never the same as stored.
"""

import http.client
import json
import re

MOST = 50
TRIES, APART = 3, 10
MOMENT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


class Unread(Exception):
    """The list could not be read. The message holds no address and nothing of the answer."""


def answered(address, send, sleep):
    for left in reversed(range(TRIES)):
        try:
            status, _, body = send("GET", f"{address}/live.json", {"Accept": "application/json"})
        except (OSError, http.client.HTTPException):
            status, body = None, b""
        if status == 200:
            return body
        if left:
            sleep(APART)
    raise Unread("the receiver does not show its list.")


def runs(address, send, repository, sleep):
    """({number: (attempt, status)}, could): could(run) says whether the list would show that run."""
    try:
        said = json.loads(answered(address, send, sleep))
        listed = said["runs"]
        found = {one["run"]: (one["attempt"], one["status"]) for one in listed}
        order = [(one["created_at"], one["run"]) for one in listed]
        right = said["repository"] == repository and len(found) == len(listed) <= MOST and order == sorted(order, reverse=True) and all(
            type(one["run"]) is int and type(one["attempt"]) is int and isinstance(one["status"], str) and MOMENT.fullmatch(one["created_at"]) for one in listed)
    except (ValueError, KeyError, TypeError, RecursionError):
        right = False
    if not right:
        raise Unread("the receiver's list is not as it should be.")
    # Fewer than 50: nothing was cut off, so every run would be there.
    oldest = order[-1] if len(order) == MOST else ("", 0)
    return found, lambda run: not run["fork"] and (run["created"], run["run"]) >= oldest
