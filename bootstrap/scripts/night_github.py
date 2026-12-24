"""The part of the night run that looks at GitHub: whether the rules are still there that the trust of all clouds rests on, and
whether the watcher (.github/scripts/watch.py) still runs.

It needs no identity of a cloud. It notices a rule that is gone, and cannot prevent it. night.py calls it.

It also warns before GitHub switches off every clock in a repo where nothing happens: that would stop the night run and the watcher
together, and then nothing would be left to tell of it.

The watcher tells of everything else by opening issues, so without it nothing would look wrong. It cannot tell of itself, and
neither its App nor its key is needed here: the night run opens its own issue.
"""

import datetime

from check_sign_in import SUBJECTS, Unusable
from github_checks import MAX_QUIET_DAYS, OWNER, LimitReached, check_environments, parse_time

IN_PLACE = "in place"
WATCHER_REPO, WATCHER = "cloud-labs", ".github/workflows/watch.yml"
# Its clock starts it twice a day, but GitHub starts such runs up to many hours late: those of the night run, twice a day too, were
# up to 29 hours apart until December 2026.
MAX_HOURS_SINCE_WATCH = 36


def clock():
    return datetime.datetime.now(datetime.timezone.utc)


def watcher_problems(fetch, now):
    """Only a green run that the clock started counts: one by hand does not show that the next will start by itself."""
    base = f"/repos/{OWNER}/{WATCHER_REPO}/actions/workflows"
    listed = (fetch(f"{base}?per_page=100") or {}).get("workflows", [])
    workflow = next((one for one in listed if one["path"] == WATCHER), None)
    if workflow is None:
        return ["there is no watch.yml"]
    problems = [] if workflow["state"] == "active" else [f"it is off ({workflow['state']})"]
    runs = (fetch(f"{base}/{workflow['id']}/runs?event=schedule&status=success&per_page=1") or {}).get("workflow_runs")
    if runs is None:
        return [*problems, "its runs cannot be read"]
    hours = (now - parse_time((runs[0] if runs else workflow)["created_at"])).total_seconds() / 3600
    if hours > MAX_HOURS_SINCE_WATCH:
        problems.append(f"last green run by the clock was {hours:.0f} hours ago" if runs else f"no green run by the clock since it was added {hours:.0f} hours ago")
    return problems


def quiet_problems(fetch, now):
    commits = fetch(f"/repos/{OWNER}/{WATCHER_REPO}/commits?sha=main&per_page=1")
    if not commits:
        return ["the commits on main cannot be read"]
    quiet = (now - parse_time(commits[0]["commit"]["committer"]["date"])).days
    return [f"no commit on main for {quiet} days, GitHub turns the clocks off at 60"] if quiet >= MAX_QUIET_DAYS else []


def night_github(env, fetch):
    """Yields what is looked at, what should come of it, and what did, for every repo and then for the watcher and the clocks. GitHub shows
    this to everyone, and to a job's own token more often than 60 times an hour."""
    if not env.get("GITHUB_TOKEN"):
        raise Unusable("Not set: GITHUB_TOKEN.")
    for repo in SUBJECTS:
        try:
            problems = check_environments(repo, fetch)
        except LimitReached:
            raise Unusable(f"GitHub did not show the rules of {repo}: not allowed, or asked too often.") from None
        yield f"find the rules of {repo}", IN_PLACE, "; ".join(problems) or IN_PLACE
    for what, look in (("find the watcher running", watcher_problems), ("find the clocks safe from GitHub's rule of 60 days", quiet_problems)):
        try:
            problems = look(fetch, clock())
        except LimitReached:
            raise Unusable(f"GitHub did not show what it takes to {what}: not allowed, or asked too often.") from None
        yield what, IN_PLACE, "; ".join(problems) or IN_PLACE
