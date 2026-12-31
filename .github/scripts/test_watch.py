"""watch.py against a pretended GitHub, and against the real one's answers as of 21 December 2026. Nothing real is called."""

import ast
import contextlib
import copy
import datetime
import io
import json
import pathlib
import re
import tempfile
import types
import unittest
import unittest.mock
import urllib.parse

import repair
import watch

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NOW = datetime.datetime(2027, 1, 20, 9, 0, tzinfo=datetime.timezone.utc)
APP = "oplf-svg-repair[bot]"


def quick():
    return watch.patient.Patience(sleep=lambda wait: None)


def ago(hours):
    return (NOW - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


class GitHub:
    """One daily workflow, "check", with the runs given: (event, hours ago, {job: conclusion, or the log of a red one})."""

    def __init__(self, *runs, waiting=(), pulls=(), state="active", made=500, conclusion=None):
        self.waiting, self.pulls, self.state, self.made, self.logs, self.runs = waiting, pulls, state, made, {}, []
        for number, (event, hours, jobs) in enumerate(runs, 1):
            entries = []
            for place, (job, end) in enumerate(jobs.items()):
                known = end in ("success", "skipped", "cancelled", "timeout", "neutral", "timed_out", None)
                entries.append({"id": number * 100 + place, "name": job, "conclusion": ("cancelled" if end == "timeout" else end) if known else "failure", "completed_at": ago(hours),
                                "steps": [] if end == "cancelled" else [{}]})
                if not known:
                    self.logs[number * 100 + place] = f"2027-01-20T07:00:00.0000000Z {end}\n2027-01-20T07:00:01.0000000Z ##[error]Process completed with exit code 1."
            ends = [one["conclusion"] for one in entries]
            self.runs.append(({"id": number, "path": ".github/workflows/check.yml", "created_at": ago(hours), "updated_at": ago(hours), "run_started_at": ago(hours),
                               "conclusion": conclusion or next((one for one in ("failure", "cancelled") if one in ends), "success"), "head_repository": {"full_name": watch.REPO}}, event, entries))

    def fetch(self, path):
        if "status=waiting" in path:
            return {"total_count": len(self.waiting), "workflow_runs": [
                {"id": 900 + n, "path": f".github/workflows/{name}.yml", "run_started_at": ago(hours), "created_at": ago(hours), "head_branch": "main", "head_repository": {"full_name": watch.REPO}}
                for n, (name, hours) in enumerate(self.waiting)]}
        if "/pulls?" in path:
            page = int(path.rpartition("=")[2])
            return [{"number": number, "user": {"type": kind}, "draft": draft, "created_at": ago(hours), "head": {"repo": {"full_name": home}}}
                    for number, kind, draft, hours, home in ((*pull, watch.REPO)[:5] for pull in self.pulls[page * 100 - 100:page * 100])]
        if "/actions/workflows?" in path:
            return {"workflows": [{"id": 5, "path": ".github/workflows/check.yml", "state": self.state, "created_at": ago(self.made).replace("Z", ".000Z")},
                                  {"id": 6, "path": "dynamic/dependabot/updates", "state": "active", "created_at": ago(500)}]}
        asked = re.search(r"/workflows/5/runs\?branch=main&event=(\w+)&", path)
        if asked:
            return {"workflow_runs": sorted((run for run, event, _ in self.runs if event == asked[1]), key=lambda run: run["created_at"], reverse=True)}
        number = int(re.search(r"/runs/(\d+)/jobs", path)[1])
        return {"jobs": next(jobs for run, _, jobs in self.runs if run["id"] == number)}

    def look(self, packages=False, cron="7 7 * * *"):
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "check.yml").write_text(f'on:\n  schedule:\n    - cron: "{cron}"\n')
            (pathlib.Path(folder) / "other.yml").write_text("on:\n  push:\n")
            return watch.checked(watch.problems(self.fetch, self.logs.__getitem__, lambda: packages, NOW, pathlib.Path(folder)))


def kinds(found):
    return [(one["kind"], one["workflow"], one["job"]) for one in found["problems"]]


LOST = "Stopped. Events were lost. Finished runs of GitHub's that are not in the store: 41."
DIFFERS = "Stopped. What is live is not what main says: it is switched off, somebody has changed it, or a deploy waits."
SAID = {
    LOST: "lost-events",
    "Stopped. Whether events were lost could not be checked: GitHub named no run at all.": "lost-events",
    "Stopped. once does not hold: runs checked 1, seen==stored 0, mismatches 1.": "once-broken",
    "Stopped. once was not counted: there is no job job-live-once.": "once-broken",
    "Stopped. once was not counted: there is no table yet.": "once-broken",
    "Stopped. once was not counted: the table holds no run.": "once-broken",
    "Stopped. once was not counted: the database holds no run.": "once-broken",
    "Stopped. once was not counted, or does not hold: the job's newest run says Failed.": "once-broken",
    "Stopped. once does not hold, or could not be counted: the table lost what it held between two readings.": "once-broken",
    DIFFERS: "live-differs",
    "Stopped. The database's firewall is not Azure's services only: run the workflow live, step start. If that refuses, live/README.md says what then.": "firewall-open",
    "Stopped. The arrival test did not pass: What GitHub sent arrived at another receiver, and not here.": "not-arrived",
    "Stopped. The arrival test could not start: GitHub said 403.": "not-arrived",
    "Stopped. What main says was undone: run 7 brought version 4, and went back to 3.": "undone",
    "Stopped. The undo did not do its work: AWS refused lambda update-alias: PreconditionFailedException.": "undo-failed",
    "Stopped. The arrival test after the undo did not pass: Nobody answers at the receiver's address.": "undo-failed",
    "Stopped. Coming back after the stop did not work: GitHub did not say what the earlier runs did.": "not-restarted",
    "no-dangling-names: does not hold.": "zone-wrong",
    "no-dangling-names: not checked. The zone could not be read.": "zone-wrong",
    "daily: DNSSEC, CAA, HSTS do not all hold.": "zone-wrong",
    "The looks could not run: OSError.": "zone-wrong",
    "What is in the zone is not what main says: somebody changed it, or an apply waits.": "live-differs",
}


class Kinds(unittest.TestCase):
    def test_each_sentence_gives_its_kind(self):
        for sentence, kind in SAID.items():
            with self.subTest(sentence=sentence):
                self.assertEqual(kinds(GitHub(("schedule", 3, {"look": sentence})).look()), [(kind, "check", "look")])

    def test_a_rehearsal_is_told_apart_from_a_real_failure(self):
        mark, then = "This is rehearsal 1 of the undo: words.", "2027-01-20T07:00:00.0Z "
        for sentence, kind in SAID.items():
            with self.subTest(sentence=sentence):
                self.assertEqual(watch.reasons(f"{then}{mark}\n{then}{sentence}"), ["rehearsal" if kind in ("not-arrived", "undone") else kind])
        self.assertEqual(watch.reasons(f"{then}{mark}\n{then}Stopped. Something new."), ["unknown"])
        # The deploy that a rehearsal lets fail. Its log has the mark from its start, so any other red of it stays a real one.
        failed = "Stopped. Rehearsal 2 of the undo lets this deploy fail here, on purpose."
        self.assertEqual(watch.reasons(f"{then}{mark}\n{then}{failed}"), ["rehearsal"])
        self.assertEqual(watch.reasons(f"{then}{mark}\n{then}{failed}\n{then}Stopped. Something new."), ["rehearsal", "unknown"])
        self.assertEqual(watch.reasons(f"{then}{mark}\n{then}Stopped. The receiver did not answer a stranger as it should."), ["unknown"])
        self.assertEqual(watch.reasons(f"{then}echo {mark}\n{then}{next(iter(SAID))}"), ["lost-events"])
        self.assertIn("rehearsal", watch.title(watch.problem("rehearsal", "live-aws", "arrived")))

    def test_a_coloured_line_is_read_and_one_in_the_middle_is_not(self):
        self.assertEqual(watch.reasons(f"\ufeff2027-01-20T07:00:00.0000000Z \x1b[31m{LOST}\x1b[0m"), ["lost-events"])
        self.assertEqual(watch.reasons(f"2027-01-20T07:00:00.0000000Z echo {LOST}"), [])

    def test_each_sentence_is_one_that_our_scripts_print(self):
        # Changed there and not here, a problem would become "unknown" without a word.
        places = [path for folder in ("bootstrap/scripts", ".github/scripts", "live/deploy", "live-aws/deploy", "live-gcp/deploy", "dns/deploy", "dns/look", "site/deploy", "site/scripts")
                  for path in (ROOT / folder).iterdir() if path.suffix in (".py", ".mjs") and "test" not in path.name and path.name != "watch.py"]
        text = "\n".join(path.read_text() for path in places)
        for part in ("once does not hold", "once was not counted", "What is live is not what main says", "The database's firewall is not Azure's services only",
                     "Stopped. The arrival test did not pass: ", "Stopped. The arrival test could not start: ", "Stopped. Coming back after the stop did not work: ", "This is rehearsal {", " of the undo lets this deploy fail here, on purpose.",
                     "no-dangling-names: does not hold.", "no-dangling-names: not checked. ", "daily: not checked. ", "do not all hold", "The looks could not run: ",
                     "What is in the zone is ", "not what main says: somebody changed it", " package versions: ", "still waits to be merged or closed.",
                     "of this workflow, started by a newer push to main, exists;", "resend: nothing more is asked: "):
            with self.subTest(part=part):
                self.assertIn(part, text)
        if (ROOT / "bootstrap/scripts/lost.py").exists():
            for part in ("Events were lost.", "Whether events were lost could not be checked"):
                self.assertIn(part, text)

    def test_a_count_of_nothing_says_so_and_is_no_trouble_of_its_own(self):
        # The look before a deploy prints this and stays green: a job that is red for something else is not about `once`.
        self.assertEqual(watch.reasons(f"once: nothing was checked: the table holds no run.\n{DIFFERS}"), ["live-differs"])
        one = watch.problem("once-broken", "live-aws", "look", ago(1), [1])
        self.assertEqual(watch.title(one), "live-aws: the claim once did not pass")
        self.assertIn("or nothing was counted (no run, no store, a failed or old job)", watch.body(one, ago(1), "2027-01-20"))

    def test_two_reasons_are_two_problems(self):
        self.assertEqual(kinds(GitHub(("schedule", 3, {"look": f"{LOST}\n2027-01-20T07:00:00.0Z {DIFFERS}"})).look()),
                         [("live-differs", "check", "look"), ("lost-events", "check", "look")])

    def test_a_resend_that_asks_nothing_has_no_issue_beside_the_lost_event(self):
        refused = "resend: nothing more is asked: the receiver did not take the newest delivery, so it may be down."
        self.assertEqual(kinds(GitHub(("schedule", 3, {"look": LOST, "resend": refused})).look()), [("lost-events", "check", "look")])
        # One that did not get as far as our script is a broken resend.
        self.assertEqual(kinds(GitHub(("schedule", 3, {"look": LOST, "resend": "timed_out"})).look()), [("lost-events", "check", "look"), ("resend-broken", "check", "resend")])

    def test_a_broken_resend_is_a_trouble_of_its_own(self):
        for reason in ("GitHub answered 403.", "there is no token.", "stopped by KeyError.", "a reason that somebody adds later."):
            found = GitHub(("schedule", 3, {"look": LOST, "resend": f"resend: nothing more is asked: {reason}"})).look()
            self.assertEqual(kinds(found), [("lost-events", "check", "look"), ("resend-broken", "check", "resend")], reason)

    def test_what_the_receiver_answered_changes_no_reason(self):
        for stop in ("the receiver did not take the newest delivery, so it may be down.", "GitHub refused."):
            log = f"resend: nothing more is asked: {stop}"
            for said in ("resend: run 7, attempt 1: the receiver answered not stored.", "resend: the receiver answered the newest delivery: not stored."):
                self.assertEqual(watch.reasons(f"{said}\n{log}"), watch.reasons(log), said)

    def test_only_these_reasons_of_resend_are_left_to_the_lost_event(self):
        """Each reason that resend.py can give, read from its source. One that is added, or a wider pattern, shows here."""
        source = ast.parse((ROOT / "bootstrap/scripts/resend.py").read_text())
        said = ["".join(part.value if isinstance(part, ast.Constant) else "403" for part in getattr(call.args[0], "values", call.args))
                for call in ast.walk(source) if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "Unclear"]
        self.assertGreater(len(set(said)), 10)
        folded = {reason for reason in [*said, "stopped by OSError."] if watch.reasons(f"resend: nothing more is asked: {reason}") == ["not-asked-again"]}
        self.assertEqual(folded, {"the receiver did not take the newest delivery, so it may be down.", "this is a later attempt of the run.",
                                  "there are too many failed deliveries to tell which is which.", "there are too many deliveries to tell which is which.",
                                  "there are more deliveries than can be read.", "no missing run has a delivery that can be asked for."})
        for reason in {*said, "stopped by OSError."} - folded:
            self.assertEqual(watch.reasons(f"resend: nothing more is asked: {reason}"), ["resend-broken"], reason)
        for line in ("resend: asking GitHub to send the delivery of run 41, attempt 1, again.", "resend: run 41, attempt 1: not asked. Words.",
                     "echo resend: nothing more is asked: GitHub answered 403.",
                     "echo resend: nothing more is asked: this is a later attempt of the run.", "resend: GitHub took 0 requests."):
            self.assertEqual(watch.reasons(line), [], line)

    def test_a_second_error_does_not_hide_behind_a_resend_that_asks_nothing(self):
        quiet = "resend: nothing more is asked: this is a later attempt of the run."
        ended = "##[error]Process completed with exit code 1."
        self.assertEqual(watch.reasons(f"{quiet}\n{ended}"), ["not-asked-again"])
        self.assertEqual(watch.reasons(f"{quiet}\n{ended}\n##[error]Something else."), ["not-asked-again", "unknown"])
        self.assertEqual(kinds(GitHub(("schedule", 3, {"resend": f"{quiet}\n2027-01-20T07:00:00.0Z ##[error]Something else."})).look()), [("resend-broken", "check", "resend")])
        # Other jobs give their reasons as before.
        self.assertEqual(watch.reasons(f"{LOST}\n{ended}\n{ended}"), ["lost-events"])

    def test_one_that_is_not_known_does_not_hide_behind_one_that_is(self):
        for more in ("Stopped by OSError.", "Stopped. Something new."):
            self.assertEqual(kinds(GitHub(("schedule", 3, {"look": f"{LOST}\n2027-01-20T07:00:00.0Z {more}"})).look()), [("lost-events", "check", "look"), ("unknown", "check", "look")])

    def test_a_red_job_without_a_known_sentence_is_unknown(self):
        for end in ("Stopped. Something new.", "timed_out", "cancelled"):
            self.assertEqual(kinds(GitHub(("schedule", 3, {"look": end})).look()), [("unknown", "check", "look")], end)
        self.assertEqual(kinds(GitHub(("schedule", 3, {}), conclusion="startup_failure").look()), [("unknown", "check", "")])

    def test_a_workflow_that_could_not_start_is_over_when_one_starts(self):
        github = GitHub(("schedule", 3, {"look": LOST}), ("schedule", 27, {}))
        github.runs[1][0]["conclusion"] = "startup_failure"
        found = github.look()
        self.assertEqual(kinds(found), [("lost-events", "check", "look")])
        self.assertIn(["check", ""], found["green"])

    def test_packages(self):
        self.assertEqual(kinds(GitHub(("schedule", 3, {"look": "success"})).look(packages=True)), [("package-notice", "site", "")])
        found = GitHub(("schedule", 3, {"look": "success"})).look(packages=None)
        self.assertEqual(kinds(found), [("unknown", "site", "packages")])
        # What was not looked at closes nothing.
        self.assertNotIn("package-notice", found["looked"])
        # The build of a push says it too: that is the same problem, not a second one.
        self.assertEqual(kinds(GitHub(("schedule", 3, {"look": "success"}), ("push", 2, {"build": "639 package versions: 4 new, 0 looked at"})).look(packages=True)),
                         [("package-notice", "site", "")])


