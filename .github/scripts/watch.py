#!/usr/bin/env python3
"""Looks at what is wrong in cloud-labs, and keeps one GitHub issue open for each problem. watch.yml runs it, twice a day. It also
looks at what went to main in webhook-platform, from here, so that whoever can write there cannot switch that off, whether
the clock still starts its daily check, whether the newest runs on its main are red, and whether the receivers follow its main.

  watch.py look   reads GitHub's own answers, and puts the problems aside for the next job
  watch.py tell   opens, renews and closes the issues, as the App oplf-svg-repair

The two halves run in two jobs. look has a token that can only read. tell holds the App's token, and takes from look only a file of
one strict form. The kind of a problem is decided by the fixed sentences that our own scripts print, never by a model. Nothing of a
log is copied: an issue holds words of this file, names of workflows and jobs, and links to runs.

An issue closes only when the same check ran again and is green, never because time has passed. The job resend runs only when an event
is lost, so the owner may have to close what is about it. One about a change that went to main without the owner's yes is never over
by itself, and is opened again unless the owner closed it. One that a person closed is not opened again for the same run. Nothing reads comments: anybody could write one. An issue that somebody else opened is never read
further than its author.

An issue that stays open gets a comment after 3 days and then every 7 days, so that it does not ring only once. The day of the
newest one stands in the issue's first line.

repair.yml is also started by each issue of the watcher's, and a failed run of those would be seen by nobody, so they are looked at
too. Its issue is of the kind unknown, which repair.py does not answer: a failed repair starts no other.

repair.py puts a label on an issue that it refused for the limit of a day or a month. tell takes it off one issue that is still so
in each run, which starts repair.yml for it again.
"""

import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "bootstrap" / "scripts"))

import packages_judge
import patient

WORKFLOWS = ROOT / ".github" / "workflows"
OWNER, REPO = "oplf-svg", "oplf-svg/cloud-labs"
API = "https://api.github.com"
FILE = "problems.json"

# GitHub starts a daily run late, up to 29.2 hours after the one before (7 to 21 December 2026). A day that was missed is 43 or more.
DAILY, WEEKLY = datetime.timedelta(hours=36), datetime.timedelta(hours=204)
WAITED = datetime.timedelta(hours=24)
# How many runs of one workflow are looked at, from the newest, and how many issues one run may open.
RUNS, NEW, PAGES = 10, 10, 10
# How many of the newest commits of main are looked at each time. That is some days of work, so a run that was missed misses nothing.
COMMITS = 50
# The App that the issues are written as, by number: a name can be given up and taken by somebody else. GitHub can filter a list of
# runs by the name only, and without the filter a stranger's issues could fill the list.
WATCHER, WATCHER_LOGIN = 373231382, "oplf-svg-repair[bot]"
# The workflow that those issues start, and how many of its newest runs are asked for their jobs, to find RUNS that say something.
REPAIR, LOOKED = "repair", 30
# The label of an issue that waits for a try of repair.py.
WAITS = "repair-waits"
# Beside this repository, the ones whose main is looked at too, and from which commit on: what is older was
# merged in other ways, and would be an alarm for ever. No date, since whoever writes a commit can write any.
OTHERS = {"webhook-platform": "eb27ec56a0bb4299fafe5c46738f34299a2cc43e"}
# Their daily check by the clock. GitHub turns a schedule off in a repository without activity, or drops it, and nothing there is
# red then. The days are more than for ours: its clock is the only thing that is looked at, not what it found.
SCHEDULED = {"webhook-platform": "watch.yml"}
SILENT = datetime.timedelta(days=3)
# Their workflows whose red run on main nothing else would tell of, and which runs of each say how it stands.
RED_THERE = {"webhook-platform": {"image.yml": ("push",), "watch.yml": ("schedule", "workflow_dispatch")}}
# The files here that name the image of theirs that each of the three live receivers runs, each with what of theirs it does not
# run: one image holds the programs of all of them. A project that is new there counts for all, until it is named here.
PINS = {"webhook-platform": {
    "live/live.json": r"src/Platform\.(?:Lambda|Google|Receiving|Healer|HealerAws)/.*",
    "live-aws/live-aws.json": r"(?:src/Platform\.(?:Api|Worker|Data|Google|Healer|HealerAws)|db|certificates)/.*",
    "live-gcp/live-gcp.json": r"(?:src/Platform\.(?:Api|Worker|Data|Lambda|Healer|HealerAws)|db|certificates)/.*",
}}
# What of theirs ends up in the image, or decides what it is made of: their Dockerfile and .github/scripts/image.sh say so. Tests,
# documents, workflows and licence texts do not. Nor does their tests.sh: it holds the command that builds the programs, but
# changes mostly for the tests. Nor Directory.Packages.props: it names the packages of every project, and each project's own
# packages.lock.json changes with those that are its.
IN_IMAGE = r"(?:src/(?!.*\.md\Z).+|db/[^/]+\.sql|certificates/.+|Dockerfile|Directory\.Build\.props|global\.json|\.github/scripts/image\.sh)"
# How long a receiver may stay behind, and when an open issue rings again: first and then.
BEHIND = datetime.timedelta(days=3)
FIRST, AGAIN = 3, 7

# Why the job resend asks nothing while nothing of its own is broken (bootstrap/scripts/resend.py). Any other reason, and one that is
# added there later, is a broken resend.
QUIET = (r"(?:the receiver did not take the newest delivery, so it may be down\.|this is a later attempt of the run\."
         r"|there are (?:too many (?:failed )?deliveries to tell which is which|more deliveries than can be read)\."
         r"|no missing run has a delivery that can be asked for\.)")
