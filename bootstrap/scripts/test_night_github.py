"""Runs the part of the night that looks at GitHub against stand-ins. Nothing real is called."""

import contextlib
import copy
import datetime
import io
import pathlib
import re
import unittest
import unittest.mock

import night
import night_github
from test_github_checks import GOOD

REPO = "cloud-labs"
BASE = f"/repos/oplf-svg/{REPO}"
LISTING = f"{BASE}/actions/workflows?per_page=100"
RUNS = f"{BASE}/actions/workflows/9/runs?event=schedule&status=success&per_page=1"
NOW = datetime.datetime(2026, 12, 25, 3, 0, tzinfo=datetime.timezone.utc)
COMMITS = f"{BASE}/commits?sha=main&per_page=1"
SEEN, CLOCKS = "find the watcher running", "find the clocks safe from GitHub's rule of 60 days"


def ago(hours):
    return (NOW - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def watcher(ran=6, added=500, state="active"):
    """What GitHub says of the workflow watch, and of its newest green run by the clock: none, or so many hours ago."""
    return {
        LISTING: {"workflows": [{"id": 7, "path": ".github/workflows/dns.yml", "state": "active", "created_at": ago(900)}, {"id": 9, "path": ".github/workflows/watch.yml", "state": state, "created_at": ago(added)}]},
        RUNS: {"workflow_runs": [] if ran is None else [{"id": 1, "created_at": ago(ran)}]},
        COMMITS: [{"commit": {"committer": {"date": ago(24)}}}],
    }


class Rules(unittest.TestCase):
    def test_the_rules_on_github(self):
        fine, asked = "in place", []

        def check(answers, token="github-token"):
            def fetch(path):
                if path in (LISTING, RUNS, COMMITS):
                    return watcher()[path]
                asked.append(path)
                return answers[path.split("/")[3]]

            screen = io.StringIO()
            with contextlib.redirect_stdout(screen), unittest.mock.patch.object(night_github, "check_environments", lambda repo, fetch: fetch(f"/repos/oplf-svg/{repo}")), unittest.mock.patch.object(night_github, "clock", lambda: NOW):
                # No cloud, so nothing of one is there.
                code = night.main(["github"], env={"GITHUB_TOKEN": token, "GITHUB_REPOSITORY": f"oplf-svg/{REPO}"}, run=None, send=None, fetch=fetch)
            self.assertNotIn("github-token", screen.getvalue())
            return code, screen.getvalue().splitlines()

        good = {repo: [] for repo in night_github.SUBJECTS}
        self.assertEqual(check(good), (0, [f"ok   find the rules of {repo}: {fine}" for repo in night_github.SUBJECTS] + [f"ok   {SEEN}: {fine}", f"ok   {CLOCKS}: {fine}"]))
        self.assertEqual(asked, [f"/repos/oplf-svg/{repo}" for repo in night_github.SUBJECTS])
        for repo in night_github.SUBJECTS:
            code, output = check(good | {repo: ["environment plan does not exist", "repo is not public"]})
            self.assertEqual((code, [line for line in output if line.startswith("FAIL")]), (1, [f"FAIL find the rules of {repo}: environment plan does not exist; repo is not public, should be {fine}"]))
            self.assertEqual(len(output), len(night_github.SUBJECTS) + 2)
        self.assertEqual(check(good, token=""), (1, ["Not checked. Not set: GITHUB_TOKEN."]))

    def test_a_refusal_by_github_is_no_success(self):
        for problem, line in ((night_github.LimitReached(), "Not checked. GitHub did not show the rules of webhook-platform: not allowed, or asked too often."), (TimeoutError("x"), "Stopped by TimeoutError.")):
            def fetch(path, problem=problem):
                raise problem

            screen = io.StringIO()
            with contextlib.redirect_stdout(screen):
                code = night.main(["github"], env={"GITHUB_TOKEN": "x"}, fetch=fetch)
            self.assertEqual((code, screen.getvalue().splitlines()), (1, [line]))

    def test_with_the_real_checks(self):
        # Everything as it should be in the one repo that the stand-in knows, and nothing known about the others.
        def look(change=None):
            data = copy.deepcopy(GOOD)
            if change:
                change(data)
            screen = io.StringIO()
            with contextlib.redirect_stdout(screen):
                code = night.main(["github"], env={"GITHUB_TOKEN": "x"}, fetch=data.get)
            return code, dict(line[5:].rsplit(": ", 1) for line in screen.getvalue().splitlines() if REPO in line), screen.getvalue()

        code, found, screen = look()
        self.assertEqual((code, found), (1, {f"find the rules of {REPO}": "in place"}))
        self.assertEqual(screen.count("repo does not exist or is not public"), 4)
        _, found, _ = look(lambda d: d[f"/repos/oplf-svg/{REPO}/environments"]["environments"][0].update(protection_rules=[{"type": "branch_policy"}]))
        self.assertEqual(found, {f"find the rules of {REPO}": "environment production must have a required reviewer, should be in place"})


class Watcher(unittest.TestCase):
    def found(self, answers):
        return night_github.watcher_problems(answers.get, NOW)

    def test_a_green_run_by_the_clock_within_the_limit(self):
        for hours in (0, 6, 30, 36):
            self.assertEqual(self.found(watcher(hours)), [], hours)
        self.assertEqual(self.found(watcher(37)), ["last green run by the clock was 37 hours ago"])
        self.assertEqual(self.found(watcher(900)), ["last green run by the clock was 900 hours ago"])

    def test_one_that_never_ran_counts_from_the_day_it_was_added(self):
        self.assertEqual(self.found(watcher(None, added=10)), [])
        self.assertEqual(self.found(watcher(None, added=40)), ["no green run by the clock since it was added 40 hours ago"])
        # A new file does not excuse an old run.
        self.assertEqual(self.found(watcher(50, added=10)), ["last green run by the clock was 50 hours ago"])

    def test_switched_off_is_red_at_once(self):
        for state in ("disabled_manually", "disabled_inactivity"):
            self.assertEqual(self.found(watcher(1, state=state)), [f"it is off ({state})"])

    def test_what_cannot_be_read_is_red(self):
        for listing in (None, {}, {"workflows": []}, {"workflows": [{"id": 7, "path": ".github/workflows/dns.yml", "state": "active"}]}):
            self.assertEqual(self.found(watcher() | {LISTING: listing}), ["there is no watch.yml"])
        for runs in (None, {}):
            self.assertEqual(self.found(watcher() | {RUNS: runs}), ["its runs cannot be read"])
            self.assertEqual(self.found(watcher(state="disabled_manually") | {RUNS: runs}), ["it is off (disabled_manually)", "its runs cannot be read"])

    def test_the_night_says_it_and_is_red(self):
        def look(answers, refuse=None):
            def fetch(path):
                if path == refuse:
                    raise night_github.LimitReached()
                return answers[path]

            screen = io.StringIO()
            with contextlib.redirect_stdout(screen), unittest.mock.patch.object(night_github, "check_environments", lambda repo, fetch: []), unittest.mock.patch.object(night_github, "clock", lambda: NOW):
                code = night.main(["github"], env={"GITHUB_TOKEN": "x"}, fetch=fetch)
            return code, screen.getvalue().splitlines()

        good, clocks = [f"ok   find the rules of {repo}: in place" for repo in night_github.SUBJECTS], f"ok   {CLOCKS}: in place"
        self.assertEqual(look(watcher()), (0, [*good, f"ok   {SEEN}: in place", clocks]))
        self.assertEqual(look(watcher(48, state="disabled_manually")), (1, [*good, f"FAIL {SEEN}: it is off (disabled_manually); last green run by the clock was 48 hours ago, should be in place", clocks]))
        self.assertEqual(look(watcher(), refuse=RUNS), (1, [*good, f"Not checked. GitHub did not show what it takes to {SEEN}: not allowed, or asked too often."]))
        quiet = watcher() | {COMMITS: [{"commit": {"committer": {"date": ago(24 * 51)}}}]}
        self.assertEqual(look(quiet), (1, [*good, f"ok   {SEEN}: in place", f"FAIL {CLOCKS}: no commit on main for 51 days, GitHub turns the clocks off at 60, should be in place"]))

    def test_a_warning_before_github_switches_every_clock_off(self):
        def quiet(days):
            return night_github.quiet_problems({COMMITS: [{"commit": {"committer": {"date": ago(24 * days)}}}]}.get, NOW)

        self.assertEqual((quiet(0), quiet(49)), ([], []))
        self.assertEqual(quiet(50), ["no commit on main for 50 days, GitHub turns the clocks off at 60"])
        for commits in (None, []):
            self.assertEqual(night_github.quiet_problems({COMMITS: commits}.get, NOW), ["the commits on main cannot be read"])

    def test_it_is_the_file_that_the_clock_starts_and_the_job_may_read_runs(self):
        root = pathlib.Path(__file__).resolve().parents[2]
        self.assertIn("schedule:", (root / night_github.WATCHER).read_text(encoding="utf-8"))
        job = re.search(r"(?ms)^  github:\n(.*?)^  \w+:\n", (root / ".github/workflows/nightly-destroy.yml").read_text(encoding="utf-8"))[1]
        self.assertIn("      actions: read\n", job)
        self.assertLess(abs((datetime.datetime.now(datetime.timezone.utc) - night_github.clock()).total_seconds()), 60)


if __name__ == "__main__":
    unittest.main()
