"""once.py against a pretended Azure that has the job and its runs, and the look that the clock starts. Nothing real is called."""

import datetime
import io
import json
import pathlib
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import deploy
import once
import test_deploy

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / ".github/scripts"))
import watch

NOW = datetime.datetime(2026, 12, 8, 7, 23, 30, tzinfo=datetime.timezone.utc)
JOB = "resourceGroups/rg-cloud-labs-live/providers/Microsoft.App/jobs/job-live-once"
LOST = "resourceGroups/rg-cloud-labs-live/providers/Microsoft.App/jobs/job-live-lost"
# How the watcher knows that a look was red for events that are lost, or for not knowing it (.github/scripts/watch.py).
WATCHED = dict((pattern, kind) for kind, pattern in watch.SENTENCES)


def ran(status, start, name="job-live-once-a1b2c3"):
    return {"name": name, "properties": {"status": status, "startTime": start, "endTime": start}}


class Pretended:
    """Azure's answers about the two jobs. It keeps what it was asked. `lost` is what job-live-lost ran, or None if there is no
    such job."""

    def __init__(self, runs=(), made="2026-12-01T10:00:00.1234567Z", job=True, lost=(("Succeeded", "2026-12-08T07:12:02Z"),)):
        self.runs, self.made, self.job, self.asked = list(runs), made, job, []
        self.lost = None if lost is None else [ran(status, start, "job-live-lost-a1b2c3") for status, start in lost]

    def __call__(self, method, path, version, body=None, what="", missing=False):
        self.asked.append((method, path, version, missing))
        if path in (LOST, f"{LOST}/executions"):
            if self.lost is None:
                return None
            return {"value": self.lost} if path.endswith("/executions") else {"name": "job-live-lost"}
        if not self.job:
            return None
        if path == JOB:
            return {"name": "job-live-once", "systemData": {"createdAt": self.made}, "properties": {"configuration": {"triggerType": "Schedule"}}}
        if path == f"{JOB}/executions":
            return {"value": self.runs}
        raise AssertionError(f"not asked for: {path}")


def checked(azure, now=NOW):
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            once.check(azure, deploy.GROUP, deploy.APPS, now=now)
        except once.Broken as problem:
            return out.getvalue(), str(problem)
    return out.getvalue(), None


class Once(unittest.TestCase):
    def test_this_mornings_count_that_held_is_green(self):
        out, broken = checked(Pretended([ran("Succeeded", "2026-12-07T07:08:02+00:00"), ran("Succeeded", "2026-12-08T07:08:03.52+00:00"),
                                          ran("Failed", "2026-12-06T07:08:01+00:00")]))
        self.assertIsNone(broken)
        self.assertEqual(out, "once: the job counted at 2026-12-08 07:08 UTC: Succeeded. Its three numbers are in its log in Azure.\n")

    def test_a_count_that_did_not_hold_is_red(self):
        out, broken = checked(Pretended([ran("Succeeded", "2026-12-07T07:08:02Z"), ran("Failed", "2026-12-08T07:08:02Z")]))
        self.assertEqual(broken, "once does not hold, or could not be counted: the job's newest run says Failed. Its log in Azure says which.")
        self.assertIn("2026-12-08 07:08 UTC: Failed", out)

    def test_a_run_that_has_not_ended_is_not_looked_at_yet(self):
        _, broken = checked(Pretended([ran("Succeeded", "2026-12-08T07:08:02Z"), ran("Running", "2026-12-08T07:23:00Z")]))
        self.assertIsNone(broken)

    def test_a_count_older_than_a_day_and_two_hours_is_red(self):
        _, broken = checked(Pretended([ran("Succeeded", "2026-12-07T05:23:29Z")]))
        self.assertEqual(broken, "once was not counted: the newest run of the job is older than 26 hours.")
        _, broken = checked(Pretended([ran("Succeeded", "2026-12-07T05:23:31Z")]))
        self.assertIsNone(broken)

    def test_a_job_that_never_ran_is_red(self):
        _, broken = checked(Pretended([], made="2026-12-01T10:00:00Z"))
        self.assertEqual(broken, "once was not counted: the job has no run that ended.")

    def test_a_job_made_today_that_has_not_run_yet_is_red_too(self):
        # Nobody counted yet, so nothing may pass as held: after the apply, the runbook starts the job by hand.
        out, broken = checked(Pretended([ran("Running", "2026-12-08T07:20:00Z")], made="2026-12-08T06:00:00Z"))
        self.assertEqual(broken, "once was not counted: the job has no run that ended.")
        self.assertNotIn("counted at", out)

    def test_no_job_is_red(self):
        out, broken = checked(Pretended(job=False))
        self.assertEqual(broken, "once was not counted: there is no job job-live-once.")
        self.assertEqual(out, "")

    def test_a_run_without_a_time_is_red(self):
        _, broken = checked(Pretended([ran("Succeeded", None)]))
        self.assertIsNotNone(broken)

    def test_it_only_reads_the_job_and_its_runs(self):
        azure = Pretended([ran("Succeeded", "2026-12-08T07:08:02Z")])
        checked(azure)
        self.assertEqual(azure.asked, [("GET", JOB, "2024-03-01", True), ("GET", f"{JOB}/executions", "2024-03-01", True)])

    def test_nothing_of_azures_but_the_time_and_the_status_is_printed(self):
        out, broken = checked(Pretended([ran("Failed", "2026-12-08T07:08:02Z", name="job-live-once-zz9q7")]))
        self.assertNotIn("zz9q7", out + broken)
        self.assertNotIn("rg-cloud-labs-live", out + broken)