# What our own scripts print when a check is red, from the start of a line, and what kind of problem that is.
SENTENCES = (
    ("lost-events", r"Stopped\. Events were lost\."),
    ("lost-events", r"Stopped\. Whether events were lost could not be checked"),
    ("once-broken", r"Stopped\. once does not hold"),
    ("once-broken", r"Stopped\. once was not counted"),
    ("live-differs", r"Stopped\. What is live is not what main says"),
    ("undone", r"Stopped\. What main says was undone: "),
    ("undo-failed", r"Stopped\. The undo did not do its work: "),
    ("undo-failed", r"Stopped\. The arrival test after the undo did not pass: "),
    ("not-arrived", r"Stopped\. The arrival test (?:did not pass|could not start): "),
    ("not-restarted", r"Stopped\. Coming back after the stop did not work: "),
    ("rehearsal", r"Stopped\. Rehearsal \d+ of the undo lets this deploy fail here, on purpose\."),
    ("firewall-open", r"Stopped\. The database's firewall is not Azure's services only"),
    ("live-differs", r"What is in the zone is not what main says"),
    ("zone-wrong", r"no-dangling-names: (?:does not hold\.|not checked\.)"),
    ("zone-wrong", r"daily: (?:.* do not all hold\.|not checked\.)"),
    ("zone-wrong", r"The looks could not run: "),
    ("resend-broken", r"resend: nothing more is asked: (?!" + QUIET + ")"),
    # Three that are said elsewhere. The first two: the watcher asks about the packages itself, and the open pull request has its own issue.
    ("package-notice", r"\d+ package versions: [1-9]\d* new,"),
    ("waits-for-owner", r"Stopped\. The import on import/[\d-]+ still waits to be merged or closed\."),
    # The lost event has its issue already, and that says enough while the resend itself works.
    ("not-asked-again", r"resend: nothing more is asked: " + QUIET),
)
# A run that a newer one replaced: its job is red on purpose, and the newer run says how it stands.
REPLACED = r"Run \d+ of this workflow, started by a newer push to main, exists;"
# A rehearsal of the undo (live-aws/live-aws.json, live/live.json) is red on purpose in these two ways, and where the deploy says so itself. Any other red of it is a real one.
REHEARSED, ON_PURPOSE = r"This is rehearsal \d+ of the undo: ", {"not-arrived", "undone"}
# A red job may give several reasons, each on a line that starts so. One that is not known does not hide behind one that is.
REASON = r"Stopped(?:\. | by )"
ELSEWHERE = {"package-notice", "waits-for-owner", "not-asked-again"}
# These are over when the watcher looked and did not find them again; the others when the same job is green.
ASKED = {"did-not-run", "package-notice", "waits-for-owner", "behind-main"}

# The night run opens an issue of its own for every job but this one.
TOLD_BY_ITSELF = {"nightly-destroy": "tell"}

# Each kind: the title, and what it means and what to do.
KINDS = {
    "lost-events": ("{workflow}: events of GitHub's are not in the store",
                    "Finished runs that GitHub has are missing in this cloud's store, or that could not be checked. The run's log names them. "
                    "GitHub sends a delivery again for 3 days only: the stack's README says how. While resend is on, the job resend of the same run says whether GitHub was asked."),
    "resend-broken": ("{workflow}: the job resend could not ask GitHub for a lost delivery",
                      "Its token, the App, its settings, GitHub's answer or the script: the run's log says which. Until it is mended, send what is "
                      "lost again by hand, within 3 days: the stack's README says how."),
    "once-broken": ("{workflow}: the claim once did not pass",
                    "A delivery was not counted exactly once, or nothing was counted (no run, no store, a failed or old job). The run's log says which."),
    "live-differs": ("{workflow}: live is not what main says ({job})",
                     "Something was changed by hand, was switched off, or a deploy has not happened. Look at the run, then start the deploy by hand, or approve it where one still asks."),
    "not-arrived": ("{workflow}: what GitHub sends was not seen to arrive after a deploy ({job})",
                    "After a deploy, a workflow that does nothing is started, and its news has to reach the receiver. It did not, or that could not be "
                    "told. The run's log says which, and whether the new version should stay. While undo is on, the job undo of the same run says what it did. It is over when a later deploy passes the test."),
    "undone": ("{workflow}: a bad release was undone, and main still names it",
               "The deploy brought a version that did not work, and the one before was put back in its place, or should have been. Nothing is deployed until a pull "
               "request changes the image or the settings. The run's log names both versions."),
    "rehearsal": ("{workflow}: a rehearsal of the undo, no real failure ({job})",
                  "The receiver's own file (`live-aws/live-aws.json`, or `live/live.json` on Azure) orders a rehearsal: the arrival test or the deploy is told to fail, and the undo has to go back to the version before. It is "
                  "over when a pull request has taken the rehearsal out again and its deploy is green."),
    "undo-failed": ("{workflow}: going back to the version before did not work ({job})",
                    "A release had to be undone, and that failed or did not help. Nothing more is done by itself: look at the receiver now."),
    "not-restarted": ("{workflow}: coming back after a stop for cost did not work",
                      "It should have been switched on again, or whether it may could not be told, or it is on and does not answer as it "
                      "should. The run's log says which. The morning look is red while it is off. To switch it on by hand: the stack's deploy workflow, step start."),
    "firewall-open": ("{workflow}: the database's firewall lets in more than it has to",
                      "Azure's database for the receiver does not take Azure's own services only. Run the workflow by hand, step start, and look who changed it. If start refuses, the stack's README says what then."),
    "zone-wrong": ("{workflow}: a check of the domain does not hold",
                   "A name points at nothing of ours, or one of the domain's protections is missing, or that could not be checked. The run's log says which."),
    "package-notice": ("site: a new security notice about a package",
                       "OSV names a package version of the site that nobody has looked at. The next build of the site is red until the package "
                       "has a new version, or a person has added the notice to `site/scripts/looked-at.json`."),
    "waits-for-owner": ("{what} waits for you", "It has waited for more than 24 hours. Nothing goes on without your yes or your no."),
    "not-approved": ("{what} went to main without your yes ({job})",
                     "The owner did not approve exactly what was merged, or it came without a pull request at all. If that was not you, somebody holds a key that can write to `main`: "
                     "suspend the Apps in GitHub's settings, look at the change, and undo it. This cannot tell who used the owner's account."),
    "silent-elsewhere": ("The clock of webhook-platform's daily check is silent",
                         "GitHub has not started it for more than 3 days, or it is switched off, so what it looks at is not looked at. Open "
                         "https://github.com/oplf-svg/webhook-platform/actions/workflows/watch.yml, switch it on if it is off. A start by hand runs the check, "
                         "but only a run that the clock started closes this issue."),
    "red-elsewhere": ("{job} is red on main",
                      "The newest finished run of this workflow on main failed. Open the run and read its log. image.yml builds and signs the "
                      "image; watch.yml looks at the night run of cloud-labs and at the .NET that is pinned. It closes after a later run is green."),
    "behind-main": ("The receivers run an older image than main",
                    "A file that ends up in the image changed on webhook-platform's main more than 3 days ago, and a receiver still names an image "
                    "from before. The commit of each stands in `live/live.json`, `live-aws/live-aws.json` and `live-gcp/live-gcp.json`; what came "
                    "since is under https://github.com/oplf-svg/webhook-platform/commits/main. A pull request that names a newer image ends it."),
    "did-not-run": ("{workflow}: the check by the clock did not run",
                    "GitHub has not started it in time, or it is switched off. What it looks at is not looked at now. Start it by hand under Actions."),
    "unknown": ("{workflow}: {job} is red, and no known sentence says why",
                "The watcher does not know this one. Read the log of the run."),
}


