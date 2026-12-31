"""Asks GitHub to send again a delivery that did not reach a receiver. Off unless the variable RESEND is exactly `on`.

The morning's look finds the runs that GitHub has and a cloud's store has not (lost.py). GitHub does not send a failed delivery
again by itself, and allows it for 3 days
(https://docs.github.com/en/webhooks/testing-and-troubleshooting-webhooks/redelivering-webhooks). This asks for it, for the runs
that the look proved missing and no others, through the repository webhook's own endpoints
(https://docs.github.com/en/rest/repos/webhooks). It needs a token with the repository permission "Webhooks: write", which
GITHUB_TOKEN cannot have
(https://docs.github.com/en/webhooks/using-webhooks/automatically-redelivering-failed-deliveries-for-a-repository-webhook).

It asks only when everything is clear: exactly one webhook of this cloud, a receiver that took the newest delivery, no time in
GitHub's list that lies ahead, and exactly one delivery of the end of that run and attempt that failed, was never sent again and
is not near 3 days old, with no other delivery of the same end, within an hour of it, that was taken or sent again.

How often: a redelivery keeps its GUID
(https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks: the header X-GitHub-Delivery is the same),
so a delivery that GitHub's list shows as sent again is not asked for; no later attempt of a run asks; and the workflow runs one
such job of a cloud at a time. That is not "once" for certain: if GitHub does not list a resend yet when another morning's run
asks, it is sent twice. A receiver knows a delivery by the SHA-256 of its body, not by its GUID, and answers a repeat with
"already here". GitHub promises the same GUID, not the same body byte for byte.

A question that GitHub answers badly for a moment is asked again (patient.py). The request for a resend never is.

It reads, and asks for a resend. It writes to no store and uses no cloud. Whether a run arrived, the job proof says (proof.py). The
job is green only when GitHub took a request.

Where a failed delivery was answered 503 with our receiver's own `not stored`, that is said too, for the run or for the newest
delivery: the repair (.github/scripts/repair.py) takes it as a sign that the receiver was up and could not keep what it was sent.
It changes nothing in what is asked for.

Printed are fixed words and numbers of runs: the job log is public.
"""

import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import patient

API = "https://api.github.com"
HOME = "oplf-svg/cloud-labs"
# Where each cloud's receiver takes deliveries: the only webhook that its job looks at.
HOSTS = {"azure": ".azurecontainerapps.io", "aws": ".on.aws", "gcp": ".run.app"}
HOOK = "/hooks/github-cloud-labs"
# How many one job asks for at most, and the seconds between two requests. A stop of up to a day has to fit: GitHub had up to
# 171 runs of this repository in one day (30 December 2026), and the look that asks comes once a day. GitHub asks for a second at
# least between two requests that change something, and limits how many come in a minute
# (https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api). The job has 10 minutes.
MOST_ASKED = 200
APART_ASKED = 1
# GitHub's 3 days, and how close to their end nothing is asked any more.
WINDOW = datetime.timedelta(days=3)
MARGIN = datetime.timedelta(hours=1)
# How far the reading goes before it says that it cannot tell: pages of 100 deliveries, and failed deliveries opened.
PAGES = 100
MOST_READ = 400
# A time in GitHub's list that lies further ahead than this runner's clock is not believed.
AHEAD = datetime.timedelta(minutes=5)
# How far from a failed delivery another one of the same end is looked for, and how many of those are opened.
TWINS = datetime.timedelta(hours=1)
MOST_TWINS = 400
MISSING = re.compile(r"[1-9]\d{0,18}:[1-9]\d{0,3}(?: [1-9]\d{0,18}:[1-9]\d{0,3})*")


class Unclear(Exception):
    """Nothing more is asked. The message holds fixed words only."""


def teller(env):
    """For lost.check's `tell`: writes the missing runs for the job that asks. None unless RESEND is on: then nothing changes."""
    if env.get("RESEND") != "on" or not env.get("GITHUB_OUTPUT"):
        return None

    def tell(missing):
        # Numbers only, made before the file is opened: nothing else can add a line to it.
        line = "missing=" + " ".join(f"{int(run)}:{int(attempt)}" for run, attempt in missing) + "\n"
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(line)

    return tell


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **more):
        return None


def answered(method, url, headers):
    try:
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, method=method, headers=headers), timeout=30) as response:
            return response.status, {key.lower(): value for key, value in response.headers.items()}, response.read()
    except urllib.error.HTTPError as problem:
        return patient.answer(problem.headers, problem.code, {}, b"")