class Runs(unittest.TestCase):
    def test_all_green(self):
        found = GitHub(("schedule", 3, {"look": "success", "deploy": "skipped"})).look()
        self.assertEqual((found["problems"], found["green"]), ([], [["watch", "pull requests"], ["check", ""], ["check", "look"], ["site", "packages"]]))
        self.assertEqual(found["looked"], ["did-not-run", "waits-for-owner", "package-notice"])

    def test_red_runs_in_a_row_are_one_problem(self):
        found = GitHub(("schedule", 3, {"look": LOST}), ("schedule", 27, {"look": LOST}), ("schedule", 51, {"look": "success"}), ("schedule", 75, {"look": LOST})).look()
        self.assertEqual([(one["runs"], one["since"]) for one in found["problems"]], [([1, 2], ago(27))])

    def test_a_push_does_not_end_what_the_clock_found(self):
        found = GitHub(("push", 1, {"look": "success"}), ("schedule", 3, {"look": LOST})).look()
        self.assertEqual(kinds(found), [("lost-events", "check", "look")])
        self.assertNotIn(["check", "look"], found["green"])

    def test_the_clock_ends_what_an_earlier_push_found_and_not_a_later_one(self):
        self.assertEqual(kinds(GitHub(("schedule", 3, {"look": "success"}), ("push", 5, {"look": "Stopped. Busy."})).look()), [])
        self.assertEqual(kinds(GitHub(("push", 1, {"look": "Stopped. Busy."}), ("schedule", 3, {"look": "success"})).look()), [("unknown", "check", "look")])

    def test_a_red_deploy_stays_until_a_deploy_is_green(self):
        red = ("push", 50, {"look": "success", "deploy": "Stopped. Busy."})
        clock = ("schedule", 3, {"look": "success", "deploy": "skipped"})
        self.assertEqual(kinds(GitHub(clock, ("push", 40, {"look": "success", "deploy": "skipped"}), red).look()), [("unknown", "check", "deploy")])
        self.assertEqual(kinds(GitHub(clock, ("workflow_dispatch", 40, {"look": "success", "deploy": "success"}), red).look()), [])

    def test_a_replaced_or_cancelled_deploy_is_no_problem(self):
        replaced = "Run 9 of this workflow, started by a newer push to main, exists; run 8 does nothing. The newer run deploys at least as much. Nothing was done."
        clock = ("schedule", 3, {"look": "success"})
        for end in (replaced, "cancelled", None):
            self.assertEqual(kinds(GitHub(clock, ("push", 5, {"deploy": end})).look()), [], end)
            # And it hides no older red one.
            self.assertEqual(kinds(GitHub(clock, ("push", 5, {"deploy": end}), ("push", 9, {"deploy": "Stopped. Busy."})).look()), [("unknown", "check", "deploy")], end)

    def test_a_deploy_that_ran_out_of_its_time_is_red(self):
        clock = ("schedule", 3, {"look": "success"})
        self.assertEqual(kinds(GitHub(clock, ("push", 5, {"deploy": "timeout"})).look()), [("unknown", "check", "deploy")])
        # Unless a newer push took its place.
        self.assertEqual(kinds(GitHub(clock, ("push", 4, {"deploy": "success"}), ("push", 5, {"deploy": "timeout"})).look()), [])
        found = GitHub(clock, ("push", 4, {"deploy": "skipped"}), ("push", 5, {"deploy": "timeout"}), ("push", 40, {"deploy": "success"})).look()
        # Neither red nor green: an issue that is open stays. What was red before it still is.
        older = GitHub(clock, ("push", 4, {"deploy": "skipped"}), ("push", 5, {"deploy": "timeout"}), ("push", 40, {"deploy": "Stopped. Busy."}), ("push", 60, {"deploy": "success"}))
        self.assertEqual(kinds(older.look()), [("unknown", "check", "deploy")])
        self.assertEqual((kinds(found), ["check", "deploy"] in found["green"]), ([], False))
        found = GitHub(clock, ("push", 4, {"deploy": "skipped"}), ("push", 5, {"deploy": "cancelled"}), ("push", 40, {"deploy": "success"})).look()
        self.assertIn(["check", "deploy"], found["green"])

    def test_a_check_that_began_before_the_red_run_does_not_end_it(self):
        github = GitHub(("schedule", 2, {"look": "success"}), ("push", 3, {"look": "Stopped. Busy."}))
        github.runs[0][0]["run_started_at"] = ago(4)
        self.assertEqual(kinds(github.look()), [("unknown", "check", "look")])

    def test_the_night_run_tells_of_itself_but_for_the_job_that_tells(self):
        github = GitHub(("schedule", 3, {"aws": "Stopped. Busy.", "tell": "Stopped. Busy."}))
        with unittest.mock.patch.object(watch, "TOLD_BY_ITSELF", {"check": "tell"}):
            self.assertEqual(kinds(github.look()), [("unknown", "check", "tell")])
        self.assertIn("  tell:\n", (watch.WORKFLOWS / "nightly-destroy.yml").read_text())

    def test_a_run_of_another_repository_does_not_count(self):
        github = GitHub(("schedule", 3, {"look": "success"}), ("push", 1, {"look": LOST}))
        github.runs[1][0]["head_repository"] = {"full_name": "someone/cloud-labs"}
        self.assertEqual(kinds(github.look()), [])


JOBS = ("read", "ready", "think", "check", "think-again", "check-again", "propose", "answer")
STRANGER = 41


class Repair:
    """The workflow repair. Each run: (event, hours ago, {job: conclusion, or the log of a red one}), and what else GitHub says of
    it. A job that is not named was skipped. Its list of runs filters by event and actor and gives one page, as GitHub's does."""

    def __init__(self, *runs, there=True):
        self.there, self.asked, self.logs, self.runs = there, [], {}, []
        for number, (event, hours, jobs, *more) in enumerate(runs, 1):
            more = more[0] if more else {}
            actor = more.get("actor", (watch.WATCHER_LOGIN, watch.WATCHER) if event == "issues" else ("somebody", 228823995))
            entries = []
            for place, job in enumerate(JOBS):
                end = jobs.get(job, "skipped")
                known = end in ("success", "skipped", "cancelled", "timeout", "never", None)
                entries.append({"id": number * 100 + place, "name": job, "completed_at": ago(hours), "steps": [] if end in ("skipped", "never") else [{}],
                                "conclusion": ("cancelled" if end in ("timeout", "never") else end) if known else "failure"})
                if not known:
                    self.logs[number * 100 + place] = f"2027-01-20T07:00:00.0000000Z {end}\n2027-01-20T07:00:01.0000000Z ##[error]Process completed with exit code 1."
            ends = [one["conclusion"] for one in entries]
            conclusion = next((one for one in ("failure", "cancelled", "success") if one in ends), "skipped")
            run = {"id": number, "created_at": ago(hours), "updated_at": ago(hours), "run_started_at": ago(hours), "conclusion": more.get("conclusion", conclusion),
                   "run_attempt": more.get("attempt", 1), "actor": {"login": actor[0], "id": actor[1]}, "head_repository": {"full_name": watch.REPO}}
            self.runs.append((run, event, entries))

    def fetch(self, path):
        self.asked.append(path)
        if "status=waiting" in path:
            return {"total_count": 0, "workflow_runs": []}
        if "/pulls?" in path:
            return []
        if "/actions/workflows?" in path:
            return {"workflows": [{"id": 7, "path": ".github/workflows/repair.yml", "state": "active", "created_at": ago(500)}] if self.there else []}
        listed = re.search(r"/workflows/7/runs\?(.*)", path)
        if listed and self.there:
            want = dict(urllib.parse.parse_qsl(listed[1]))
            runs = [run for run, event, _ in self.runs if event == want["event"] and want.get("actor", run["actor"]["login"]) == run["actor"]["login"]]
            return {"workflow_runs": sorted(runs, key=lambda run: run["created_at"], reverse=True)[:int(want["per_page"])]}
        number, first = re.search(r"/runs/(\d+)(/attempts/1)?/jobs", path).groups()
        run, _, jobs = self.runs[int(number) - 1]
        if run["run_attempt"] > 1 and not first:  # Every job of repair.yml does nothing in a later attempt.
            return {"jobs": [job | {"conclusion": "skipped", "steps": []} for job in jobs]}
        return {"jobs": jobs}

    def look(self):
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "repair.yml").write_text("on:\n  issues:\n    types: [opened]\n  workflow_dispatch:\n")
            return watch.checked(watch.problems(self.fetch, self.logs.__getitem__, lambda: False, NOW, pathlib.Path(folder)))

    def job_questions(self):
        return sum("/jobs" in path for path in self.asked)


