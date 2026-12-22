"""once.py against a pretended Azure that has the job and its runs, and the look that the clock starts. Nothing real is called."""

import datetime
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import deploy
import once
import test_deploy

NOW = datetime.datetime(2026, 12, 8, 7, 23, 30, tzinfo=datetime.timezone.utc)
JOB = "resourceGroups/rg-cloud-labs-live/providers/Microsoft.App/jobs/job-live-once"


def ran(status, start, name="job-live-once-a1b2c3"):
    return {"name": name, "properties": {"status": status, "startTime": start, "endTime": start}}


class Pretended:
    """Azure's answers about the job alone. It keeps what it was asked."""

    def __init__(self, runs=(), made="2026-12-01T10:00:00.1234567Z", job=True):
        self.runs, self.made, self.job, self.asked = list(runs), made, job, []

    def __call__(self, method, path, version, body=None, what="", missing=False):
        self.asked.append((method, path, version, missing))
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


class Morning(unittest.TestCase):
    """The look that the clock starts says what the job counted, and is red when it did not hold."""

    def look(self, azure):
        world = World()
        out = io.StringIO()
        with tempfile.NamedTemporaryFile("r") as output, redirect_stdout(out), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (azure, None, {"resource_changes": []}, "f" * 64)), \
                mock.patch.object(deploy, "Azure", lambda *a: azure), \
                mock.patch.object(deploy.lost, "check", lambda *a, **k: None), \
                mock.patch.object(deploy, "firewall_state", lambda azure: "fits"), \
                mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(once.datetime, "datetime", Fixed):
            env = test_deploy.ENV | {"GITHUB_EVENT_NAME": "schedule", "GITHUB_OUTPUT": output.name}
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
