"""The made-up messages of a round, and what the receiver has to store for each.

A message is a run of a workflow, in the form of GitHub's news, because that is what the receiver takes. All of it follows from the
round's name and the message's number. So the judge can work out by itself what was sent, and asks nobody. No two rounds have a
message in common: a receiver that is still warm remembers the last ones, and would answer without storing.
"""

import calendar
import hashlib
import hmac
import json
import time

import common

FEED = "github-arena"
REPOSITORY = "oplf-svg/arena"
NAME = "message"
NUMBERS = range(common.LAST_MESSAGE // 2 + 1)  # One every two seconds, from second 0 on.
FORGED = range(900, 920)
TRIAL = 999


def begun(round_):
    """When the round was started, from its name: seconds since 1970."""
    return calendar.timegm(time.strptime(round_[:15], "%Y%m%d-%H%M%S"))


def written(moment):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


def number_of(round_, number):
    return begun(round_) * 1000 + number


def body(round_, number):
    moment = written(begun(round_))
    return json.dumps({
        "action": "completed",
        "workflow_run": {
            "id": number_of(round_, number), "name": NAME, "event": "push", "status": "completed", "conclusion": "success", "run_attempt": 1,
            "created_at": moment, "run_started_at": moment, "updated_at": moment, "node_id": round_, "head_repository": {"full_name": REPOSITORY},
        },
        "repository": {"full_name": REPOSITORY},
    }, separators=(",", ":")).encode()


def sign(secret, sent):
    return "sha256=" + hmac.new(secret, sent, hashlib.sha256).hexdigest()


def headers(round_, number, signature):
    """The id is GitHub's for one delivery. The receiver goes by the fingerprint of the body instead."""
    name = hashlib.sha256(f"{round_} {number}".encode()).hexdigest()
    given = {"content-type": "application/json", "x-github-event": "workflow_run",
             "x-github-delivery": f"{name[:8]}-{name[8:12]}-4{name[13:16]}-8{name[17:20]}-{name[20:32]}"}
    return given | ({"x-hub-signature-256": signature} if signature else {})


def forged(round_, number, secret):
    """One of three kinds: signed with another secret, not signed, or changed after it was signed."""
    sent = body(round_, number)
    kind = number % 3
    if kind == 0:
        return sent, sign(b"somebody-else-" + secret[::-1], sent)
    if kind == 1:
        return sent, None
    return sent + b" ", sign(secret, sent)


def record_key(round_, number):
    return f"r#{REPOSITORY}#{number_of(round_, number)}"


def delivery_key(sent):
    return f"d#{hashlib.sha256(sent).hexdigest()}"


def stored(round_, number):
    """The two items that the receiver has to have written for this message. Only the moment when it came is not known here."""
    moment, run = written(begun(round_)), number_of(round_, number)
    record = {
        "pk": record_key(round_, number), "repository": REPOSITORY, "run": run, "attempt": 1, "workflow": NAME, "event": "push",
        "status": "completed", "conclusion": "success", "created_at": moment, "started_at": moment, "updated_at": moment,
        "rank": f"0001|{moment}|10", "from_fork": False, "shown_pk": REPOSITORY, "shown_sk": f"{moment}|{run:020d}", "seen": 1,
    }
    return record, {"pk": delivery_key(body(round_, number)), "about": record["pk"]}
