"""restart.py against a pretended GitHub and AWS. Nothing real is called."""

import datetime
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import deploy
import restart
import after_stop
from test_deploy import ENV, World

NOW = 1_800_000_000 // 3600 * 3600 + 1800
FIVE, DAY = 50_000, 300_000
SETTINGS = {"image": None, "on": True, "stop_after_requests_in_5_minutes": FIVE, "stop_after_requests_in_a_day": DAY}
ADDRESS = "https://abcdefghijklmnopqrstuvwxyz.lambda-url.eu-west-2.on.aws/"


def stamp(seconds):
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(seconds, value):
    return {(NOW - seconds) // 60 * 60: value}


def flood(end=7200, each=20_000, minutes=4):
    """Too many calls in the minutes that ended so long ago."""
    return {(NOW - end) // 60 * 60 - 60 * n: each for n in range(minutes)}


class Cloud(World):
    """World, with counts by the minute, the alarms and the rule."""

    def __init__(self, invocations=None, requests=None, throttles=None, concurrency=0, alarms=None, rule="ENABLED", fired=None, failed=None, **more):
        super().__init__(deploy.SUBJECT["start"], concurrency=concurrency, **more)
        self.counts = {"Invocations": flood() if invocations is None else invocations, "Throttles": throttles or {}}
        self.counts["UrlRequestCount"] = dict(self.counts["Invocations"]) if requests is None else requests
        self.rule = rule
        # When the rule of the stop started its runbook: by itself, a minute after the last of the calls.
        calls = [at for at, count in self.counts["Invocations"].items() if count]
        self.counts["AWS/Events Invocations"] = ({max(calls) + 60: 1} if calls else {}) if fired is None else fired
        self.counts["AWS/Events FailedInvocations"] = failed or {}
        self.alarms = [{"AlarmName": name, "StateValue": "OK", "ActionsEnabled": True, "Period": period, "Threshold": float(limit)}
                       for name, period, limit in zip(deploy.ALARMS, (300, 86400), (FIVE, DAY))] if alarms is None else alarms

    def run(self, command, env=None, **more):
        value = lambda flag: command[command.index(flag) + 1]
        answered = None
        if command[1:3] == ["cloudwatch", "get-metric-statistics"]:
            start, end = (int(datetime.datetime.fromisoformat(value(flag).replace("Z", "+00:00")).timestamp()) for flag in ("--start-time", "--end-time"))
            period, sums = int(value("--period")), {}
            assert (end - start) / period <= 1440, "more than one answer holds"
            name = value("--metric-name")
            if value("--namespace") == "AWS/Events":
                assert value("--dimensions") == "Name=RuleName,Value=live-stop"
                name = f"AWS/Events {name}"
            else:
                assert value("--dimensions") == f"Name=FunctionName,Value={deploy.FUNCTION}"
            for at, count in self.counts[name].items():
                if start <= at < end:
                    first = start + (at - start) // period * period
                    sums[first] = sums.get(first, 0) + count
            answered = {"Datapoints": [{"Timestamp": stamp(at), "Sum": float(count)} for at, count in sums.items()]}
        elif command[1:3] == ["cloudwatch", "describe-alarms"]:
            answered = {"MetricAlarms": self.alarms}
        elif command[1:3] == ["events", "describe-rule"]:
            answered = {"State": self.rule}
        if answered is None:
            return super().run(command, env=env, **more)
        self.commands.append(command)
        return subprocess.CompletedProcess(command, 0, json.dumps(answered), "")

    def changed(self):
        return [command[1:3] for command in self.commands if command[2].startswith(("put-", "set-", "update-", "delete-"))]


class CostStop(unittest.TestCase):
    def proof(self, **counts):
        cloud = Cloud(**counts)
        aws = lambda *arguments, **options: json.loads(cloud.run(["aws", *arguments]).stdout or "{}")
        return restart.Aws(aws, SETTINGS, ADDRESS, None, None).cost_stop(NOW)

    def test_five_minutes_over_the_limit(self):
        self.assertIsNotNone(self.proof())
        # Across two of the alarm's five minutes, and with a few calls until the stop took hold.
        self.assertIsNotNone(self.proof(invocations=flood() | ago(6500, 3)))

    def test_a_day_over_the_limit(self):
        self.assertIsNotNone(self.proof(invocations={(NOW - 3000 - 600 * n) // 60 * 60: 3000 for n in range(120)}))

    def test_no_proof(self):
        for counts in ({}, ago(7200, 10), flood(each=12_000), flood(end=3 * 86400, each=12_000)):
            self.assertIsNone(self.proof(invocations=counts))

    def test_an_old_flood_is_no_proof_for_a_later_stop(self):
        # It was started again since, and went quiet for another reason.
        self.assertIsNone(self.proof(invocations=flood(end=90_000 * 2) | ago(3600, 5)))

    def test_a_stop_of_some_days_ago_counts_and_one_of_weeks_ago_does_not(self):
        self.assertIsNotNone(self.proof(invocations=flood(end=10 * 86400)))
        self.assertIsNone(self.proof(invocations=flood(end=20 * 86400)))

    def test_only_where_the_automatic_stop_really_fired(self):
        # Never, long before, long after, or it could not start the runbook.
        for more in ({"fired": {}}, {"fired": ago(20_000, 1)}, {"fired": ago(3000, 1)}, {"failed": ago(7100, 1)}):
            with self.subTest(more=more):
                self.assertIsNone(self.proof(**more))

    def test_no_counts_at_the_address_is_cannot_tell(self):
        with self.assertRaises(after_stop.Cannot):
            self.proof(requests={})


class Quiet(unittest.TestCase):
    def why(self, **counts):
        cloud = Cloud(**counts)
        aws = lambda *arguments, **options: json.loads(cloud.run(["aws", *arguments]).stdout or "{}")
        return restart.Aws(aws, SETTINGS, ADDRESS, None, None).not_quiet(NOW)

    def test_quiet(self):
        self.assertIsNone(self.why(invocations=flood(), throttles=ago(600, 200), requests=ago(600, 200)))

    def test_the_flood_goes_on_against_the_closed_address(self):
        for counts in ({"requests": ago(600, FIVE + 1)}, {"throttles": ago(600, FIVE + 1)},
                       # Below the limit of five minutes, and above the day's if it went on.
                       {"requests": {(NOW - 300 * n) // 60 * 60: 2000 for n in range(1, 12)}}):
            self.assertIn("last hour", self.why(invocations=flood(), **counts))

    def test_the_day_still_holds_too_much(self):
        self.assertIn("last day", self.why(invocations=flood(each=80_000)))


class Armed(unittest.TestCase):
    def why(self, **more):
        cloud = Cloud(**more)
        aws = lambda *arguments, **options: json.loads(cloud.run(["aws", *arguments]).stdout or "{}")
        return restart.Aws(aws, SETTINGS, ADDRESS, None, None).not_armed()

    def test_armed(self):
        self.assertIsNone(self.why())

    def test_not_armed(self):
        good = Cloud().alarms
        for alarms in ([], good[:1], [good[0] | {"StateValue": "ALARM"}, good[1]], [good[0], good[1] | {"ActionsEnabled": False}],
                       [good[0] | {"Threshold": 9.0}, good[1]]):
            self.assertIsNotNone(self.why(alarms=alarms))
        self.assertIn("rule", self.why(rule="DISABLED"))
        self.assertIn("rule", self.why(targets=0))


class Main(unittest.TestCase):
    def go(self, step="switch", cloud=None, env=None, settings=None, fetch=None, deliver=None, dispatched=(), history=()):
        cloud = cloud or Cloud()
        output = tempfile.NamedTemporaryFile("r")
        self.addCleanup(output.close)
        env = ENV | {"RESTART": "on", "GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ID": "50", "GITHUB_OUTPUT": output.name} | (env or {})

        def github(path):
            if "/commits?" in path:
                return [{"sha": "b" * 40}]
            runs = list(dispatched) if "event=workflow_dispatch" in path else []
            if "live-aws-restart.yml" in path:
                runs = list(history)
            return {"total_count": len(runs), "workflow_runs": runs}

        def answers(url, body, headers, timeout=30):
            status, result = (401, "refused") if "X-Hub-Signature-256" in headers else (400, "malformed")
            return status, json.dumps({"result": result}).encode()

        said = io.StringIO()
        with mock.patch.object(deploy, "read_settings", lambda: settings or SETTINGS), \
                mock.patch.object(restart, "check_environments", lambda repo, fetch: []), redirect_stdout(said):
            code = restart.main([step], env=env, run=cloud.run, send=cloud.send, fetch=fetch or github,
                                sleep=lambda seconds: None, now=lambda: NOW, deliver=deliver or answers)
        return code, said.getvalue(), output.read(), cloud

    def test_decide_says_go_and_changes_nothing(self):
        code, said, output, cloud = self.go("decide")
        self.assertEqual((code, output), (0, "go=yes\n"), said)
        self.assertEqual(cloud.changed(), [])

    def test_switch_does_what_start_does(self):
        code, said, _, cloud = self.go()
        self.assertEqual(code, 0, said)
        arm = [["cloudwatch", "set-alarm-state"]] * 2
        self.assertEqual(cloud.changed(), [*arm, ["lambda", "put-function-concurrency"], *arm])
        self.assertEqual(cloud.concurrency, deploy.CONCURRENCY)
        self.assertIn("stranger gets the right answers", said)

    def test_nothing_is_done_in_one_line_and_without_aws_unless_exactly_on(self):
        for env, settings in (({"RESTART": "On"}, None), ({"RESTART": ""}, None),
                              ({"GITHUB_EVENT_NAME": "workflow_dispatch"}, None), ({}, SETTINGS | {"on": False})):
            code, said, output, cloud = self.go(env=env, settings=settings)
            self.assertEqual((code, output, cloud.commands, said.count("\n")), (0, "", [], 1), said)

    def test_a_run_that_is_started_again_stays_red(self):
        # Green would close the watcher's issue about the run that failed.
        for step in ("decide", "switch"):
            code, said, output, cloud = self.go(step, env={"GITHUB_RUN_ATTEMPT": "2"})
            self.assertEqual((code, output, cloud.commands), (1, "", []), said)
            self.assertTrue(said.startswith("Stopped. Coming back after the stop did not work: "), said)

    def test_on_or_not_there(self):
        for concurrency in (5, None):
            code, said, output, cloud = self.go("decide", Cloud(concurrency=concurrency))
            self.assertEqual((code, output, cloud.changed()), (0, "", []), said)
            self.assertIn("nothing to do", said)

    def test_left_off_is_green(self):
        stop = {"id": 1, "display_title": "live-aws step stop", "updated_at": stamp(NOW - 60)}
        for cloud, dispatched, words in ((Cloud(invocations={}), (), "no sign"), (Cloud(), (stop,), "by hand"),
                                         (Cloud(requests=flood() | ago(600, FIVE + 1)), (), "waits"),
                                         (Cloud(pointers=({"AliasArn": "a", "Name": "live", "FunctionVersion": "2", "RevisionId": "r",
                                                           "Description": "Run 5 moved it from 2 to 3, and undid that."},),
                                                answers={"CodeSha256": "new"}), (), "undone")):
            code, said, _, cloud = self.go(cloud=cloud, dispatched=dispatched)
            self.assertEqual((code, cloud.changed()), (0, []), said)
            self.assertIn(words, said)

    def test_waits_without_a_try_when_main_has_moved(self):
        def moved(path):
            if "/commits?" in path:
                return [{"sha": ("a" if "sha=main" in path else "b") * 40}]
            return {"total_count": 0, "workflow_runs": []}
        code, said, output, cloud = self.go("decide", fetch=moved)
        self.assertEqual((code, output, cloud.changed()), (0, "", []), said)
        self.assertIn("newer version", said)

    def test_red_and_off_when_the_alarms_are_not_armed(self):
        for more in ({"alarms": []}, {"rule": "DISABLED"}):
            code, said, _, cloud = self.go(cloud=Cloud(**more))
            self.assertEqual((code, cloud.concurrency), (1, 0), said)
            self.assertNotIn(["lambda", "put-function-concurrency"], cloud.changed())
            self.assertTrue(said.splitlines()[-1].startswith("Stopped. Coming back after the stop did not work: "), said)
            self.assertNotRegex(said, "(?i)alarm|armed|live-stop|rule")

    def test_on_after_a_run_that_failed_is_red_until_the_answers_are_right(self):
        failed = {"id": 40, "status": "completed", "conclusion": "failure", "created_at": stamp(NOW - 100_000), "updated_at": stamp(NOW - 99_000)}
        for answered, expected in ((500, 1), (None, 0)):
            def refused(url, body, headers, timeout=30):
                return 500, b"{}"
            code, said, output, cloud = self.go("decide", cloud=Cloud(concurrency=deploy.CONCURRENCY), history=(failed,),
                                                deliver=refused if answered else None)
            self.assertEqual((code, output, cloud.changed()), (expected, "", []), said)

    def test_red_when_a_stranger_gets_a_wrong_answer(self):
        code, said, _, _ = self.go(deliver=lambda *arguments, **more: (200, b"{}"))
        self.assertEqual(code, 1, said)

    def test_red_and_nothing_changed_when_github_is_silent(self):
        code, said, output, cloud = self.go("decide", fetch=lambda path: None)
        self.assertEqual((code, output, cloud.changed()), (1, "", []), said)
        self.assertIn("GitHub did not say", said)


if __name__ == "__main__":
    unittest.main()
