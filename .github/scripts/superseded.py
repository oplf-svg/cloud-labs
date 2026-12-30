#!/usr/bin/env python3
"""Stops what a newer run on main makes pointless: a deploy that has not begun.

  superseded.py look     The last step of every look. Writes newer=true to the job's outputs if a newer run of the same
                         workflow exists that a push to main started, else newer=false, and is green either way: a run that
                         rightly does nothing is no failure. The deploy's `if` skips it on newer=true, so an older run's
                         deploy is never queued: queued, it could wait in front of the newer run (for an approval, where the
                         environment asks for one), or push the newer run's pending job out of their concurrency group. Red only if it cannot tell.
  superseded.py check    The first step of every deploy job, before any sign-in to a cloud. Red, and nothing done, if a newer
                         run exists. Once the look has said newer it never gets here, so red here means something unexpected.
  Both: a run that the clock or a pull request started only looks, and is never held to it (newer=false).
  superseded.py cancel   The only step of the job supersede, in a run that a push to main started. Cancels each older run of
                         the same workflow that a push to main started, in which no job works and a deploy job has yet to
                         begin, read again right before each cancel. It looks twice, the second time 60 seconds later, for a
                         deploy that GitHub listed in the seconds between an older look's check and this run.

The jobs decide, not the run's status. On 30 December 2026 a deploy held its concurrency group for 84 minutes and never got a
runner; the newer runs looked four times and did not find its run listed as waiting, so they did not end it. A deploy job is one
named deploy, deploy-... or release-...; so a run that has deployed and has only its test or its undo to come is left alone.

Why that is safe: cancel only ever picks a run older than its own, and once its own run exists, the older run's deploy stops
itself at check, before it signs in anywhere. So if a person approves an older run at the very second it is cancelled, the
cancel lands in a job that was going to stop anyway. The same holds for a deploy that was approved a moment ago and has no
runner yet, which looks like one that is stuck. A deploy that already applies has a job that works, so it is left alone, and the
concurrency group makes the newer run wait for it. Runs that a person or the clock starts are never cancelled; a deploy that a
person started still stops at check.

It uses GitHub's API with the job's GITHUB_TOKEN only. The log is public, so it prints run numbers and its own words, never what
GitHub answered.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
# A job that is running, or in a state that this script does not know, is never cancelled.
IDLE = {"completed", "waiting", "queued", "pending", "requested"}
# Runs that can deploy. The others only look.
DEPLOYING = {"push", "workflow_dispatch"}
AGAIN = 60


class Stop(Exception):
    """Ends the script red, with these words."""


class GitHub:
    """GitHub's REST API, as this job's token sees it."""

    def __init__(self, token, repository):
        self.token, self.repository = token, repository

    def send(self, method, path):
        request = urllib.request.Request(
            f"{API}/repos/{self.repository}{path}",
            method=method,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "cloud-labs-superseded"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                status, body = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, body = error.code, b""
        except (urllib.error.URLError, TimeoutError, OSError):
            raise Stop("GitHub's API did not answer.") from None
        return status, body

    def get(self, path):
        status, body = self.send("GET", path)
        if status != 200:
            raise Stop(f"GitHub's API said {status} to a question.")
        try:
            return json.loads(body)
        except ValueError:
            raise Stop("GitHub's API answered with something that is not JSON.") from None

    def cancel(self, run_id):
        status, _ = self.send("POST", f"/actions/runs/{run_id}/cancel")
        if status != 202:
            raise Stop(f"GitHub's API said {status} to a cancel.")


def this_run(github, run_id):
    """The workflow, the number and the event of the run that this job is part of."""
    run = github.get(f"/actions/runs/{run_id}")
    try:
        return int(run["workflow_id"]), int(run["run_number"]), str(run["event"])
    except (KeyError, TypeError, ValueError):
        raise Stop("GitHub's API did not say which run this is.") from None


def pushed_to_main(github, workflow):
    """The runs of this workflow that a push to main started, newest first, as GitHub lists them."""
    runs = github.get(f"/actions/workflows/{workflow}/runs?branch=main&event=push&per_page=100")
    if not isinstance(runs, dict) or not isinstance(runs.get("workflow_runs"), list):
        raise Stop("GitHub's API did not list the runs.")
    found = []
    for run in runs["workflow_runs"]:
        try:
            int(run["id"]), int(run["run_number"])
            if (int(run["workflow_id"]), run["head_branch"], run["event"]) == (workflow, "main", "push"):
                found.append(run)
        except (KeyError, TypeError, ValueError):
            raise Stop("GitHub's API listed a run without its id, number, workflow, branch or event.") from None
    return found


def newest(github, run_id):
    """This run's number, and the newest run that a push to main started after it, if any. None for a run that only looks."""
    workflow, number, event = this_run(github, run_id)
    if event not in DEPLOYING:
        print(f"Run {number} only looks. It may go on.")
        return number, None
    newer = sorted(int(run["run_number"]) for run in pushed_to_main(github, workflow) if int(run["run_number"]) > number)
    return number, (newer[-1] if newer else None)