class RepairRuns(unittest.TestCase):
    """A run of repair that an issue started. Nothing else looks at it."""

    RED = "Stopped by KeyError."
    FAILED = {"read": "success", "ready": "success", "think": RED}
    GOOD = {"read": "success", "ready": "success", "think": "success", "check": "success", "propose": "success", "answer": "success"}
    NOTHING = {"read": "success"}  # About an issue that is no error in a receiver, such as the watcher's own about repair.

    def red(self, found):
        return [(one["kind"], one["job"], one["runs"]) for one in found["problems"]]

    def test_a_failed_run_that_the_watchers_issue_started_is_a_problem(self):
        github = Repair(("issues", 3, self.FAILED))
        found = github.look()
        self.assertEqual(self.red(found), [("unknown", "think", [1])])
        self.assertEqual(watch.title(found["problems"][0]), "repair: think is red, and no known sentence says why")
        self.assertNotIn(["repair", "think"], found["green"])

    def test_the_constants_are_those_of_repair(self):
        self.assertEqual(watch.WATCHER, repair.WATCHER)

    def test_strangers_issues_say_nothing_and_cost_no_question(self):
        stranger = {"actor": ("stranger", STRANGER)}
        runs = [("issues", 1, {}, stranger) for _ in range(300)]
        github = Repair(("issues", 3, self.FAILED), *runs)
        self.assertEqual(self.red(github.look()), [("unknown", "think", [1])])
        self.assertEqual(github.job_questions(), 1)
        alone = Repair(*runs)
        found = alone.look()
        self.assertEqual((found["problems"], alone.job_questions()), ([], 0))
        self.assertNotIn(["repair", "think"], found["green"])

    def test_only_a_run_of_the_apps_number_counts(self):
        # The name can be given up and taken by somebody else.
        github = Repair(("issues", 3, self.FAILED, {"actor": (watch.WATCHER_LOGIN, STRANGER)}))
        self.assertEqual((github.look()["problems"], github.job_questions()), ([], 0))

    def test_a_run_that_only_read_says_nothing(self):
        # The watcher's issue about a failed repair starts one. It must not turn anything green.
        found = Repair(("issues", 1, self.NOTHING), ("issues", 3, {"read": self.RED}), ("issues", 5, self.GOOD)).look()
        self.assertEqual(self.red(found), [("unknown", "read", [2])])
        self.assertEqual(found["green"].count(["repair", "read"]), 0)
        found = Repair(("issues", 1, self.NOTHING)).look()
        self.assertEqual([check for check in found["green"] if check[0] == "repair"], [])

    def test_runs_that_say_nothing_do_not_push_a_failure_out_of_sight(self):
        runs = [("issues", 2, self.NOTHING) for _ in range(15)] + [("workflow_dispatch", 2, self.NOTHING) for _ in range(5)]
        github = Repair(("issues", 3, self.FAILED), *runs)
        self.assertEqual(self.red(github.look()), [("unknown", "think", [1])])
        self.assertEqual(github.job_questions(), 21)

    def test_a_job_that_never_began_or_is_not_over_says_nothing(self):
        for jobs in ({"read": "never"}, {"read": None}, {"read": "success", "think": None}):
            newer = [("issues", 1, jobs, {"conclusion": "cancelled" if "never" in jobs.values() else None}) for _ in range(watch.RUNS)]
            self.assertEqual(self.red(Repair(("issues", 3, self.FAILED), *newer).look()), [("unknown", "think", [1])], jobs)

    def test_the_questions_for_jobs_have_an_end(self):
        github = Repair(*(("issues", 2, self.NOTHING) for _ in range(200)))
        github.look()
        self.assertEqual(github.job_questions(), watch.LOOKED)

    def test_the_questions_of_an_ordinary_look(self):
        github = Repair(("issues", 3, self.GOOD), ("issues", 27, self.GOOD))
        github.look()
        self.assertEqual(sum("event=issues" in path for path in github.asked), 1)
        self.assertEqual(github.job_questions(), 2)
        # Enough runs that say something end the questions.
        github = Repair(*(("issues", 3, self.GOOD) for _ in range(watch.RUNS * 2)))
        github.look()
        self.assertEqual(github.job_questions(), watch.RUNS)

    def test_a_job_that_ran_out_of_its_time_is_red_although_runs_came_after_it(self):
        # repair waits in line: a newer run replaces nothing.
        found = Repair(("issues", 1, {"read": "success", "answer": "success"}), ("issues", 3, {"read": "success", "think": "timeout"}), ("issues", 9, self.GOOD)).look()
        self.assertEqual(self.red(found), [("unknown", "think", [2])])
        # One that never began only waited.
        self.assertEqual(Repair(("issues", 3, {"read": "never"})).look()["problems"], [])

    def test_running_a_run_again_does_not_hide_how_it_failed(self):
        for event, conclusion in (("issues", "skipped"), ("issues", "success"), ("workflow_dispatch", "skipped")):
            github = Repair((event, 3, self.FAILED, {"attempt": 2, "conclusion": conclusion}), ("issues", 27, self.GOOD))
            found = github.look()
            self.assertEqual(self.red(found), [("unknown", "think", [1])], conclusion)
            self.assertNotIn(["repair", "think"], found["green"])

    def test_a_later_run_that_works_ends_it(self):
        found = Repair(("issues", 1, self.GOOD), ("issues", 3, self.FAILED)).look()
        self.assertEqual(found["problems"], [])
        self.assertIn(["repair", "think"], found["green"])
        # A run where no model was asked ends no trouble of the job that asks one.
        found = Repair(("issues", 1, {"read": "success", "answer": "success"}), ("issues", 3, self.FAILED)).look()
        self.assertEqual(self.red(found), [("unknown", "think", [2])])

    def test_one_started_by_hand_is_still_seen(self):
        self.assertEqual(self.red(Repair(("workflow_dispatch", 3, self.FAILED)).look()), [("unknown", "think", [1])])

    def test_a_run_that_could_not_start(self):
        found = Repair(("issues", 3, {}, {"conclusion": "startup_failure"})).look()
        self.assertEqual(self.red(found), [("unknown", "", [1])])

    def test_nothing_is_asked_before_the_workflow_is_there(self):
        github = Repair(there=False)
        found = github.look()
        self.assertEqual(found["problems"], [])
        self.assertEqual([path for path in github.asked if "/workflows/" in path], [])

    def test_a_404_for_a_workflow_that_is_listed_stops_the_look(self):
        ask = lambda *_: (404, b"", None)
        refused, _ = watch.reader("t", ask=ask, patience=quick())
        for event in ("push", "workflow_dispatch", "issues"):
            github = Repair()
            fetch = github.fetch
            github.fetch = lambda path: refused(path) if f"event={event}&" in path else fetch(path)
            with self.subTest(event=event), self.assertRaisesRegex(watch.Stop, "404"):
                github.look()

    def test_no_sentence_in_a_log_of_repair_gives_another_kind(self):
        for sentence in (*SAID, "Stopped. The import on import/2027-01-18 still waits to be merged or closed.", "639 package versions: 4 new, 0 looked at",
                         "Run 9 of this workflow, started by a newer push to main, exists; run 8 does nothing."):
            found = Repair(("issues", 3, {"think": sentence})).look()
            self.assertEqual(self.red(found), [("unknown", "think", [1])], sentence)

    def test_what_a_person_closed_stays_closed_and_a_good_run_closes(self):
        def states(issues):
            return [one["state"] for one in issues.issues.values()]

        failed = Repair(("issues", 3, self.FAILED)).look()
        good = Repair(("issues", 1, self.GOOD), ("issues", 3, self.FAILED)).look()
        issues = Issues()
        with contextlib.redirect_stdout(io.StringIO()):
            watch.tell(failed, issues, APP, NOW)
            watch.tell(good, issues, APP, NOW)
            self.assertEqual(states(issues), ["closed"])
            issues = Issues()
            watch.tell(failed, issues, APP, NOW)
            issues.close()
            watch.tell(failed, issues, APP, NOW + datetime.timedelta(days=2))
            self.assertEqual(states(issues), ["closed"])

    def test_while_the_switch_is_off_the_runs_say_nothing_and_cost_no_question(self):
        github = Repair(*(("issues", 1, {}) for _ in range(12)), ("issues", 3, self.FAILED))
        self.assertEqual(self.red(github.look()), [("unknown", "think", [13])])
        self.assertEqual(github.job_questions(), 1)


class NoLoop(unittest.TestCase):
    """Every issue of the watcher's starts repair, also the one about repair. A model that is asked costs money."""

    def issue(self, one):
        return {"user": {"id": repair.WATCHER, "type": "Bot"}, "state": "open", "number": 9, "body": watch.body(one, ago(1), "2027-01-20")}

    def test_repair_answers_no_issue_about_itself(self):
        real = watch.problem("lost-events", "live-aws", "look", ago(1), [1])
        self.assertEqual(repair.understood(self.issue(real))["cloud"], "aws")
        for kind in watch.KINDS:
            for job in ("", *JOBS):
                self.assertIsNone(repair.understood(self.issue(watch.problem(kind, "repair", job, ago(1), [1]))), (kind, job))


class Attempts(unittest.TestCase):
    """A run that a person started again. GitHub's list of jobs shows the last attempt only, unless it is asked for all."""

    REFUSED = "resend: nothing more is asked: GitHub answered 403."
    LATER = "resend: nothing more is asked: this is a later attempt of the run."

    def again(self, *attempts, more=0):
        """One run by the clock. Each attempt: {job: end}."""
        github = GitHub(*(("schedule", 3, jobs) for jobs in attempts))
        entries = [entry | {"run_attempt": number, "id": entry["id"]} for number, (_, _, jobs) in enumerate(github.runs, 1) for entry in jobs]
        last = [entry for entry in entries if entry["run_attempt"] == len(attempts)]
        run = github.runs[-1][0] | {"id": 1, "run_attempt": len(attempts)}
        github.runs = [(run, "schedule", last)]
        fetch = github.fetch

        def answered(path):
            if "/runs/1/jobs" in path and "filter=all" in path:
                page = int(path.rpartition("=")[2])
                return {"total_count": len(entries) + more, "jobs": entries[page * 100 - 100:page * 100]}
            return fetch(path)

        github.fetch = answered
        return github.look()

    def test_a_refused_resend_is_not_hidden_by_running_the_run_again(self):
        first = {"look": LOST, "resend": self.REFUSED}
        for then in ({"look": LOST, "resend": self.LATER}, {"look": "success", "resend": "skipped"}, {"look": "success", "resend": self.LATER}):
            found = self.again(first, then)
            self.assertIn(("resend-broken", "check", "resend"), kinds(found), then)
            self.assertNotIn(["check", "resend"], found["green"])
            self.assertEqual([one["runs"] for one in found["problems"] if one["kind"] == "resend-broken"], [[1]])
        # However many times it was started.
        self.assertIn(("resend-broken", "check", "resend"), kinds(self.again(first, {"resend": self.LATER}, {"resend": "skipped"})))

    def test_a_resend_that_worked_at_first_stays_green(self):
        found = self.again({"look": LOST, "resend": "success"}, {"look": "success", "resend": "skipped"})
        self.assertEqual(found["problems"], [])
        self.assertIn(["check", "resend"], found["green"])

    def test_a_resend_that_asked_nothing_for_a_quiet_reason_stays_quiet(self):
        quiet = "resend: nothing more is asked: the receiver did not take the newest delivery, so it may be down."
        self.assertEqual(kinds(self.again({"look": LOST, "resend": quiet}, {"look": LOST, "resend": self.LATER})), [("lost-events", "check", "look")])

    def test_an_older_run_adds_no_reason_however_often_it_was_started(self):
        quiet = "resend: nothing more is asked: the receiver did not take the newest delivery, so it may be down."
        github = GitHub(("schedule", 3, {"look": LOST, "resend": quiet}), ("schedule", 27, {"look": LOST, "resend": self.REFUSED}))
        # The older one was handled long ago, and then another job of it was run again: GitHub lists its resend twice, with the same log.
        run, event, first = github.runs[1]
        first = [entry | {"run_attempt": 1} for entry in first]
        copies = [entry | {"run_attempt": 2, "id": entry["id"] + 50} for entry in first]
        github.logs |= {entry["id"] + 50: github.logs[entry["id"]] for entry in first}
        github.runs[1] = (run | {"run_attempt": 2}, event, copies)
        fetch = github.fetch

        def answered(path):
            if "/runs/2/jobs" in path and "filter=all" in path:
                return {"total_count": 4, "jobs": first + copies}
            return fetch(path)

        github.fetch = answered
        self.assertEqual(kinds(github.look()), [("lost-events", "check", "look")])

    def test_other_jobs_are_green_when_the_last_attempt_is(self):
        self.assertEqual(kinds(self.again({"look": LOST, "deploy": "Stopped. Busy."}, {"look": "success", "deploy": "success"})), [])

    def test_fewer_jobs_than_github_has_is_not_green(self):
        with self.assertRaises(watch.Stop):
            self.again({"resend": "skipped"}, {"resend": "skipped"}, more=1)


class Late(unittest.TestCase):
    GREEN = {"look": "success"}

    def test_a_daily_check_that_did_not_run(self):
        self.assertEqual(kinds(GitHub(("schedule", 35, self.GREEN)).look()), [])
        self.assertEqual(kinds(GitHub(("schedule", 37, self.GREEN)).look()), [("did-not-run", "check", "")])
        # A push is not the clock.
        self.assertEqual(kinds(GitHub(("push", 1, self.GREEN), ("schedule", 37, self.GREEN)).look()), [("did-not-run", "check", "")])

    def test_a_weekly_one(self):
        self.assertEqual(kinds(GitHub(("schedule", 203, self.GREEN)).look(cron="0 6 * * 1")), [])
        self.assertEqual(kinds(GitHub(("schedule", 205, self.GREEN)).look(cron="0 6 * * 1")), [("did-not-run", "check", "")])

    def test_one_that_is_switched_off_or_new(self):
        self.assertEqual(kinds(GitHub(("schedule", 3, self.GREEN), state="disabled_inactivity").look()), [("did-not-run", "check", "")])
        self.assertEqual(kinds(GitHub(made=35).look()), [])
        self.assertEqual(kinds(GitHub(made=37).look()), [("did-not-run", "check", "")])

    def test_the_real_clocks(self):
        self.assertEqual(watch.clocks(watch.WORKFLOWS) | {"watch": watch.DAILY}, {
            "dns": watch.DAILY, "import": watch.WEEKLY, "live": watch.DAILY, "live-aws": watch.DAILY, "live-aws-restart": watch.DAILY, "live-gcp": watch.DAILY, "live-restart": watch.DAILY,
            "nightly-destroy": watch.DAILY, "packages": watch.DAILY, "site": watch.DAILY, "watch": watch.DAILY})


