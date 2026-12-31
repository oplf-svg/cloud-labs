"""The claim `once` on Azure, as the look sees it: whether the job job-live-once counted it lately, and whether the count held.

The database takes only Azure's own addresses, and the look runs on GitHub. So the count runs beside the database, in the job
JOB, every morning before the look (live/infra/apps.tf). The job is webhook-platform's own program (`Platform.Worker.dll once`,
db/once.sql there): signed in as the role id-live-look, which may read only inbox (feed, state, body) and runs (repository,
run_id, seen), it counts for each run the worker's `seen` against the done deliveries of GitHub's feeds about it, writes
`runs checked N, seen==stored N, mismatches N` to its log in Azure, and ends with 1 on any mismatch and, depending on the image, when
it found no run to check.

The look only reads the job's runs (its identity reads configuration, never logs or data): red when the newest finished run did
not succeed, or is older than HOURS hours, so that a job that stopped running cannot look like one that holds. A job that is not
there, or has no run that ended, is red too, and so is a list of runs that Azure does not give readably: what nobody counted
must not pass as held. The numbers stay in Azure's log, which the look may not read.

The look cannot tell an empty database from a mismatch, so a failed or old count stops a deploy too. After an empty or restored
database: once the first run has arrived, start the job by hand (Azure portal, Run now), or wait for the next morning. Only where
nothing can have been counted yet, with no job or no run of it that ended (NotYet), does the look before a deploy go on
(deploy.py, count_before_a_deploy): else there could be no first deploy. The morning's look is red then too.

A second job, LOST_JOB, is read the same way, by the look that the clock starts and by no other: webhook-platform's program
`lost` (`Platform.Worker.dll lost`), which compares GitHub's finished runs with the database. It ends with 1 when a run is
missing and also when it could not tell, and the look cannot see which. It is a job of its own, so that a lost event never turns
`once` red: the look before a deploy reads `once`, and a lost event must not block the deploy that may repair it. Its Failed stays
until its next morning, also when what it missed has arrived since. It is over sooner only where the receiver's list itself shows that
nothing is left that it could have missed (covered).
"""

import datetime
import time

import lost
import proof

JOB = "job-live-once"
LOST_JOB = "job-live-lost"
HOURS = 26
# What Azure says of a run that has ended. Running and Processing ones are not looked at yet.
ENDED = {"Succeeded", "Failed", "Stopped", "Degraded", "Unknown"}


class Broken(Exception):
    """`once` does not hold, or nobody counted it lately. The message holds no value of Azure's."""


class Failed(lost.Lost):
    """The newest ended run of LOST_JOB did not succeed. It may be over: covered says."""


class NotYet(Broken):
    """There is no job, or no run of it that ended, as before the first deploy and right after it: nothing can have been counted."""


def moment(text):
    """Azure's time, as UTC. None if there is none or it cannot be read."""
    try:
        found = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return found.astimezone(datetime.timezone.utc) if found.tzinfo else None


def said(when):
    return when.strftime("%Y-%m-%d %H:%M UTC")


def newest(azure, group, version, name, what, broken, none=None):
    """(when, status) of the job's newest run that has ended. Raises as ended does."""
    return ended(azure, group, version, name, what, broken, none)[-1]


def ended(azure, group, version, name, what, broken, none=None):
    """(when, status) of the job's runs that have ended, the newest last. Raises broken(why) if there is none that can be believed, and
    none(why), where given, if there is no job or no run of it that ended."""
    none = none or broken
    path = f"{group}/providers/Microsoft.App/jobs/{name}"
    job = azure("GET", path, version, what=f"read the job {what}", missing=True)
    if job is None:
        raise none(f"there is no job {name}.")
    answered = azure("GET", f"{path}/executions", version, what=f"read the runs of the job {what}", missing=True)
    listed = answered.get("value") if isinstance(answered, dict) else None
    # Only a list that was really read may say that no run ended: that lets a first deploy through (NotYet).
    if not isinstance(listed, list) or (not listed and answered.get("nextLink")) or not all(
            isinstance(run, dict) and isinstance(run.get("properties"), dict) and isinstance(run["properties"].get("status"), str) for run in listed):
        raise broken("Azure did not give a readable list of the job's runs.")
    over = sorted(
        ((moment(run["properties"].get("startTime")), run["properties"]["status"]) for run in listed if run["properties"]["status"] in ENDED),
        key=lambda pair: pair[0] or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc),
    )
    if not over:
        raise none("the job has no run that ended.")
    if over[-1][0] is None:
        raise broken("Azure gave the newest run of the job no time.")
    return over


def check(azure, group, version, now=None):
    """Reads the job and its runs, says what the newest ended one says, and is red if it failed or is too old, or if there is no
    job or no run that ended."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    when, status = newest(azure, group, version, JOB, "once", lambda why: Broken(f"once was not counted: {why}"),
                          none=lambda why: NotYet(f"once was not counted: {why}"))
    print(f"once: the job counted at {said(when)}: {status}. Its three numbers are in its log in Azure.", flush=True)
    if when <= now - datetime.timedelta(hours=HOURS):
        raise Broken(f"once was not counted: the newest run of the job is older than {HOURS} hours.")
    if status != "Succeeded":
        raise Broken(f"once was not counted, or does not hold: the job's newest run says {status}. It fails on a mismatch and, depending on its image, where it found no run. Its log in Azure says which. After an empty or restored database: once the first run has arrived, start {JOB} by hand (Azure portal, Run now), or wait for its run at 07:08 UTC.")


def looked_for_lost(azure, group, version, now=None):
    """The same for the job that looks for lost events. Raises lost.Lost, whose first words the watcher knows."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    nobody = "Whether events were lost could not be checked"
    when, status = newest(azure, group, version, LOST_JOB, "lost", lambda why: lost.Lost(f"{nobody}: {why}"))
    print(f"lost: the job {LOST_JOB} looked at {said(when)}: {status}. Its numbers are in its log in Azure.", flush=True)
    if when <= now - datetime.timedelta(hours=HOURS):
        raise lost.Lost(f"{nobody}: the newest run of the job {LOST_JOB} is older than {HOURS} hours.")
    if status != "Succeeded":
        raise Failed(f"{nobody}, or some were: the newest run of the job {LOST_JOB} says {status}. Its log in Azure says which.")


def covered(azure, group, version, stored, repo, fetch, now=None, sleep=time.sleep):
    """Whether a Failed of LOST_JOB is over. The job's last success has seen every run that had ended before it, by the job's own
    rules. So it is over only if every run that ended since, an hour earlier to be sure, is in the receiver's list. A run that the
    list would not show, and no success to start from, is not over. Nor one of a job that did not succeed more than proof.MOST times
    within proof.DAYS days: that comes too often to be settled alone. It takes as given that what the table held at that success is
    still there. stored: as for lost.check."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    jobs = ended(azure, group, version, LOST_JOB, "lost", lost.Lost)
    ran = [when for when, status in jobs if status == "Succeeded" and when]
    failures = [when for when, status in jobs if status != "Succeeded" and when and when >= now - datetime.timedelta(days=proof.DAYS)]
    if not ran or len(failures) > proof.MOST:
        return False
    since, allowed = lost.accepted("azure")
    runs = lost.finished(repo, since, now, lost.patient(fetch, sleep))
    there, _ = stored()
    after = max(ran) - lost.FRESH
    return all(lost.is_stored(run, there) or run["attempt"] <= allowed.get(run["run"], 0) for run in runs if run["updated"] >= after)