class Stop(Exception):
    """Why it stopped. Never holds a token, nor anything of an answer."""


def moment(text):
    """GitHub writes a moment in more than one way: some with parts of a second, some with an offset."""
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)", str(text)):
        raise Stop("GitHub gave a time that is none.")
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def written(when):
    return when.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def said(log):
    """The log's lines as they were printed: each starts with GitHub's time, and may be coloured."""
    return [re.sub(r"\x1b\[[0-9;]*m", "", re.sub(r"\A\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ", "", line)) for line in log.splitlines()]


def reasons(log):
    """The kinds that the log's own lines name."""
    lines = said(log)
    if any(re.match(REPLACED, line) for line in lines):
        return None
    found = {kind for kind, sentence in SENTENCES for line in lines if re.match(sentence, line)}
    if any(re.match(REASON, line) and not any(re.match(sentence, line) for _, sentence in SENTENCES) for line in lines):
        found.add("unknown")
    # A step says one such line when it fails. A second one is a second trouble, which the reason of a quiet resend does not cover.
    if "not-asked-again" in found and sum(line.startswith("##[error]") for line in lines) > 1:
        found.add("unknown")
    if any(re.match(REHEARSED, line) for line in lines):
        found = {"rehearsal" if kind in ON_PURPOSE else kind for kind in found}
    return sorted(found)


def problem(kind, workflow, job="", since="", runs=(), also=(), pull=0, young=False, attempt=1):
    """young: it waits for less than a day. That opens no issue, but keeps one that is open. attempt: of the newest run."""
    return {"kind": kind, "workflow": workflow, "job": job, "since": since, "runs": list(runs), "also": list(also), "pull": pull, "young": young, "attempt": attempt}


def results(name, clock, runs, jobs, log, queued=False):
    """{job: (green, when it ended, first moment and numbers of its red runs in a row, kinds)} from the newest runs of one workflow,
    either those that the clock started or the others. What was skipped, replaced or is not over says nothing. jobs(run) gives the
    jobs of a run, newest attempt first. queued: no run replaces another, each waits its turn."""
    found, done, unsure = {}, set(), set()
    for place, run in enumerate(runs[:RUNS]):
        if run["conclusion"] == "startup_failure":
            entries = [("", "failure", run["updated_at"], 0, True)]
        else:
            entries = [(job["name"], job["conclusion"], job["completed_at"], job["id"], bool(job.get("steps"))) for job in jobs(run)
                       if not (job["name"] == "resend" and job.get("run_attempt", 1) > 1 and job["conclusion"] == "failure" and reasons(log(job["id"])) == ["not-asked-again"])]
            if run["conclusion"] in ("success", "failure"):
                entries.append(("", "success", run["updated_at"], 0, True))  # It could start.
        for job, conclusion, ended, number, began in entries:
            if job in done or conclusion in (None, "skipped", "neutral"):
                continue
            # GitHub calls a job cancelled that ran out of its time, too. One that never began only waited, and one that a newer run
            # follows was replaced. But one that had begun leaves it open how things stand, so nothing older makes it green; an
            # older red still counts.
            if conclusion == "cancelled" and not clock and (not began or place and not queued):
                if began:
                    unsure.add(job)
                continue
            if conclusion == "success":
                if job not in unsure:
                    found.setdefault(job, {"green": True, "ended": ended, "started": run["run_started_at"]})
                done.add(job)
                continue
            # Of the job resend every attempt of a run counts: a later one never asks, so it takes nothing back. Of the newest red run
            # only: what an older one was refused is not said again.
            another = job == "resend" and job in found and found[job]["runs"] == [run["id"]]
            if job not in found or another:
                kinds = reasons(log(number)) if number and conclusion == "failure" else []
                if kinds is None:
                    continue
                if another:
                    found[job]["kinds"] = sorted({*found[job]["kinds"], *(kinds or ["unknown"])})
                    continue
                found[job] = {"green": False, "ended": ended, "kinds": kinds or ["unknown"], "runs": []}
            if run["id"] not in found[job]["runs"]:
                found[job]["runs"].append(run["id"])
            found[job]["since"] = run["created_at"]
        # Every job of it went well: older runs have nothing to add. By the clock the deploys are always left out.
        if run["conclusion"] == "success" and (clock or all(conclusion == "success" for _, conclusion, *_ in entries)):
            break
    return found


def clocks(folder):
    """{name of the workflow's file: how long it may be since the clock started it}, from the files themselves."""
    found = {}
    for path in sorted(folder.glob("*.yml")):
        days = re.findall(r'(?m)^ *- cron: "\S+ \S+ \S+ \S+ (\S+)"', path.read_text(encoding="utf-8"))
        if days:
            found[path.stem] = DAILY if "*" in days else WEEKLY
    return found


def ours(run):
    return (run.get("head_repository") or {}).get("full_name") == REPO


