"""The claim `once` on Azure, as the look sees it: whether the job job-live-once counted it lately, and whether the count held.

The database takes only Azure's own addresses, and the look runs on GitHub. So the count runs beside the database, in the job
JOB, every morning before the look (live/infra/apps.tf). The job is webhook-platform's own program (`Platform.Worker.dll once`,
db/once.sql there): signed in as the role id-live-look, which may read only inbox (feed, state, body) and runs (repository,
run_id, seen), it counts for each run the worker's `seen` against the done deliveries of GitHub's feeds about it, writes
`runs checked N, seen==stored N, mismatches N` to its log in Azure, and ends with 1 on any mismatch.

The look only reads the job's runs (its identity reads configuration, never logs or data): red when the newest finished run did
not succeed, or is older than HOURS hours, so that a job that stopped running cannot look like one that holds. A job made less
than HOURS hours ago that has not run yet is not red. The numbers stay in Azure's log, which the look may not read.
"""

import datetime

JOB = "job-live-once"
HOURS = 26
# What Azure says of a run that has ended. Running and Processing ones are not looked at yet.
ENDED = {"Succeeded", "Failed", "Stopped", "Degraded", "Unknown"}


class Broken(Exception):
    """`once` does not hold, or nobody counted it lately. The message holds no value of Azure's."""


def moment(text):
    """Azure's time, as UTC. None if there is none or it cannot be read."""
    try:
        found = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return found.astimezone(datetime.timezone.utc) if found.tzinfo else None


def said(when):
    return when.strftime("%Y-%m-%d %H:%M UTC")


def check(azure, group, version, now=None):
    """Reads the job and its runs, says what the newest ended one says, and is red if it failed or is too old."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    path = f"{group}/providers/Microsoft.App/jobs/{JOB}"
    job = azure("GET", path, version, what="read the job once", missing=True)
    if job is None:
        print("once: there is no job yet, so nothing to check.")
        return
    listed = (azure("GET", f"{path}/executions", version, what="read the runs of the job once", missing=True) or {}).get("value") or []
    ended = sorted(
        ((moment((run.get("properties") or {}).get("startTime")), (run.get("properties") or {}).get("status")) for run in listed
         if (run.get("properties") or {}).get("status") in ENDED),
        key=lambda pair: pair[0] or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc),
    )
    too_old = now - datetime.timedelta(hours=HOURS)
    if not ended:
        made = moment((job.get("systemData") or {}).get("createdAt"))
        if made is not None and made > too_old:
            print(f"once: the job was made at {said(made)} and has not counted yet.")
            return
        raise Broken(f"once was not counted: the job has no run that ended in the last {HOURS} hours.")
    when, status = ended[-1]
    if when is None:
        raise Broken("once was not counted: Azure gave the newest run of the job no time.")
    print(f"once: the job counted at {said(when)}: {status}. Its three numbers are in its log in Azure.", flush=True)
    if when <= too_old:
        raise Broken(f"once was not counted: the newest run of the job is older than {HOURS} hours.")
    if status != "Succeeded":
        raise Broken(f"once does not hold, or could not be counted: the job's newest run says {status}. Its log in Azure says which.")