class Waits(unittest.TestCase):
    CLOCK = ("schedule", 3, {"look": "success"})

    def test_an_approval(self):
        self.assertEqual([one["young"] for one in GitHub(self.CLOCK, waiting=[("check", 23)]).look()["problems"]], [True])
        found = GitHub(self.CLOCK, waiting=[("check", 25), ("check", 60)]).look()["problems"]
        self.assertEqual([(one["kind"], one["since"], one["runs"], one["young"]) for one in found], [("waits-for-owner", ago(60), [901, 900], False)])

    def test_only_our_own_runs_on_main(self):
        for part in ({"head_branch": "x"}, {"head_repository": {"full_name": "someone/cloud-labs"}}, {"head_repository": None}, {"path": ".github/workflows/Evil Name.yml"}, {"path": ".github/workflows/none.yml"}):
            github = GitHub(self.CLOCK, waiting=[("check", 25)])
            fetch = github.fetch
            github.fetch = lambda path: {"total_count": 1, "workflow_runs": [fetch(path)["workflow_runs"][0] | part]} if "status=waiting" in path else fetch(path)
            self.assertEqual(kinds(github.look()), [], part)

    def test_a_newer_push_does_not_begin_the_wait_again(self):
        def look(*runs):
            """runs: (event, hours ago, end, how many hours ago it was over)."""
            github = GitHub(self.CLOCK, *((event, hours, {"deploy": end}) for event, hours, end, _ in runs), waiting=[("check", 1)])
            for (run, _, _), (_, _, _, over) in zip(github.runs[1:], runs):
                run["updated_at"] = ago(over)
            return [(one["since"], one["young"]) for one in github.look()["problems"]]

        self.assertEqual(look(("push", 20, "cancelled", 1), ("push", 40, "cancelled", 20), ("push", 60, "success", 59), ("push", 80, "cancelled", 60)), [(ago(40), False)])
        # What a person starts by hand in between answers nothing.
        self.assertEqual(look(("workflow_dispatch", 2, "success", 2), ("push", 20, "cancelled", 1), ("push", 60, "cancelled", 20)), [(ago(60), False)])
        # One that somebody stopped, long before, was not replaced.
        self.assertEqual(look(("push", 200, "cancelled", 199)), [(ago(1), True)])
        # One that saw a newer push, and so skipped its deploys, never asked. The wait goes on, whether it ended green or red.
        for more in ({}, {"build": "Stopped. Busy."}):
            github = GitHub(self.CLOCK, ("push", 2, {"deploy": "skipped", "deploy-aws": "skipped"} | more), ("push", 40, {"deploy": "cancelled"}), waiting=[("check", 1)])
            github.runs[1][0]["updated_at"], github.runs[2][0]["updated_at"] = ago(1), ago(2)
            self.assertEqual([(one["since"], one["young"]) for one in github.look()["problems"] if one["kind"] == "waits-for-owner"], [(ago(40), False)])
        # One whose build was red never asked either, even if the push that mends it came long after it had ended.
        github = GitHub(self.CLOCK, ("push", 5, {"build": "Stopped. Busy.", "deploy": "skipped"}), ("push", 40, {"deploy": "cancelled"}), waiting=[("check", 1)])
        github.runs[1][0]["updated_at"], github.runs[2][0]["updated_at"] = ago(4), ago(5)
        self.assertEqual([(one["since"], one["young"]) for one in github.look()["problems"] if one["kind"] == "waits-for-owner"], [(ago(40), False)])
        # But one that ended well before the next push did not see it, and one without deploys never asks.
        self.assertEqual(look(("push", 5, "skipped", 4), ("push", 40, "cancelled", 5)), [(ago(1), True)])
        github = GitHub(self.CLOCK, ("push", 2, {"build": "success"}), ("push", 40, {"deploy": "cancelled"}), waiting=[("check", 1)])
        github.runs[1][0]["updated_at"], github.runs[2][0]["updated_at"] = ago(1), ago(2)
        self.assertEqual([one["young"] for one in github.look()["problems"]], [True])

    def test_a_pull_request_of_a_bot(self):
        pulls = [(1, "Bot", False, 25), (2, "Bot", False, 23), (3, "User", False, 99), (4, "Bot", True, 99), (5, "Bot", False, 99, "someone/cloud-labs")]
        self.assertEqual([(one["pull"], one["young"]) for one in GitHub(self.CLOCK, pulls=pulls).look()["problems"]], [(1, False), (2, True)])

    def test_a_flood_of_pull_requests_hides_nothing_else(self):
        flood = [(number, "User", False, 1) for number in range(10, 160)]
        self.assertEqual([one["pull"] for one in GitHub(self.CLOCK, pulls=flood + [(1, "Bot", False, 25)]).look()["problems"]], [1])
        found = GitHub(("schedule", 3, {"look": LOST}), pulls=flood * 7).look()
        self.assertEqual(kinds(found), [("unknown", "watch", "pull requests"), ("lost-events", "check", "look")])
        self.assertNotIn("waits-for-owner", found["looked"])
        self.assertNotIn(["watch", "pull requests"], found["green"])

    def test_live_differs_while_its_deploy_waits_is_one_issue(self):
        red = ("schedule", 3, {"look": f"{DIFFERS}\n2027-01-20T07:00:00.0Z {LOST}"})
        found = GitHub(red, waiting=[("check", 25)]).look()["problems"]
        self.assertEqual([(one["kind"], one["also"]) for one in found], [("live-differs", []), ("lost-events", []), ("waits-for-owner", ["live-differs"])])
        issues = Issues()
        told(found, issues)
        self.assertEqual([one["title"][:12] for one in issues.issues.values()], ["check: event", "A run of che"])
        # One that was open before the wait was a day old stays, until its check is green. A wait that is still young hides nothing.
        issues = Issues()
        told(GitHub(red, waiting=[("check", 9)]).look()["problems"], issues)
        self.assertEqual(len(issues.issues), 2)
        told(found, issues)
        self.assertEqual([one["state"] for one in issues.issues.values()], ["open"] * 3)
        told([], issues, green=[("check", "look")])
        self.assertEqual([one["state"] for one in issues.issues.values()], ["closed"] * 3)
        self.assertIn("live-differs", [kind for kind, _, _ in kinds(GitHub(red, waiting=[("other", 25)]).look())])

    def test_more_than_was_read_stops(self):
        github = GitHub(self.CLOCK, waiting=[("check", 25)])
        fetch = lambda path: github.fetch(path) | ({"total_count": 200} if "status=waiting" in path else {}) if "/pulls?" not in path else []
        with self.assertRaises(watch.Stop):
            watch.problems(fetch, None, lambda: False, NOW)


class December(unittest.TestCase):
    """GitHub's own answers as of 21 December 2026, 19:00 UTC, when four things were wrong for up to two weeks and nobody was told clearly."""

    def test_the_four_failures_and_what_else_waited(self):
        kept = json.loads((HERE / "watch_answers.json").read_text())
        found = watch.checked(watch.problems(kept["answers"].__getitem__, lambda number: kept["logs"][str(number)], lambda: True, watch.moment(kept["now"])))
        issues = Issues()
        told(found["problems"], issues)
        self.assertEqual(sorted(one["title"] for one in issues.issues.values()), [
            # The front door's certificate had to be made again: the site's deploy waited, and its daily check on AWS was red.
            "A run of live-aws waits for you", "A run of live-gcp waits for you", "A run of site waits for you",
            "Pull request 122 waits for you",
            # Last week's evidence.
            "Pull request 125 waits for you",
            # A record that was merged and not applied.
            "dns: a check of the domain does not hold", "dns: live is not what main says (look)",
            # css-what.
            "site: a new security notice about a package"])
        self.assertEqual([one["also"] for one in found["problems"] if one["workflow"] == "site" and one["kind"] == "waits-for-owner"], [["live-differs"]])


class Issues:
    """GitHub's issues, as the App's token sees them."""

    def __init__(self, *open_):
        self.issues, self.calls, self.now = {issue["number"]: issue for issue in open_}, [], ago(0)

    def close(self, days=0):
        """A person closes all of them."""
        for issue in self.issues.values():
            if issue["state"] == "open":
                issue.update(state="closed", closed_at=ago(-24 * days))

    def __call__(self, method, path, content, wanted):
        self.calls.append((method, path.partition("?")[0], content))
        if method == "GET" and path.startswith("/issues/"):
            return copy.deepcopy(self.issues[int(path.split("/")[2])])
        if method == "GET":
            state = re.search(r"state=(open|closed)&", path)[1]
            return [copy.deepcopy(one) for one in reversed(self.issues.values()) if one["state"] == state]
        if path == "/issues":
            number = max(self.issues, default=0) + 1
            self.issues[number] = {"number": number, "state": "open", "user": {"login": APP}, "created_at": self.now} | content
            return self.issues[number]
        number = int(path.split("/")[2])
        if method == "PATCH":
            self.issues[number] |= content
            if content.get("state") == "closed":
                self.issues[number]["closed_at"] = self.now
        return {}

    def did(self):
        done, self.calls = [(method, path) for method, path, _ in self.calls if method != "GET"], []
        return done


def told(found, issues, days=0, green=(), looked=("did-not-run", "waits-for-owner", "package-notice")):
    issues.now = ago(-24 * days)
    with contextlib.redirect_stdout(io.StringIO()):
        watch.tell({"problems": list(found), "green": [list(one) for one in green], "looked": list(looked)}, issues, APP, NOW + datetime.timedelta(days=days))