def said(number, newer):
    return f"Run {newer} of this workflow, started by a newer push to main, exists; run {number} does nothing. The newer run deploys at least as much."


def check(github, run_id):
    number, newer = newest(github, run_id)
    if newer:
        raise Stop(said(number, newer))
    print(f"Run {number} is the newest that a push to main started. It may go on.")


def look(github, run_id, output):
    if not output:
        raise Stop("GITHUB_OUTPUT has to be set.")
    number, newer = newest(github, run_id)
    with open(output, "a", encoding="utf-8") as file:
        file.write(f"newer={'true' if newer else 'false'}\n")
    if newer:
        print(said(number, newer) + " Its deploy is skipped.")
    else:
        print(f"Run {number} is the newest that a push to main started, or only looks. Its deploy may go on.")


def cancel(github, run_id, sleep=time.sleep):
    workflow, number, _ = this_run(github, run_id)
    cancelled = cancel_older(github, workflow, number, set())
    sleep(AGAIN)
    cancelled |= cancel_older(github, workflow, number, cancelled)
    print(f"{len(cancelled)} older run(s) cancelled." if cancelled else "No older run was cancelled.")


def deploys(name):
    """Whether this is the name of a job that deploys: one of those whose first step is check."""
    return name == "deploy" or str(name).startswith(("deploy-", "release-"))


def works(job):
    """Whether a job has begun and not ended. A runner or a step says so, whatever its status says."""
    status = job.get("status")
    return status not in IDLE or (status != "completed" and bool(job.get("steps") or job.get("runner_id")))


def cancel_older(github, workflow, number, before):
    """The runs it cancelled. Those of the look before are not asked again: GitHub may need a while to end them."""
    older = sorted((int(run["run_number"]), int(run["id"])) for run in pushed_to_main(github, workflow) if int(run["run_number"]) < number and run.get("status") != "completed")
    cancelled = set()
    for older_number, older_id in older:
        if older_id in before:
            continue
        # Each read just before the cancel, and the jobs last.
        again = github.get(f"/actions/runs/{older_id}")
        if again.get("status") == "completed" or int(again.get("run_number", -1)) != older_number or int(again.get("workflow_id", -1)) != workflow:
            print(f"Run {older_number} is over. Left alone.")
            continue
        jobs = github.get(f"/actions/runs/{older_id}/jobs?filter=latest&per_page=100")
        if not isinstance(jobs, dict) or not isinstance(jobs.get("jobs"), list):
            raise Stop("GitHub's API did not list the jobs.")
        if any(works(job) for job in jobs["jobs"]):
            print(f"Run {older_number} has a job that works. Left alone.")
            continue
        # A job that waits for another is not listed yet, so a run in its first minutes is left alone too: its own look will
        # say newer and skip its deploys.
        if not any(deploys(job.get("name")) and job.get("status") != "completed" for job in jobs["jobs"]):
            print(f"Run {older_number} has no deploy still to begin. Left alone.")
            continue
        github.cancel(older_id)
        cancelled.add(older_id)
        print(f"Run {older_number} cancelled: a deploy of it had not begun, and run {number} is newer.")
    return cancelled


def main(argv, environ, github=None, sleep=time.sleep):
    if len(argv) != 2 or argv[1] not in ("look", "check", "cancel"):
        print("usage: superseded.py look | superseded.py check | superseded.py cancel")
        return 2
    try:
        repository, run_id, token = environ.get("GITHUB_REPOSITORY", ""), environ.get("GITHUB_RUN_ID", ""), environ.get("GITHUB_TOKEN", "")
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repository) or not re.fullmatch(r"[0-9]+", run_id) or not token:
            raise Stop("GITHUB_REPOSITORY, GITHUB_RUN_ID and GITHUB_TOKEN have to be set.")
        github = github or GitHub(token, repository)
        if argv[1] == "look":
            look(github, int(run_id), environ.get("GITHUB_OUTPUT", ""))
        elif argv[1] == "check":
            check(github, int(run_id))
        else:
            cancel(github, int(run_id), sleep)
    except Stop as stop:
        print(f"{stop} Nothing {'more was cancelled' if argv[1] == 'cancel' else 'was done'}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv, os.environ))
