"""deploy.py of the arena against a pretended GitHub, AWS, docker and Terraform. Nothing real is called."""

import base64
import hashlib
import io
import json
import pathlib
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import deploy

live = deploy.live

RUNNER = tempfile.mkdtemp()
ENV = {
    "PATH": "/usr/bin:/bin",
    "RUNNER_TEMP": RUNNER,
    "GITHUB_REPOSITORY": "oplf-svg/cloud-labs",
    "GITHUB_SHA": "a" * 40,
    "GITHUB_RUN_ID": "7",
    "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_OUTPUT": "/dev/null",
    "GITHUB_TOKEN": "token-of-the-job",
    "AWS_ACCOUNT_ID": "111122223333",
    "AWS_ROLE_ARN": "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-arena",
    "AWS_STATE_BUCKET": "tfstate-0a1b2c3d",
    "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.invalid/token?x=1",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request",
}
SUBJECT = "repo:oplf-svg@1/cloud-labs@2:environment:arena:ref:refs/heads/main"
IMAGE = {"digest": "sha256:" + "1" * 64, "commit": "2" * 40}
SETTINGS = {"image": IMAGE, "on": False, "stop_door_in_5_minutes": 10, "stop_door_in_a_day": 20, "stop_target_in_5_minutes": 30, "stop_target_in_a_day": 40}
TARGET = 'aws_lambda_function.target["one"]'
ALIAS = 'aws_lambda_alias.target["one"]'
ROUND = 'aws_lambda_function.part["round"]'
ADDRESS = "https://secretaddress1234567890.lambda-url.eu-west-2.on.aws/"


def jwt(subject):
    part = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode()).decode().rstrip("=")
    return f"e30.{part}.c2ln"


def plan(*changes, values=None, **extra):
    made = {"format_version": "1.2", "complete": True, "resource_changes": [
        {"address": address, "change": {"actions": actions, "before": before, "after": after, "after_unknown": {}}} for address, actions, before, after in changes
    ], **extra}
    if values is not None:
        made["planned_values"] = {"root_module": {"resources": [{"address": TARGET, "values": values}]}}
    return made


def target_values(table="arena-records", code="new"):
    return {"source_code_hash": code, "role": "arn:aws:iam::111122223333:role/workload/arena-target", "runtime": "dotnet10",
            "handler": "h", "memory_size": 256, "timeout": 10, "architectures": ["arm64"], "reserved_concurrent_executions": 5,
            "environment": [{"variables": {"PLATFORM_LIVE_TABLE": table, "PLATFORM_GITHUB_FEED": "github-arena"}}]}


def published(number, table, sha, values=None):
    values = values or target_values()
    return {"Version": str(number), "CodeSha256": sha, "Role": values["role"], "Runtime": values["runtime"], "Handler": values["handler"],
            "MemorySize": 256, "Timeout": 10, "Architectures": ["arm64"], "Environment": {"Variables": {"PLATFORM_LIVE_TABLE": table, "PLATFORM_GITHUB_FEED": "github-arena"}}}


class Settings(unittest.TestCase):
    def read(self, **change):
        folder = pathlib.Path(tempfile.mkdtemp())
        (folder / "arena.json").write_text(json.dumps(SETTINGS | change))
        return deploy.read_settings(folder / "arena.json")

    def test_visitors_may_not_start_yet(self):
        # Before "on" may become true, the judge has to tell a flood from outside from an attack that won: somebody who floods the
        # receiver gets the sender refused, and today that reads as a win. Change this test only together with that check.
        self.assertIs(deploy.read_settings()["on"], False)

    def test_refuses(self):
        for change in ({"on": True, "image": None}, {"on": "no"}, {"image": {"digest": "latest", "commit": "2" * 40}},
                       {"stop_door_in_a_day": 0}, {"stop_target_in_5_minutes": 10**9}, {"extra": 1}):
            with self.subTest(change=change), self.assertRaises(deploy.Stop):
                self.read(**change)

    def test_the_subject_comes_from_the_bootstrap_and_has_one_form(self):
        folder = pathlib.Path(tempfile.mkdtemp())
        with self.assertRaisesRegex(deploy.Stop, "bootstrap/arena.json"):
            deploy.arena_subject(folder / "missing.json")
        for wrong in (SUBJECT.replace("arena:ref", "live-aws:ref"), SUBJECT.replace("main", "other")):
            (folder / "arena.json").write_text(json.dumps({"cloud-labs": {"arena": wrong}}))
            with self.subTest(wrong=wrong), self.assertRaises(deploy.Stop):
                deploy.arena_subject(folder / "arena.json")
        (folder / "arena.json").write_text(json.dumps({"cloud-labs": {"arena": SUBJECT}}))
        self.assertEqual(deploy.arena_subject(folder / "arena.json"), SUBJECT)