class Tell(unittest.TestCase):
    RED = watch.problem("lost-events", "live-aws", "look", ago(3), [8, 7])
    WAITS = watch.problem("waits-for-owner", "", since=ago(30), pull=125)

    def test_a_new_problem_opens_one_issue_with_the_owner(self):
        issues = Issues()
        told([self.RED], issues)
        self.assertEqual(issues.issues[1]["title"], "live-aws: events of GitHub's are not in the store")
        self.assertEqual(issues.issues[1]["assignees"], ["oplf-svg"])
        self.assertIn("- https://github.com/oplf-svg/cloud-labs/actions/runs/8\n- https", issues.issues[1]["body"])
        issues.did()
        # The same again: nothing. Another run of it: the same issue, first seen as before.
        told([self.RED], issues, days=1)
        self.assertEqual(issues.did(), [])
        told([self.RED | {"runs": [9, 8, 7], "since": ago(1)}], issues, days=1)
        self.assertEqual(issues.did(), [("PATCH", "/issues/1")])
        self.assertIn(f"First seen: {ago(3)}", issues.issues[1]["body"])

    def test_it_closes_only_when_the_same_check_is_green(self):
        issues = Issues()
        told([self.RED], issues)
        for green in ((), [("live", "look")], [("live-aws", "deploy")]):
            told([], issues, days=40, green=green)
            self.assertEqual(issues.issues[1]["state"], "open", green)
        # The check is red for another reason: it was not green, so this one stays too.
        told([watch.problem("once-broken", "live-aws", "look", ago(1), [9])], issues)
        self.assertEqual([one["state"] for one in issues.issues.values()], ["open", "open"])
        told([], issues, green=[("live-aws", "look")])
        self.assertEqual([one["state"] for one in issues.issues.values()], ["closed", "closed"])
        # Back again in a new run: a new issue.
        told([self.RED | {"runs": [10]}], issues)
        self.assertEqual(len(issues.issues), 3)

    def test_what_waits_is_said_again_once_a_day(self):
        issues = Issues()
        told([self.WAITS], issues)
        issues.did()
        told([self.WAITS], issues)
        self.assertEqual(issues.did(), [])
        for _ in range(2):
            told([self.WAITS], issues, days=1)
        self.assertEqual(issues.did(), [("PATCH", "/issues/1"), ("POST", "/issues/1/comments")])
        told([], issues, days=2)
        self.assertEqual(issues.issues[1]["state"], "closed")

    def test_what_waits_for_a_try_is_started_again(self):
        """repair.py leaves a label on an issue that was refused for the day or the month. Taking it off starts repair.yml."""
        undone = watch.problem("undone", "live", "undo", ago(2), [6])
        issues = Issues()
        told([self.RED, undone, self.WAITS], issues)
        for number in (1, 2, 3):
            issues.issues[number]["labels"] = [{"name": watch.WAITS}, {"name": "bug"}]
        issues.did()
        told([self.RED, undone], issues)
        # One in each run of the watcher: a release that was undone first, then the oldest.
        self.assertEqual([call for call in issues.did() if call[0] == "DELETE"], [("DELETE", "/issues/2/labels/repair-waits")])
        issues.issues[2]["labels"] = []
        more = watch.problem("lost-events", "live-gcp", "look", ago(1), [11])
        told([self.RED, undone, more], issues)
        issues.issues[max(issues.issues)]["labels"] = [{"name": watch.WAITS}]
        issues.did()
        told([more, self.RED, undone], issues)
        self.assertEqual([call for call in issues.did() if call[0] == "DELETE"], [("DELETE", "/issues/1/labels/repair-waits")])
        # One that is over is closed, and not started again.
        told([], issues, green=[("live-aws", "look"), ("live", "undo")])
        self.assertEqual([call for call in issues.did() if call[0] == "DELETE"], [])
        issues.issues[1].update(state="open", labels=[{"name": "bug"}])
        told([self.RED], issues)
        self.assertEqual([call for call in issues.did() if call[0] == "DELETE"], [])

    def test_a_wait_that_is_still_young_opens_nothing_and_closes_nothing(self):
        young, issues = self.WAITS | {"young": True}, Issues()
        told([young], issues)
        self.assertEqual(issues.issues, {})
        told([self.WAITS], issues)
        told([young], issues, days=1)
        self.assertEqual((issues.issues[1]["state"], [call for call in issues.did() if "comments" in call[1]]), ("open", []))

    def test_what_a_person_closed_is_not_opened_again_for_the_same_run(self):
        issues = Issues()
        told([self.RED, self.WAITS], issues)
        issues.close()
        told([self.RED, self.WAITS], issues)
        self.assertEqual(len(issues.issues), 2)
        # The next day it still waits, and a newer run is red too.
        told([self.RED, self.WAITS], issues, days=1)
        self.assertEqual(len(issues.issues), 3)
        told([self.RED | {"runs": [9, 8, 7]}], issues, days=1)
        self.assertEqual(len(issues.issues), 4)

    def test_what_is_about_no_run_is_not_opened_again_on_the_day_that_a_person_closed_it(self):
        for one in (watch.problem("package-notice", "site", since=ago(3)), watch.problem("unknown", "watch", "pull requests", ago(3))):
            issues = Issues()
            told([one], issues)
            issues.close(days=5)
            told([one], issues, days=5)
            self.assertEqual(len(issues.issues), 1)
            told([one], issues, days=6)
            self.assertEqual(len(issues.issues), 2)

    def test_what_the_watcher_closed_itself_opens_again_on_the_same_day(self):
        for one in (watch.problem("package-notice", "site", since=ago(3)), self.WAITS):
            issues = Issues()
            told([one], issues)
            told([], issues, looked=[one["kind"]])
            self.assertEqual([issue["state"] for issue in issues.issues.values()], ["closed"])
            told([one], issues)
            self.assertEqual([issue["state"] for issue in issues.issues.values()], ["closed", "open"])

    def test_a_run_that_was_told_of_is_not_told_of_again_after_the_watcher_closed_it(self):
        issues = Issues()
        told([self.RED], issues)
        told([], issues, green=[(self.RED["workflow"], self.RED["job"])])
        self.assertEqual([issue["state"] for issue in issues.issues.values()], ["closed"])
        for days in (0, 3):
            told([self.RED], issues, days=days)
            self.assertEqual(len(issues.issues), 1)

    def test_a_wait_that_was_answered_is_over_even_if_another_begins(self):
        issues = Issues()
        told([self.WAITS], issues)
        told([self.WAITS | {"young": True, "since": ago(-23)}], issues, days=1)
        self.assertEqual([one["state"] for one in issues.issues.values()], ["closed"])

    def test_two_of_the_same_are_closed_together(self):
        issues = Issues()
        told([self.RED], issues)
        issues.issues[2] = issues.issues[1] | {"number": 2}
        told([], issues, green=[("live-aws", "look")])
        self.assertEqual([one["state"] for one in issues.issues.values()], ["closed", "closed"])

    def test_what_was_not_looked_at_closes_nothing(self):
        issues = Issues()
        told([watch.problem("package-notice", "site", since=ago(1))], issues)
        told([], issues, looked=("did-not-run", "waits-for-owner"), green=[("site", ""), ("site", "packages")])
        self.assertEqual(issues.issues[1]["state"], "open")
        told([], issues)
        self.assertEqual(issues.issues[1]["state"], "closed")

    def test_a_broken_resend_says_who_closes_it_and_a_good_day_does_not(self):
        issues = Issues()

        def day(days, *runs):
            found = GitHub(*runs).look()
            told(found["problems"], issues, days=days, green=found["green"])
            return [one["state"] for one in issues.issues.values()]

        broken, good = ("schedule", 27, {"look": "success", "resend": "failure"}), ("schedule", 3, {"look": "success", "resend": "skipped"})
        self.assertEqual(day(0, broken), ["open"])
        self.assertIn("No other day shows anything: after you have mended it, close this issue yourself", issues.issues[1]["body"])
        self.assertNotIn("when it finds that this is over", issues.issues[1]["body"])
        self.assertEqual(day(1, good, broken), ["open"])
        self.assertEqual(day(2, ("schedule", 1, {"look": "success", "resend": "success"}), good, broken), ["closed"])
        # Closed by the owner, it is not opened again for the same run.
        issues = Issues()
        day(0, broken)
        issues.close()
        self.assertEqual(day(1, good, broken), ["closed"])
        self.assertIn("It closes this issue when it finds that this is over.", watch.body(self.RED, ago(3), "2027-01-20"))

    def test_issues_of_others_are_left_alone(self):
        text = watch.body(self.RED, ago(3), "2027-01-20")
        others = [{"number": 1, "state": "open", "user": {"login": "someone"}, "body": text}, {"number": 2, "state": "open", "user": {"login": APP}, "body": "No mark."},
                  {"number": 3, "state": "open", "user": {"login": APP}, "body": text, "pull_request": {}}, {"number": 4, "state": "open", "user": {"login": APP}, "body": None},
                  {"number": 5, "state": "open", "user": {"login": APP}, "body": "x\n" + text}]
        issues = Issues(*others)
        told([], issues, green=[("live-aws", "look")])
        self.assertEqual(issues.did(), [])
        told([self.RED], issues)
        self.assertEqual(issues.did(), [("POST", "/issues")])

    def test_every_kind_is_found_again_by_its_mark(self):
        for kind in watch.KINDS:
            one = watch.problem(kind, "site", "look (aws)", ago(3), pull=4)
            self.assertEqual(watch.MARK.match(watch.body(one, one["since"], "2027-01-20"))[1], watch.key(one))

    def test_a_flood_opens_ten_and_is_red(self):
        issues = Issues()
        with self.assertRaisesRegex(watch.Stop, "^2 more problems"):
            told([watch.problem("waits-for-owner", since=ago(30), workflow="", pull=n) for n in range(1, 13)], issues)
        self.assertEqual(len(issues.issues), 10)
        with self.assertRaisesRegex(watch.Stop, "More issues are open"):
            told([], Issues(*({"number": n, "state": "open", "user": {"login": APP}, "body": ""} for n in range(100))))


OWNER, AGENT = {"login": "oplf-svg"}, {"login": "oplf-svg-agent[bot]"}
HEAD = "b" * 40


class Merges(unittest.TestCase):
    """Whatever is on main had the owner's yes to exactly that, or there is an issue."""

    def look(self, reviews=(), pull=(), base=(), pulls=None, commits=("a" * 40,), before=0, parents=1, late=False, other=""):
        """One commit of main, from one pull request with these reviews: (who, state, of which commit)."""
        made = {"number": 7, "user": AGENT, "merged_at": ago(5), "merge_commit_sha": "a" * 40, "head": {"sha": HEAD},
                "base": {"ref": "main", "repo": {"full_name": watch.place(other)}} | dict(base)} | dict(pull)
        listed = [{"user": AGENT, "state": "COMMENTED", "commit_id": HEAD}] * before + [{"user": who, "state": state, "commit_id": sha} for who, state, sha in reviews]

        asked = []

        def fetch(path):
            self.assertTrue(path.startswith(f"/repos/{watch.place(other)}/"), path)
            if "/commits?" in path:
                self.assertIn(f"sha=main&per_page={watch.COMMITS}", path)
                return [{"sha": sha, "parents": [{}] * parents} for sha in commits]
            if "/reviews?" in path:
                page = int(path.rpartition("=")[2])
                return listed[page * 100 - 100:page * 100]
            self.assertRegex(path, r"/commits/[0-9a-f]{40}/pulls\?per_page=100\Z")
            asked.append(path)
            return [] if late and len(asked) == 1 else [made] if pulls is None else pulls
        self.slept = []
        with contextlib.redirect_stdout(io.StringIO()) as said:
            found = watch.merges(fetch, NOW, other, self.slept.append)
        self.said = said.getvalue()
        self.assertEqual({one["workflow"] for one in found} - {other}, set())
        watch.checked({"problems": found, "green": [], "looked": []})
        self.since = [one["since"] for one in found]
        return [(one["kind"], one["job"], one["pull"]) for one in found]

    ALARM = [("not-approved", "a" * 12, 7)]

    def test_the_owners_yes_to_what_was_merged(self):
        self.assertEqual(self.look([(OWNER, "APPROVED", HEAD)]), [])
        self.assertEqual(self.look([(OWNER, "CHANGES_REQUESTED", HEAD), (OWNER, "APPROVED", HEAD), (OWNER, "COMMENTED", HEAD), (AGENT, "CHANGES_REQUESTED", HEAD)]), [])
        self.assertEqual(self.look([(OWNER, "APPROVED", HEAD)], before=150), [])

    def test_anything_less_is_an_alarm(self):
        for reviews in ([], [(AGENT, "APPROVED", HEAD)], [({"login": "oplf-svg-judge[bot]"}, "APPROVED", HEAD)], [(None, "APPROVED", HEAD)], [(OWNER, "COMMENTED", HEAD)],
                        [(OWNER, "APPROVED", "c" * 40)], [(OWNER, "APPROVED", HEAD), (OWNER, "CHANGES_REQUESTED", HEAD)], [(OWNER, "DISMISSED", HEAD)], [(OWNER, "APPROVED", HEAD), (OWNER, "DISMISSED", HEAD)], [(OWNER, "APPROVED", HEAD), (OWNER, "APPROVED", "c" * 40)]):
            with self.subTest(reviews=reviews):
                self.assertEqual(self.look(reviews), self.ALARM)
        self.assertEqual(self.look([(OWNER, "APPROVED", HEAD)], before=1000), self.ALARM)

    def test_one_that_the_owner_opened_needs_a_yes_too(self):
        self.assertEqual(self.look(pull={"user": OWNER, "merged_by": OWNER}), self.ALARM)

    def test_one_behind_others_is_found_and_says_when(self):
        good, bad = [(OWNER, "APPROVED", HEAD)], "d" * 40
        self.assertEqual(self.look(good, commits=("a" * 40, bad)), [("not-approved", bad[:12], 0)])
        self.assertEqual(self.look(commits=("a" * 40, bad)), [*self.ALARM, ("not-approved", bad[:12], 0)])
        self.assertEqual(self.since, [ago(5), ago(0)])

    def test_the_second_pull_request_of_a_commit_counts(self):
        made = {"number": 7, "merged_at": ago(5), "merge_commit_sha": "a" * 40, "head": {"sha": HEAD}, "base": {"ref": "main", "repo": {"full_name": watch.REPO}}}
        self.assertEqual(self.look([(OWNER, "APPROVED", HEAD)], pulls=[made | {"head": {"sha": "c" * 40}}, made]), [])

    def test_what_is_no_squash_is_an_alarm_whatever_it_names(self):
        for parents in (0, 2, 3):
            with self.subTest(parents=parents):
                self.assertEqual(self.look([(OWNER, "APPROVED", HEAD)], parents=parents), self.ALARM)

    def test_github_gets_a_moment_to_know_where_a_commit_came_from(self):
        self.assertEqual(self.look([(OWNER, "APPROVED", HEAD)], late=True), [])
        self.assertEqual(self.slept, [30])
        self.look([(OWNER, "APPROVED", HEAD)])
        self.assertEqual(self.slept, [])
        self.look(pulls=[], commits=tuple(f"{n:040x}" for n in range(9)))
        self.assertEqual(self.slept, [30])

    def test_a_commit_that_no_pull_request_brought(self):
        yes = [(OWNER, "APPROVED", HEAD)]
        for more in ({"pulls": []}, {"pull": {"merged_at": None}}, {"pull": {"merge_commit_sha": "c" * 40}}, {"base": {"ref": "other"}}, {"base": {"repo": {"full_name": "someone/cloud-labs"}}}):
            with self.subTest(more=more):
                self.assertEqual(self.look(yes, **more), [("not-approved", "a" * 12, 0)])

    def test_no_answer_is_no_yes(self):
        for commits in ([], ["x"], ["a" * 39]):
            with self.subTest(commits=commits), self.assertRaises(watch.Stop):
                self.look(commits=commits)

    def test_it_is_told_once_and_only_the_owner_ends_it(self):
        for pull in (7, 0):
            one = watch.problem("not-approved", "", "a" * 12, ago(5), pull=pull)
            issues = Issues()
            told([one], issues)
            (issue,) = issues.issues.values()
            self.assertEqual(issue["title"], f"{'Pull request 7' if pull else 'A commit'} went to main without your yes (aaaaaaaaaaaa)")
            self.assertIn(f"https://github.com/oplf-svg/cloud-labs/commit/{'a' * 12}\n", issue["body"])
            self.assertIn("It stays open until the owner closes it.", issue["body"])
            # Still there when nothing is found any more, because the commit is no longer among the newest.
            told([], issues, looked=sorted(watch.ASKED), green=[["", ""], ["watch", "pull requests"]])
            self.assertEqual(issue["state"], "open")
            for number, who in enumerate((AGENT, {"login": APP}, None), 2):
                list(issues.issues.values())[-1].update(state="closed", closed_at=ago(24 * 9), closed_by=who)
                told([one], issues)
                self.assertEqual(len(issues.issues), number)
            list(issues.issues.values())[-1].update(state="closed", closed_at=ago(24 * 9), closed_by=OWNER)
            told([one], issues)
            self.assertEqual(len(issues.issues), 4)

    def test_the_other_repository_is_looked_at_from_its_first_commit_on(self):
        yes, other, start = [(OWNER, "APPROVED", HEAD)], "webhook-platform", watch.OTHERS["webhook-platform"]
        old = ("e" * 40, "f" * 40)
        self.assertEqual(self.look(yes, commits=("a" * 40, start, *old), other=other), [])
        self.assertEqual(self.said, "oplf-svg/webhook-platform: 1 commits of main looked at, 0 without the owner's yes.\n")
        self.assertEqual(self.look(commits=("a" * 40, start, *old), other=other), self.ALARM)
        self.assertEqual(self.look(yes, commits=("a" * 40, "d" * 40, start, *old), other=other), [("not-approved", "d" * 12, 0)])
        self.assertEqual(self.look(yes, commits=("a" * 40, start), parents=2, other=other), self.ALARM)
        self.assertEqual(self.look(yes, commits=(start, *old), other=other), [])

    def test_a_history_written_anew_is_looked_at_as_a_whole(self):
        old = ("e" * 40, "f" * 40)
        self.assertEqual(len(self.look([(OWNER, "APPROVED", HEAD)], commits=("a" * 40, *old), other="webhook-platform")), 2)
        # Here nothing is left out, whatever the others' first commit is.
        self.assertEqual(len(self.look([(OWNER, "APPROVED", HEAD)], commits=("a" * 40, watch.OTHERS["webhook-platform"], *old))), 3)

    def test_a_pull_request_of_this_repository_is_no_yes_for_the_other(self):
        self.assertEqual(self.look([(OWNER, "APPROVED", HEAD)], base={"repo": {"full_name": watch.REPO}}, other="webhook-platform"), [("not-approved", "a" * 12, 0)])

    def test_one_that_cannot_be_read_hides_nothing_of_the_rest(self):
        there = watch.problem("not-approved", "webhook-platform", "b" * 12, ago(4))
        job = "merges of webhook-platform"
        for answer, wanted, green in ((watch.Stop("secret"), watch.problem("unknown", "watch", job, ago(0)), []), (KeyError("secret"), watch.problem("unknown", "watch", job, ago(0)), []),
                                      ([there], there, [["watch", job]])):
            with self.subTest(answer=answer), unittest.mock.patch.object(watch, "merges", side_effect=[answer]), unittest.mock.patch.object(watch, "silent", return_value=[]), quiet_elsewhere(), \
                    contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual(watch.elsewhere(None, NOW), ([wanted] if wanted else [], [*green, ["watch", "clock of webhook-platform"]], []))
                self.assertNotIn("secret", said.getvalue())
        issues = Issues()
        told([wanted := watch.problem("unknown", "watch", job, ago(0))], issues)
        told([], issues, green=[["watch", job]])
        self.assertEqual((wanted["kind"], issues.issues[1]["state"]), ("unknown", "closed"))

    def test_the_same_number_in_both_repositories_is_two_issues(self):
        issues, commit = Issues(), "a" * 12
        told([watch.problem("not-approved", other, commit, ago(5), pull=7) for other in ("", "webhook-platform")], issues)
        here, there = issues.issues.values()
        self.assertEqual((here["title"], there["title"]), (f"Pull request 7 went to main without your yes ({commit})", f"Pull request 7 of webhook-platform went to main without your yes ({commit})"))
        for issue, repo in ((here, "cloud-labs"), (there, "webhook-platform")):
            self.assertIn(f"\nhttps://github.com/oplf-svg/{repo}/pull/7\n\nhttps://github.com/oplf-svg/{repo}/commit/{commit}\n", issue["body"])
        self.assertEqual(watch.title(watch.problem("not-approved", "webhook-platform", commit, ago(5))), f"A commit of webhook-platform went to main without your yes ({commit})")

    def test_it_is_the_other_repository_that_is_read_there(self):
        self.assertEqual(watch.OTHERS, {"webhook-platform": "eb27ec56a0bb4299fafe5c46738f34299a2cc43e"})
        asked = []

        def fetch(path):
            asked.append(path)
            return [{"sha": "a" * 40, "parents": [{}]}] if "/commits?" in path else []
        with unittest.mock.patch.object(watch, "silent", return_value=[]), quiet_elsewhere(), contextlib.redirect_stdout(io.StringIO()):
            (found,), green, _ = watch.elsewhere(fetch, NOW, lambda _: None)
        self.assertEqual((found["kind"], found["workflow"], green[0]), ("not-approved", "webhook-platform", ["watch", "merges of webhook-platform"]))
        self.assertEqual({path.split("/commits")[0] for path in asked}, {"/repos/oplf-svg/webhook-platform"})

    def test_the_look_puts_them_before_all_others_and_the_other_repository_last(self):
        there = watch.problem("not-approved", "webhook-platform", "b" * 12, ago(5))
        alarm, other = watch.problem("not-approved", "", "a" * 12, ago(5)), watch.problem("did-not-run", "site", since=ago(5))
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(watch, "elsewhere", return_value=([there], [["watch", "x"]], [])), \
                unittest.mock.patch.object(watch, "merges", return_value=[alarm]), contextlib.redirect_stdout(io.StringIO()), \
                unittest.mock.patch.object(watch, "problems", return_value={"problems": [other], "green": [], "looked": []}):
            watch.look({"GH_TOKEN": "x", "RUNNER_TEMP": folder})
            put = json.loads(pathlib.Path(folder, "watch", watch.FILE).read_text())
            self.assertEqual((put["problems"], put["green"]), ([alarm, other, there], [["watch", "x"]]))


