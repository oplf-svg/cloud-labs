"""superseded.py against a stand-in of GitHub's API: what it stops, what it cancels, and what it never touches."""

import contextlib
import io
import json
import pathlib
import re
import sys
import unittest
import unittest.mock
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import superseded  # noqa: E402

WORKFLOW, OTHER = 71, 72
ENV = {"GITHUB_REPOSITORY": "oplf-svg/cloud-labs", "GITHUB_RUN_ID": "9000", "GITHUB_TOKEN": "a-token-never-printed"}


def job(name="deploy", status="queued", steps=0, runner=0):
    """A job as GitHub lists it. One that has not begun has no step, and no runner (0 or null)."""
    return {"name": name, "status": status, "steps": [{"status": "completed"}] * steps, "runner_id": runner}


def run(number, status="completed", event="push", branch="main", workflow=WORKFLOW, jobs=("completed",)):
    """A run. A job given as a bare status is its deploy job."""
    jobs = [one if isinstance(one, dict) else job(status=one) for one in jobs]
    return {"id": 8000 + number, "run_number": number, "status": status, "event": event, "head_branch": branch, "workflow_id": workflow, "jobs": jobs}


BUILT = job("build", "completed", steps=8, runner=1)
# Run 380 of site on 30 December 2026: built and looked at, and its first deploy never got a runner or a step.
STUCK = (BUILT, job("supersede", "completed", 5, 1), job("look-azure", "completed", 8, 1), job("deploy-azure"))


class Stand(superseded.GitHub):
    """GitHub, as far as the script asks it. `later` changes a run after its n-th question, as a person might at that second."""

    def __init__(self, runs, me=None, later=None, fail=None):
        self.runs = {one["id"]: one for one in runs}
        self.me = me or run(50, status="in_progress", jobs=("in_progress",))
        self.runs[9000] = self.me | {"id": 9000}
        self.calls, self.later, self.fail, self.done = [], later or {}, fail, []
        self.waits = []
        self.patience = superseded.patient.Patience(sleep=self.waits.append)

    def send(self, method, path):
        self.calls.append((method, path))
        if self.fail and re.search(self.fail, path):
            return 500, b""
        for at, change in list(self.later.items()):
            if len(self.calls) > at:
                change(self.runs)
                del self.later[at]
        return self.answer(method, path)

    def answer(self, method, path):
        url = urllib.parse.urlsplit(path)
        query = dict(urllib.parse.parse_qsl(url.query))
        if method == "POST" and (found := re.fullmatch(r"/actions/runs/(\d+)/cancel", url.path)):
            self.runs[int(found[1])]["status"] = "completed"
            self.done.append(self.runs[int(found[1])]["run_number"])
            return 202, b""
        if found := re.fullmatch(r"/actions/runs/(\d+)", url.path):
            one = self.runs.get(int(found[1]))
            return (200, json.dumps({key: value for key, value in one.items() if key != "jobs"}).encode()) if one else (404, b"")
        if found := re.fullmatch(r"/actions/runs/(\d+)/jobs", url.path):
            return 200, json.dumps({"jobs": self.runs[int(found[1])]["jobs"]}).encode()
        if found := re.fullmatch(r"/actions/workflows/(\d+)/runs", url.path):
            # GitHub filters as asked, newest first.
            listed = [one for one in self.runs.values() if one["workflow_id"] == int(found[1])]
            for key, field in (("branch", "head_branch"), ("event", "event"), ("status", "status")):
                if key in query:
                    listed = [one for one in listed if one[field] == query[key]]
            listed.sort(key=lambda one: -one["run_number"])
            return 200, json.dumps({"workflow_runs": [{key: value for key, value in one.items() if key != "jobs"} for one in listed]}).encode()
        return 404, b""

    def sleep(self, seconds):
        self.calls.append(("SLEEP", seconds))
        for at, change in list(self.later.items()):
            if len(self.calls) >= at:
                change(self.runs)
                del self.later[at]

    def cancelled(self):
        """The run numbers that GitHub cancelled for it."""
        return sorted(self.done)


