#!/usr/bin/env python3
"""After a deploy of a receiver: does what GitHub really sends still get in?

  arrived.py start        starts probe.yml, a workflow that does nothing, and writes number=<its number> to the job's outputs
  arrived.py wait CLOUD   waits up to ten minutes until that run stands in the public list of CLOUD's receiver, up to its end
  arrived.py again CLOUD  the same after an undo: whether the version before gets what GitHub sends

GitHub signs and sends the news of that run to every receiver, as it does for any run, so this needs no secret and no identity. The
deploy itself only asks as a stranger: a receiver that turns strangers away and stores nothing would pass there, and not here.

If the run is not there in time, the two other receivers are asked. One that has it shows that GitHub sent it. If none has it, the
trouble may be GitHub's, and going back to an earlier version would repair nothing. A receiver that is off, or that the automatic stop
took off, is no fault of the new version either. In doubt the answer is to call the owner.

If the receiver answered 429 while GitHub's news was due, it was not taking all calls then, and a missing delivery does not show that
the new version is at fault. The test is red, says so, and writes slowed=yes to the job's outputs. It takes two looks in a row at the
start of the wait: a single one, or one that comes later, explains nothing. Only a 429 counts: it is the cloud's own answer, which the
receiver's program does not give.

In a rehearsal of the undo, which only the cloud's own file on main can order (live-aws/live-aws.json, live/live.json), one thing is made
up: what did arrive there is taken for missing. The log says so. The test after the undo makes nothing up, and neither does this script where it is the deploy that fails.

What it cannot see: a loss that happens only under load, or only for other runs. lost.py finds that the next morning. The log is
public, so it prints its own words and the run's number, never an address or what was answered.
"""

import http.client
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
# At the end: no other name there may take the place of one of the caller's.
sys.path.append(str(ROOT / "live" / "deploy"))
import shown  # noqa: E402

# The clouds whose undo can be rehearsed, and the file that orders it.
SETTINGS = {"aws": ROOT / "live-aws" / "live-aws.json", "azure": ROOT / "live" / "live.json"}
RECEIVERS = ROOT / "site" / "packages" / "core" / "data" / "receivers.json"
REPO = "oplf-svg/cloud-labs"
START = f"https://api.github.com/repos/{REPO}/actions/workflows/probe.yml/dispatches"
WAIT, APART = 600, 15

# What a receiver's list says about the run.
DONE, SEEN, ABSENT = "up to its end", "but not its end", "not there"
# And why it says nothing: it is off (Azure and Google answer 404 then, AWS 429), nobody answered, or the answer was wrong.
OFF, SILENT, BROKEN = "off", "silent", "broken"
OFF_ANSWERS = {403, 404, 429}

KEEP, UNDO, CALL = "keep", "undo", "call the owner"


class Stop(Exception):
    """Why it stopped. Never holds a token, an address or anything of an answer."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **more):
        return None


OPEN = urllib.request.build_opener(NoRedirect).open


def send(method, url, headers=None, body=None):
    try:
        with OPEN(urllib.request.Request(url, data=body, method=method, headers=headers or {}), timeout=15) as response:
            return response.status, response.headers, response.read(1_000_000)
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.headers, b""


def start(token, ask=send):
    """The number of the run that GitHub made. Only GitHub's own word for it counts: another run must never be taken for it."""
    headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}", "Content-Type": "application/json",
               "User-Agent": "arrived", "X-GitHub-Api-Version": "2022-11-28"}
    try:
        status, _, body = ask("POST", START, headers, json.dumps({"ref": "main", "return_run_details": True}).encode())
    except (OSError, http.client.HTTPException):
        raise Stop("GitHub did not answer.") from None
    if status != 200:
        raise Stop(f"GitHub said {status}.")
    try:
        number = json.loads(body)["workflow_run_id"]
    except (ValueError, KeyError, TypeError):
        number = None
    if type(number) is not int or number < 1:
        raise Stop("GitHub did not say which run it made.")
    return number


def look(address, run, ask=send):
    """What this receiver's list says about the run now."""
    said = []

    def noted(*args):
        said.append(None)
        answer = ask(*args)
        said[-1] = answer[0]
        return answer
    try:
        found, _ = shown.runs(address, noted, REPO, lambda _: None)
    except shown.Unread:
        return SILENT if said[-1] is None else OFF if said[-1] in OFF_ANSWERS else BROKEN
    if run not in found:
        return ABSENT
    return DONE if found[run][1] == "completed" else SEEN


def rehearsal(cloud, fails=None):
    """The number of the rehearsal of the undo that this commit orders on this cloud, or None. Only for the image that it names, and only
    if it is the one that is asked for: fails is None where the arrival test is told to fail, "deploy" where the deploy is."""
    if cloud not in SETTINGS:
        return None
    settings = json.loads(SETTINGS[cloud].read_text(encoding="utf-8"))
    ordered = settings.get("rehearsal")
    return ordered["number"] if ordered and ordered["digest"] == (settings["image"] or {}).get("digest") and ordered.get("fails") == fails else None


def look_after_deploy(cloud, address, run, ask=send):
    """(what look says, whether that was made up): in a rehearsal what is there counts as missing. Any real trouble stays what it is."""
    found = look(address, run, ask)
    return (ABSENT, True) if found in (DONE, SEEN) and rehearsal(cloud) else (found, False)


