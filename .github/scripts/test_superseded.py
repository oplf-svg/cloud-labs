"""superseded.py against a stand-in of GitHub's API: what it stops, what it cancels, and what it never touches."""

import contextlib
import io
import json
import pathlib
import re
import sys
import unittest
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import superseded  # noqa: E402

WORKFLOW, OTHER = 71, 72
ENV = {"GITHUB_REPOSITORY": "oplf-svg/cloud-labs", "GITHUB_RUN_ID": "9000", "GITHUB_TOKEN": "a-token-never-printed"}


def run(number, status="completed", event="push", branch="main", workflow=WORKFLOW, jobs=("completed",), waits=True):
    return {"id": 8000 + number, "run_number": number, "status": status, "event": event, "head_branch": branch, "workflow_id": workflow, "jobs": list(jobs), "waits": waits}


class Stand(superseded.GitHub):
    """GitHub, as far as the script asks it. `later` changes a run after its n-th question, as a person might at that second."""

    def __init__(self, runs, me=None, later=None, fail=None):
        self.runs = {one["id"]: one for one in runs}
        self.me = me or run(50, status="in_progress", jobs=("in_progress",))
        self.runs[9000] = self.me | {"id": 9000}
        self.calls, self.later, self.fail, self.done = [], later or {}, fail, []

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
            self.runs[int(found[1])]["status"] = "cancelled"
            self.done.append(self.runs[int(found[1])]["run_number"])
            return 202, b""
        if found := re.fullmatch(r"/actions/runs/(\d+)", url.path):
            one = self.runs.get(int(found[1]))
            return (200, json.dumps({key: value for key, value in one.items() if key not in ("jobs", "waits")}).encode()) if one else (404, b"")
        if found := re.fullmatch(r"/actions/runs/(\d+)/pending_deployments", url.path):
            one = self.runs[int(found[1])]
            return 200, json.dumps([{"environment": {"name": "live"}}] if one["waits"] and one["status"] == "waiting" else []).encode()
        if found := re.fullmatch(r"/actions/runs/(\d+)/jobs", url.path):
            return 200, json.dumps({"jobs": [{"status": status} for status in self.runs[int(found[1])]["jobs"]]}).encode()
        if found := re.fullmatch(r"/actions/workflows/(\d+)/runs", url.path):
            # GitHub filters as asked, newest first.
            listed = [one for one in self.runs.values() if one["workflow_id"] == int(found[1])]
            for key, field in (("branch", "head_branch"), ("event", "event"), ("status", "status")):
                if key in query:
                    listed = [one for one in listed if one[field] == query[key]]
            listed.sort(key=lambda one: -one["run_number"])
            return 200, json.dumps({"workflow_runs": [{key: value for key, value in one.items() if key not in ("jobs", "waits")} for one in listed]}).encode()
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