def go(step, stand, env=ENV):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = superseded.main(["superseded.py", step], env, github=stand, sleep=stand.sleep)
    return code, out.getvalue()


class Check(unittest.TestCase):
    def test_a_newer_push_to_main_stops_it(self):
        code, said = go("check", Stand([run(49), run(51, status="queued")]))
        self.assertEqual(code, 1)
        self.assertIn("Run 51", said)
        self.assertIn("Nothing was done", said)

    def test_also_when_the_newer_run_is_over_or_waits(self):
        for status in ("completed", "waiting", "in_progress", "cancelled"):
            with self.subTest(status=status):
                self.assertEqual(go("check", Stand([run(51, status=status)]))[0], 1)

    def test_runs_that_a_person_the_clock_or_a_pull_request_started_never_stop_it(self):
        for event in ("workflow_dispatch", "schedule", "pull_request"):
            with self.subTest(event=event):
                code, said = go("check", Stand([run(49), run(51, event=event), run(52, event=event)]))
                self.assertEqual(code, 0, said)
                self.assertIn("Run 50 is the newest", said)

    def test_nor_do_older_runs_other_workflows_or_branches(self):
        stand = Stand([run(49, status="waiting"), run(48), run(60, workflow=OTHER), run(61, branch="other"), run(62, branch="mainline")])
        self.assertEqual(go("check", stand)[0], 0)

    def test_a_run_of_the_clock_or_of_a_pull_request_only_looks_and_passes(self):
        for event in ("schedule", "pull_request"):
            with self.subTest(event=event):
                code, said = go("check", Stand([run(51), run(52, status="waiting")], me=run(50, event=event, status="in_progress")))
                self.assertEqual(code, 0)
                self.assertIn("Run 50 only looks.", said)

    def test_a_hand_started_deploy_stops_too_when_a_newer_push_exists(self):
        self.assertEqual(go("check", Stand([run(51)], me=run(50, event="workflow_dispatch", status="in_progress")))[0], 1)

    def test_it_asks_github_for_pushes_to_main_only(self):
        stand = Stand([])
        go("check", stand)
        self.assertEqual(stand.calls[1], ("GET", f"/actions/workflows/{WORKFLOW}/runs?branch=main&event=push&per_page=100"))

    def test_and_filters_them_again_if_github_did_not(self):
        class Unfiltered(Stand):
            def answer(self, method, path):
                return super().answer(method, path.partition("?")[0])

        for event, branch, workflow in (("workflow_dispatch", "main", WORKFLOW), ("schedule", "main", WORKFLOW), ("push", "other", WORKFLOW)):
            with self.subTest(event=event, branch=branch):
                self.assertEqual(go("check", Unfiltered([run(51, event=event, branch=branch, workflow=workflow)]))[0], 0)
        stand = Unfiltered([run(48, status="waiting", event="workflow_dispatch"), run(49, status="waiting", branch="other"), run(47, status="completed")])
        self.assertEqual((go("cancel", stand)[0], stand.cancelled()), (0, []))

    def test_it_never_cancels_anything(self):
        stand = Stand([run(49, status="waiting"), run(51, status="waiting")])
        go("check", stand)
        self.assertEqual([call for call in stand.calls if call[0] != "GET"], [])