def problems(fetch, log, packages, now, folder=WORKFLOWS):
    """Everything that is wrong now. fetch(path) gives GitHub's answer, log(number) a job's log, packages() whether OSV has news."""
    found, green, looked, base = [], [], ["did-not-run", "waits-for-owner"], f"/repos/{REPO}"

    def jobs(number):
        return fetch(f"{base}/actions/runs/{number}/jobs?per_page=100")["jobs"]

    def attempts(run):
        """The jobs of a run's last attempt, and for the job resend those of the attempts before it as well. A run that was
        started again would else hide what the first attempt was refused."""
        last = jobs(run["id"])
        if run.get("run_attempt", 1) <= 1:
            return last
        every = []
        for page in range(1, PAGES + 1):
            answer = fetch(f"{base}/actions/runs/{run['id']}/jobs?filter=all&per_page=100&page={page}")
            every += answer["jobs"]
            if len(answer["jobs"]) < 100:
                break
        if len(every) < answer["total_count"]:
            raise Stop("GitHub gave fewer jobs of a run than it has.")
        shown = {job["id"] for job in last}
        before = [job for job in every if job["name"] == "resend" and job["id"] not in shown]
        return last + sorted(before, key=lambda job: job["run_attempt"], reverse=True)

    def silent(job):
        """Skipped, not over, cancelled before it began, or read green: an issue that is no error in a receiver gets that far."""
        end = job["conclusion"]
        return end in (None, "skipped") or end == "cancelled" and not job.get("steps") or (job["name"], end) == ("read", "success")

    def speaking(runs):
        """(the newest runs of repair that say something, {run: jobs of its first attempt}). Each job does something in the first
        attempt only. A run whose jobs are all silent takes none of the RUNS places: every issue that the watcher opens starts one."""
        kept, asked, of = [], 0, {}
        for run in runs:
            if run["conclusion"] == "skipped" and run.get("run_attempt", 1) == 1:
                continue  # Not one job of it started.
            if run["conclusion"] != "startup_failure":
                if len(kept) == RUNS or asked == LOOKED:
                    break
                asked += 1
                of[run["id"]] = fetch(f"{base}/actions/runs/{run['id']}/attempts/1/jobs?per_page=100")["jobs"]
                if all(map(silent, of[run["id"]])):
                    continue
            kept.append(run)
        return kept, of

    def waits(since, **more):
        since = min(map(moment, since))
        return problem("waits-for-owner", since=written(since), young=now - since <= WAITED, **more)

    def pulls():
        for page in range(1, PAGES + 1):
            some = fetch(f"{base}/pulls?state=open&per_page=100&page={page}")
            yield from some
            if len(some) < 100:
                return
        # Anybody can open pull requests, so this stops nothing else.
        found.append(problem("unknown", "watch", "pull requests", written(now)))
        looked.remove("waits-for-owner")

    listed = fetch(f"{base}/actions/runs?status=waiting&per_page=100")
    if listed["total_count"] > len(listed["workflow_runs"]):
        raise Stop("More runs wait than GitHub gave.")
    waiting = {}
    for run in listed["workflow_runs"]:
        name = pathlib.PurePath(run["path"].partition("@")[0]).stem
        if run["head_branch"] == "main" and ours(run) and re.fullmatch(NAME, name) and (folder / f"{name}.yml").exists():
            waiting.setdefault(name, []).append(run)
    for pull in pulls():
        if pull["user"]["type"] == "Bot" and not pull["draft"] and (pull["head"]["repo"] or {}).get("full_name") == REPO:
            found.append(waits([pull["created_at"]], workflow="", pull=pull["number"]))
    if "waits-for-owner" in looked:
        green.append(["watch", "pull requests"])

    allowed = clocks(folder)
    known = {pathlib.PurePath(one["path"]).stem: one for one in fetch(f"{base}/actions/workflows?per_page=100")["workflows"]
             if re.fullmatch(r"\.github/workflows/[a-z0-9-]+\.yml", one["path"])}
    also = {}
    for name, workflow in sorted(known.items()):
        if not (folder / f"{name}.yml").exists():
            continue

        def newest(event):
            runs = fetch(f"{base}/actions/workflows/{workflow['id']}/runs?branch=main&event={event}&per_page={RUNS}")["workflow_runs"]
            return [run for run in runs if ours(run)]

        by_clock = newest("schedule") if name in allowed else []
        if name in allowed:
            # One that the clock never started counts from the day it was added.
            last = by_clock[0]["created_at"] if by_clock else workflow["created_at"]
            if workflow["state"] != "active" or now - moment(last) > allowed[name]:
                found.append(problem("did-not-run", name, since=written(moment(last)), runs=[run["id"] for run in by_clock[:1]]))
        pushes = newest("push")
        others = pushes + newest("workflow_dispatch")
        if name == REPAIR:
            # Only what the watcher's own issues started. Anybody can open an issue, and each starts a run in which nothing runs.
            listed = fetch(f"{base}/actions/workflows/{workflow['id']}/runs?branch=main&event=issues&actor={urllib.parse.quote(WATCHER_LOGIN)}&per_page=100")
            others += [run for run in listed["workflow_runs"] if (run["actor"] or {}).get("id") == WATCHER]
        others = sorted(others, key=lambda run: run["created_at"], reverse=True)
        clock = results(name, True, by_clock, attempts, log)
        if name == REPAIR:
            kept, of = speaking(others)
            # No log is read: no sentence of one may give a kind that repair.py answers, or say that the run was replaced.
            other = results(name, False, kept, lambda run: of[run["id"]], lambda number: "", queued=True)
        else:
            other = results(name, False, others, attempts, log)
        if name in waiting:
            # A newer push takes the place of a run that waits, and the owner is waited for all along: so it counts from the first of
            # them in a row. One that was cancelled before the next began was not replaced, but stopped by somebody. One that skipped
            # its deploys, because a newer push was there already or its build was red, never asked, so nobody answered.
            first = min(waiting[name], key=lambda run: moment(run["created_at"]))
            for run in pushes:
                if moment(run["created_at"]) < moment(first["created_at"]):
                    if moment(run["updated_at"]) < moment(first["created_at"]) and run["conclusion"] != "failure":
                        break
                    if run["conclusion"] == "cancelled":
                        waiting[name].append(run)
                    elif {job["conclusion"] for job in jobs(run["id"]) if job["name"].startswith("deploy")} != {"skipped"}:
                        break
                    first = run
        for job in sorted(set(clock) | set(other)):
            if name in TOLD_BY_ITSELF and job not in ("", TOLD_BY_ITSELF[name]):
                continue
            red = [one for one in (clock.get(job), other.get(job)) if one and not one["green"]]
            # A check by the clock looks at least at what the others look at, so if it began after their red, its green ends that. Not
            # the other way.
            if len(red) == 1 and red[0] is other.get(job) and job in clock and moment(clock[job]["started"]) > moment(red[0]["ended"]):
                red = []
            if not red:
                green.append([name, job])
            # Whatever else makes the job resend red, such as a token that is refused, is a broken resend.
            kinds = {"resend-broken" if (job, kind) == ("resend", "unknown") else kind: one
                     for one in reversed(red) for kind in one["kinds"] if kind not in ELSEWHERE}
            for kind, one in sorted(kinds.items()):
                if kind == "live-differs" and name in waiting:
                    also.setdefault(name, []).append(kind)
                found.append(problem(kind, name, job, written(moment(one["since"])), one["runs"]))
    for name, runs in sorted(waiting.items()):
        numbers = sorted({run["id"] for run in runs}, reverse=True)[:RUNS]
        found.append(waits([run["run_started_at"] for run in runs], workflow=name, runs=numbers, also=sorted(set(also.get(name, [])))))
    news = packages()
    if news is None:
        found.append(problem("unknown", "site", "packages", written(now)))
    else:
        looked.append("package-notice")
        green.append(["site", "packages"])
        if news:
            found.append(problem("package-notice", "site", since=written(now)))
    return {"problems": found, "green": green, "looked": looked}


