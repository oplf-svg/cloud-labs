"""deploy.py of the arena against a pretended GitHub, AWS, docker and Terraform. Nothing real is called."""

import base64
import hashlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import deploy

sys.path.append(str(deploy.ARENA / "parts"))
import stand_in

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
        # The judge can tell a flood from outside from an attack that won (parts/judge.py, crowded). What is missing before "on" may
        # become true: ten rounds of each attack on AWS, started by the owner. Change this test only with their results.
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

    def test_a_function_whose_copies_are_not_what_the_plan_that_was_looked_at_had_is_refused(self):
        def stands(address, before):
            return plan((address, ["update"], {COPIES_OF: before}, {COPIES_OF: deploy.COPIES["arena-target"]}), values=target_values())

        for address in (TARGET, 'aws_lambda_function.part["door"]'):
            with self.subTest(address=address), self.assertRaisesRegex(deploy.Stop, "copies"):
                deploy.as_looked_at(stands(address, 5), stands(address, 0))
        # The first step switched the receiver on: that it stands at 5 now is its doing.
        deploy.as_looked_at(stands(TARGET, 0), stands(TARGET, 5))

    def test_after_the_first_step_only_the_numbers_may_differ(self):
        def round_env(broken, secret="/arena/signing"):
            return {"environment": [{"variables": {"ARENA_BROKEN": broken, "ARENA_SECRET": secret}}]}

        looked = plan((ROUND, ["update"], round_env("0"), round_env("0")), values=target_values())
        left = {COPIES_OF: deploy.COPIES["arena-target"]}
        deploy.as_looked_at(looked, plan((ROUND, ["update"], round_env("0"), round_env("8")), (TARGET, ["update"], left, left), values=target_values()))
        # A resource that moves only because of the number, with the time of change that AWS then gives it.
        one_copy = {COPIES_OF: deploy.COPIES["arena-round"]}
        later = plan((ROUND, ["update"], round_env("7") | one_copy | {"last_modified": "then"}, round_env("8") | one_copy), values=target_values())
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


PART = {name: f'aws_lambda_function.part["{name}"]' for name in ("door", "round", "judge", "reset")}
FUNCTIONS = {"arena-target": TARGET, "arena-healer": 'aws_lambda_function.healer["one"]', **{f"arena-{name}": address for name, address in PART.items()}}
COPIES_OF = "reserved_concurrent_executions"


# What a stop leaves: everything off but the judge, which changes nothing of the receiver.
STOPPED_ARENA = deploy.COPIES | dict.fromkeys(deploy.STOPPED, 0)


class AwsSays(Exception):
    """What the command line ends with: an error code."""