class Webhooks:
    """The four questions this may ask GitHub about the repo's webhooks, and nothing else."""

    def __init__(self, token, send, patience):
        self.token, self.send, self.patience = token, send, patience

    def call(self, method, path, wanted):
        def once():
            return self.send(method, f"{API}/repos/{HOME}/hooks{path}", {
                "Accept": "application/vnd.github+json", "Authorization": f"Bearer {self.token}", "User-Agent": "cloud-labs-resend", "X-GitHub-Api-Version": "2022-11-28"})

        # Only a question is asked again. A request for a resend whose answer is bad or lost may have been taken: never twice.
        status, headers, body = self.patience(once, lambda answer: answer[0]) if method == "GET" else once()
        if status != wanted:
            raise Unclear(f"GitHub answered {int(status)}.")
        return headers, body

    def hooks(self):
        return json.loads(self.call("GET", "?per_page=100", 200)[1])

    def page(self, hook, cursor):
        headers, body = self.call("GET", f"/{hook}/deliveries?per_page=100" + (f"&cursor={urllib.parse.quote(cursor, safe='')}" if cursor else ""), 200)
        link = headers.get("link", "")
        further = re.search(r'<([^<>]*)>;\s*rel="next"', link)
        if not further:
            if 'rel="next"' in link:
                raise Unclear("GitHub's next page cannot be told.")
            return json.loads(body), None
        # Only the cursor is taken from GitHub's link, never the address.
        cursor = urllib.parse.parse_qs(urllib.parse.urlsplit(further[1]).query).get("cursor")
        if not cursor:
            raise Unclear("GitHub's next page cannot be told.")
        return json.loads(body), cursor[0]

    def delivery(self, hook, number):
        return json.loads(self.call("GET", f"/{hook}/deliveries/{number}", 200)[1])

    def again(self, hook, number):
        self.call("POST", f"/{hook}/deliveries/{number}/attempts", 202)


def moment(text):
    found = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if not found.tzinfo:
        raise ValueError("no zone")
    return found


def hook_of(cloud, listed):
    if not isinstance(listed, list) or len(listed) >= 100:
        raise Unclear("the list of webhooks cannot be read.")
    mine = []
    for hook in listed:
        address = urllib.parse.urlsplit(hook["config"].get("url", ""))
        if hook["active"] is True and address.scheme == "https" and (address.hostname or "").endswith(HOSTS[cloud]) and address.path == HOOK:
            mine.append(hook["id"])
    if len(mine) != 1 or type(mine[0]) is not int:
        raise Unclear("there is not exactly one active webhook for this receiver.")
    return mine[0]


def deliveries(webhooks, hook, since, now):
    """Every delivery back to `since`, newest first as GitHub gives them."""
    found, cursor = [], None
    for _ in range(PAGES):
        page, cursor = webhooks.page(hook, cursor)
        for one in page:
            if not (type(one["id"]) is int and type(one["status_code"]) is int and type(one["redelivery"]) is bool and isinstance(one["guid"], str)):
                raise Unclear("GitHub's list of deliveries is not as it should be.")
            one["at"] = moment(one["delivered_at"])
            if one["at"] > now + AHEAD:
                raise Unclear("GitHub's list has a delivery from a time that has not come.")
        found += page
        if not cursor or (page and all(one["at"] < since for one in page)):
            return found
    raise Unclear("there are more deliveries than can be read.")


def taken(one):
    return 200 <= one["status_code"] < 300


def grouped(found):
    """The entries of each GUID."""
    groups = {}
    for one in found:
        groups.setdefault(one["guid"], []).append(one)
    return list(groups.values())


def ends(one):
    return one.get("event") == "workflow_run" and one.get("action") == "completed"


def sendable(found, since):
    """The deliveries of a run's end that may still be asked for: failed, never sent again, and young enough. Oldest first."""
    # A GUID that is there twice was sent again, whatever its entries say.
    right = [group[0] for group in grouped(found) if len(group) == 1 and not group[0]["redelivery"] and not taken(group[0])]
    return sorted((one for one in right if ends(one) and one["at"] > since), key=lambda one: one["at"])


def not_stored(one, said):
    """Whether the receiver answered this delivery with its own `not stored`: that status and exactly that body."""
    try:
        body = said["response"]["payload"]
        if isinstance(body, str):
            body = json.loads(body)
        return one["status_code"] == 503 and body == {"result": "not stored"}
    except (KeyError, TypeError, ValueError, RecursionError):
        return False


def carried(webhooks, hook, one, unkept=None):
    """(run, attempt) whose end this delivery told of, or None. unkept: gets the number of a delivery that was not stored."""
    said = webhooks.delivery(hook, one["id"])
    if unkept is not None and not_stored(one, said):
        unkept.add(one["id"])
    if said["guid"] != one["guid"]:
        raise Unclear("GitHub answered about another delivery.")
    payload = said["request"]["payload"]
    if payload["action"] != "completed" or payload["repository"]["full_name"] != HOME:
        return None
    return payload["workflow_run"]["id"], payload["workflow_run"]["run_attempt"]


