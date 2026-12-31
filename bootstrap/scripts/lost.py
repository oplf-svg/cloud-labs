"""Whether an event of GitHub's was lost: the finished runs that GitHub has, against the runs that a cloud's store has.

`once` compares two numbers of the same store, so a delivery that never got into it is invisible there, and GitHub does not send
again by itself what failed. So each morning's look also asks GitHub's public API which runs of cloud-labs finished, and looks for
each in the cloud's store. A run is right when the store has it with the same attempt and as completed, or with a newer attempt.

Not looked at: a run that finished less than an hour ago (its delivery may be on its way) or more than 30 days ago, and one made
before the cloud's `since` in bootstrap/accepted-losses.json. Nor a stranger's run that nobody has allowed to start: GitHub calls it
completed, with action_required. An attempt that is there under `accepted`, with its reason, is not missing; a later one is.

Printed are numbers only, how many and which: the runs of a public repo are public. No body, no address: the job log is public.
"""

import datetime
import json
import pathlib
import re
import time
import urllib.error

FILE = pathlib.Path(__file__).resolve().parents[1] / "accepted-losses.json"
OWNER = "oplf-svg"
FRESH = datetime.timedelta(hours=1)
WINDOW = datetime.timedelta(days=30)
# GitHub filters by the day a run was made. A run can be started again for 30 days and then wait 30 days for a person's yes.
BACK = datetime.timedelta(days=95)
WEEK = 7
# What GitHub gives at most to one question, and on one page of it.
MOST, PAGE = 1000, 100
TRIES, APART = 3, 10


class Lost(Exception):
    """Runs are missing, or nobody could tell. The message holds only fixed words and numbers of runs."""


def moment(text):
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", str(text)):
        raise ValueError("not a moment")
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def accepted(cloud, file=FILE):
    """(the first moment that counts, {run: the last attempt whose loss is accepted}). Each has its reason in the file."""
    try:
        part = json.loads(file.read_text())[cloud]
        if set(part) != {"since", "accepted"}:
            raise ValueError
        runs = {}
        for entry in part["accepted"]:
            if set(entry) != {"run", "attempt", "why"} or any(type(entry[name]) is not int or entry[name] < 1 for name in ("run", "attempt")) or entry["run"] in runs \
                    or not isinstance(entry["why"], str) or len(entry["why"].strip()) < 10:
                raise ValueError
            runs[entry["run"]] = entry["attempt"]
        return moment(part["since"]), runs
    except (OSError, ValueError, KeyError, TypeError) as problem:
        raise Lost("Whether events were lost could not be checked: accepted-losses.json is not as it should be.") from problem


def patient(fetch, sleep):
    """The same question again when the network or GitHub's server failed: one bad moment in a morning is not a lost event. A
    refusal is not asked again."""
    def ask(path):
        for left in reversed(range(TRIES)):
            try:
                return fetch(path)
            except OSError as problem:
                if not left or (isinstance(problem, urllib.error.HTTPError) and problem.code < 500):
                    raise
                sleep(APART)
    return ask