def say_rehearsal(cloud):
    """The mark by which the watcher knows that a red job is no real failure (.github/scripts/watch.py): only where something was made up."""
    print(f"This is rehearsal {rehearsal(cloud)} of the undo: what GitHub sent did arrive here, and is taken for missing.", flush=True)


def wait(here, others, sleep=time.sleep, clock=time.monotonic):
    """(here, others): what each said last. here and others are asked by calling them. Ends as soon as the run's end is here."""
    end = clock() + WAIT
    while True:
        found = here()
        if found == DONE:
            return found, []
        if clock() >= end:
            # This one last, so that what arrives in these seconds is not held against it.
            said = [other() for other in others]
            return here(), said
        sleep(APART)


def decide(here, others):
    """What follows, and why."""
    if here == DONE:
        return KEEP, "What GitHub sent arrived, up to the run's end."
    if here == SEEN:
        if others and all(one in (SEEN, ABSENT) for one in others):
            return KEEP, "What GitHub sent arrived. No receiver has heard of the run's end yet."
        return CALL, "The run is there, and its end is not."
    if here == OFF:
        return CALL, "The receiver is off, was stopped, or has no list any more."
    if here == SILENT:
        return CALL, "Nobody answers at the receiver's address."
    if here == BROKEN:
        return CALL, "This receiver's list cannot be read: the new version, or the store behind it, does not work."
    if any(one in (DONE, SEEN) for one in others):
        return UNDO, "What GitHub sent arrived at another receiver, and not here."
    if others and all(one == ABSENT for one in others):
        return CALL, "What GitHub sent arrived at no receiver, so the trouble may be GitHub's."
    return CALL, "What GitHub sent did not arrive here, and the other receivers could not tell more."


# GitHub sends the news of the run within moments. Calls turned away after so many seconds of waiting do not explain that it is missing.
DUE = 120
TURNED_AWAY = "the receiver turned calls away while it was tested, so this does not show whether the new version works."

# What the owner reads after the reason.
THEN = {
    UNDO: "If this deploy changed the receiver, the new version should not stay: a pull request puts the old one back. If it changed nothing, look at this receiver's webhook and its secret.",
    CALL: "This does not show for sure that the new version is at fault.",
}


def main(argv, env, ask=send, sleep=time.sleep, clock=time.monotonic):
    receivers = json.loads(RECEIVERS.read_text(encoding="utf-8"))
    if argv != ["start"] and not (len(argv) == 2 and argv[0] in ("wait", "again") and argv[1] in receivers):
        print("usage: arrived.py start | arrived.py wait|again aws|azure|gcp")
        return 2
    if argv == ["start"]:
        try:
            if not env.get("GITHUB_TOKEN") or not env.get("GITHUB_OUTPUT"):
                raise Stop("GITHUB_TOKEN and GITHUB_OUTPUT have to be set.")
            number = start(env["GITHUB_TOKEN"], ask)
        except Stop as problem:
            print(f"Stopped. The arrival test could not start: {problem} Whether this receiver stores what GitHub sends is not known.")
            return 1
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"number={number}\n")
        print(f"Run {number} of probe.yml started. GitHub sends its news to every receiver.")
        return 0
    if not re.fullmatch(r"[1-9][0-9]{0,18}", env.get("PROBE_RUN", "")):
        print("Stopped. The arrival test did not pass: nobody said which run to wait for.")
        return 1
    run, cloud = int(env["PROBE_RUN"]), argv[1]
    print(f"Waiting for run {run} in the list of the receiver on {cloud}.", flush=True)
    if argv[0] == "wait" and rehearsal(cloud):
        print(f"Rehearsal {rehearsal(cloud)} of the undo is ordered: what arrives here will be taken for missing, for the whole ten minutes.", flush=True)
    made_up, away = False, set()
    looks, began = 0, clock()

    def heard(*args):
        """What this receiver answers, noting an early 429, also one that look() asked past."""
        answered = ask(*args)
        if answered[0] == 429 and clock() - began <= DUE:
            away.add(looks)
        return answered

    def here():
        nonlocal made_up, looks
        looks += 1
        # After an undo nothing is made up any more.
        found, made_up = (look(receivers[cloud], run, ask), False) if argv[0] == "again" else look_after_deploy(cloud, receivers[cloud], run, heard)
        return found
    others = [lambda address=address: look(address, run, ask) for one, address in receivers.items() if one != cloud]
    answer, why = decide(*wait(here, others, sleep, clock))
    if answer == KEEP:
        print(why)
        return 0
    if argv[0] == "again":
        print(f"Stopped. The arrival test after the undo did not pass: {why} Going back did not help, or the fault lies elsewhere. Nothing more is done by itself.")
        return 1
    # One look is no sign yet: it takes two in a row. What a rehearsal made up is not explained by calls that were turned away.
    if any(one + 1 in away for one in away) and not made_up:
        if env.get("GITHUB_OUTPUT"):
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write("slowed=yes\n")
        if answer == UNDO:
            print(f"Stopped. The arrival test did not pass: {TURNED_AWAY} This test undoes nothing itself.")
            return 1
        why += " It also turned calls away while it was tested."
    if made_up and answer == UNDO:
        say_rehearsal(cloud)
    print(f"Stopped. The arrival test did not pass: {why} {THEN[answer]} This test undoes nothing itself. To test again, start the job probe again: this one alone would wait for the same run.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
