"""Proves that what was lost has arrived, after GitHub was asked to send it again. The job proof of each live workflow runs this.

The morning's look finds runs that GitHub has and the store has not (lost.py), and the job resend asks for them (resend.py). Only
where the workflow says that the job proof follows (PROOF) does the look leave such a loss to it, and is not red for it. proof then
reads the store until each of those runs is in it, with that attempt or a newer one, or until the wait is over. It asks about each
run by its number: a run that the store no longer shows is not proven. It is red when one did not arrive, when that could not be
told, or when a loss comes on more mornings than MOST in DAYS days, counted from GitHub's own list of the workflow's runs. A loss that
is healed is said here, counted and named.

It only reads: the store, as the look does, and GitHub's runs. Printed are fixed words and numbers of runs: the job log is public.
"""

import datetime
import re

import lost
import resend

FOLLOWS = "follows"
# How often the store is read, and the seconds in between: five minutes in all. Only after resend ended well, else once.
READS, APART = 6, 60
# A loss on more mornings than this, in this many days, is not settled alone: something is wrong that a resend does not mend.
DAYS, MOST = 7, 2
UNKNOWN = "Whether events were lost could not be checked"


def teller(env, tell):
    """For lost.check: what tells the job resend (tell), which also says True where the job proof follows this look."""
    if tell is None or env.get("PROOF") != FOLLOWS or env.get("GITHUB_EVENT_NAME") != "schedule":
        return tell

    def passed_on(missing):
        tell(missing)
        say(env, len(missing))
        return True

    return passed_on


def say(env, count):
    """How many the morning's look passed on, also none: where the job proof follows it."""
    if env.get("PROOF") == FOLLOWS and env.get("GITHUB_EVENT_NAME") == "schedule" and env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"passed={int(count)}\n")


def nothing(env):
    """Whether the look said that it passed nothing on."""
    return env.get("PASSED") == "0" and not env.get("MISSING")


def listed(text):
    """[(run, attempt)] of such a text, or a lost.Lost."""
    found = [tuple(map(int, one.split(":"))) for one in text.split(" ")] if resend.MISSING.fullmatch(text) else []
    if not found or len({run for run, _ in found}) != len(found):
        raise lost.Lost(f"{UNKNOWN}: the list of missing runs is not as it should be.")
    return found


def passed(env):
    """[(run, attempt)] that the look passed on: as many as it said. Raises lost.Lost else."""
    count = env.get("PASSED", "")
    if not re.fullmatch(r"[1-9]\d{0,5}", count):
        raise lost.Lost(f"{UNKNOWN}: the look did not say how many it passed on.")
    missing = listed(env.get("MISSING", ""))
    if len(missing) != int(count):
        raise lost.Lost(f"{UNKNOWN}: the list of missing runs is not as long as the look said.")
    return missing


def arrived(missing, stored, reads, sleep, safe=()):
    """Reads the store until every run of missing is there, at most `reads` times. stored and safe: as for lost.check."""
    left, unread = list(missing), None
    for number in range(reads):
        if number:
            sleep(APART)
        try:
            there, _ = stored()
            unread = None
        except lost.Lost:
            # It has said already why nothing could be told: the receiver is off.
            raise
        except safe as problem:
            unread = str(problem)
        except Exception as problem:
            unread = f"the store could not be read ({type(problem).__name__})."
        else:
            left = [(run, attempt) for run, attempt in left if not lost.is_stored({"run": run, "attempt": attempt}, there)]
        if not left:
            return
    if unread:
        raise lost.Lost(f"{UNKNOWN}: {unread}")
    raise lost.Lost(f"Events were lost. Finished runs of GitHub's that are not in the store: {', '.join(str(run) for run, _ in left)}.")


def mornings(workflow, env, fetch, now):
    """How many earlier morning runs of the workflow in the last DAYS days had a job resend that did something."""
    since = now - datetime.timedelta(days=DAYS)
    base = f"/repos/{lost.OWNER}/cloud-labs/actions"

    def every(path, name):
        answered = fetch(path)
        if len(answered[name]) < answered["total_count"]:
            raise ValueError("not all")
        return answered[name]

    found = 0
    for run in every(f"{base}/workflows/{workflow}.yml/runs?branch=main&event=schedule&created=%3E%3D{since.date()}&per_page=100", "workflow_runs"):
        if str(run["id"]) == env["GITHUB_RUN_ID"] or lost.moment(run["created_at"]) < since:
            continue
        jobs = every(f"{base}/runs/{int(run['id'])}/jobs?filter=all&per_page=100", "jobs")
        found += any(job["name"] == "resend" and job["conclusion"] not in (None, "skipped") for job in jobs)
    return found


def settled(runs):
    """Names the runs of a red proof that is not about their being missing: the repair reads them from it (repair.py, named)."""
    return f"Runs whose loss is not settled: {', '.join(map(str, runs))}."


def judge(workflow, env, stored, fetch, now, sleep, safe=(), also=None):
    """The whole proof. also(): what else has to hold before the loss is called healed. Raises lost.Lost.

    A run that the job resend says was answered `not stored` stays red also when it is here now: the receiver was up and could not
    keep it, which is a fault of ours and not of a stop. The repair looks at it then."""
    missing = passed(env)
    could_not = listed(env["UNKEPT"]) if env.get("UNKEPT") else []
    unkept = [run for run, attempt in missing if (run, attempt) in could_not]
    try:
        arrived(missing, stored, READS if env.get("RESENT") == "success" else 1, sleep, safe)
        if also:
            also()
    except lost.Lost as problem:
        if not unkept:
            raise
        raise lost.Lost(f"{problem} The receiver had answered not stored. {settled(unkept)}") from problem
    stands = f"Events were lost. All {len(missing)} are in the store now, but"
    if unkept:
        raise lost.Lost(f"{stands} the receiver had answered not stored: the fault may be ours. {settled(unkept)}")
    every = settled([run for run, _ in missing])
    try:
        times = mornings(workflow, env, lost.patient(fetch, sleep), now) + 1
    except Exception as problem:
        raise lost.Lost(f"{stands} how often this happens could not be counted. {every}") from problem
    if times > MOST:
        raise lost.Lost(f"{stands} this is morning {times} with a loss in the last {DAYS} days: more than {MOST} are too often for the software to settle alone. {every}")
    print(f"healed: {len(missing)} lost event{'' if len(missing) == 1 else 's'} {'is' if len(missing) == 1 else 'are'} in the store now: "
          f"{', '.join(str(run) for run, _ in missing)}.")
    print(f"healed: mornings with a loss in the last {DAYS} days, this one included: {times}.", flush=True)