class Plans(unittest.TestCase):
    def test_adds_and_adjusts_only(self):
        self.assertEqual(deploy.changes(plan((TARGET, ["create"], None, {}))), [f"create {TARGET}"])
        for address, actions in ((TARGET, ["delete"]), (TARGET, ["delete", "create"]), ('aws_dynamodb_table.rounds["one"]', ["delete", "create"]),
                                 ("aws_iam_role.more", ["create"])):
            with self.subTest(address=address, actions=actions), self.assertRaises(deploy.Stop):
                deploy.changes(plan((address, actions, {}, {})))

    def test_only_the_receivers_plan_may_be_incomplete_and_holds_nothing_else(self):
        with self.assertRaises(deploy.Stop):
            deploy.changes(plan(complete=False) | {"complete": False})
        deploy.changes(plan((TARGET, ["update"], {}, {})) | {"complete": False}, part=True)
        with self.assertRaises(deploy.Stop):
            deploy.changes(plan((ALIAS, ["update"], {}, {})) | {"complete": False}, part=True)

    def test_another_cloud_is_refused(self):
        with self.assertRaisesRegex(deploy.Stop, "another cloud"):
            deploy.changes(plan((TARGET, ["create"], None, {"x": "https://a.azurewebsites.net/azure"})))

    def test_after_the_first_step_only_the_numbers_may_differ(self):
        def round_env(broken, secret="/arena/signing"):
            return {"environment": [{"variables": {"ARENA_BROKEN": broken, "ARENA_SECRET": secret}}]}

        looked = plan((ROUND, ["update"], round_env("0"), round_env("0")), values=target_values())
        deploy.as_looked_at(looked, plan((ROUND, ["update"], round_env("0"), round_env("8")), (TARGET, ["update"], {}, {}), values=target_values()))
        # A resource that moves only because of the number, with the time of change that AWS then gives it.
        later = plan((ROUND, ["update"], round_env("7") | {"last_modified": "then"}, round_env("8")), values=target_values())
        later["resource_changes"][0]["change"]["after_unknown"] = {"last_modified": True}
        deploy.as_looked_at(plan(values=target_values()), later)
        for other in (plan((ROUND, ["update"], round_env("0"), round_env("8", "/other")), values=target_values()),
                      plan(('aws_lambda_function.healer["one"]', ["update"], {"memory_size": 1}, {"memory_size": 2}), values=target_values()),
                      plan(values=target_values(code="newer"))):
            with self.subTest(other=other), self.assertRaises(deploy.Stop):
                deploy.as_looked_at(looked, other)


class BrokenVersions(unittest.TestCase):
    def setUp(self):
        self.package = pathlib.Path(tempfile.mkdtemp()) / "target.zip"
        self.package.write_bytes(b"zip")
        self.sha = base64.b64encode(hashlib.sha256(b"zip").digest()).decode()

    def test_the_newest_broken_version_of_these_files_and_settings(self):
        found = [published(3, deploy.NOWHERE, self.sha), published(4, "arena-records", self.sha), published(5, deploy.NOWHERE, "old")]
        self.assertEqual(deploy.broken_version(found, self.package), "3")
        self.assertEqual(deploy.broken_version(found, self.package, target_values()), "3")
        self.assertIsNone(deploy.broken_version(found, self.package, target_values() | {"memory_size": 512}))
        self.assertIsNone(deploy.broken_version(found[1:], self.package))