def looked(azure, now=NOW):
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            once.looked_for_lost(azure, deploy.GROUP, deploy.APPS, now=now)
        except once.lost.Lost as problem:
            return out.getvalue(), str(problem)
    return out.getvalue(), None


class LostEvents(unittest.TestCase):
    """The job job-live-lost compares beside the database. The look sees only whether its newest run succeeded."""

    def red(self, azure):
        out, problem = looked(azure)
        self.assertIsNotNone(problem, out)
        line = f"Stopped. {problem}"
        self.assertEqual([kind for pattern, kind in WATCHED.items() if re.match(pattern, line)], ["lost-events"], line)
        return out, problem

    def test_this_mornings_comparison_that_passed_is_green(self):
        out, problem = looked(Pretended(lost=[("Failed", "2026-12-07T07:12:02Z"), ("Succeeded", "2026-12-08T07:12:02Z")]))
        self.assertIsNone(problem)
        self.assertEqual(out, "lost: the job job-live-lost looked at 2026-12-08 07:12 UTC: Succeeded. Its numbers are in its log in Azure.\n")

    def test_a_job_that_failed_is_red_and_does_not_say_which_of_the_two_it_was(self):
        out, problem = self.red(Pretended(lost=[("Failed", "2026-12-08T07:12:02Z")]))
        self.assertEqual(problem, "Whether events were lost could not be checked, or some were: the newest run of the job job-live-lost says Failed. Its log in Azure says which.")

    def test_every_other_end_is_red(self):
        for status in ("Failed", "Stopped", "Degraded", "Unknown"):
            with self.subTest(status):
                self.red(Pretended(lost=[(status, "2026-12-08T07:12:02Z")]))

    def test_no_job_no_run_an_old_run_and_no_time_are_red(self):
        for lost, why in ((None, "there is no job job-live-lost."), ([], "the job has no run that ended."),
                          ([("Running", "2026-12-08T07:20:00Z")], "the job has no run that ended."),
                          ([("Succeeded", "2026-12-07T05:23:29Z")], "the newest run of the job job-live-lost is older than 26 hours."),
                          ([("Succeeded", None)], "Azure gave the newest run of the job no time.")):
            with self.subTest(why):
                self.assertEqual(self.red(Pretended(lost=lost))[1], f"Whether events were lost could not be checked: {why}")

    def test_it_only_reads_the_job_and_its_runs(self):
        azure = Pretended()
        looked(azure)
        self.assertEqual(azure.asked, [("GET", LOST, "2024-03-01", True), ("GET", f"{LOST}/executions", "2024-03-01", True)])


class Morning(unittest.TestCase):
    """The look that the clock starts says what the job counted, and is red when it did not hold."""

    def look(self, azure, event="schedule"):
        world = World()
        out = io.StringIO()
        with tempfile.NamedTemporaryFile("r") as output, redirect_stdout(out), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (azure, None, {"resource_changes": []}, "f" * 64)), \
                mock.patch.object(deploy, "Azure", lambda *a: azure), \
                mock.patch.object(deploy, "read_settings", lambda: {"on": True, "image": {"digest": test_deploy.DIGEST, "commit": test_deploy.COMMIT}}), \
                mock.patch.object(deploy.lost, "check", lambda *a, **k: None), \
                mock.patch.object(deploy, "firewall_state", lambda azure: "fits"), \
                mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(once.datetime, "datetime", Fixed):
            env = test_deploy.ENV | {"GITHUB_EVENT_NAME": event, "GITHUB_OUTPUT": output.name}
            code = deploy.main(["look"], env=env, send=world.send, fetch=lambda path: None)
        return code, out.getvalue()

    def test_green_says_when_it_was_counted(self):
        code, out = self.look(Pretended([ran("Succeeded", "2026-12-08T07:08:02Z")]))
        self.assertEqual(code, 0, out)
        self.assertIn("once: the job counted at 2026-12-08 07:08 UTC: Succeeded.", out)

    def test_once_broken_is_red(self):
        code, out = self.look(Pretended([ran("Failed", "2026-12-08T07:08:02Z")]))
        self.assertEqual(code, 1)
        self.assertIn("Stopped. once does not hold, or could not be counted: the job's newest run says Failed.", out)

    def test_no_job_is_red(self):
        code, out = self.look(Pretended(job=False))
        self.assertEqual(code, 1)
        self.assertIn("Stopped. once was not counted: there is no job job-live-once.", out)

    def test_a_comparison_that_failed_is_red_beside_a_count_that_held(self):
        code, out = self.look(Pretended([ran("Succeeded", "2026-12-08T07:08:02Z")], lost=[("Failed", "2026-12-08T07:12:02Z")]))
        self.assertEqual(code, 1)
        self.assertIn("once: the job counted at 2026-12-08 07:08 UTC: Succeeded.", out)
        self.assertEqual([line for line in out.splitlines() if line.startswith("Stopped")],
                         ["Stopped. Whether events were lost could not be checked, or some were: the newest run of the job job-live-lost says Failed. Its log in Azure says which."])

    def test_a_look_before_a_deploy_does_not_read_the_comparison(self):
        # Else a lost event would block the deploy that repairs what lost it.
        azure = Pretended([ran("Succeeded", "2026-12-08T07:08:02Z")], lost=[("Failed", "2026-12-08T07:12:02Z")])
        code, out = self.look(azure, event="push")
        self.assertEqual(code, 0, out)
        self.assertNotIn(LOST, [path for _, path, _, _ in azure.asked])