class ClockElsewhere(unittest.TestCase):
    """webhook-platform's daily watch.yml: GitHub turns a schedule off, or drops it, without making anything red there."""

    JOB = "clock of webhook-platform"

    def look(self, hours=3, state="active", made=500, broken=()):
        """hours: since the newest run that the clock started, None for none."""
        def fetch(path):
            self.assertTrue(path.startswith("/repos/oplf-svg/webhook-platform/actions/workflows/watch.yml"), path)
            if broken:
                raise broken[0]
            if "/runs?" in path:
                self.assertIn("branch=main&event=schedule&per_page=1", path)
                return {"workflow_runs": [] if hours is None else [{"created_at": ago(hours)}]}
            return {"state": state, "created_at": ago(made).replace("Z", ".000Z")}

        with unittest.mock.patch.object(watch, "merges", return_value=[]), quiet_elsewhere(), contextlib.redirect_stdout(io.StringIO()) as said:
            found, green, _ = watch.elsewhere(fetch, NOW)
        self.assertNotIn("secret", said.getvalue())
        watch.checked({"problems": found, "green": green, "looked": []})
        self.assertIn(["watch", "merges of webhook-platform"], green)
        return [(one["kind"], one["job"]) for one in found], ["watch", self.JOB] in green

    FINE = ([], True)
    SILENT = ([("silent-elsewhere", JOB)], False)

    def test_three_days_without_a_run_of_the_clock(self):
        self.assertEqual(self.look(3), self.FINE)
        self.assertEqual(self.look(71), self.FINE)
        self.assertEqual(self.look(73), self.SILENT)

    def test_switched_off_is_said_at_once(self):
        for state in ("disabled_inactivity", "disabled_manually"):
            self.assertEqual(self.look(1, state=state), self.SILENT)

    def test_one_that_never_ran_counts_from_the_day_it_was_added(self):
        self.assertEqual(self.look(None, made=71), self.FINE)
        self.assertEqual(self.look(None, made=73), self.SILENT)

    def test_no_answer_closes_nothing(self):
        for broken in (watch.Stop("secret"), KeyError("secret")):
            self.assertEqual(self.look(broken=(broken,)), ([("unknown", self.JOB)], False))
        issues = Issues()
        told([watch.problem("silent-elsewhere", "watch", self.JOB, ago(80))], issues)
        told([watch.problem("unknown", "watch", self.JOB, ago(0))], issues, looked=sorted(watch.ASKED), green=[["watch", "merges of webhook-platform"]])
        self.assertEqual(issues.issues[1]["state"], "open")
        told([], issues, green=[["watch", self.JOB]])
        self.assertEqual(issues.issues[1]["state"], "closed")

    def test_merges_that_cannot_be_read_do_not_hide_it(self):
        def fetch(path):
            return {"workflow_runs": []} if "/runs?" in path else {"state": "disabled_inactivity", "created_at": ago(500)}
        with unittest.mock.patch.object(watch, "merges", side_effect=KeyError), quiet_elsewhere(), contextlib.redirect_stdout(io.StringIO()):
            found, green, _ = watch.elsewhere(fetch, NOW)
        self.assertEqual([(one["kind"], one["job"]) for one in found], [("unknown", "merges of webhook-platform"), ("silent-elsewhere", self.JOB)])
        self.assertEqual(green, [])

    def test_the_issue_says_where_to_look(self):
        issues = Issues()
        told([watch.problem("silent-elsewhere", "watch", self.JOB, ago(80))], issues)
        (issue,) = issues.issues.values()
        self.assertEqual(issue["title"], "The clock of webhook-platform's daily check is silent")
        self.assertIn("https://github.com/oplf-svg/webhook-platform/actions/workflows/watch.yml", issue["body"])


@contextlib.contextmanager
def quiet_elsewhere():
    """Nothing red over there, and no receiver behind: for the tests of the other checks."""
    with unittest.mock.patch.object(watch, "red", return_value=None), unittest.mock.patch.object(watch, "behind", return_value=None):
        yield