class Cancel(unittest.TestCase):
    def test_it_cancels_older_runs_that_wait_with_no_job_running(self):
        stand = Stand([run(47, status="waiting", jobs=("completed", "waiting")), run(48, status="waiting", jobs=("completed", "waiting")), run(46)])
        code, said = go("cancel", stand)
        self.assertEqual((code, stand.cancelled()), (0, [47, 48]), said)
        self.assertIn("2 older run(s) cancelled.", said)

    def test_it_asks_github_for_waiting_pushes_to_main(self):
        stand = Stand([])
        go("cancel", stand)
        self.assertEqual(stand.calls[1], ("GET", f"/actions/workflows/{WORKFLOW}/runs?branch=main&event=push&per_page=100&status=waiting"))

    def test_never_itself_or_a_newer_run(self):
        stand = Stand([run(51, status="waiting"), run(52, status="waiting")], me=run(50, status="waiting"))
        self.assertEqual((go("cancel", stand)[0], stand.cancelled()), (0, []))

    def test_never_a_run_with_a_job_that_runs(self):
        for status in ("in_progress", "something_new", None):
            with self.subTest(status=status):
                stand = Stand([run(49, status="waiting", jobs=("completed", status))])
                code, said = go("cancel", stand)
                self.assertEqual((code, stand.cancelled()), (0, []))
                self.assertIn("Run 49 has a job that runs. Left alone.", said)

    def test_never_another_workflow_branch_or_kind_of_run(self):
        stand = Stand([
            run(40, status="waiting", workflow=OTHER),
            run(41, status="waiting", branch="feature"),
            run(42, status="waiting", event="workflow_dispatch"),
            run(43, status="waiting", event="schedule"),
            run(44, status="waiting", event="pull_request"),
        ])
        self.assertEqual((go("cancel", stand)[0], stand.cancelled()), (0, []))

    def test_never_a_run_that_is_over_queued_or_running(self):
        stand = Stand([run(45), run(46, status="queued"), run(47, status="in_progress", jobs=("in_progress",)), run(48, status="cancelled")])
        code, said = go("cancel", stand)
        self.assertEqual((code, stand.cancelled()), (0, []))
        self.assertIn("No older run waits for an approval.", said)

    def test_never_a_run_that_waits_for_no_approval(self):
        stand = Stand([run(49, status="waiting", waits=False)])
        code, said = go("cancel", stand)
        self.assertEqual((code, stand.cancelled()), (0, []))
        self.assertIn("Run 49 waits for no approval.", said)

    def test_the_jobs_are_read_right_before_each_cancel(self):
        stand = Stand([run(48, status="waiting", jobs=("completed", "waiting")), run(49, status="waiting", jobs=("completed", "waiting"))])
        go("cancel", stand)
        cancels = [at for at, call in enumerate(stand.calls) if call[0] == "POST"]
        self.assertEqual(len(cancels), 2)
        for at in cancels:
            run_id = re.fullmatch(r"/actions/runs/(\d+)/cancel", stand.calls[at][1])[1]
            self.assertEqual(stand.calls[at - 3 : at], [("GET", f"/actions/runs/{run_id}/pending_deployments"), ("GET", f"/actions/runs/{run_id}"), ("GET", f"/actions/runs/{run_id}/jobs?filter=latest&per_page=100")])

    def test_a_run_approved_at_that_second_is_left_alone(self):
        # Approved after the list: by the time the jobs are read, its deploy runs.
        def approve(runs):
            runs[8049]["status"], runs[8049]["jobs"] = "in_progress", ["completed", "in_progress"]

        for at in (1, 2, 3, 4):
            with self.subTest(after_question=at):
                stand = Stand([run(49, status="waiting", jobs=("completed", "waiting"))], later={at: approve})
                code, said = go("cancel", stand)
                self.assertEqual((code, stand.cancelled()), (0, []), said)
        # Approved between the last read and the cancel: the cancel lands in a deploy whose first step, check, stops it anyway,
        # because this run is newer. That is the one race left, and why check comes before any sign-in.
        stand = Stand([run(49, status="waiting", jobs=("completed", "waiting"))], later={5: approve})
        self.assertEqual(go("cancel", stand)[0], 0)
        self.assertIn(("POST", "/actions/runs/8049/cancel"), stand.calls)

    def test_it_looks_again_a_minute_later(self):
        # An older deploy that began to wait in the seconds after this run's first look.
        def waits(runs):
            runs[8049]["status"], runs[8049]["jobs"] = "waiting", ["completed", "waiting"]

        stand = Stand([run(49, status="in_progress", jobs=("completed", "in_progress"))], later={3: waits})
        code, said = go("cancel", stand)
        self.assertEqual((code, stand.cancelled()), (0, [49]), said)
        self.assertEqual([call for call in stand.calls if call[0] == "SLEEP"], [("SLEEP", 60)])
        self.assertIn("1 older run(s) cancelled.", said)

    def test_a_run_cancelled_at_the_first_look_is_not_cancelled_again(self):
        stand = Stand([run(49, status="waiting", jobs=("completed", "waiting"))])
        go("cancel", stand)
        self.assertEqual([call for call in stand.calls if call[0] == "POST"], [("POST", "/actions/runs/8049/cancel")])

    def test_an_error_of_the_api_cancels_nothing(self):
        for where in (r"^/actions/runs/9000$", r"/workflows/", r"pending_deployments", r"^/actions/runs/8049$", r"/jobs", r"/cancel"):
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


class Log(unittest.TestCase):
    def test_it_prints_run_numbers_and_its_own_words_only(self):
        stand = Stand([run(47, status="waiting", jobs=("waiting",)), run(48, status="waiting", jobs=("in_progress",)), run(49, status="waiting", waits=False)])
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


if __name__ == "__main__":
    unittest.main()