class BeforeADeploy(unittest.TestCase):
    """The job fails on an empty database, and there is none before the first deploy. Then nothing may stop the deploy."""

    HOST = "https://ca-live.example.uksouth.azurecontainerapps.io"
    NOTHING = {"no job": dict(job=False), "no run of it": dict(), "a job that failed": dict(runs=[ran("Failed", "2026-12-08T07:08:02Z")])}

    def look(self, azure, address, listed=(), image=True):
        world = World()

        def send(method, url, headers=None, body=None):
            if url != f"{self.HOST}/live.json":
                return world.send(method, url, headers, body)
            if listed is None:
                return 500, {}, b""
            return 200, {}, json.dumps({"repository": "oplf-svg/cloud-labs", "runs": [
                {"run": number, "attempt": 1, "status": "completed", "created_at": "2026-12-08T06:00:00Z"} for number in listed]}).encode()

        azure.address = lambda: address
        out = io.StringIO()
        settings = {"on": True, "image": {"digest": test_deploy.DIGEST, "commit": test_deploy.COMMIT} if image else None}
        with tempfile.NamedTemporaryFile("r") as output, redirect_stdout(out), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (azure, None, {"resource_changes": []}, "f" * 64)), \
                mock.patch.object(deploy, "Azure", lambda *a: azure), \
                mock.patch.object(deploy, "read_settings", lambda: settings), \
                mock.patch.object(deploy, "say_way_back", lambda *a: False), \
                mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(once.datetime, "datetime", Fixed):
            env = test_deploy.ENV | {"GITHUB_EVENT_NAME": "push", "GITHUB_OUTPUT": output.name}
            code = deploy.main(["look"], env=env, send=send, fetch=lambda path: None, sleep=lambda _: None)
            written = pathlib.Path(output.name).read_text()
        return code, out.getvalue(), written

    def test_where_the_receiver_shows_no_run_the_count_does_not_stop_the_deploy(self):
        shows = {"no receiver yet": dict(address=None, image=False), "off the internet": dict(address=None),
                 "an empty list": dict(address=self.HOST), "no list": dict(address=self.HOST, listed=None)}
        for job, made in self.NOTHING.items():
            for name, receiver in shows.items():
                with self.subTest(job=job, receiver=name):
                    code, out, written = self.look(Pretended(**made), **receiver)
                    self.assertEqual((code, written), (0, f"fingerprint={'f' * 64}\n"), out)
                    self.assertRegex(out, r"(?m)^once: nothing shows that there is anything to count, so this does not stop the deploy: once ")
                    self.assertNotIn("Stopped", out)

    def test_where_the_receiver_shows_runs_the_count_still_stops_the_deploy(self):
        for job, made in self.NOTHING.items():
            with self.subTest(job=job):
                code, out, written = self.look(Pretended(**made), address=self.HOST, listed=(41,))
                self.assertEqual((code, written), (1, ""), out)
                self.assertIn("Stopped. once ", out)


class Fixed(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW


class World:
    """GitHub's token and Entra's."""

    def send(self, method, url, headers=None, body=None):
        import base64
        if "example.invalid/token" in url:
            part = base64.urlsafe_b64encode(json.dumps({"sub": deploy.SUBJECTS["cloud-labs"]["plan"]}).encode()).decode().rstrip("=")
            return 200, {}, json.dumps({"value": f"e30.{part}.c2ln"}).encode()
        if "login.microsoftonline.com" in url:
            return 200, {}, json.dumps({"access_token": "key"}).encode()
        return 500, {}, b""


if __name__ == "__main__":
    unittest.main()