class RedElsewhere(unittest.TestCase):
    """A red run on webhook-platform's main opens an issue here, one for each workflow."""

    IMAGE, DAILY = "image.yml of webhook-platform", "watch.yml of webhook-platform"

    def red(self, job, *runs):
        """runs, newest first: (conclusion, event, hours ago[, attempt]). One that is "timed out" is cancelled after its job had begun;
        one with the conclusion None is not over."""
        def fetch(path):
            name = job.split(" ")[0]
            if "/jobs?" in path:
                number = int(re.fullmatch(r"/repos/oplf-svg/webhook-platform/actions/runs/(\d+)/jobs\?per_page=100", path)[1])
                began = runs[100 - number][0] == "timed out"
                return {"jobs": [{"conclusion": "success", "steps": [{}]}, {"conclusion": "cancelled", "steps": [{}] if began else []}]}
            self.assertEqual(path, f"/repos/oplf-svg/webhook-platform/actions/workflows/{name}/runs?branch=main&per_page={watch.RUNS * 3}")
            return {"workflow_runs": [{"id": 100 - n, "conclusion": "cancelled" if end == "timed out" else end, "status": "completed" if end else "in_progress",
                                       "event": event, "created_at": ago(hours), "run_attempt": next(iter(more), 1)} for n, (end, event, hours, *more) in enumerate(runs)]}
        found = watch.red(fetch, NOW, "webhook-platform", job.split(" ")[0])
        if found is not None:
            watch.checked({"problems": found, "green": [], "looked": []})
        return found

    def test_the_newest_run_says_how_it_stands(self):
        for job, event in ((self.IMAGE, "push"), (self.DAILY, "schedule"), (self.DAILY, "workflow_dispatch")):
            for end in ("failure", "timed_out", "startup_failure"):
                with self.subTest(job=job, end=end):
                    (one,) = self.red(job, (end, event, 2), ("failure", event, 26), ("success", event, 50))
                    self.assertEqual((one["kind"], one["workflow"], one["job"], one["runs"], one["since"]), ("red-elsewhere", "watch", job, [100, 99], ago(26)))
            self.assertEqual(self.red(job, ("success", event, 2), ("failure", event, 26)), [])

    def test_a_run_that_says_nothing_leaves_an_older_red(self):
        (one,) = self.red(self.IMAGE, ("cancelled", "push", 1), ("skipped", "push", 2), ("failure", "push", 3))
        self.assertEqual(one["runs"], [98])

    def test_a_job_that_ran_out_of_its_time_is_red(self):
        # GitHub calls that cancelled. One that never began only waited.
        (one,) = self.red(self.IMAGE, ("timed out", "push", 1), ("success", "push", 2))
        self.assertEqual(one["runs"], [100])
        self.assertEqual(self.red(self.IMAGE, ("cancelled", "push", 1), ("success", "push", 2)), [])

    def test_no_run_that_says_something_closes_nothing(self):
        for runs in ((), (("cancelled", "push", 1),), (("success", "pull_request", 1), ("failure", "workflow_dispatch", 2))):
            self.assertIsNone(self.red(self.IMAGE, *runs), runs)

    def test_the_streak_ends_at_the_last_green_run(self):
        (one,) = self.red(self.IMAGE, ("failure", "push", 1), ("success", "push", 2), ("failure", "push", 3))
        self.assertEqual((one["runs"], one["since"]), ([100], ago(1)))

    def test_a_run_that_is_not_over_neither_opens_nor_closes(self):
        for runs in (((None, "push", 1), ("success", "push", 2)), ((None, "push", 1), ("failure", "push", 2)), (("success", "push", 1), (None, "push", 2)),
                     (("failure", "push", 1), (None, "push", 2))):
            self.assertIsNone(self.red(self.IMAGE, *runs), runs)
        # Another event's run says nothing about this workflow.
        self.assertEqual(self.red(self.IMAGE, (None, "pull_request", 1), ("success", "push", 2)), [])

    def told_after(self, issues, *runs):
        found = self.red(self.IMAGE, *runs)
        told(found or [], issues, green=[["watch", self.IMAGE]] if found == [] else [])
        return [one["state"] for one in issues.issues.values()]

    RED, AGAIN, OLD = ("failure", "push", 2), ("failure", "push", 2, 2), ("success", "push", 30)

    def test_red_run_again_red_again_green(self):
        issues = Issues()
        self.assertEqual(self.told_after(issues, self.RED, self.OLD), ["open"])
        self.assertEqual(self.told_after(issues, (None, "push", 2, 2), self.OLD), ["open"])
        self.assertEqual(self.told_after(issues, self.AGAIN, self.OLD), ["open"])
        self.assertIn("/webhook-platform/actions/runs/100/attempts/2\n", issues.issues[1]["body"])
        self.assertEqual(self.told_after(issues, ("success", "push", 2, 3), self.OLD), ["closed"])

    def test_a_failed_second_attempt_is_told_again(self):
        issues = Issues()
        self.told_after(issues, self.RED, self.OLD)
        issues.close()
        self.assertEqual(self.told_after(issues, self.RED, self.OLD), ["closed"])
        self.assertEqual(self.told_after(issues, self.AGAIN, self.OLD), ["closed", "open"])
        issues.close()
        self.assertEqual(self.told_after(issues, self.AGAIN, self.OLD), ["closed", "closed"])

    def test_what_the_watcher_closed_itself_silences_nothing(self):
        issues = Issues()
        self.told_after(issues, self.RED, self.OLD)
        self.told_after(issues, ("success", "push", 1), self.RED, self.OLD)
        self.assertEqual(self.told_after(issues, self.RED, self.OLD), ["closed", "open"])

    def look(self, image, daily, silent=()):
        answers = {"image.yml": image, "watch.yml": daily}
        with unittest.mock.patch.object(watch, "merges", return_value=[]), unittest.mock.patch.object(watch, "behind", return_value=None), \
                unittest.mock.patch.object(watch, "silent", return_value=list(silent)), unittest.mock.patch.object(watch, "red", side_effect=lambda fetch, now, other, name: answers[name]), \
                contextlib.redirect_stdout(io.StringIO()):
            found, green, _ = watch.elsewhere(None, NOW)
        return [(one["kind"], one["job"]) for one in found], [job for _, job in green if ".yml" in job]

    def test_one_issue_for_each_workflow_and_none_beside_a_silent_clock(self):
        image, daily = (watch.problem("red-elsewhere", "watch", job, ago(2), [1]) for job in (self.IMAGE, self.DAILY))
        self.assertEqual(self.look([image], [daily]), ([("red-elsewhere", self.IMAGE), ("red-elsewhere", self.DAILY)], []))
        self.assertEqual(self.look([], []), ([], [self.IMAGE, self.DAILY]))
        self.assertEqual(self.look(None, None), ([], []))
        silent = watch.problem("silent-elsewhere", "watch", "clock of webhook-platform", ago(80))
        self.assertEqual(self.look([], [daily], [silent]), ([("silent-elsewhere", "clock of webhook-platform")], [self.IMAGE]))

    def test_the_issue_links_the_run_over_there_and_closes_after_a_green_one(self):
        issues = Issues()
        told([watch.problem("red-elsewhere", "watch", self.IMAGE, ago(5), [88])], issues)
        (issue,) = issues.issues.values()
        self.assertEqual(issue["title"], "image.yml of webhook-platform is red on main")
        self.assertIn("\n- https://github.com/oplf-svg/webhook-platform/actions/runs/88\n", issue["body"])
        told([], issues, green=[["watch", self.IMAGE]])
        self.assertEqual(issue["state"], "closed")


class Behind(unittest.TestCase):
    """The receivers name an image of webhook-platform. A change of what is in it that they do not follow is said after 3 days."""

    PINS = ("a" * 40, "a" * 40, "a" * 40)

    def look(self, commits=(), status="ahead", pins=PINS, down=(), histories=None):
        """commits, oldest first: (hours ago, [files]). "-name" puts a file back as the pinned commit has it, (new, old) renames one.
        histories: {pin: commits} where the pins have not the same."""
        histories = histories or {pin: commits for pin in pins}

        def entry(name):
            return {"filename": name[0], "previous_filename": name[1]} if isinstance(name, tuple) else {"filename": name.removeprefix("-")}

        def differs(history):
            state = {}
            for _, names in history:
                for name in names:
                    if isinstance(name, str) and name.startswith("-"):
                        state.pop(name[1:], None)
                    else:
                        state[entry(name)["filename"]] = entry(name)
            return list(state.values())

        def fetch(path):
            self.assertTrue(path.startswith("/repos/oplf-svg/webhook-platform/"), path)
            if "/compare/" in path:
                pin, head, more = re.search(r"/compare/([0-9a-f]{40})\.\.\.(main|[0-9a-f]{40})\?(.*)\Z", path).groups()
                history = histories[pin]
                shas = [f"{pin[0]}{n:039x}" for n in range(len(history))]
                if head != "main":
                    return {"files": differs(history[:shas.index(head) + 1])}
                page = int(re.fullmatch(r"per_page=100&page=(\d+)", more)[1])
                return {"status": status if history else "identical", "files": differs(history), "commits": [{"sha": sha} for sha in shas[page * 100 - 100:page * 100]]}
            sha = path.rpartition("/")[2]
            pin = next(pin for pin in histories if pin[0] == sha[0])
            hours, names = histories[pin][int(sha[1:], 16)]
            return {"commit": {"committer": {"date": ago(hours)}}, "files": [entry(name) for name in names]}

        with tempfile.TemporaryDirectory() as folder:
            for name, pin in zip(watch.PINS["webhook-platform"], pins):
                path = pathlib.Path(folder, name)
                path.parent.mkdir()
                path.write_text(json.dumps({"image": {"commit": pin}, "tearing_down": name in down}))
            found = watch.behind(fetch, NOW, "webhook-platform", pathlib.Path(folder))
        watch.checked({"problems": found, "green": [], "looked": ["behind-main"]})
        return [(one["kind"], one["workflow"], one["job"], one["since"]) for one in found]

    def alarm(self, hours):
        return [("behind-main", "watch", "images of webhook-platform", ago(hours))]

    def test_the_three_receivers_are_watched_and_not_the_arena(self):
        self.assertEqual(list(watch.PINS["webhook-platform"]), ["live/live.json", "live-aws/live-aws.json", "live-gcp/live-gcp.json"])
        for name in watch.PINS["webhook-platform"]:
            self.assertRegex(json.loads((ROOT / name).read_text())["image"]["commit"], r"\A[0-9a-f]{40}\Z")

    def test_what_is_in_the_image(self):
        for name in ("src/Platform.Lambda/Entry.cs", "src/Platform.Api/packages.lock.json", "db/claim.sql", "certificates/aws-rds-eu-west-2.pem", "Dockerfile",
                     "Directory.Build.props", "global.json", ".github/scripts/image.sh"):
            with self.subTest(name=name):
                self.assertEqual(self.look([(100, [name])]), self.alarm(100))

    def test_tests_texts_and_workflows_are_no_reason(self):
        for name in ("tests/Platform.Tests/OnceTests.cs", "crash/wrong/claim.waits.sql", "docs/container.md", "README.md", ".github/workflows/image.yml",
                     ".github/scripts/tests.sh", ".github/scripts/image_test.py", "Directory.Packages.props",
                     "src/Platform.Healer/Healer.cs", "src/Platform.HealerAws/packages.lock.json", "licenses/npgsql.txt", "src/notes.md", "webhook-platform.slnx"):
            with self.subTest(name=name):
                self.assertEqual(self.look([(500, [name])]), [])

    def test_it_counts_from_the_first_change_that_was_not_followed(self):
        self.assertEqual(self.look([(200, ["README.md"]), (100, ["db/claim.sql"]), (1, ["src/A.cs"])]), self.alarm(100))
        self.assertEqual(self.look([(200, ["README.md"]), (71, ["src/A.cs"])]), [])
        self.assertEqual(self.look([(73, ["src/A.cs"])]), self.alarm(73))
        self.assertEqual(self.look(), [])

    def test_a_change_that_was_taken_back_is_none(self):
        self.assertEqual(self.look([(200, ["src/A.cs"]), (100, ["-src/A.cs"])]), [])

    def test_what_was_taken_back_does_not_date_a_later_change(self):
        self.assertEqual(self.look([(200, ["src/A.cs"]), (150, ["-src/A.cs"]), (10, ["src/B.cs"])]), [])
        self.assertEqual(self.look([(200, ["src/A.cs"]), (150, ["-src/A.cs"]), (10, ["src/A.cs"])]), [])
        self.assertEqual(self.look([(200, ["src/A.cs"]), (150, ["-src/A.cs"]), (100, ["src/A.cs"]), (1, ["src/A.cs"])]), self.alarm(100))
        self.assertEqual(self.look([(200, ["src/A.cs"]), (150, ["src/B.cs"]), (10, ["-src/A.cs"])]), self.alarm(150))

    def test_a_file_renamed_out_of_the_image_is_a_change(self):
        self.assertEqual(self.look([(100, [("docs/A.md", "src/A.cs")])]), self.alarm(100))

    def test_the_oldest_of_all_pins_says_since_when(self):
        pins = ("a" * 40, "b" * 40, "c" * 40)
        for old, new in (("a", "b"), ("b", "a")):
            histories = {old * 40: [(200, ["global.json"])], new * 40: [(100, ["global.json"])], "c" * 40: []}
            self.assertEqual(self.look(pins=pins, histories=histories), self.alarm(200))
        histories = {"a" * 40: [(10, ["global.json"])], "b" * 40: [(100, ["global.json"])], "c" * 40: []}
        self.assertEqual(self.look(pins=pins, histories=histories), self.alarm(100))

    def test_each_receiver_counts_what_it_runs(self):
        stacks = tuple(watch.PINS["webhook-platform"])
        for name, runs in (("src/Platform.Api/Api.cs", "live"), ("src/Platform.Data/Sql.cs", "live"), ("db/claim.sql", "live"), ("certificates/a.pem", "live"),
                           ("src/Platform.Lambda/Entry.cs", "aws"), ("src/Platform.Google/Server.cs", "gcp"), ("src/Platform.Receiving/Receiver.cs", "aws gcp"),
                           ("src/Platform.Core/Run.cs", "live aws gcp"), ("src/Platform.New/New.cs", "live aws gcp"), ("Dockerfile", "live aws gcp"),
                           ("src/Platform.Healer/Healer.cs", "")):
            for short, only in zip(("live", "aws", "gcp"), stacks):
                with self.subTest(name=name, stack=short):
                    found = self.look([(100, [name])], down=tuple(one for one in stacks if one != only))
                    self.assertEqual(found, self.alarm(100) if short in runs.split() else [])

    def test_more_than_a_page_of_commits_is_read(self):
        self.assertEqual(self.look([(300, ["src/A.cs"])] + [(200, ["README.md"])] * 120 + [(90, ["-src/A.cs"]), (80, ["src/A.cs"])]), self.alarm(80))

    def test_a_stack_that_is_coming_down_is_left_alone(self):
        pins, down = ("a" * 40, "a" * 40, "b" * 40), ("live-gcp/live-gcp.json",)
        self.assertEqual(self.look([(100, ["src/A.cs"])], pins=pins, down=down), self.alarm(100))
        self.assertEqual(self.look([(100, ["src/A.cs"])], down=watch.PINS["webhook-platform"]), [])

    def test_what_cannot_be_told_is_not_fine(self):
        with self.assertRaises(watch.Stop):
            self.look([(100, ["src/A.cs"])], status="diverged")
        with self.assertRaises(watch.Stop):
            self.look([(100, [f"docs/{n}.md" for n in range(300)])])
        with self.assertRaises(watch.Stop):
            self.look(pins=("main", "a" * 40, "a" * 40))

    def test_it_closes_only_after_a_look_that_worked(self):
        issues = Issues()
        told([watch.problem("behind-main", "watch", "images of webhook-platform", ago(80))], issues)
        (issue,) = issues.issues.values()
        self.assertEqual(issue["title"], "The receivers run an older image than main")
        told([], issues)
        self.assertEqual(issue["state"], "open")
        told([], issues, looked=["behind-main"])
        self.assertEqual(issue["state"], "closed")

    def test_the_look_says_that_it_looked_only_when_it_did(self):
        for answer, looked in (([], ["behind-main"]), (KeyError("secret"), [])):
            with unittest.mock.patch.object(watch, "merges", return_value=[]), unittest.mock.patch.object(watch, "silent", return_value=[]), \
                    unittest.mock.patch.object(watch, "red", return_value=None), unittest.mock.patch.object(watch, "behind", side_effect=[answer]), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(watch.elsewhere(None, NOW)[2], looked)