class Look(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.folder = tempfile.TemporaryDirectory()
        self.output = pathlib.Path(self.folder.name, "output")
        self.output.write_text("fingerprint=abc\n")
        self.env = ENV | {"GITHUB_OUTPUT": str(self.output)}

    def tearDown(self):
        self.folder.cleanup()

    def test_a_newer_push_says_newer_and_stays_green(self):
        code, said = go("look", Stand([run(51, status="queued")]), self.env)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.output.read_text(), "fingerprint=abc\nnewer=true\n")
        self.assertIn("Run 51", said)
        self.assertIn("Its deploy is skipped.", said)

    def test_otherwise_newer_is_false(self):
        for runs, me in (([run(49), run(51, event="workflow_dispatch")], None), ([run(51)], run(50, event="schedule", status="in_progress")), ([run(51)], run(50, event="pull_request", status="in_progress"))):
            with self.subTest(me=me):
                self.output.write_text("")
                self.assertEqual(go("look", Stand(runs, me=me), self.env)[0], 0)
                self.assertEqual(self.output.read_text(), "newer=false\n")

    def test_it_is_red_and_writes_nothing_when_it_cannot_tell(self):
        for where in (r"^/actions/runs/9000$", r"/workflows/"):
            with self.subTest(where=where):
                self.output.write_text("")
                code, said = go("look", Stand([run(51)], fail=where), self.env)
                self.assertEqual(code, 1)
                self.assertEqual(self.output.read_text(), "")
        self.assertEqual(go("look", Stand([run(51)]))[0], 1)

    def test_it_never_cancels_anything(self):
        stand = Stand([run(49, status="waiting"), run(51, status="waiting")])
        go("look", stand, self.env)
        self.assertEqual([call for call in stand.calls if call[0] != "GET"], [])