def elsewhere(fetch, now, sleep=time.sleep):
    """(problems, green checks, kinds looked for) of the others: what went to their main, the clock of their daily check, the
    newest runs on their main, and the images of the receivers. One of these that cannot be read hides nothing of the rest, and
    closes nothing."""
    found, green, looked, quiet = [], [], [], set()

    def asked(job, check):
        """check()'s answer, or None with an issue that it could not be read."""
        try:
            return check()
        except Exception as reason:
            # Its kind only: the reason itself could quote an answer.
            print(f"{job} could not be read: {type(reason).__name__}.")
            found.append(problem("unknown", "watch", job, written(now)))

    for other in OTHERS:
        job = f"merges of {other}"
        problems_ = asked(job, lambda: merges(fetch, now, other, sleep))
        if problems_ is not None:
            found.extend(problems_)
            # An alarm about a merge is its own issue, so the look itself was fine.
            green.append(["watch", job])
    for other, clock in SCHEDULED.items():
        job = f"clock of {other}"
        problems_ = asked(job, lambda: silent(fetch, now, other))
        if problems_:
            found.extend(problems_)
            quiet.add((other, clock))  # A silent clock says enough about that workflow.
        elif problems_ is not None:
            green.append(["watch", job])
    for other, workflows in RED_THERE.items():
        for name in workflows:
            job = f"{name} of {other}"
            problems_ = asked(job, lambda: red(fetch, now, other, name))
            if problems_ == []:
                green.append(["watch", job])
            elif problems_ and (other, name) not in quiet:
                found.extend(problems_)
    for other in PINS:
        problems_ = asked(f"images of {other}", lambda: behind(fetch, now, other))
        if problems_ is not None:
            found.extend(problems_)
            looked.append("behind-main")
            green.append(["watch", f"images of {other}"])
    return found, green, looked