class Rounds(unittest.TestCase):
    def aws(self, state=None, lease=0, refuses=0):
        item = None if state is None else {"state": {"S": state}, "lease": {"N": str(lease)}}
        self.writes, left = [], [refuses]

        def aws(*arguments, **_):
            if arguments[1] == "get-item":
                return {"Item": item} if item else {}
            self.writes.append(arguments)
            if left[0]:
                left[0] -= 1
                return None
            return {}
        return aws

    def test_a_deploy_holds_the_arena_and_gives_it_back(self):
        aws = self.aws("free")
        with redirect_stdout(io.StringIO()):
            until = deploy.hold(aws, lambda _: None, lambda: 1000)
        self.assertEqual(until, 1000 + deploy.HELD)
        deploy.release(aws, until)
        self.assertIn(":zero", json.dumps(self.writes[-1]))
        self.assertIn('"stuck"', self.writes[-1][self.writes[-1].index("--expression-attribute-values") + 1])

    def test_a_round_under_way_is_waited_for_and_in_the_end_refused(self):
        waited = []
        with self.assertRaisesRegex(deploy.Stop, "under way"):
            deploy.hold(self.aws("running", 2000, refuses=99), waited.append, lambda: 1000, tries=3)
        self.assertEqual(len(waited), 3)
        with self.assertRaises(deploy.Stop):
            deploy.wait_for_no_round(self.aws("running", 2000), waited.append, lambda: 1000, tries=2)
        deploy.wait_for_no_round(self.aws("running", 999), waited.append, lambda: 1000)

    def test_no_arena_yet_is_nothing_to_hold(self):
        self.assertIsNone(deploy.hold(self.aws(), None, lambda: 0))
        self.assertEqual(self.writes, [])

    def test_a_try_that_fails_is_red(self):
        with self.assertRaisesRegex(deploy.Stop, "not tried"):
            deploy.wait_until_tried(self.aws("stuck", 5), lambda _: None, tries=3)
        with redirect_stdout(io.StringIO()):
            deploy.wait_until_tried(self.aws("free"), lambda _: None)


class Pretend:
    """AWS, docker and Terraform, as far as the deploy asks them."""

    def __init__(self, first=False):
        self.log, self.copies, self.item = [], dict(deploy.COPIES), {"state": {"S": "free"}, "lease": {"N": "0"}}
        self.first, self.plans, self.versions, self.statements = first, {}, [], {}

    def answer(self, arguments):
        service, what = arguments[0], arguments[1]

        def value(flag):
            return arguments[arguments.index(flag) + 1]

        if what == "assume-role-with-web-identity":
            return {"Credentials": {"AccessKeyId": "k", "SecretAccessKey": "s", "SessionToken": "t"}}
        if what == "head-object":
            return {"ContentLength": 10}
        if what == "get-item":
            return {"Item": self.item}
        if what == "update-item":
            new = json.loads(value("--expression-attribute-values"))
            self.log.append("hold" if ":free" in new else "release")
            if ":free" in new:
                self.item = {"state": {"S": "stuck"}, "lease": new[":until"]}
            else:
                self.item = {"state": {"S": "free"}, "lease": new[":zero"]}  # As the reset leaves it.
            return {}
        if what in ("get-function", "get-function-configuration"):
            return {"Concurrency": {"ReservedConcurrentExecutions": self.copies[value("--function-name")]}}
        if what == "put-function-concurrency":
            self.copies[value("--function-name")] = int(value("--reserved-concurrent-executions"))
            self.log.append(f"copies {value('--function-name')} {value('--reserved-concurrent-executions')}")
            return {}
        if what == "list-versions-by-function":
            return {"Versions": self.versions}
        if what == "get-policy":
            return {"Policy": json.dumps({"Statement": self.statements.get(value("--function-name"), [])})}
        if what == "list-subscriptions-by-topic":
            return {"Subscriptions": [{"SubscriptionArn": value("--topic-arn") + ":1"}]}
        if what == "get-metric-statistics":
            return {"Datapoints": []}
        return {}

    def run(self, command, env=None, **_):
        def done(out=""):
            return subprocess.CompletedProcess(command, 0, out, "")

        if command[0] == "aws":
            return done(json.dumps(self.answer(command[1:-4])))
        if command[0] == "docker":
            if command[1] == "cp":
                folder = pathlib.Path(command[-1])
                folder.mkdir()
                (folder / "Ours.dll").write_bytes(command[2].encode())
                (folder / "Ours.runtimeconfig.json").write_text(json.dumps({"runtimeOptions": {"framework": {"name": "x"}}}))
            return done()
        if command[0] == "terraform":
            return done(self.terraform(command[2:], env))
        return done()

    def terraform(self, arguments, env):
        release, number = env.get("TF_VAR_release"), env.get("TF_VAR_broken_version")
        if arguments[0] == "plan":
            out = next(one for one in arguments if one.startswith("-out="))[5:]
            partial = any(one.startswith("-target=") for one in arguments)
            table = deploy.NOWHERE if release == "broken" else "arena-records"
            made = plan((TARGET, ["update"], target_values("old"), target_values(table)), values=target_values(table))
            # On the first deploy the log groups are new, and -target brings all of them with the receiver.
            if self.first and "apply broken.tfplan" not in self.log:
                made["resource_changes"] += [{"address": address, "change": {"actions": ["create"], "before": None, "after": {}, "after_unknown": {}}}
                                             for address in sorted(deploy.BROKEN_ALONE - {TARGET})]
            if partial:
                made["complete"] = False
            else:
                made["resource_changes"].append({"address": ROUND, "change": {"actions": ["update"], "before": {}, "after_unknown": {},
                                                 "after": {"environment": [{"variables": {"ARENA_BROKEN": number}}]}}})
            self.plans[out] = (made, release, env["TF_VAR_target_package"])
            self.log.append(f"plan {pathlib.Path(out).name} {release} {number}")
            return ""
        if arguments[0] == "show":
            return json.dumps(self.plans[arguments[-1]][0])
        if arguments[0] == "apply":
            made, release, package = self.plans[arguments[-1]]
            self.log.append(f"apply {pathlib.Path(arguments[-1]).name}")
            sha = base64.b64encode(hashlib.sha256(pathlib.Path(package).read_bytes()).digest()).decode()
            self.versions.append(published(len(self.versions) + 1, deploy.NOWHERE if release == "broken" else "arena-records", sha))
        return ""