class Wait(unittest.TestCase):
    """A newer run's look waits for an older run's deploy of the same cloud."""

    def go(self, stand, clock=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = superseded.main(["superseded.py", "wait", "deploy-aws"], ENV, github=stand, sleep=stand.sleep, clock=clock or (lambda: 0))
        return code, out.getvalue()

    def slept(self, stand):
        return [call for call in stand.calls if call[0] == "SLEEP"]

    def deploying(self, name="deploy-aws", **kwargs):
        return run(49, status="in_progress", jobs=(job(name, "in_progress", steps=3, runner=1),), **kwargs)

    def test_it_waits_until_the_older_deploy_of_this_cloud_has_ended(self):
        def ends(runs):
            runs[8049]["jobs"][0]["status"] = "completed"

        stand = Stand([self.deploying()], later={4: ends})
        code, said = self.go(stand)
        self.assertEqual((code, len(self.slept(stand))), (0, 1))
        self.assertIn("Run 49 is still deploying. Waiting.", said)
        self.assertIn("No older run is deploying.", said)
        self.assertEqual(stand.cancelled(), [])

    def test_it_does_not_wait_for_what_cannot_change_that_cloud(self):
        for older in (self.deploying("deploy-azure"), run(49, status="waiting", jobs=(job("deploy-aws", "waiting"),)),
                      self.deploying(event="schedule"), run(49), run(51, status="in_progress", jobs=(job("deploy-aws", "in_progress", 1, 1),))):
            stand = Stand([older])
            self.assertEqual((self.go(stand)[0], self.slept(stand)), (0, []), older)

    def test_the_clock_and_a_pull_request_never_wait(self):
        for event in ("schedule", "pull_request"):
            stand = Stand([self.deploying()], me=run(50, status="in_progress", event=event))
            self.assertEqual((self.go(stand), self.slept(stand)), ((0, ""), []))

    def test_it_is_green_after_the_longest_wait_and_when_it_cannot_tell(self):
        times = iter((0, superseded.WAIT))
        code, said = self.go(Stand([self.deploying()]), clock=lambda: next(times))
        self.assertEqual(code, 0)
        self.assertIn("This look goes on; its deploy may then stop.", said)
        code, said = self.go(Stand([self.deploying()], fail="/workflows/"))
        self.assertEqual(code, 0)
        self.assertIn("This look goes on without waiting.", said)

    def test_it_takes_jobs_to_wait_for_and_no_other_step_does(self):
        for arguments in (["wait"], ["look", "deploy-aws"]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(superseded.main(["superseded.py", *arguments], ENV, github=Stand([])), 2)


def approve_deploy(runs, number=49):
    runs[8000 + number]["status"], runs[8000 + number]["jobs"] = "in_progress", [BUILT, job(status="in_progress", steps=1, runner=2)]


class Cancel(unittest.TestCase):
    def left_alone(self, stand):
        code, said = go("cancel", stand)
        self.assertEqual((code, stand.cancelled()), (0, []), said)
        return said

    def ended(self, stand, numbers=(49,)):
        code, said = go("cancel", stand)
        self.assertEqual((code, stand.cancelled()), (0, list(numbers)), said)
        return said

    def test_it_cancels_older_runs_whose_deploy_has_not_begun(self):
        said = self.ended(Stand([run(47, status="waiting", jobs=("completed", "waiting")), run(48, status="waiting", jobs=("completed", "waiting")), run(46)]), (47, 48))
        self.assertIn("2 older run(s) cancelled.", said)

    def test_whatever_idle_status_github_gives_the_run_and_the_job(self):
        # GitHub's status of the run says nothing sure: the stuck one was never listed as waiting. So the jobs decide.
        for status in ("queued", "pending", "waiting", "requested", "in_progress", "something_new"):
            for of_job in ("queued", "pending", "waiting", "requested"):
                with self.subTest(run=status, job=of_job):
                    self.ended(Stand([run(49, status=status, jobs=(BUILT, job("deploy-azure", of_job)))]))

    def test_the_run_that_stayed_queued_without_a_runner(self):
        for runner in (0, None):
            with self.subTest(runner=runner):
                self.ended(Stand([run(49, status="queued", jobs=STUCK[:-1] + (job("deploy-azure", runner=runner),))]))

    def test_a_later_deploy_of_a_run_that_has_deployed_one_cloud(self):
        for name in ("deploy-aws", "release-gcp"):
            with self.subTest(name=name):
                self.ended(Stand([run(49, status="pending", jobs=(BUILT, job("deploy-azure", "completed", 6, 3), job(name, "pending")))]))

    def test_it_asks_github_for_every_push_to_main(self):
        stand = Stand([])
        go("cancel", stand)
        self.assertEqual(stand.calls[1], ("GET", f"/actions/workflows/{WORKFLOW}/runs?branch=main&event=push&per_page=100"))

    def test_never_itself_or_a_newer_run(self):
        self.left_alone(Stand([run(51, status="queued", jobs=STUCK), run(52, status="waiting", jobs=("waiting",))], me=run(50, status="queued", jobs=STUCK)))

    def test_never_a_run_with_a_job_that_works(self):
        working = [job("look-aws", "in_progress"), job("look-aws", "something_new"), job("look-aws", None), job("deploy-aws", "in_progress", 1, 2)]
        # Idle by its status, but a runner or a step says that it has begun.
        working += [job("deploy-aws", "queued", runner=7), job("deploy-aws", "waiting", steps=1), job("probe", "queued", steps=1)]
        for one in working:
            with self.subTest(job=one):
                said = self.left_alone(Stand([run(49, status="queued", jobs=(BUILT, job("deploy-azure"), one))]))
                self.assertIn("Run 49 has a job that works. Left alone.", said)

    def test_never_a_run_with_no_deploy_still_to_begin(self):
        deployed = job("deploy", "completed", 9, 3)
        cases = {
            # After a deploy of live: the arrival test and the undo are still to come.
            "probe": (BUILT, deployed, job("probe")),
            "undo": (BUILT, deployed, job("probe", "completed", 3, 4), job("arrived", "completed", 3, 5), job("undo", "queued")),
            "undo waits": (deployed, job("undo", "waiting")),
            "probe again": (deployed, job("undo", "completed", 4, 6), job("probe-again", "pending")),
            # A run in its first minutes. Its deploy is not listed yet, and its look will say newer and skip it.
            "build": (job("supersede", "completed", 5, 1), job("build")),
            "look": (BUILT, job("look-azure"), job("look-aws")),
            "no name": (BUILT, {"status": "queued"}),
            "not a deploy": (job("deployment-report"), job("redeploy")),
        }
        for case, jobs in cases.items():
            with self.subTest(case=case):
                self.assertIn("Run 49 has no deploy still to begin. Left alone.", self.left_alone(Stand([run(49, status="queued", jobs=jobs)])))

    def test_never_another_workflow_branch_or_kind_of_run(self):
        self.left_alone(Stand([
            run(40, status="queued", jobs=STUCK, workflow=OTHER),
            run(41, status="queued", jobs=STUCK, branch="feature"),
            run(42, status="queued", jobs=STUCK, event="workflow_dispatch"),
            run(43, status="queued", jobs=STUCK, event="schedule"),
            run(44, status="queued", jobs=STUCK, event="pull_request"),
        ]))

    def test_never_a_run_that_is_over(self):
        stand = Stand([run(45), run(48, jobs=STUCK)])
        said = self.left_alone(stand)
        self.assertIn("No older run was cancelled.", said)
        # Nor asked about: most of the runs that GitHub lists are over.
        self.assertFalse([path for method, path in stand.calls if method == "GET" and "/actions/runs/80" in path])

    def test_the_jobs_are_read_right_before_each_cancel(self):
        stand = Stand([run(48, status="waiting", jobs=("completed", "waiting")), run(49, status="queued", jobs=STUCK)])
        go("cancel", stand)
        cancels = [at for at, call in enumerate(stand.calls) if call[0] == "POST"]
        self.assertEqual(len(cancels), 2)
        for at in cancels:
            run_id = re.fullmatch(r"/actions/runs/(\d+)/cancel", stand.calls[at][1])[1]
            self.assertEqual(stand.calls[at - 2 : at], [("GET", f"/actions/runs/{run_id}"), ("GET", f"/actions/runs/{run_id}/jobs?filter=latest&per_page=100")])

    def test_a_deploy_that_begins_at_that_second_is_left_alone(self):
        # Begun after the list: by the time the jobs are read, it has a runner.
        for status in ("waiting", "queued"):
            for at in (1, 2, 3):
                with self.subTest(status=status, after_question=at):
                    self.left_alone(Stand([run(49, status=status, jobs=("completed", status))], later={at: approve_deploy}))
            # Begun between the last read and the cancel: the cancel lands in a deploy whose first step, check, stops it
            # anyway, because this run is newer. That is the one race left, and why check comes before any sign-in.
            stand = Stand([run(49, status=status, jobs=("completed", status))], later={4: approve_deploy})
            self.assertEqual(go("cancel", stand)[0], 0)
            self.assertIn(("POST", "/actions/runs/8049/cancel"), stand.calls)

    def test_a_run_that_ends_at_that_second_is_not_cancelled(self):
        def ends(runs):
            runs[8049]["status"] = "completed"

        said = self.left_alone(Stand([run(49, status="queued", jobs=STUCK)], later={2: ends}))
        self.assertIn("Run 49 is over. Left alone.", said)

    def test_it_looks_again_a_minute_later(self):
        # An older deploy that began to wait in the seconds after this run's first look.
        def waits(runs):
            runs[8049]["status"], runs[8049]["jobs"] = "waiting", [BUILT, job(status="waiting")]

        stand = Stand([run(49, status="in_progress", jobs=("completed", "in_progress"))], later={3: waits})
        said = self.ended(stand)
        self.assertEqual([call for call in stand.calls if call[0] == "SLEEP"], [("SLEEP", 60)])
        self.assertIn("1 older run(s) cancelled.", said)

    def test_a_run_cancelled_at_the_first_look_is_not_cancelled_again(self):
        stand = Stand([run(49, status="waiting", jobs=("completed", "waiting"))])
        go("cancel", stand)
        self.assertEqual([call for call in stand.calls if call[0] == "POST"], [("POST", "/actions/runs/8049/cancel")])

    def test_a_run_that_github_takes_long_to_end_is_asked_once(self):
        class Slow(Stand):
            def answer(self, method, path):
                status = self.runs[8049]["status"]
                said = super().answer(method, path)
                self.runs[8049]["status"] = status  # A minute later it is still not over.
                return said

        self.assertIn("1 older run(s) cancelled.", self.ended(Slow([run(49, status="waiting", jobs=("completed", "waiting"))])))

    def test_an_error_of_the_api_cancels_nothing(self):
        for where in (r"^/actions/runs/9000$", r"/workflows/", r"^/actions/runs/8049$", r"/jobs", r"/cancel"):
            with self.subTest(where=where):
                stand = Stand([run(49, status="waiting", jobs=("completed", "waiting"))], fail=where)
                code, said = go("cancel", stand)
                self.assertEqual(code, 1, said)
                self.assertEqual(stand.cancelled(), [])
                self.assertIn("Nothing more was cancelled.", said)

    def test_a_check_with_an_error_of_the_api_does_nothing(self):
        for where in (r"^/actions/runs/9000$", r"/workflows/"):
            with self.subTest(where=where):
                code, said = go("check", Stand([], fail=where))
                self.assertEqual(code, 1)
                self.assertIn("Nothing was done.", said)


class Names(unittest.TestCase):
    def test_the_deploy_jobs_of_every_workflow_are_known_by_their_names(self):
        # A deploy job is one that checks first. cancel knows it by its name only, so a new one must be named like these.
        found = 0
        for file in sorted(pathlib.Path(__file__).resolve().parents[1].joinpath("workflows").glob("*.yml")):
            text = file.read_text(encoding="utf-8")
            if "superseded.py cancel" not in text:
                continue
            jobs = re.split(r"(?m)^  (?=[A-Za-z0-9_-]+:\n)", text.split("\njobs:\n", 1)[1])
            for block in filter(str.strip, jobs):
                name = block.partition(":")[0]
                with self.subTest(file=file.name, job=name):
                    self.assertEqual(superseded.deploys(name), "superseded.py check" in block)
                    self.assertNotRegex(block, r"(?m)^    name:")
                    found += superseded.deploys(name)
        self.assertGreaterEqual(found, 9)


class Log(unittest.TestCase):
    def test_it_prints_run_numbers_and_its_own_words_only(self):
        stand = Stand([run(47, status="waiting", jobs=("waiting",)), run(48, status="waiting", jobs=("in_progress",)), run(49, status="queued", jobs=(job("build"),))])
        for step in ("cancel", "check"):
            said = go(step, stand)[1]
            self.assertNotIn("a-token-never-printed", said)
            self.assertNotRegex(said, r"80\d\d|oplf-svg|live|environment|\{")
            self.assertEqual(set(re.findall(r"\d+", said)) - {"47", "48", "49", "50", "1", "2", "0"}, set())

    def test_it_needs_its_settings(self):
        for missing in ENV:
            with self.subTest(missing=missing):
                code, said = go("check", Stand([]), {key: value for key, value in ENV.items() if key != missing})
                self.assertEqual(code, 1)
        self.assertEqual(go("check", Stand([]), ENV | {"GITHUB_RUN_ID": "9000; echo"})[0], 1)
        self.assertEqual(go("delete", Stand([]))[0], 2)

    def test_a_listing_without_its_fields_stops_it(self):
        class Broken(Stand):
            def answer(self, method, path):
                if "/workflows/" in path:
                    return 200, b'{"workflow_runs": [{"run_number": 51}]}'
                return super().answer(method, path)

        self.assertEqual(go("check", Broken([]))[0], 1)
        self.assertEqual(go("cancel", Broken([]))[0], 1)


class Bumpy(Stand):
    """Answers as said, one for each question that matches, then as GitHub does."""

    def __init__(self, runs, where, *bad, method="GET"):
        super().__init__(runs)
        self.where, self.bad, self.method, self.tried = where, list(bad), method, 0

    def send(self, method, path):
        if method == self.method and re.search(self.where, path):
            self.tried += 1
            if self.bad:
                said = self.bad.pop(0)
                if isinstance(said, Exception):
                    raise said
                return said, b""
        return super().send(method, path)


class Patient(unittest.TestCase):
    def test_one_bad_answer_to_a_question_passes(self):
        for bad in (502, 503, 429, TimeoutError(), OSError()):
            with self.subTest(bad=bad):
                stand = Bumpy([run(49)], r"/workflows/", bad)
                self.assertEqual((go("check", stand)[0], stand.tried), (0, 2))

    def test_answers_that_stay_bad_are_red_within_the_budget(self):
        for bad, words in ((502, "said 502 to a question"), (OSError(), "did not answer")):
            with self.subTest(bad=bad):
                stand = Bumpy([run(49)], r"/workflows/", *[bad] * 20)
                code, said = go("check", stand)
                self.assertEqual(code, 1)
                self.assertIn(words, said)
                self.assertLessEqual(sum(stand.waits), 60)

    def test_a_refusal_is_asked_once(self):
        for code in (403, 404):
            stand = Bumpy([run(49)], r"/workflows/", code, code)
            self.assertEqual((go("check", stand)[0], stand.tried), (1, 1))

    def test_a_cancel_that_failed_in_passing_is_left_to_the_next_look(self):
        for bad in (502, OSError()):
            with self.subTest(bad=bad):
                stand = Bumpy([run(49, status="waiting", jobs=STUCK)], r"/cancel$", bad, method="POST")
                code, said = go("cancel", stand)
                self.assertEqual((code, stand.cancelled(), stand.tried), (0, [49], 2), said)
                # The run's jobs were read again between the two.
                first, second = [at for at, (method, _) in enumerate(stand.calls) if method == "SLEEP"][0], len(stand.calls)
                self.assertIn(("GET", "/actions/runs/8049/jobs?filter=latest&per_page=100"), stand.calls[first:second])

    def test_the_second_look_is_tried_again_after_a_cancel_that_failed_in_passing(self):
        stand = Bumpy([run(49, status="waiting", jobs=STUCK)], r"/cancel$", 502, 502, method="POST")
        code, said = go("cancel", stand)
        self.assertEqual((code, stand.cancelled(), stand.tried), (0, [49], 3), said)

    def test_four_cancels_that_all_time_out_end_within_the_job(self):
        now, listed = [0], Stand([run(number, status="waiting", jobs=STUCK) for number in (46, 47, 48, 49)])

        def sleep(seconds):
            now[0] += seconds

        class Slow(superseded.GitHub):
            def send(self, method, path):
                return super().send(method, path)

        def urlopen(request, timeout):
            path = request.full_url.removeprefix(f"{superseded.API}/repos/oplf-svg/cloud-labs")
            if request.method == "POST":
                now[0] += timeout
                raise TimeoutError
            status, body = listed.answer("GET", path)
            reply = io.BytesIO(body)
            reply.status = status
            return reply

        github = Slow("t", "oplf-svg/cloud-labs", superseded.patient.Patience(sleep=sleep, clock=lambda: now[0]), clock=lambda: now[0])
        out = io.StringIO()
        with unittest.mock.patch("urllib.request.urlopen", urlopen), contextlib.redirect_stdout(out):
            code = superseded.main(["superseded.py", "cancel"], ENV, github=github, sleep=sleep)
        self.assertEqual(code, 1, out.getvalue())
        self.assertLessEqual(now[0], 240)

    def test_a_cancel_that_stays_bad_is_red_and_a_refused_one_is_not_repeated(self):
        for bad, tried in ((502, (2, 5)), (403, (1, 1))):
            with self.subTest(bad=bad):
                stand = Bumpy([run(49, status="waiting", jobs=STUCK)], r"/cancel$", *[bad] * 20, method="POST")
                code, said = go("cancel", stand)
                self.assertEqual(code, 1, said)
                self.assertIn(f"said {bad} to a cancel", said)
                self.assertTrue(tried[0] <= stand.tried <= tried[1], stand.tried)
                self.assertLessEqual(sum(stand.waits), 60)


if __name__ == "__main__":
    unittest.main()