class Reminders(unittest.TestCase):
    """An issue that stays open rings again: after 3 days, then every week."""

    RED = watch.problem("lost-events", "live-aws", "look", ago(3), [8, 7])

    def days(self, found, days, issues=None, **more):
        """The days, counted from the opening, on which a comment was made, with two looks a day."""
        issues, rang = issues or Issues(), []
        for day in range(days):
            for _ in range(2):
                told(found, issues, days=day, **more)
                rang += [day for method, path in issues.did() if path.endswith("/comments")]
        return rang

    def test_after_three_days_and_then_weekly(self):
        self.assertEqual(self.days([self.RED], 25), [3, 10, 17, 24])

    def test_one_that_is_not_found_again_but_not_over_rings_too(self):
        issues = Issues()
        told([one := watch.problem("not-approved", "", "a" * 12, ago(5))], issues)
        self.assertEqual(self.days([], 11, issues), [3, 10])

    def test_one_that_is_over_does_not_ring(self):
        issues = Issues()
        told([self.RED], issues)
        told([], issues, days=4, green=[["live-aws", "look"]])
        self.assertEqual([path for _, path in issues.did() if "comments" in path], [])

    def test_what_waits_for_the_owner_has_its_own_comment_and_no_other(self):
        issues = Issues()
        told([waits := watch.problem("waits-for-owner", "", since=ago(30), pull=1)], issues)
        self.assertEqual(self.days([waits], 8, issues), list(range(1, 8)))

    def failing(self, method, ending):
        """Two issues that are due, of which the first cannot be reminded, and a third that waits for the repair."""
        issues = Issues()
        told([self.RED, self.RED | {"workflow": "live"}], issues)
        issues.issues[2]["labels"] = [{"name": watch.WAITS}]

        def call(how, path, content, wanted):
            if how == method and path == ending:
                raise watch.Stop("GitHub answered 500.")
            return issues(how, path, content, wanted)

        issues.now = ago(-24 * 3)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(watch.Stop, "1 reminder"):
            watch.tell({"problems": [self.RED, self.RED | {"workflow": "live"}], "green": [], "looked": []}, call, APP, NOW + datetime.timedelta(days=3))
        return issues

    def test_one_that_fails_does_not_stop_the_rest(self):
        for method, path in (("POST", "/issues/1/comments"), ("PATCH", "/issues/1")):
            with self.subTest(method=method):
                issues = self.failing(method, path)
                done = issues.did()
                self.assertIn(("POST", "/issues/2/comments"), done)
                self.assertIn(("DELETE", f"/issues/2/labels/{watch.WAITS}"), done)
                self.assertNotIn(("POST", "/issues/1/comments"), done)
                # Not remembered as said, so it rings at the next look, once.
                self.assertEqual(watch.MARK.match(issues.issues[1]["body"])[3], "2027-01-20")
                self.assertEqual(self.days([self.RED], 5, issues), [3])

    def test_a_mark_that_cannot_be_written_means_no_comment(self):
        issues = Issues()
        told([self.RED], issues)

        def call(how, path, content, wanted):
            if how == "PATCH":
                raise watch.Stop("GitHub answered 500.")
            return issues(how, path, content, wanted)

        for _ in range(3):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(watch.Stop):
                watch.tell({"problems": [self.RED], "green": [], "looked": []}, call, APP, NOW + datetime.timedelta(days=3))
        self.assertEqual([path for _, path in issues.did() if "comments" in path], [])

    def test_the_owners_daily_comment_that_fails_stops_nothing_either(self):
        waits = watch.problem("waits-for-owner", "", since=ago(30), pull=1)
        found = [waits, self.RED, self.RED | {"workflow": "live"}]
        for method, ending in (("POST", "/issues/1/comments"), ("PATCH", "/issues/1")):
            with self.subTest(method=method):
                issues = Issues()
                told(found, issues)
                issues.issues[3]["labels"] = [{"name": watch.WAITS}]

                def call(how, path, content, wanted):
                    if how == method and path == ending:
                        raise watch.Stop("GitHub answered 500.")
                    return issues(how, path, content, wanted)

                issues.did()
                issues.now = ago(-24 * 3)
                with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(watch.Stop, "1 reminder"):
                    watch.tell({"problems": found, "green": [], "looked": []}, call, APP, NOW + datetime.timedelta(days=3))
                done = issues.did()
                self.assertNotIn(("POST", "/issues/1/comments"), done)
                for wanted in (("POST", "/issues/2/comments"), ("POST", "/issues/3/comments"), ("DELETE", f"/issues/3/labels/{watch.WAITS}")):
                    self.assertIn(wanted, done)
                self.assertEqual(watch.MARK.match(issues.issues[1]["body"])[3], "2027-01-20")
                self.assertEqual(self.days([waits], 4, issues), [1, 2, 3])

    def test_the_comment_and_the_mark(self):
        issues = Issues()
        told([self.RED], issues)
        told([self.RED], issues, days=3)
        (comment,) = [content["body"] for method, path, content in issues.calls if path.endswith("/comments")]
        self.assertEqual(comment, "Still open on 2027-01-23: live-aws: events of GitHub's are not in the store.")
        body = issues.issues[1]["body"]
        self.assertEqual(watch.MARK.match(body)[3], "2027-01-23")
        self.assertEqual(watch.reasons(comment), [])


class Between(unittest.TestCase):
    """What tell takes from look: one strict form, or nothing is done."""

    def test_another_form_is_refused(self):
        good = {"problems": [watch.problem("unknown", "site", "look-aws", ago(1), [5])], "green": [["site", "build"]], "looked": ["did-not-run"]}
        self.assertEqual(watch.checked(copy.deepcopy(good)), good)
        one = good["problems"][0]
        for wrong in ([], None, good | {"more": 1}, good | {"looked": ["all"]}, good | {"green": [["site"]]}, good | {"green": [["site", "<b>"]]},
                      *(good | {"problems": [one | part]} for part in (
                          {"kind": "other"}, {"kind": None}, {"kind": "not-approved"}, {"kind": "not-approved", "workflow": "k8s-platform-lab"}, {"workflow": "a b"}, {"workflow": "x\n"}, {"job": "a -->"}, {"job": "@someone"}, {"job": "a|b"}, {"job": 5}, {"since": "today"},
                          {"runs": ["5"]}, {"runs": [True]}, {"runs": [0]}, {"runs": list(range(1, 12))}, {"also": ["text"]}, {"pull": "1"}, {"pull": -1}, {"text": "x"}, {"young": 1}, {"since": "2027-01-20T09:00:00.5Z"}))):
            with self.subTest(wrong=wrong), self.assertRaises(watch.Stop):
                watch.checked(wrong)


class Wire(unittest.TestCase):
    def test_the_log_is_fetched_without_the_token(self):
        asked, got = [], []

        def ask(method, path, body, token):
            asked.append((method, path, token))
            return 302, b"", "https://logs.example/1?signed"

        _, log = watch.reader("secret", ask, lambda url: got.append(url) or b"text")
        self.assertEqual(log(7), "text")
        self.assertEqual((asked, got), ([("GET", "/repos/oplf-svg/cloud-labs/actions/jobs/7/logs", "secret")], ["https://logs.example/1?signed"]))

    def test_any_other_answer_stops(self):
        for status in (404, 410):  # Refused before it began, or deleted by age.
            self.assertEqual(watch.reader("secret", lambda *_: (status, b"", None), None)[1](7), "")
        for status, place in ((200, None), (500, None), (302, None), (302, "http://logs.example")):
            fetch, log = watch.reader("secret", lambda *_: (status, b"[]", place), lambda url: b"", quick())
            with self.assertRaises(watch.Stop):
                log(7)
            if status != 200:
                with self.assertRaises(watch.Stop):
                    fetch("/x")

    def test_one_passing_answer_does_not_stop_the_look(self):
        for bad in (500, 502, 503, 504, 429, OSError("x")):
            answers = [bad, 200]

            def ask(*_):
                said = answers.pop(0)
                if isinstance(said, Exception):
                    raise said
                return said, b"{}", None

            self.assertEqual(watch.reader("secret", ask, None, quick())[0]("/x"), {}, bad)

    def test_a_passing_answer_for_a_log_or_its_store(self):
        answers, stored = [(502, b"", None), (302, b"", "https://logs.example/1")], [OSError("x"), b"text"]

        def get(url):
            said = stored.pop(0)
            if isinstance(said, Exception):
                raise said
            return said

        self.assertEqual(watch.reader("secret", lambda *_: answers.pop(0), get, quick())[1](7), "text")

    def test_a_lasting_answer_stops_and_a_refusal_is_asked_once(self):
        for status, times in ((502, 4), (403, 1), (401, 1), (422, 1)):
            asked = []
            fetch = watch.reader("secret", lambda *_: asked.append(1) or (status, b"", None), None, quick())[0]
            with self.assertRaisesRegex(watch.Stop, f"^GitHub answered {status} to a question.$"):
                fetch("/x")
            self.assertEqual(len(asked), times, status)

    def test_tell_asks_again_for_what_it_reads_and_never_makes_a_second_issue(self):
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "watch").mkdir()
            one = watch.problem("unknown", "site", "build", ago(1), [5])
            (pathlib.Path(folder) / "watch" / watch.FILE).write_text(json.dumps({"problems": [one], "green": [], "looked": []}))
            answers, asked = [502], []

            def ask(method, path, body, token):
                asked.append(method)
                if method == "POST":
                    return 502, b"", None
                return (answers.pop(0), b"", None) if answers else (200, b"[]", None)

            with self.assertRaisesRegex(watch.Stop, "^GitHub answered 502 to POST"):
                watch.tell_github({"RUNNER_TEMP": folder, "GH_TOKEN": "secret", "APP_SLUG": "oplf-svg-repair"}, ask, quick())
            self.assertEqual(asked, ["GET", "GET", "GET", "POST"])

    def test_an_app_under_another_name_is_told_of(self):
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "watch").mkdir()
            (pathlib.Path(folder) / "watch" / watch.FILE).write_text(json.dumps({"problems": [watch.problem("unknown", "ci", "test", ago(1), [1])], "green": [], "looked": []}))
            made = []

            def ask(method, path, body, token):
                if method == "GET":
                    return 200, b"[]", None
                made.append(path)
                return 201, b'{"number": 5}', None

            with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(watch.Stop, "WATCHER_LOGIN"):
                watch.tell_github({"RUNNER_TEMP": folder, "GH_TOKEN": "secret", "APP_SLUG": "renamed"}, ask, quick())
            self.assertEqual(made, [f"/repos/{watch.REPO}/issues"])  # Told first: nothing of the look is lost.

    def test_what_osv_says(self):
        def run(code, text):
            def start(command, env, **_):
                self.assertEqual(set(env), {"PATH"})
                return types.SimpleNamespace(returncode=code, stdout=text)
            return start

        for code, text, wanted in ((0, "639 package versions: 0 new, 2 looked at\n", False), (1, "NEW       a 1: X\n639 package versions: 4 new, 0 looked at\n", True),
                                   (1, "Not answered, so nothing is built: OSV answered HTTP 500\n", None), (1, "639 package versions: 0 new, 2 looked at\n", None), (0, "", None)):
            self.assertIs(watch.packages(run(code, text), lambda _: None), wanted)
        # One bad moment is none.
        answers = ["", "639 package versions: 0 new, 2 looked at\n"]
        self.assertIs(watch.packages(lambda *_, **__: types.SimpleNamespace(returncode=0, stdout=answers.pop(0)), lambda _: None), False)

    def test_tell_needs_its_token_and_a_small_file(self):
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "watch").mkdir()
            file = pathlib.Path(folder) / "watch" / watch.FILE
            file.write_text(json.dumps({"problems": [], "green": [], "looked": []}))
            asked = []

            def ask(method, path, body, token):
                asked.append((method, path, token))
                return 200, b"[]", None

            env = {"RUNNER_TEMP": folder, "GH_TOKEN": "secret", "APP_SLUG": "oplf-svg-repair"}
            watch.tell_github(env, ask)
            self.assertEqual(asked, [("GET", f"/repos/oplf-svg/cloud-labs/issues?state={state}&creator=oplf-svg-repair%5Bbot%5D&per_page=100", "secret") for state in ("open", "closed")])
            for part in ({"GH_TOKEN": ""}, {"APP_SLUG": ""}, {"APP_SLUG": "a b"}):
                with self.assertRaises(watch.Stop):
                    watch.tell_github(env | part, ask)
            file.write_text(" " * (1024 * 1024 + 1))
            with self.assertRaises(watch.Stop):
                watch.tell_github(env, ask)

    def test_a_failure_says_no_more_than_its_name(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), unittest.mock.patch.object(watch, "look", side_effect=OSError("https://secret.example")):
            self.assertEqual(watch.main(["look"]), 1)
        self.assertEqual(out.getvalue(), "Stopped by OSError.\n")


if __name__ == "__main__":
    unittest.main()