class Pretend:
    """AWS, docker and Terraform, as far as the deploy asks them. The table of rounds keeps DynamoDB's conditions (arena/parts'
    stand-in). A plan reads the copies that stand, and an apply sets them only where the plan saw a difference, as the provider does.
    On the first deploy there is no function and no item "now"."""

    def __init__(self, first=False):
        self.log, self.alarms, self.plans, self.versions, self.statements = [], [], {}, [], {}
        self.copies, self.table = {} if first else dict(deploy.COPIES), stand_in.Table()
        # $LATEST and what the pointer stands on. They differ where lags says so.
        self.latest = self.answers = None if first else published(1, "arena-records", "earlier")
        self.first, self.changed = first, {TARGET, PART["round"]}
        self.lags = self.reset_fails = False
        self.unreserved, self.calls, self.subscribed, self.refused = 900, 0, True, {}
        self.stop_after = self.second_also = self.broken_also = None
        if not first:
            self.round_is("free", 0)

    # The one item.
    def round_is(self, state, lease):
        self.table.put_item(TableName="arena-rounds", Item={"pk": {"S": "now"}, "sk": {"S": "now"}, "state": {"S": state}, "lease": {"N": str(lease)}})

    def state(self):
        item = self.table.get_item(TableName="arena-rounds", Key=deploy.NOW, ConsistentRead=True).get("Item")
        return item and (item["state"]["S"], int(item["lease"]["N"]))

    def tick(self, moment=1000):
        """What AWS's clock does meanwhile: arena-reset, if it has a copy, makes the item, or takes one whose lease is over."""
        if self.copies.get("arena-reset") and not self.reset_fails:
            found = self.state()
            if found is None or (found[0] != "free" and found[1] <= moment):
                self.round_is("free", 0)

    def stop(self):
        self.copies |= {name: 0 for name in deploy.STOPPED if name in self.copies}
        self.log.append("--- a stop ---")

    def answer(self, arguments):
        service, what = arguments[0], arguments[1]

        def value(flag):
            return arguments[arguments.index(flag) + 1]

        def function():
            if value("--function-name") not in self.copies:
                raise AwsSays("ResourceNotFoundException")
            return value("--function-name")

        if what == "assume-role-with-web-identity":
            return {"Credentials": {"AccessKeyId": "k", "SecretAccessKey": "s", "SessionToken": "t"}}
        if what == "head-object":
            return {"ContentLength": 10}
        if what == "get-item":
            return self.table.get_item(TableName=value("--table-name"), Key=json.loads(value("--key")), ConsistentRead=True)
        if what == "update-item":
            new = json.loads(value("--expression-attribute-values"))
            try:
                self.table.update_item(TableName=value("--table-name"), Key=json.loads(value("--key")), UpdateExpression=value("--update-expression"),
                                       ConditionExpression=value("--condition-expression"),
                                       ExpressionAttributeNames=json.loads(value("--expression-attribute-names")), ExpressionAttributeValues=new)
            except stand_in.Refused as problem:
                raise AwsSays(problem.response["Error"]["Code"]) from None
            self.log.append("hold" if ":free" in new else "release")
            return {}
        if what == "get-function":
            return {"Concurrency": {"ReservedConcurrentExecutions": self.copies[function()]}}
        if what == "get-function-configuration":
            name = function()
            if name != "arena-target":
                return {}
            return self.answers if "--qualifier" in arguments else self.latest
        if what == "get-account-settings":
            return {"AccountLimit": {"ConcurrentExecutions": 1000, "UnreservedConcurrentExecutions": self.unreserved}}
        if what == "put-function-concurrency":
            name, copies = function(), int(value("--reserved-concurrent-executions"))
            if self.refused.get(name, 0):
                self.refused[name] -= 1
                raise AwsSays("TooManyRequestsException")
            self.copies[name] = copies
            self.log.append(f"copies {name} {copies}")
            return {}
        if what == "publish-version":
            self.log.append("publish-version")
            return {}
        if what == "set-alarm-state":
            self.alarms.append(value("--alarm-name"))
            return {}
        if what == "list-versions-by-function":
            return {"Versions": self.versions}
        if what == "get-policy":
            return {"Policy": json.dumps({"Statement": self.statements.get(value("--function-name"), [])})}
        if what == "list-subscriptions-by-topic":
            return {"Subscriptions": [{"SubscriptionArn": value("--topic-arn") + ":1"}] if self.subscribed else []}
        if what == "get-metric-statistics":
            return {"Datapoints": [{"Sum": self.calls}]}
        return {}

    def run(self, command, env=None, **_):
        def done(out="", code=0, error=""):
            return subprocess.CompletedProcess(command, code, out, error)

        if command[0] == "aws":
            try:
                return done(json.dumps(self.answer(command[1:-4])))
            except AwsSays as problem:
                return done(code=254, error=f"An error occurred ({problem}) when calling the operation")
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

    def planned_changes(self, partial, table, number):
        made = []
        for name, address in FUNCTIONS.items():
            if partial and name != "arena-target":
                continue
            stands, wanted = self.copies.get(name), deploy.COPIES[name]
            if stands is not None and stands == wanted and address not in self.changed:
                continue
            before = None if stands is None else {COPIES_OF: stands}
            after = {COPIES_OF: wanted}
            if address == TARGET:
                before = None if stands is None else target_values("old") | before
                after = target_values(table) | after
            if address == PART["round"]:
                after |= {"environment": [{"variables": {"ARENA_BROKEN": number}}]}
            made.append((address, ["create"] if stands is None else ["update"], before, after))
        return made

    def terraform(self, arguments, env):
        release, number = env.get("TF_VAR_release"), env.get("TF_VAR_broken_version")
        if arguments[0] == "plan":
            if env.get("TF_VAR_results_bucket") != "arena-results-0a1b2c3d":
                raise AssertionError("The plan was not told the bootstrap's bucket of results.")
            out = next(one for one in arguments if one.startswith("-out="))[5:]
            name = pathlib.Path(out).name
            partial = any(one.startswith("-target=") for one in arguments)
            table = deploy.NOWHERE if release == "broken" else "arena-records"
            made = plan(*self.planned_changes(partial, table, number), values=target_values(table))
            # On the first deploy the log groups are new, and -target brings all of them with the receiver.
            if self.first and "apply broken.tfplan" not in self.log:
                made["resource_changes"] += [{"address": address, "change": {"actions": ["create"], "before": None, "after": {}, "after_unknown": {}}}
                                             for address in sorted(deploy.BROKEN_ALONE - {TARGET})]
            for wanted, also in (("broken.tfplan", self.broken_also), ("second.tfplan", self.second_also)):
                if name == wanted and also:
                    made["resource_changes"].append(also)
            if partial:
                made["complete"] = False
            self.plans[out] = (made, release, env["TF_VAR_target_package"])
            self.log.append(f"plan {name} {release} {number}")
            self.after(f"plan {name}")
            return ""
        if arguments[0] == "show":
            return json.dumps(self.plans[arguments[-1]][0])
        if arguments[0] == "apply":
            made, release, package = self.plans[arguments[-1]]
            name = pathlib.Path(arguments[-1]).name
            self.log.append(f"apply {name}")
            addresses = {address: function for function, address in FUNCTIONS.items()}
            for one in made["resource_changes"]:
                function, before, after = addresses.get(one["address"]), one["change"]["before"], one["change"]["after"]
                if function and (before is None or before[COPIES_OF] != after[COPIES_OF]):
                    self.copies[function] = after[COPIES_OF]
            sha = base64.b64encode(hashlib.sha256(pathlib.Path(package).read_bytes()).digest()).decode()
            table = deploy.NOWHERE if release == "broken" else "arena-records"
            self.versions.append(published(len(self.versions) + 1, table, sha))
            self.latest = published(len(self.versions), table, sha)
            if not self.lags:
                self.answers = self.latest
            self.after(f"apply {name}")
        return ""

    def after(self, step):
        if step == self.stop_after:
            self.stop()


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
                               fetch=lambda _: [{"sha": "s"}], sleep=lambda seconds: (slept.append(seconds), pretend.tick()), clock=lambda: 1000)
        self.assertNotIn("secretaddress", said.getvalue())
        return code, said.getvalue(), output.read_text(), slept

    def known_broken_version(self, pretend):
        """As after an earlier deploy of the same files: then one apply is enough."""
        files = pathlib.Path(tempfile.mkdtemp())
        (files / "Ours.dll").write_bytes(b"arena-files:/app/lambda")
        (files / "Ours.runtimeconfig.json").write_text(json.dumps({"runtimeOptions": {"framework": {"name": "x"}}}))
        with redirect_stdout(io.StringIO()):
            zipped = live.pack(files, files.parent / f"{files.name}.zip")
        sha = base64.b64encode(hashlib.sha256(zipped.read_bytes()).digest()).decode()
        pretend.versions = [published(1, deploy.NOWHERE, sha), published(2, "arena-records", sha)]
        return pretend

    def looked_then_applied(self, make, change=lambda pretend: None):
        """A look at one world, then the apply in another like it, which change may make differ."""
        code, said, output, _ = self.main("look", make())
        self.assertEqual(code, 0, said)
        pretend = make()
        change(pretend)
        code, said, _, slept = self.main("apply", pretend, FINGERPRINT=output.strip().removeprefix("fingerprint="))
        return code, said, pretend

    def everything_changes(self, known=False):
        def make():
            pretend = Pretend()
            pretend.changed = set(FUNCTIONS.values())
            return self.known_broken_version(pretend) if known else pretend
        return make

    def test_a_stop_at_any_point_of_a_deploy_stays(self):
        for known, points in ((False, ("plan good.tfplan", "plan broken.tfplan", "apply broken.tfplan", "plan second.tfplan", "apply second.tfplan")),
                              (True, ("plan good.tfplan", "apply good.tfplan"))):
            for point in points:
                with self.subTest(point=point, one_step=known):
                    code, said, pretend = self.looked_then_applied(self.everything_changes(known), lambda pretend: setattr(pretend, "stop_after", point))
                    self.assertIn("--- a stop ---", pretend.log)
                    self.assertEqual((code, pretend.copies, pretend.alarms), (1, STOPPED_ARENA, []), said)
                    self.assertIn("The arena was stopped", said)
                    self.assertIn("release", pretend.log)
                    after = pretend.log[pretend.log.index("--- a stop ---") + 1:]
                    self.assertEqual([line for line in after if line.startswith("apply")], [])

    def test_a_stop_in_the_middle_of_the_last_apply_takes_everything_off_again(self):
        # Terraform sets the functions one after the other. Those that it reaches after the stop did stay on, unless the deploy acts.
        for known, last in ((False, "apply second.tfplan"), (True, "apply good.tfplan")):
            with self.subTest(one_step=known):
                def make():
                    pretend = self.everything_changes(known)()
                    pretend.copies = dict.fromkeys(deploy.COPIES, 0)
                    return pretend

                def half(pretend):
                    after = pretend.after

                    def stop_reached_these_after_terraform(step):
                        after(step)
                        if step == last:
                            pretend.copies |= {"arena-door": 0, "arena-target": 0}

                    pretend.after = stop_reached_these_after_terraform

                code, said, pretend = self.looked_then_applied(make, half)
                self.assertEqual((code, [pretend.copies[name] for name in deploy.STOPPED], pretend.alarms), (1, [0] * 5, []), said)
                self.assertIn("A stop always wins", said)
                # Off before the arena is given back to the reset.
                self.assertLess(pretend.log.index("copies arena-reset 0"), len(pretend.log) - 1)

    def test_an_apply_that_fails_while_a_stop_comes_leaves_nothing_on(self):
        # The reset is on and the receiver off: given back like that, the reset would bring the receiver back.
        def fails(pretend):
            def half(step):
                if step.startswith("apply"):
                    pretend.copies |= {"arena-door": 0, "arena-target": 0}
                    raise deploy.Stop("Terraform failed.")

            pretend.after = half

        code, said, pretend = self.looked_then_applied(self.everything_changes(known=True), fails)
        self.assertEqual((code, [pretend.copies[name] for name in deploy.STOPPED], pretend.alarms), (1, [0] * 5, []), said)
        self.assertIn("Terraform failed.", said)

    def nothing_came_back(self, code, said, pretend):
        """Red, and neither now nor at the clock's next minutes does anything come back."""
        pretend.tick()
        self.assertEqual((code, [pretend.copies[name] for name in deploy.STOPPED], pretend.alarms), (1, [0] * 5, []), said)

    def test_a_stop_that_was_only_half_done_is_finished_by_a_deploy_that_refuses(self):
        # That stop could not switch the reset off. The deploy must not wake it by giving the arena back.
        def half_stopped():
            pretend = Pretend()
            pretend.copies |= {"arena-target": 0, "arena-door": 0}
            return pretend

        code, said, pretend = self.looked_then_applied(half_stopped, lambda pretend: setattr(pretend, "changed", set()))
        self.nothing_came_back(code, said, pretend)
        self.assertIn("not what was looked at", said)
        code, said, pretend = self.looked_then_applied(half_stopped, lambda pretend: setattr(pretend, "calls", 10**6))
        self.nothing_came_back(code, said, pretend)

    def test_the_arena_stays_held_while_the_reset_cannot_be_switched_off(self):
        def change(pretend):
            pretend.stop_after, pretend.refused = "apply good.tfplan", {"arena-reset": 999}
            stop = pretend.stop

            def without_the_reset():
                stop()
                pretend.copies["arena-reset"] = 1
            pretend.stop = without_the_reset
        code, said, pretend = self.looked_then_applied(self.everything_changes(known=True), change)
        self.assertEqual((code, pretend.copies["arena-target"], pretend.alarms), (1, 0, []), said)
        self.assertNotIn("release", pretend.log)
        self.assertEqual(pretend.state(), ("stuck", 1000 + deploy.HELD))
        self.assertIn("Run the step stop now", said)

    def test_copies_that_cannot_be_looked_up_after_a_failure_count_as_a_stop(self):
        def fails(pretend):
            answer, broken = pretend.answer, []

            def half(step):
                if step.startswith("apply"):
                    pretend.copies["arena-target"] = 0
                    broken.append(True)
                    raise deploy.Stop("Terraform failed.")

            def once(arguments):
                if broken and arguments[1] == "get-function":
                    broken.clear()
                    raise AwsSays("ServiceException")
                return answer(arguments)
            pretend.after, pretend.answer = half, once
        code, said, pretend = self.looked_then_applied(self.everything_changes(known=True), fails)
        self.nothing_came_back(code, said, pretend)
        self.assertIn("Terraform failed.", said)

    def test_why_it_failed_is_said_also_if_the_switch_off_fails(self):
        def fails(pretend):
            pretend.refused = {"arena-door": 999}

            def half(step):
                if step.startswith("apply"):
                    pretend.copies["arena-target"] = 0
                    raise deploy.Stop("Terraform failed.")
            pretend.after = half
        code, said, _ = self.looked_then_applied(self.everything_changes(known=True), fails)
        self.assertEqual(code, 1)
        self.assertIn("Terraform failed.", said)
        self.assertIn("NOT off: arena-door", said)

    def test_a_deploy_that_is_cancelled_leaves_nothing_half_on(self):
        pretend = self.everything_changes(known=True)()
        _, _, output, _ = self.main("look", pretend)

        def half(step):
            if step.startswith("apply"):
                pretend.copies["arena-target"] = 0
                raise KeyboardInterrupt
        pretend.after = half
        with self.assertRaises(KeyboardInterrupt):
            self.main("apply", pretend, FINGERPRINT=output.strip().removeprefix("fingerprint="))
        self.nothing_came_back(1, "", pretend)

    def test_what_an_apply_opened_to_more_than_the_stack_says_goes_off(self):
        # The door for anybody, also without its address: such a call would count as the owner's.
        anybody = {"Sid": "through-the-public-address", "Effect": "Allow", "Principal": "*", "Action": "lambda:InvokeFunction"}
        only_the_address = anybody | {"Condition": {"Bool": {"lambda:InvokedViaFunctionUrl": "true"}}}

        def opens(statement, then=lambda: None):
            def change(pretend):
                def after(step):
                    if step.startswith("apply"):
                        pretend.statements["arena-door"] = [statement]
                        then()
                pretend.after = after
            return change

        def fails():
            raise KeyboardInterrupt
        code, said, pretend = self.looked_then_applied(self.everything_changes(known=True), opens(only_the_address))
        self.assertEqual((code, pretend.copies), (0, deploy.COPIES), said)
        code, said, pretend = self.looked_then_applied(self.everything_changes(known=True), opens(anybody))
        self.assertEqual((code, [pretend.copies[name] for name in deploy.STOPPED]), (1, [0] * 5), said)
        self.assertIn("The policy of arena-door lets something more call it", said)
        # Also where the apply itself did not get to its end.
        pretend = self.everything_changes(known=True)()
        _, _, output, _ = self.main("look", pretend)
        opens(anybody, fails)(pretend)
        with self.assertRaises(KeyboardInterrupt):
            self.main("apply", pretend, FINGERPRINT=output.strip().removeprefix("fingerprint="))
        self.assertEqual([pretend.copies[name] for name in deploy.STOPPED], [0] * 5)
        # A start does not bring it back.
        code, said, _, _ = self.main("start", pretend)
        self.assertEqual((code, [pretend.copies[name] for name in deploy.STOPPED]), (1, [0] * 5), said)
        # And one that was open before a deploy goes off too, though nothing is applied.
        code, said, pretend = self.looked_then_applied(self.everything_changes(known=True), lambda pretend: pretend.statements.update({"arena-door": [anybody]}))
        self.assertEqual((code, [pretend.copies[name] for name in deploy.STOPPED]), (1, [0] * 5), said)
        self.assertFalse([line for line in pretend.log if line.startswith("apply")], said)

    def test_a_stop_that_the_apply_wrote_over_is_seen_by_its_last_switch_off(self):
        # The arena was off, and this deploy switches it on. A stop in the middle of that sets what is 0 already, and Terraform then
        # writes over it. What is left of that stop is its last step: the receiver to 0 once more, 210 seconds later.
        def make():
            pretend = self.everything_changes(known=True)()
            pretend.copies = dict.fromkeys(deploy.COPIES, 0)
            return pretend

        def change(pretend):
            tick, seen = pretend.tick, []

            def later(*_):
                if "apply good.tfplan" in pretend.log:
                    seen.append(True)
                    if len(seen) == 21:
                        pretend.copies["arena-target"] = 0
                tick()
            pretend.tick = later
        code, said, pretend = self.looked_then_applied(make, change)
        self.assertEqual((code, [pretend.copies[name] for name in deploy.STOPPED]), (1, [0] * 5), said)
        self.assertIn("A stop always wins", said)

    def test_an_arena_that_was_off_is_off_again_if_the_deploy_fails(self):
        # Everything is on by then. But a stop that Terraform wrote over could not be told from none, so off is the safe end.
        def make():
            pretend = self.everything_changes(known=True)()
            pretend.copies = dict.fromkeys(deploy.COPIES, 0)
            return pretend

        def lookups_fail(pretend):
            answer, looks = pretend.answer, []

            def once(arguments):
                if pretend.alarms and arguments[1] == "get-function":
                    looks.append(True)
                    if len(looks) == 5:
                        raise AwsSays("ServiceException")
                return answer(arguments)
            pretend.answer = once
        for change in (lambda pretend: setattr(pretend, "lags", True), lookups_fail):
            code, said, pretend = self.looked_then_applied(make, change)
            pretend.tick()
            self.assertEqual((code, [pretend.copies[name] for name in deploy.STOPPED]), (1, [0] * 5), said)

    def failing_lookups(self, pretend, times):
        """The first lookups after the alarms were armed fail."""
        answer, left = pretend.answer, [times]

        def some(arguments):
            if pretend.alarms and arguments[1] == "get-function" and left[0]:
                left[0] -= 1
                raise AwsSays("ServiceException")
            return answer(arguments)
        pretend.answer = some

    def test_one_failed_lookup_at_the_end_keeps_nothing_held_and_many_say_what_happened(self):
        code, said, pretend = self.looked_then_applied(self.everything_changes(known=True), lambda pretend: self.failing_lookups(pretend, 2))
        self.assertEqual((code, pretend.copies, pretend.state()[0]), (0, deploy.COPIES, "free"), said)
        code, said, pretend = self.looked_then_applied(self.everything_changes(known=True), lambda pretend: self.failing_lookups(pretend, 999))
        self.assertEqual((code, pretend.state()), (1, ("stuck", 1000 + deploy.HELD)), said)
        self.assertIn("stays held", said)
        self.assertNotIn("was not tried with success", said)

    def test_an_arena_whose_reset_is_off_is_not_kept_held(self):
        def fails(pretend):
            pretend.refused = {"arena-door": 999}

            def half(step):
                if step.startswith("apply"):
                    pretend.copies["arena-target"] = 0
                    raise deploy.Stop("Terraform failed.")
            pretend.after = half
        code, said, pretend = self.looked_then_applied(self.everything_changes(known=True), fails)
        self.assertEqual((code, pretend.copies["arena-reset"], pretend.copies["arena-target"], pretend.state()), (1, 0, 0, ("stuck", 0)), said)
        self.assertNotIn("stays held", said)

    def test_a_deploy_switches_a_stopped_arena_on_in_one_step_and_in_two(self):
        for known in (False, True):
            with self.subTest(one_step=known):
                def make():
                    pretend = self.everything_changes(known)()
                    pretend.copies = dict.fromkeys(deploy.COPIES, 0)
                    return pretend
                code, said, pretend = self.looked_then_applied(make)
                self.assertEqual((code, pretend.copies, pretend.alarms), (0, deploy.COPIES, list(deploy.ALARMS)), said)

    def test_too_many_calls_keep_a_stopped_arena_off(self):
        def stopped():
            pretend = Pretend()
            pretend.copies["arena-door"] = 0
            return pretend

        code, said, pretend = self.looked_then_applied(stopped, lambda pretend: setattr(pretend, "calls", 10**6))
        self.assertEqual((code, pretend.copies["arena-door"], pretend.alarms), (1, 0, []), said)
        self.assertIn("would fire", said)
        pretend = Pretend()
        pretend.copies, pretend.calls = dict.fromkeys(deploy.COPIES, 0), 10**6
        code, said, _, _ = self.main("start", pretend)
        self.assertEqual((code, set(pretend.copies.values()), pretend.alarms), (1, {0}, []), said)

    def test_the_second_plan_has_to_be_what_was_looked_at(self):
        also = {"address": 'aws_lambda_function.healer["one"]',
                "change": {"actions": ["update"], "before": {"memory_size": 1, COPIES_OF: 1}, "after": {"memory_size": 2, COPIES_OF: 1}, "after_unknown": {}}}
        code, said, pretend = self.looked_then_applied(Pretend, lambda pretend: setattr(pretend, "second_also", also))
        self.assertEqual((code, [line for line in pretend.log if line.startswith("apply")]), (1, ["apply broken.tfplan"]), said)
        self.assertIn("did not when it was looked at", said)

    def test_the_fingerprint_covers_the_broken_versions_plan(self):
        also = {"address": 'aws_cloudwatch_log_group.function["target"]',
                "change": {"actions": ["update"], "before": {"retention_in_days": 1}, "after": {"retention_in_days": 2}, "after_unknown": {}}}
        marks = []
        for extra in (None, also):
            pretend = Pretend()
            pretend.broken_also = extra
            code, said, output, _ = self.main("look", pretend)
            self.assertEqual(code, 0, said)
            marks.append(output)
        self.assertNotEqual(*marks)

    def test_a_deploy_is_red_if_the_reset_cannot_try_the_arena(self):
        code, said, pretend = self.looked_then_applied(Pretend, lambda pretend: setattr(pretend, "reset_fails", True))
        self.assertEqual(code, 1, said)
        self.assertIn("was not tried", said)

    def test_a_deploy_is_red_and_publishes_if_the_pointer_lags(self):
        code, said, pretend = self.looked_then_applied(Pretend, lambda pretend: setattr(pretend, "lags", True))
        self.assertEqual(code, 1, said)
        self.assertIn("pointer does not stand", said)
        self.assertIn("publish-version", pretend.log)

    def test_a_look_waits_for_no_round_and_wants_somebody_to_hear_the_mails(self):
        for change, words in ((lambda pretend: (pretend.round_is("running", 5000), setattr(pretend, "reset_fails", True)), "under way"),
                              (lambda pretend: setattr(pretend, "subscribed", False), "no confirmed subscription")):
            pretend = Pretend()
            change(pretend)
            code, said, output, _ = self.main("look", pretend)
            self.assertEqual((code, output), (1, ""), said)
            self.assertIn(words, said)

    def test_nothing_is_made_where_the_account_has_too_few_copies_left(self):
        for first, unreserved, code in ((True, 114, 0), (True, 113, 1), (False, 0, 0)):
            with self.subTest(first=first, unreserved=unreserved):
                pretend = Pretend(first=first)
                pretend.unreserved = unreserved
                got, said, output, _ = self.main("look", pretend)
                self.assertEqual((got, bool(output)), (code, not code), said)
        code, said, pretend = self.looked_then_applied(lambda: Pretend(first=True), lambda pretend: setattr(pretend, "unreserved", 113))
        self.assertEqual((code, pretend.copies), (1, {}), said)
        self.assertIn("at least 100", said)

    def test_stop_tries_again_and_is_red_if_one_stays_on(self):
        for times, code in ((2, 0), (3, 1), (99, 1)):
            with self.subTest(times=times):
                pretend = Pretend()
                pretend.refused = {"arena-reset": times}
                got, said, _, slept = self.main("stop", pretend)
                self.assertEqual(got, code, said)
                self.assertIn(deploy.WAIT_FOR_THE_RUNNING, slept)
                self.assertEqual(pretend.copies, dict.fromkeys(deploy.COPIES, 0) | {"arena-judge": 1} | ({"arena-reset": 1} if code else {}))
                # The others are off before the one is tried again.
                self.assertEqual(pretend.log[:4], [f"copies {name} 0" for name in deploy.STOPPED[1:]])

    def test_stop_goes_on_after_any_failure_and_the_last_switch_off_is_tried_again(self):
        pretend = Pretend()
        pretend.refused = {"arena-target": 5}
        code, said, _, slept = self.main("stop", pretend)
        self.assertEqual((code, pretend.copies["arena-target"]), (0, 0), said)
        pretend, real = Pretend(), deploy.put

        def put(aws, function, *more, **options):
            if function == "arena-healer":
                raise subprocess.TimeoutExpired("aws", 600)
            return real(aws, function, *more, **options)

        with mock.patch.object(deploy, "put", put):
            code, said, _, slept = self.main("stop", pretend)
        self.assertEqual((code, pretend.copies["arena-target"], pretend.copies["arena-door"]), (1, 0, 0), said)
        self.assertIn(deploy.WAIT_FOR_THE_RUNNING, slept)

    def test_a_stop_that_comes_while_start_runs_wins(self):
        for when, what in ((1, "the last switch-off"), (20, "the last switch-off"), (3, "all")):
            with self.subTest(when=when, what=what):
                pretend = Pretend()
                pretend.copies = dict.fromkeys(deploy.COPIES, 0)
                tick, seen = pretend.tick, []

                def later():
                    tick()
                    # Counted from the moment that the alarms are armed again.
                    if pretend.alarms:
                        seen.append(None)
                        if len(seen) == when:
                            pretend.stop() if what == "all" else pretend.copies.update({"arena-target": 0})

                pretend.tick = later
                code, said, _, _ = self.main("start", pretend)
                self.assertEqual(code, 1, said)
                self.assertEqual([pretend.copies[name] for name in deploy.STOPPED], [0] * 5)
                self.assertIn("A stop always wins", said)

    def test_start_arms_the_stop_again_and_watches_longer_than_a_stop_takes(self):
        pretend = Pretend()
        pretend.copies = dict.fromkeys(deploy.COPIES, 0)
        code, said, _, slept = self.main("start", pretend)
        self.assertEqual((code, pretend.alarms), (0, list(deploy.ALARMS)), said)
        self.assertGreater(sum(slept), deploy.WAIT_FOR_THE_RUNNING)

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
        # No item "now" yet: nothing to hold, and the reset makes it.
        self.assertEqual([line for line in pretend.log if not line.startswith("copies")],
                         ["plan good.tfplan good 0", "plan broken.tfplan broken 0", "apply broken.tfplan", "plan second.tfplan good 1", "apply second.tfplan"])
        self.assertEqual((pretend.copies, pretend.alarms, pretend.state()), (deploy.COPIES, list(deploy.ALARMS), ("free", 0)))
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