def asked(repo, first, last, fetch):
    """Every run made from the day `first` to the day `last`, as GitHub gives them."""
    found, total = {}, None
    for page in range(1, MOST // PAGE + 1):
        answered = fetch(f"/repos/{OWNER}/{repo}/actions/runs?created={first}..{last}&per_page={PAGE}&page={page}")
        if total is None:
            total = answered["total_count"]
            if total > MOST and first < last:
                middle = first + (last - first) // 2
                return asked(repo, first, middle, fetch) | asked(repo, middle + datetime.timedelta(days=1), last, fetch)
        found |= {run["id"]: run for run in answered["workflow_runs"]}
        if len(found) >= total or not answered["workflow_runs"]:
            break
    if len(found) < total:
        raise Lost(f"Whether events were lost could not be checked: GitHub gave {len(found)} runs of {total}.")
    return found


def finished(repo, since, now, fetch):
    """The runs that have to be in the store: {"run", "attempt", "created", "updated", "fork"} of each, by number."""
    first, today, found = max(since, now - BACK).date(), now.date(), {}
    while first <= today:
        last = min(first + datetime.timedelta(days=WEEK - 1), today)
        found |= asked(repo, first, last, fetch)
        first = last + datetime.timedelta(days=1)
    if not found:
        raise Lost("Whether events were lost could not be checked: GitHub named no run at all.")
    right = []
    for number, run in sorted(found.items()):
        if run["status"] != "completed" or run["conclusion"] == "action_required" or moment(run["created_at"]) < since or not now - WINDOW <= moment(run["updated_at"]) <= now - FRESH:
            continue
        # As the receiver decides it (webhook-platform, src/Platform.Core/Run.cs): without a known origin it counts as a fork's.
        origin = (run.get("head_repository") or {}).get("full_name")
        right.append({"run": number, "attempt": run["run_attempt"], "created": run["created_at"], "updated": moment(run["updated_at"]), "fork": origin != f"{OWNER}/{repo}"})
    return right


def is_stored(run, stored):
    attempt, status = stored.get(run["run"], (0, ""))
    return attempt > run["attempt"] or (attempt == run["attempt"] and status == "completed")


def check(cloud, stored, repo, fetch, safe=(), now=None, file=FILE, sleep=time.sleep, tell=None):
    """Says the numbers, and raises Lost if a run is missing or if it could not be told. `stored` reads the store and gives
    ({run: (attempt, status)}, could): could(run) says whether the store would show that run at all; None means it shows every one.
    safe: the errors of `stored` whose own words may be printed.
    tell: given [(run, attempt)] of the runs that are proven missing (resend.py). Where it says True, the job proof follows and judges
    them (proof.py): then a loss is named and not red here, and True is given back."""
    since, allowed = accepted(cloud, file)
    try:
        runs = finished(repo, since, now or datetime.datetime.now(datetime.timezone.utc), patient(fetch, sleep))
    except Lost:
        raise
    except Exception as problem:
        raise Lost(f"Whether events were lost could not be checked: GitHub did not say its runs ({type(problem).__name__}).") from problem
    try:
        there, could = stored()
    except Lost:
        raise
    except safe as problem:
        raise Lost(f"Whether events were lost could not be checked: {problem}") from problem
    except Exception as problem:
        raise Lost(f"Whether events were lost could not be checked: the store could not be read ({type(problem).__name__}).") from problem
    absent = [run for run in runs if not is_stored(run, there)]
    unseen = [run for run in absent if could and not could(run)]
    waived = [run for run in absent if run not in unseen and run["attempt"] <= allowed.get(run["run"], 0)]
    missing = [run["run"] for run in absent if run not in unseen and run not in waived]
    print(f"lost: runs at GitHub {len(runs)}, stored {len(runs) - len(absent)}, missing {len(missing)}"
          + (f", not seen {len(unseen)}" if could else "") + (f", accepted {len(waived)}" if waived else ""), flush=True)
    passed = False
    if missing and tell:
        try:
            passed = tell([(run["run"], run["attempt"]) for run in absent if run["run"] in missing]) is True
        except Exception as problem:
            # The loss is said whatever happens here.
            print(f"lost: the missing runs could not be passed on ({type(problem).__name__}).", flush=True)
    if missing and passed:
        print(f"lost: {len(missing)} not in the store, passed on to be asked for again: {', '.join(map(str, missing))}. "
              "The job proof says whether they arrived.", flush=True)
        return True
    if missing:
        raise Lost(f"Events were lost. Finished runs of GitHub's that are not in the store: {', '.join(map(str, missing))}.")


def every(steps, kinds):
    """Runs every step, also after one that stopped, and gives one line for each reason: so none hides another."""
    lines = []
    for step in steps:
        try:
            step()
        except (Lost, *kinds) as problem:
            lines.append(f"Stopped. {problem}")
        except Exception as problem:
            # Not the problem itself: it could quote a command, an address or an answer.
            lines.append(f"Stopped by {type(problem).__name__}.")
    return lines
