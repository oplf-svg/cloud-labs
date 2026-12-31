"""Brings a receiver back after the automatic stop for its cost: what is the same on each cloud.

The cloud's own part (live-aws/deploy/restart.py) hands over a `cloud` with:
  DEPLOYS, RESTARTS   the file names of its two workflows
  standing()          "off", "on" or "absent"
  cost_stop(now)      from which moment the calls were too many just before the receiver went quiet, or None: nothing shows it
  not_quiet(now)      why it is not quiet yet, or None
  undone_version()    why what would answer must not be switched on, or None
  switch(on), arm()   on or off, and the automatic stop armed again
  not_armed()         why the automatic stop would not work, or None
  wrong_answers()     why a stranger does not get the right answers, or None

Where it is on and the last run of RESTARTS did not work, the runs stay red until a stranger gets the right answers again or a
person has run start or deploy: a green one would close the watcher's issue.

It comes back only after a stop for the cost, never after a stop by hand, only once it is quiet, and at most once in 24 hours.
What people did and what this did before stands in GitHub's lists of runs, and where GitHub does not say, nothing is switched.
A stop by hand is a run of the deploy workflow that a person started, unless its title says another step (the workflow's run-name):
one from before there were such titles counts too.
"""

import datetime
import time

import patient

OWNER, REPO = "oplf-svg", "cloud-labs"
BASE = f"/repos/{OWNER}/{REPO}"
DAY = 86400
# The step of the job restart that switches. GitHub lists it as begun before anything is switched: that is the record of a try.
SWITCH_STEP = "Switch the receiver on again"
JOB = "restart"
# A run can be started again for 30 days, so an old one can have stopped the receiver today.
RUN_AGAIN = 31 * DAY
PAGES = 10
# GitHub's lists can lag behind its own count of them for a moment. Such an answer is asked for again. One for
# the whole process, so all of that waits about a minute at most, also with the receiver just switched on. What the question itself
# waits when GitHub does not answer (github_checks.py) comes on top.
PATIENCE = patient.Patience()
WORKING = ("in_progress", "queued", "waiting", "pending", "requested")
# How long the receiver has to stay on before this says that it does: as the step start of the deploy workflow waits.
STAYS = 90
# All that the public log says where the automatic stop is not as it should be: not whether one is armed.
UNSURE = "Whether it may be switched on could not be told."


class Cannot(Exception):
    """It should have come back and did not, or whether it may cannot be told. Red."""


def switched_on(env):
    """The owner's switch. GitHub's == does not tell On from on; this does."""
    return env.get("RESTART") == "on"