class ThroughCloudFront(unittest.TestCase):
    """The two statements that the bootstrap puts on the door for its distribution of starts, as AWS says them."""

    OURS = "arn:aws:cloudfront::111122223333:distribution/E2ABCDEF012345"

    def statement(self, sid="arena-door-address", action="lambda:InvokeFunctionUrl", source=OURS, principal="cloudfront.amazonaws.com", **more):
        condition = {"ArnLike": {"AWS:SourceArn": source}} | more
        return {"Sid": sid, "Effect": "Allow", "Principal": {"Service": principal}, "Action": action, "Condition": condition}

    def test_they_are_right_on_the_door_and_only_there(self):
        address = self.statement(StringEquals={"lambda:FunctionUrlAuthType": "AWS_IAM"})
        through = self.statement("arena-door-through-address", "lambda:InvokeFunction")
        for statement in (address, through):
            self.assertTrue(deploy.statement_right("arena-door", statement))
            for function in ("arena-target", "arena-round", "arena-reset"):
                self.assertFalse(deploy.statement_right(function, statement))

    def test_no_wider_one_is_right(self):
        for wrong in (self.statement(source="arn:aws:cloudfront::111122223333:distribution/*"), self.statement(source=""),
                      self.statement(principal="s3.amazonaws.com"), self.statement(action="lambda:InvokeFunction"),
                      self.statement(action="lambda:*"), self.statement(StringEquals={"lambda:FunctionUrlAuthType": "NONE"}),
                      self.statement(Bool={"lambda:InvokedViaFunctionUrl": "true"}), self.statement() | {"Principal": "*"}):
            self.assertFalse(deploy.statement_right("arena-door", wrong), wrong)


if __name__ == "__main__":
    unittest.main()