class TheSteps(unittest.TestCase):
    def setUp(self):
        for name, value in (("read_settings", lambda *_: dict(SETTINGS)), ("arena_subject", lambda *_: SUBJECT),
                            ("check_environments", lambda *_: []), ("environment_problems", lambda *_: [])):
            patcher = mock.patch.object(deploy, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(live, "check_image")
        patcher.start()
        self.addCleanup(patcher.stop)

    def main(self, step, pretend, more=(), **env):
        subject = deploy.SUBJECTS["cloud-labs"]["plan"] if step == "look" else SUBJECT
        output = pathlib.Path(tempfile.mkdtemp()) / "output"
        output.touch()

        def send(*_):
            return 200, {}, json.dumps({"value": jwt(subject)}).encode()

        said, slept = io.StringIO(), []
        with redirect_stdout(said):
            code = deploy.main([step, *more], env=ENV | {"GITHUB_OUTPUT": str(output)} | env, run=pretend.run, send=send,
                               fetch=lambda _: [{"sha": "s"}], sleep=slept.append, clock=lambda: 1000)
        self.assertNotIn("secretaddress", said.getvalue())
        return code, said.getvalue(), output.read_text(), slept

    def test_rounds_signs_in_as_the_arena_after_the_checks_and_plays_what_was_asked(self):
        for arguments, attacks in ((["--attack", "all"], ["off", "broken", "record", "forged", "ten"]), (["--attack", "record", "--times", "3"], ["record"] * 3)):
            with self.subTest(arguments=arguments):
                played, checked, pretend = [], [], Pretend()
                with mock.patch.object(deploy, "play_rounds", lambda aws, work, asked, *_: played.append(asked)), \
                        mock.patch.object(deploy, "environment_problems", lambda *_: checked.append(1) or []):
                    code, said, _, _ = self.main("rounds", pretend, arguments)
                self.assertEqual((code, played, checked), (0, [attacks], [1]), said)

    def test_a_look_then_the_deploy_publishes_the_broken_version_first(self):
        pretend = Pretend(first=True)
        code, said, output, _ = self.main("look", pretend)
        self.assertEqual(code, 0, said)
        self.assertEqual([line for line in pretend.log if line.startswith(("plan", "apply", "hold"))], ["plan good.tfplan good 0", "plan broken.tfplan broken 0"])
        mark = output.strip().removeprefix("fingerprint=")
        pretend = Pretend(first=True)
        code, said, _, _ = self.main("apply", pretend, FINGERPRINT=mark)
        self.assertEqual(code, 0, said)
        self.assertEqual([line for line in pretend.log if not line.startswith("copies")],
                         ["hold", "plan good.tfplan good 0", "plan broken.tfplan broken 0", "apply broken.tfplan", "plan second.tfplan good 1", "apply second.tfplan", "release"])
        self.assertEqual([version["Environment"]["Variables"]["PLATFORM_LIVE_TABLE"] for version in pretend.versions], [deploy.NOWHERE, "arena-records"])

    def test_something_else_than_was_looked_at_changes_nothing_and_gives_the_arena_back(self):
        pretend = Pretend()
        code, said, _, _ = self.main("apply", pretend, FINGERPRINT="0" * 64)
        self.assertEqual(code, 1)
        self.assertIn("not what was looked at", said)
        self.assertEqual([line for line in pretend.log if line.startswith("apply")], [])
        self.assertEqual(pretend.log[-1], "release")

    def test_a_known_broken_version_needs_one_apply(self):
        pretend = Pretend()
        files = pathlib.Path(tempfile.mkdtemp())
        (files / "Ours.dll").write_bytes(b"arena-files:/app/lambda")
        (files / "Ours.runtimeconfig.json").write_text(json.dumps({"runtimeOptions": {"framework": {"name": "x"}}}))
        with redirect_stdout(io.StringIO()):
            zipped = live.pack(files, files.parent / f"{files.name}.zip")
        sha = base64.b64encode(hashlib.sha256(zipped.read_bytes()).digest()).decode()
        pretend.versions = [published(1, deploy.NOWHERE, sha), published(2, "arena-records", sha)]
        code, said, _, _ = self.main("look", pretend)
        self.assertEqual(code, 0, said)
        self.assertEqual([line for line in pretend.log if line.startswith("plan")], ["plan good.tfplan good 1"])

    def test_a_door_that_anybody_may_call_directly_stops_the_look(self):
        pretend = Pretend()
        pretend.statements = {"arena-door": [{"Sid": "through-the-public-address", "Effect": "Allow", "Principal": "*", "Action": "lambda:InvokeFunction"}]}
        code, said, _, _ = self.main("look", pretend)
        self.assertEqual(code, 1)
        self.assertIn("arena-door", said)

    def test_stop_takes_those_that_give_copies_back_first_waits_and_sets_the_receiver_again(self):
        pretend = Pretend()
        code, said, _, slept = self.main("stop", pretend)
        self.assertEqual(code, 0, said)
        self.assertEqual([line.split()[1] for line in pretend.log], [*deploy.STOPPED, "arena-target"])
        self.assertEqual(slept, [deploy.WAIT_FOR_THE_RUNNING])

    def test_rounds_needs_an_attack_all_goes_once_and_there_has_to_be_an_arena(self):
        for arguments, words in ((["rounds"], "needs an attack"), (["rounds", "--attack", "all", "--times", "2"], "only once")):
            said = io.StringIO()
            with redirect_stdout(said):
                code = deploy.main(arguments, env=ENV, run=None, send=None, fetch=lambda _: [])
            self.assertEqual(code, 1)
            self.assertIn(words, said.getvalue())
        said = io.StringIO()
        with mock.patch.object(deploy, "read_settings", lambda *_: SETTINGS | {"image": None}), redirect_stdout(said):
            self.assertEqual(deploy.main(["rounds", "--attack", "off"], env=ENV), 1)
        self.assertIn("No image yet", said.getvalue())

    def test_start_gives_the_copies_back_the_door_last(self):
        pretend = Pretend()
        pretend.copies = dict.fromkeys(deploy.COPIES, 0)
        code, said, _, _ = self.main("start", pretend)
        self.assertEqual(code, 0, said)
        self.assertEqual(pretend.copies, deploy.COPIES)
        self.assertEqual(pretend.log[-1], "copies arena-door 5")


if __name__ == "__main__":
    unittest.main()