def twins(found, one):
    """Other deliveries of a run's end, close to this one in time, that were taken or sent again: any may be of the same end."""
    return [group[0] for group in grouped(found)
            if group[0]["guid"] != one["guid"] and ends(group[0]) and any(abs(other["at"] - one["at"]) <= TWINS for other in group)
            and (len(group) > 1 or group[0]["redelivery"] or taken(group[0]))]


def say_newest(webhooks, hook, found):
    """Says so if the newest delivery was not stored. Whatever goes wrong here, the job stops in the words it would have used."""
    try:
        newest = max(found, key=lambda one: one["at"])
        if newest["status_code"] == 503 and not_stored(newest, webhooks.delivery(hook, newest["id"])):
            print("resend: the receiver answered the newest delivery: not stored.", flush=True)
    except Exception:
        pass


def ask(cloud, missing, webhooks, now, sleep):
    """missing: [(run, attempt)]. Asks for at most MOST_ASKED of them, and says what it does."""
    since = now - WINDOW + MARGIN
    hook = hook_of(cloud, webhooks.hooks())
    found = deliveries(webhooks, hook, since, now)
    if not found or not taken(max(found, key=lambda one: one["at"])):
        say_newest(webhooks, hook, found)
        raise Unclear("the receiver did not take the newest delivery, so it may be down.")
    failed = sendable(found, since)
    if len(failed) > MOST_READ:
        raise Unclear("there are too many failed deliveries to tell which is which.")
    unkept = set()
    told = [(carried(webhooks, hook, one, unkept), one) for one in failed]

    def not_asked(run, attempt):
        print(f"resend: run {run}, attempt {attempt}: not asked. GitHub shows not exactly one failed delivery of its end that was "
              "never sent again and is younger than 3 days, with no other that was taken or sent again.", flush=True)

    matched = []
    for run, attempt in missing:
        those = [one for what, one in told if what == (run, attempt)]
        if any(one["id"] in unkept for one in those):
            print(f"resend: run {run}, attempt {attempt}: the receiver answered not stored.", flush=True)
        if len(those) == 1:
            matched.append((those[0], run, attempt))
        else:
            not_asked(run, attempt)
    matched.sort(key=lambda entry: entry[0]["at"])
    chosen, others, left = [], {}, 0
    for one, run, attempt in matched:
        if len(chosen) == MOST_ASKED:
            left += 1
            continue
        for other in twins(found, one):
            if other["id"] not in others:
                if len(others) == MOST_TWINS:
                    raise Unclear("there are too many deliveries to tell which is which.")
                others[other["id"]] = carried(webhooks, hook, other)
            if others[other["id"]] == (run, attempt):
                not_asked(run, attempt)
                break
        else:
            chosen.append((one, run, attempt))
    if not chosen:
        # Not green: green says that GitHub took a request, and the watcher closes what it said about resend on it.
        raise Unclear("no missing run has a delivery that can be asked for.")
    for place, (one, run, attempt) in enumerate(chosen):
        if place:
            sleep(APART_ASKED)
        # Said first: a request whose answer is lost may have been taken. It is never made twice.
        print(f"resend: asking GitHub to send the delivery of run {run}, attempt {attempt}, again.", flush=True)
        webhooks.again(hook, one["id"])
    print(f"resend: GitHub took {len(chosen)} request{'' if len(chosen) == 1 else 's'}." + (
        f" {left} more are not asked for now. Some may run out of GitHub's 3 days before they are asked for: a person has to look." if left else ""))


def main(argv=None, env=os.environ, send=answered, now=None, patience=None, sleep=time.sleep):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cloud", choices=HOSTS)
    cloud = parser.parse_args(argv).cloud
    if env.get("RESEND") != "on":
        print("resend: off.")
        return 0
    try:
        if env.get("GITHUB_RUN_ATTEMPT", "1") != "1":
            raise Unclear("this is a later attempt of the run.")
        text = env.get("MISSING", "")
        missing = [tuple(map(int, one.split(":"))) for one in text.split(" ")] if MISSING.fullmatch(text) else []
        if not missing or len({run for run, _ in missing}) != len(missing):
            raise Unclear("the list of missing runs is not as it should be.")
        if not env.get("HOOKS_TOKEN"):
            raise Unclear("there is no token.")
        ask(cloud, missing, Webhooks(env["HOOKS_TOKEN"], send, patience or patient.Patience()), now or datetime.datetime.now(datetime.timezone.utc), sleep)
    except Unclear as problem:
        print(f"resend: nothing more is asked: {problem}")
        return 1
    except Exception as problem:
        # Not the problem itself: it could quote an address or an answer.
        print(f"resend: nothing more is asked: stopped by {type(problem).__name__}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