def when(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def day(seconds):
    return time.strftime("%Y-%m-%d", time.gmtime(seconds))


def told(fetch, path, whole):
    """GitHub's answer. One that is not whole is asked for again, and what stays so is for the caller to refuse."""
    try:
        answer = PATIENCE(lambda: fetch(path), lambda one: None if one is None or whole(one) else 503)
    except Exception:
        answer = None
    if answer is None:
        raise Cannot("GitHub did not say what the earlier runs did.")
    return answer


def every(fetch, path, name, whole):
    """The list in GitHub's answer, or Cannot where it is not whole(the list, how many GitHub says there are)."""
    def right(answer):
        some, total = answer.get(name), answer.get("total_count")
        return some is not None and isinstance(total, int) and whole(some, total)
    answer = told(fetch, path, right)
    if not right(answer):
        raise Cannot("GitHub did not say all that the earlier runs did.")
    return answer[name]


def listed(fetch, path):
    """Every run that GitHub lists for this question, or Cannot."""
    found = []
    for page in range(1, PAGES + 1):
        some = every(fetch, f"{path}&per_page=100&page={page}", "workflow_runs",
                     lambda some, total: len(some) >= 100 or len(found) + len(some) >= total)
        found += some
        if len(some) < 100:
            return found
    raise Cannot("There are too many runs to say what they did.")


def jobs_of(fetch, run):
    """The jobs of every attempt of a run. Only one that was skipped or is not over may have none."""
    may_have_none = run.get("status") != "completed" or run.get("conclusion") == "skipped"
    return every(fetch, f"{BASE}/actions/runs/{run['id']}/jobs?filter=all&per_page=100", "jobs",
                 lambda jobs, total: len(jobs) >= total and (jobs or may_have_none))


def runs_of(workflow):
    return f"{BASE}/actions/workflows/{workflow}/runs?"


def created(since, now):
    return f"created={day(since - RUN_AGAIN)}..{day(now + DAY)}"


def by_a_person(fetch, cloud, since, now):
    """(the runs that a person started and that did something since then, the titles of those that switch it on)."""
    name = cloud.DEPLOYS.removesuffix(".yml")
    runs = listed(fetch, f"{runs_of(cloud.DEPLOYS)}event=workflow_dispatch&{created(since, now)}")
    return [run for run in runs if when(run["updated_at"]) >= since], {f"{name} step {step}" for step in ("deploy", "start")}


def stopped_by_hand(fetch, cloud, since, now):
    """Whether a person may have stopped the receiver since then."""
    runs, on = by_a_person(fetch, cloud, since, now)
    return any(run.get("display_title") not in on for run in runs)


def failed_before(fetch, cloud, env, now):
    """When the newest earlier run of the restart's own workflow began, if it did not work, or None. A run that stays red for it
    did not work either, so this is carried from run to run."""
    runs = [run for run in listed(fetch, f"{runs_of(cloud.RESTARTS)}{created(now - DAY, now)}")
            if run.get("status") == "completed" and run.get("conclusion") != "skipped" and str(run["id"]) != env.get("GITHUB_RUN_ID")]
    newest = max(runs, key=lambda run: when(run["created_at"]), default=None)
    return None if newest is None or newest.get("conclusion") == "success" else when(newest["created_at"])


def still_wrong(cloud, env, fetch, now):
    """Why a run that finds it on has to be red, or None."""
    since = failed_before(fetch, cloud, env, now)
    if since is None:
        return None
    runs, on = by_a_person(fetch, cloud, since, now)
    if any(run.get("display_title") in on and run.get("conclusion") == "success" for run in runs):
        return None
    try:
        return cloud.wrong_answers()
    except Exception:
        return "Whether a stranger gets the right answers could not be told."


def at_work(fetch, cloud):
    """Whether a deploy or a switch runs, or waits to. What the clock started only looks."""
    return any(run.get("event") != "schedule" for status in WORKING for run in listed(fetch, f"{runs_of(cloud.DEPLOYS)}status={status}"))


def last_try(fetch, cloud, env, now):
    """(when, whether it worked) of the newest run of the last 24 hours that began to switch it on, also one that broke off, or
    None."""
    since, own, found = now - DAY, (env.get("GITHUB_RUN_ID"), env.get("GITHUB_RUN_ATTEMPT")), []
    for run in listed(fetch, f"{runs_of(cloud.RESTARTS)}{created(since, now)}"):
        if when(run["updated_at"]) < since:
            continue
        for job in jobs_of(fetch, run):
            if job.get("name") != JOB or (str(run["id"]), str(job.get("run_attempt"))) == own or job.get("conclusion") == "skipped":
                continue
            steps = job.get("steps")
            if not steps:
                # One that has not begun did nothing. One that is over and shows no steps may have done anything.
                if job.get("status") == "completed":
                    found.append((when(job.get("started_at") or run["updated_at"]), False))
                continue
            found += [(when(step.get("started_at") or job.get("started_at") or run["updated_at"]), step.get("conclusion") == "success")
                      for step in steps if step.get("name") == SWITCH_STEP and step.get("conclusion") != "skipped"]
    return max((one for one in found if one[0] >= since), default=None)


def look(cloud, env, fetch, now):
    """(whether to switch it on, one line that says so or why not). Changes nothing."""
    go, words, _ = judge(cloud, env, fetch, now)
    return go, words


def judge(cloud, env, fetch, now):
    """look(), and since when a stop by hand counts."""
    def no(words):
        return False, f"restart: {words}", None

    state = cloud.standing()
    if state == "on":
        why = still_wrong(cloud, env, fetch, now)
        if why:
            raise Cannot(f"An earlier run did not work, and it is still not right. {why}")
    if state != "off":
        return no(f"the receiver is {'on' if state == 'on' else 'not there'}, so there is nothing to do.")
    tried = last_try(fetch, cloud, env, now)
    # Red for as long as the try is remembered, and before CloudWatch is asked: the calls of the short time that it was on would
    # hide the stop's. A green run here would close the watcher's issue about it.
    if tried and not tried[1]:
        if stopped_by_hand(fetch, cloud, tried[0], now):
            return no("left off: it was, or may have been, stopped by hand since the last try.")
        raise Cannot("The last try, less than 24 hours ago, did not work.")
    began = cloud.cost_stop(now)
    if began is None:
        return no("left off: there is no sign that the calls stopped it.")
    if stopped_by_hand(fetch, cloud, began, now):
        return no("left off: it was, or may have been, stopped by hand since then.")
    if at_work(fetch, cloud):
        return no("waits: a deploy or a switch is at work.")
    if tried:
        return no("waits: it was tried once in the last 24 hours.")
    why = cloud.not_quiet(now)
    if why:
        return no(f"waits: {why}")
    why = cloud.undone_version()
    if why:
        return no(f"left off: {why}")
    return True, "restart: the calls stopped the receiver, and it is quiet now. It can be switched on again.", began


def off_again(cloud, why):
    try:
        cloud.switch(False)
    except BaseException as problem:
        raise Cannot(f"{why} And it could NOT be switched off again: run the deploy workflow, step stop.") from problem


def come_back(cloud, env, fetch, now, sleep):
    """Looks again, switches it on, arms the stop, asks as a stranger. A stop by hand that comes in between wins."""
    go, words, began = judge(cloud, env, fetch, now())
    if not go:
        return words

    def stop_came():
        if not stopped_by_hand(fetch, cloud, began, now()):
            return False
        off_again(cloud, "It was stopped by hand while this run switched it on.")
        return True

    def arm():
        try:
            cloud.arm()
            why = cloud.not_armed()
        except Exception as problem:
            raise Cannot(UNSURE) from problem
        if why:
            raise Cannot(UNSURE)

    by_hand = "restart: somebody stopped it by hand in between, so it is off again."
    # Before the switch too: a runner that dies right after it would leave it on with nobody to look.
    arm()
    try:
        cloud.switch(True)
        arm()
        if stop_came():
            return by_hand
        sleep(STAYS)
        if stop_came():
            return by_hand
        if cloud.standing() != "on":
            raise Cannot("It is not on, though it was switched on.")
    except BaseException as problem:
        off_again(cloud, str(problem) if isinstance(problem, Cannot) else "The switch broke off.")
        raise
    why = cloud.wrong_answers()
    if why:
        raise Cannot(why)
    return "restart: the receiver is on again, and a stranger gets the right answers."