def red(fetch, now, other, name):
    """A problem if the newest run on main that says something is red, [] if it is green, None if no run says either, or if one is
    not over: a run that goes on again shows no result, and what an older run says would pass for it."""
    runs = fetch(f"/repos/{place(other)}/actions/workflows/{name}/runs?branch=main&per_page={RUNS * 3}")["workflow_runs"]
    runs = [run for run in runs if run["event"] in RED_THERE[other][name]]
    if any(run["status"] != "completed" for run in runs):
        return None
    failed = []
    for run in runs:
        if run["conclusion"] == "success":
            if not failed:
                return []
            break
        # GitHub calls a job cancelled that ran out of its time, too. One that never began only waited.
        if run["conclusion"] in ("failure", "timed_out", "startup_failure") or run["conclusion"] == "cancelled" and any(
                job["conclusion"] == "cancelled" and job.get("steps") for job in fetch(f"/repos/{place(other)}/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]):
            failed.append(run)
    if not failed:
        return None
    failed = failed[:RUNS]
    return [problem("red-elsewhere", "watch", f"{name} of {other}", written(moment(failed[-1]["created_at"])), [run["id"] for run in failed],
                    attempt=failed[0]["run_attempt"])]


def behind(fetch, now, other, root=ROOT):
    """A problem if a receiver's image lacks a change of what it runs that has been on their main for more than BEHIND."""
    base, pins = f"/repos/{place(other)}", {}
    for name, unused in PINS[other].items():
        stack = json.loads((root / name).read_text(encoding="utf-8"))
        if not stack.get("tearing_down"):
            pins.setdefault(stack["image"]["commit"], []).append(unused)
    details, states, oldest = {}, {}, []

    def paths(files):
        if len(files) >= 300:
            raise Stop("GitHub gave no more than 300 files of a change.")
        return {name for one in files for name in (one["filename"], one.get("previous_filename")) if name}

    def detail(sha):
        if sha not in details:
            answer = fetch(f"{base}/commits/{sha}")
            details[sha] = (moment(answer["commit"]["committer"]["date"]), paths(answer["files"]))
        return details[sha]

    def differs(pin, sha):
        """The files that are not as in the pinned commit, when main stood at this one."""
        if (pin, sha) not in states:
            states[pin, sha] = paths(fetch(f"{base}/compare/{pin}...{sha}?per_page=1")["files"])
        return states[pin, sha]

    for pin, stacks in sorted(pins.items()):
        if not re.fullmatch(r"[0-9a-f]{40}", pin):
            raise Stop("A stack names a commit that is none.")
        shas = []
        for page in range(1, PAGES + 1):
            since = fetch(f"{base}/compare/{pin}...main?per_page=100&page={page}")
            if since["status"] not in ("ahead", "identical"):
                raise Stop("A stack names a commit that is not on main.")
            if page == 1:
                lacking = {name for name in paths(since["files"]) if re.fullmatch(IN_IMAGE, name) and any(not re.fullmatch(unused, name) for unused in stacks)}
            shas += [one["sha"] for one in since["commits"]]
            if not lacking or len(since["commits"]) < 100:
                break
        else:
            raise Stop("A stack is more commits behind than were read.")
        for name in sorted(lacking):
            touched = [sha for sha in shas if name in detail(sha)[1]]
            if not touched:
                raise Stop("A file differs that no commit names.")
            # Since the change after it was last as in the pinned commit: what was taken back does not date a later one.
            first = next((after for before, after in reversed(list(zip(touched, touched[1:]))) if name not in differs(pin, before)), touched[0])
            oldest.append(detail(first)[0])
    if not oldest or now - min(oldest) <= BEHIND:
        return []
    return [problem("behind-main", "watch", f"images of {other}", written(min(oldest)))]


def silent(fetch, now, other):
    """A problem if the clock has not started the other repository's daily check for too long, or it is switched off."""
    base = f"/repos/{place(other)}/actions/workflows/{SCHEDULED[other]}"
    workflow = fetch(base)
    runs = fetch(f"{base}/runs?branch=main&event=schedule&per_page=1")["workflow_runs"]
    # One that the clock never started counts from the day it was added.
    last = moment(runs[0]["created_at"] if runs else workflow["created_at"])
    if workflow["state"] == "active" and now - last <= SILENT:
        return []
    return [problem("silent-elsewhere", "watch", f"clock of {other}", written(last))]


def merges(fetch, now, other="", sleep=time.sleep, judged=packages_judge.judged):
    """The newest commits of main, here or in one of the others, that the owner did not say yes to. There is one exception, only here
    and only while HANDS_OFF is on: a package update that the judge App approved and that passes the fixed rules again. A pull request that the owner opened needs the yes of somebody else, so that is worth a
    look, too. What is on main here can also change this very file. So it tells of a key that was used, and is no wall: the rules of main are."""
    repo, found = place(other), []
    base = f"/repos/{repo}"

    def brought(sha):
        """The pull requests whose merge this commit is."""
        return [one for one in fetch(f"{base}/commits/{sha}/pulls?per_page=100") if one["merged_at"] and one["merge_commit_sha"] == sha and one["base"]["ref"] == "main"
                and one["base"]["repo"]["full_name"] == repo]

    # In the order of the branch, not by a date: whoever writes a commit can write any date.
    commits = fetch(f"{base}/commits?sha=main&per_page={COMMITS}")
    if not commits:
        raise Stop("GitHub named no commit of main.")
    if not all(re.fullmatch(r"[0-9a-f]{40}", one["sha"]) for one in commits):
        raise Stop("GitHub named a commit that is none.")
    # It is not among them when enough commits came after it, or when somebody wrote the history anew: then nothing is cut off.
    names = [one["sha"] for one in commits]
    if OTHERS.get(other) in names:
        commits = commits[:names.index(OTHERS[other])]
    pulls = {one["sha"]: brought(one["sha"]) for one in commits}
    if not all(pulls.values()):
        sleep(30)  # GitHub may need a moment to know what a new commit came from.
        pulls |= {sha: brought(sha) for sha, some in pulls.items() if not some}
    for one in commits:
        # A squash has one parent. What else somebody put together may hold more than the pull request that it names.
        if len(one["parents"]) == 1 and any(agreed(fetch, repo, pull) for pull in pulls[one["sha"]]):
            continue
        if not other and any(judged(fetch, repo, pull, one) for pull in pulls[one["sha"]]):
            continue
        pull = next(iter(pulls[one["sha"]]), None)
        # Without a pull request, only the commit itself says when it was, and it can say anything.
        found.append(problem("not-approved", other, one["sha"][:12], written(moment(pull["merged_at"]) if pull else now), pull=pull["number"] if pull else 0))
    # So that no alarm and no look do not read the same.
    print(f"{repo}: {len(commits)} commits of main looked at, {len(found)} without the owner's yes.")
    return found


def place(other):
    return f"{OWNER}/{other}" if other else REPO


def agreed(fetch, repo, pull):
    """Whether the owner's last word about a merged pull request is a yes to exactly the commit that was merged."""
    said = []
    for page in range(1, PAGES + 1):
        some = fetch(f"/repos/{repo}/pulls/{pull['number']}/reviews?per_page=100&page={page}")
        said += [one for one in some if (one["user"] or {}).get("login") == OWNER and one["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")]
        if len(some) < 100:
            return bool(said) and said[-1]["state"] == "APPROVED" and said[-1]["commit_id"] == pull["head"]["sha"]
    return False  # More than anybody reads. A person looks.


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The token goes only to the address written here."""

    def redirect_request(self, *args, **more):
        return None


OPEN = urllib.request.build_opener(NoRedirect).open


def github(method, path, body=None, token=None):
    """GitHub's answer: its status, its bytes, and where it sends us. The token is sent in a header only."""
    request = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "User-Agent": "watch", "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with OPEN(request, timeout=30) as response:
            return response.status, response.read(), None
    except urllib.error.HTTPError as error:
        with error:
            return patient.answer(error.headers, error.code, b"", error.headers.get("Location"))


def reader(token, ask=github, get=lambda url: urllib.request.urlopen(url, timeout=60).read(), patience=None):
    """(fetch, log) with the job's token. A log lies elsewhere: GitHub gives an address for it, which gets no token. A bad moment
    of GitHub's is asked again (patient.py): it would make this run red, and the next one open an issue about it."""
    patience = patience or patient.Patience()

    def asked(path):
        return patience(lambda: ask("GET", path, None, token), lambda answer: answer[0])

    def fetch(path):
        status, body, _ = asked(path)
        if status != 200:
            raise Stop(f"GitHub answered {status} to a question.")
        return json.loads(body)

    def log(number):
        status, _, place = asked(f"/repos/{REPO}/actions/jobs/{number}/logs")
        if status in (404, 410):
            return ""  # A job that was refused has none, and an old one is deleted: red, and nothing says why.
        if status != 302 or not str(place).startswith("https://"):
            raise Stop(f"GitHub answered {status} to the question for a log.")
        return patience(lambda: get(place)).decode("utf-8", "replace")
    return fetch, log


def packages(run=subprocess.run, sleep=time.sleep):
    """Whether OSV names a package version of the site that nobody has looked at. None if three tries did not tell."""
    for left in (2, 1, 0):
        found = asked_osv(run)
        if found is not None or not left:
            return found
        sleep(30)


def asked_osv(run):
    done = run(["node", "scripts/ask-osv.mjs", "package-lock.json", "scripts/looked-at.json"], cwd=ROOT / "site", env={"PATH": os.environ["PATH"]},
               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    said = re.findall(r"(?m)^\d+ package versions: (\d+) new, \d+ looked at$", done.stdout)
    if len(said) != 1 or (done.returncode == 0) != (said[0] == "0"):
        return None
    return said[0] != "0"


def look(env=os.environ):
    if not env.get("GH_TOKEN"):
        raise Stop("GH_TOKEN is not set.")
    fetch, log = reader(env["GH_TOKEN"])
    now = datetime.datetime.now(datetime.timezone.utc)
    found = problems(fetch, log, packages, now)
    # One run may open only so many issues. So what went to main here comes first, before a flood of other problems, and the other
    # repositories come last, so that a flood there does not hold up a problem here.
    there, green, asked = elsewhere(fetch, now)
    found["problems"] = merges(fetch, now) + found["problems"] + there
    found["green"] += green
    found["looked"] += asked
    checked(found)
    aside = pathlib.Path(env["RUNNER_TEMP"]) / "watch"
    aside.mkdir(parents=True, exist_ok=True)
    (aside / FILE).write_text(json.dumps(found, indent=1), encoding="utf-8")
    for one in found["problems"]:
        print(f"{one['kind']}: {title(one)}")
    print(f"{len(found['problems'])} problems, {len(found['green'])} checks green.")


NAME, JOB = r"[a-z0-9-]{0,40}", r"[A-Za-z0-9 ()_./,-]{0,100}"


def checked(found):
    """The file as it has to be, or nothing is done with it."""
    try:
        right = set(found) == {"problems", "green", "looked"} and set(found["looked"]) <= ASKED and all(
            re.fullmatch(NAME, name) and re.fullmatch(JOB, job) for name, job in found["green"])
        for one in found["problems"]:
            right = right and set(one) == {"kind", "workflow", "job", "since", "runs", "also", "pull", "young", "attempt"} \
                and type(one["attempt"]) is int and one["attempt"] >= 1 and type(one["young"]) is bool and one["kind"] in KINDS \
                and re.fullmatch(NAME, one["workflow"]) and re.fullmatch(JOB, one["job"]) and written(moment(one["since"])) == one["since"] \
                and len(one["runs"]) <= RUNS and all(type(run) is int and run > 0 for run in one["runs"]) \
                and (one["kind"] != "not-approved" or one["workflow"] in ("", *OTHERS)) and set(one["also"]) <= set(KINDS) and type(one["pull"]) is int and one["pull"] >= 0
    except (AttributeError, KeyError, TypeError, ValueError, Stop):
        right = False
    if not right:
        raise Stop("What the look put aside is not of the form that it has to be. Nothing was changed.")
    return found


def title(one):
    what = f"Pull request {one['pull']}" if one["pull"] else "A commit" if one["kind"] == "not-approved" else f"A run of {one['workflow']}"
    if one["kind"] == "not-approved" and one["workflow"]:
        what += f" of {one['workflow']}"
    return KINDS[one["kind"]][0].format(workflow=one["workflow"], job=one["job"] or "the run", what=what)


def key(one):
    return "|".join((one["kind"], one["workflow"], one["job"], str(one["pull"])))


MARK = re.compile(rf"\A<!-- watch ((?:{'|'.join(KINDS)})\|{NAME}\|{JOB}\|\d+) since (\S+) said (\d{{4}}-\d\d-\d\d) -->\n")


def body(one, since, said):
    repo = place(one["workflow"]) if one["kind"] == "not-approved" else REPO
    ran = place(one["job"].rpartition(" of ")[2]) if one["kind"] == "red-elsewhere" else REPO
    lines = [f"<!-- watch {key(one)} since {since} said {said} -->", KINDS[one["kind"]][1], "", f"First seen: {since}" + (" or earlier" if len(one["runs"]) == RUNS else "")]
    if one["pull"]:
        lines += ["", f"https://github.com/{repo}/pull/{one['pull']}"]
    if one["kind"] == "not-approved":
        lines += ["", f"https://github.com/{repo}/commit/{one['job']}"]
    if one["runs"]:
        more = f" ({RUNS} or more in a row)" if len(one["runs"]) == RUNS else ""
        lines += ["", f"Runs, newest first{more}:", ""] + [f"- https://github.com/{ran}/actions/runs/{run}" for run in one["runs"]]
        if one["attempt"] > 1:
            lines[-len(one["runs"])] += f"/attempts/{one['attempt']}"
    if "live-differs" in one["also"]:
        lines += ["", "Its daily check also says that live is not what `main` says. That may be this same wait, and is looked at again after it."]
    end = "It stays open until the owner closes it." if one["kind"] == "not-approved" else "It closes this issue when it finds that this is over."
    if one["job"] == "resend":
        end = ("It closes this issue only when the job resend is green again, which is when GitHub takes a request from it, on a morning with a lost "
               "event. No other day shows anything: after you have mended it, close this issue yourself.")
    return "\n".join(lines + ["", f"Written by `.github/scripts/watch.py`. {end}"]) + "\n"


OVER = "\nClosed by `.github/scripts/watch.py`: this is over.\n"


def told_already(one, closed, today, call):
    """The issue about this very run or commit was closed; or, if it is about neither, a person closed it today."""
    if one["kind"] == "not-approved":
        # Only the owner ends it. An App whose key was stolen may be able to close an issue, but then the next run opens another.
        return any((call("GET", f"/issues/{issue['number']}", None, 200)["closed_by"] or {}).get("login") == OWNER for issue in closed.get(key(one), ()))
    if one["kind"] == "red-elsewhere":
        # A later attempt of the same run that failed is news. So is a red run after the watcher itself closed the issue.
        link = f"/actions/runs/{one['runs'][0]}" + (f"/attempts/{one['attempt']}" if one["attempt"] > 1 else "") + "\n"
        texts = (issue["body"].replace("\r\n", "\n") for issue in closed.get(key(one), ()))
        return any(link in text and OVER not in text for text in texts)
    if one["kind"] in ASKED or not one["runs"]:
        return any(str(issue["closed_at"])[:10] == today and OVER not in issue["body"].replace("\r\n", "\n") for issue in closed.get(key(one), ()))
    return any(f"/actions/runs/{one['runs'][0]}\n" in issue["body"].replace("\r\n", "\n") for issue in closed.get(key(one), ()))


def due(issue, said, now):
    """said: the day of its newest comment, or of its opening while it has none."""
    first = said == str(issue.get("created_at", said))[:10]
    return (now.date() - datetime.date.fromisoformat(said)).days >= (FIRST if first else AGAIN)


def remind(call, number, words, text, said, today):
    """The day is written first: a comment whose day could not be written would be made again at each look."""
    call("PATCH", f"/issues/{number}", {"body": text.replace(f" said {said} -->", f" said {today} -->", 1)}, 200)
    try:
        call("POST", f"/issues/{number}/comments", {"body": words}, 201)
    except Exception:
        call("PATCH", f"/issues/{number}", {"body": text}, 200)
        raise


def tell(found, call, app, now):
    """Brings the open issues of the App in line with what was found. call(method, path, body, wanted) is GitHub with its token."""
    today = now.date().isoformat()
    lists = [call("GET", f"/issues?state={state}&creator={urllib.parse.quote(app)}&per_page=100", None, 200) for state in ("open", "closed")]
    if len(lists[0]) == 100:
        raise Stop("More issues are open than were read. Nothing was changed.")
    mine, closed = {}, {}
    for state, listed in zip((mine, closed), lists):
        for issue in listed:
            mark = MARK.match(str(issue.get("body")).replace("\r\n", "\n"))
            if issue["user"]["login"] == app and "pull_request" not in issue and mark:
                state.setdefault(mark[1], []).append((issue, mark[2], mark[3]) if state is mine else issue)
    # What is said in the issue about a wait gets no second one, but one that is open already stays until its check is green.
    folded = {(kind, one["workflow"]) for one in found["problems"] if not one["young"] for kind in one["also"]}
    opened, waiting, still, failed = 0, [], {}, 0

    def ring(number, words, text, said):
        """One that cannot be made stops nothing else."""
        nonlocal failed
        try:
            remind(call, number, words, text, said, today)
        except Exception as reason:
            failed += 1
            print(f"Issue {number} could not be reminded: {type(reason).__name__}.")
    for name, issues in mine.items():
        issue, _, said = issues[0]
        still[issue["number"]] = (name.split("|")[0], issue, said, issue["body"].replace("\r\n", "\n"))
    for one in found["problems"]:
        if key(one) in mine:
            issue, since, said = mine[key(one)][0]
            if one["young"] and moment(one["since"]) > moment(since):
                continue  # That wait is over, and another has begun. Closed below, with those that were not found again.
            del mine[key(one)]
            if any(label["name"] == WAITS for label in issue.get("labels", ())):
                waiting.append((one["kind"] != "undone", issue["number"]))
            again = one["kind"] == "waits-for-owner" and said != today and not one["young"]
            text = body(one, since, said)
            if again:
                ring(issue["number"], f"Still so on {today}: {title(one)}.", text, said)
            elif text != issue["body"].replace("\r\n", "\n"):
                call("PATCH", f"/issues/{issue['number']}", {"body": text}, 200)
            still[issue["number"]] = (one["kind"], issue, said, text)
        elif one["young"] or (one["kind"], one["workflow"]) in folded or told_already(one, closed, today, call):
            continue
        elif opened < NEW:
            made = call("POST", "/issues", {"title": title(one), "body": body(one, one["since"], today), "assignees": [OWNER]}, 201)
            print(f"Opened issue {made['number']}: {title(one)}")
            opened += 1
        else:
            opened += 1
    green = {tuple(check) for check in found["green"]}
    for name, issues in mine.items():
        kind, workflow, job, _ = name.split("|")
        for issue, _, _ in issues if (kind in found["looked"] if kind in ASKED else (workflow, job) in green) else ():
            call("PATCH", f"/issues/{issue['number']}", {"state": "closed", "state_reason": "completed", "body": issue["body"].replace("\r\n", "\n") + OVER}, 200)
            print(f"Closed issue {issue['number']}.")
            still.pop(issue["number"], None)
    # One that stays open rings again. What waits for the owner has a comment of its own each day.
    for number, (kind, issue, said, text) in still.items():
        if kind != "waits-for-owner" and due(issue, said, now):
            ring(number, f"Still open on {today}: {issue['title']}.", text, said)
    # Last, when each issue says what is so now. One in a run: each repair asks GitHub much, and its token may only so often in an
    # hour. A release that was undone goes first, as it has tries that lost events do not get, then the oldest.
    for _, number in sorted(waiting)[:1]:
        call("DELETE", f"/issues/{number}/labels/{WAITS}", None, 200)
        print(f"Issue {number} is taken up again.")
    if opened > NEW:
        raise Stop(f"{opened - NEW} more problems than the {NEW} issues that one run may open.")
    if failed:
        raise Stop(f"{failed} reminder(s) could not be made.")


def tell_github(env=os.environ, ask=github, patience=None):
    token, app = env.get("GH_TOKEN", ""), f"{env.get('APP_SLUG', '')}[bot]"
    if not token or not re.fullmatch(r"[a-z0-9-]+\[bot\]", app):
        raise Stop("GH_TOKEN and APP_SLUG have to be set.")

    patience = patience or patient.Patience()

    def call(method, path, content, wanted):
        def once():
            return ask(method, f"/repos/{REPO}{path}", content, token)

        # Only what reads is asked again: an issue or a comment that was made a second time would stay.
        status, answered, _ = patience(once, lambda answer: answer[0]) if method == "GET" else once()
        if status != wanted:
            raise Stop(f"GitHub answered {status} to {method} {re.sub(r'[?].*', '', path)}.")
        return json.loads(answered)

    aside = pathlib.Path(env["RUNNER_TEMP"]) / "watch" / FILE
    if aside.is_symlink() or aside.stat().st_size > 1024 * 1024:
        raise Stop("What the look put aside is not a small file.")
    tell(checked(json.loads(aside.read_text(encoding="utf-8"))), call, app, datetime.datetime.now(datetime.timezone.utc))
    # The look asks for the runs by this name. Under another it would find none, without a word.
    if app != WATCHER_LOGIN:
        raise Stop("The App has another name than WATCHER_LOGIN says, so the runs of repair are not looked at.")


def main(arguments):
    if arguments not in (["look"], ["tell"]):
        print("usage: watch.py look|tell", file=sys.stderr)
        return 2
    try:
        look() if arguments == ["look"] else tell_github()
    except Stop as reason:
        print(f"Stopped. {reason}")
        return 1
    except Exception as problem_:
        # Not the problem itself: it could quote an answer.
        print(f"Stopped by {type(problem_).__name__}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
