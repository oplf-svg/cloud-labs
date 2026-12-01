"""deploy.py of the AWS receiver against a pretended GitHub, AWS, docker and Terraform. Nothing real is called."""

import base64
import hashlib
import io
import json
import pathlib
import re
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from unittest import mock

import deploy

ENV = {
    "PATH": "/usr/bin:/bin",
    "GITHUB_REPOSITORY": "oplf-svg/cloud-labs",
    "GITHUB_SHA": "a" * 40,
    "GITHUB_RUN_ID": "7",
    "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_TOKEN": "token-of-the-job",
    "AWS_ACCOUNT_ID": "111122223333",
    "AWS_ROLE_ARN": "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-live-aws",
    "AWS_STATE_BUCKET": "tfstate-0a1b2c3d",
    "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.invalid/token",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request",
}
DIGEST = "sha256:" + "1" * 64
COMMIT = "2" * 40


def jwt(subject):
    part = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode()).decode().rstrip("=")
    return f"e30.{part}.c2ln"


def plan(*changes, **extra):
    return {"format_version": "1.2", "complete": True, "resource_changes": [
        {"address": address, "change": {"actions": actions, "before": before, "after": after, "after_unknown": {}}} for address, actions, before, after in changes
    ], **extra}


class World:
    """GitHub's token, and the aws command: the role's keys and the function's concurrency."""

    def __init__(self, subject, concurrency=5):
        self.subject, self.concurrency, self.commands = subject, concurrency, []

    def send(self, method, url, headers=None, body=None):
        return 200, {}, json.dumps({"value": jwt(self.subject)}).encode()

    def run(self, command, env=None, **_):
        self.commands.append(command)
        answer = {}
        if command[1:3] == ["sts", "assume-role-with-web-identity"]:
            answer = {"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}}
        elif command[1:3] == ["lambda", "get-function-concurrency"]:
            if self.concurrency is None:
                return subprocess.CompletedProcess(command, 254, "", "An error occurred (ResourceNotFoundException) when calling")
            answer = {"ReservedConcurrentExecutions": self.concurrency}
        elif command[1:3] == ["lambda", "put-function-concurrency"]:
            self.concurrency = int(command[command.index("--reserved-concurrent-executions") + 1])
        return subprocess.CompletedProcess(command, 0, json.dumps(answer), "")


class Settings(unittest.TestCase):
    def read(self, value):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "live-aws.json"
            path.write_text(json.dumps(value) if not isinstance(value, str) else value)
            return deploy.read_settings(path)

    def test_the_one_in_the_repo_is_read(self):
        self.assertEqual(deploy.read_settings(), {"image": None, "on": False, "stop_after_requests_in_5_minutes": 50000, "stop_after_requests_in_a_day": 300000})

    def test_wrong_ones_are_refused(self):
        good = {"image": {"digest": DIGEST, "commit": COMMIT}, "on": True, "stop_after_requests_in_5_minutes": 50000, "stop_after_requests_in_a_day": 300000}
        self.assertEqual(self.read(good), good)
        for wrong in ({"image": {"digest": "latest", "commit": COMMIT}}, {"image": {"digest": DIGEST}}, {"image": None, "on": True}, {"on": "yes"},
                      {"stop_after_requests_in_5_minutes": 0}, {"stop_after_requests_in_a_day": 2_000_000}, {"other": 1}):
            with self.subTest(wrong=wrong), self.assertRaises(deploy.Stop):
                self.read(good | wrong)
        with self.assertRaises(deploy.Stop):
            self.read("{not json")


class Package(unittest.TestCase):
    def files(self, folder):
        (folder / "lib").mkdir(parents=True)
        (folder / "Platform.Lambda.dll").write_bytes(b"code")
        (folder / "lib" / "Platform.Core.dll").write_bytes(b"more code")
        return folder

    def test_the_zip_is_the_same_byte_for_byte_each_time(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            with redirect_stdout(io.StringIO()):
                first = deploy.pack(self.files(pathlib.Path(one) / "lambda"), pathlib.Path(one) / "a.zip")
            files = self.files(pathlib.Path(two) / "lambda")
            for path in files.rglob("*"):
                path.touch()
            with redirect_stdout(io.StringIO()):
                second = deploy.pack(files, pathlib.Path(two) / "b.zip")
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with zipfile.ZipFile(first) as archive:
                self.assertEqual(archive.namelist(), ["Platform.Lambda.dll", "lib/Platform.Core.dll"])
                self.assertEqual({info.date_time for info in archive.infolist()}, {(1980, 1, 1, 0, 0, 0)})

    def test_a_link_or_nothing_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            (folder / "empty").mkdir()
            with self.assertRaises(deploy.Stop):
                deploy.pack(folder / "empty", folder / "a.zip")
            files = self.files(folder / "lambda")
            (files / "elsewhere").symlink_to("/etc/hosts")
            with self.assertRaises(deploy.Stop):
                deploy.pack(files, folder / "b.zip")

    def test_the_files_come_out_of_the_image_by_its_fingerprint(self):
        seen = []

        def run(command, **_):
            seen.append(command)
            if command[:2] == ["docker", "cp"]:
                self.files(pathlib.Path(command[3]))
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as work, redirect_stdout(io.StringIO()):
            zipped = deploy.package({"digest": DIGEST, "commit": COMMIT}, ENV, run, pathlib.Path(work))
            self.assertTrue(zipped.exists())
        self.assertEqual([command[:3] for command in seen], [["docker", "pull", "--quiet"], ["docker", "create", "--name"], ["docker", "cp", "live-receiver-files:/app/lambda"], ["docker", "rm", "live-receiver-files"]])
        self.assertEqual(seen[0][3], f"ghcr.io/oplf-svg/webhook-platform@{DIGEST}")
        self.assertIsNone(deploy.package(None, ENV, self.fail, pathlib.Path("/tmp")))

    def test_the_signature_is_checked_with_every_condition(self):
        seen = []

        def run(command, **_):
            seen.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")

        with redirect_stdout(io.StringIO()):
            deploy.check_image({"digest": DIGEST, "commit": COMMIT}, ENV, run, pathlib.Path("/tmp"))
        self.assertEqual(seen, [[
            "gh", "attestation", "verify", f"oci://ghcr.io/oplf-svg/webhook-platform@{DIGEST}",
            "--repo", "oplf-svg/webhook-platform", "--signer-workflow", "oplf-svg/webhook-platform/.github/workflows/image.yml",
            "--source-ref", "refs/heads/main", "--source-digest", COMMIT,
        ]])


class Plans(unittest.TestCase):
    def test_creating_and_adjusting_is_shown_by_path(self):
        lines = deploy.changes(plan(
            ("aws_dynamodb_table.live", ["create"], None, {"name": "live"}),
            ('aws_lambda_function.live["one"]', ["update"], {"reserved_concurrent_executions": 0}, {"reserved_concurrent_executions": 5}),
        ))
        self.assertEqual(lines, ["create aws_dynamodb_table.live", 'update aws_lambda_function.live["one"]: reserved_concurrent_executions'])

    def test_nothing_that_holds_data_or_an_address_is_deleted_or_replaced(self):
        for address in ("aws_dynamodb_table.live", 'aws_lambda_function.live["one"]', 'aws_lambda_function_url.live["one"]', "aws_iam_role.function", "aws_cloudwatch_log_group.live"):
            for actions in (["delete"], ["delete", "create"], ["create", "delete"]):
                with self.subTest(address=address, actions=actions), self.assertRaises(deploy.Stop):
                    deploy.changes(plan((address, actions, {}, None)))
        self.assertEqual(deploy.changes(plan(('aws_ssm_document.stop["one"]', ["delete", "create"], {}, {}))), ['replace aws_ssm_document.stop["one"]'])

    def test_nothing_outside_the_stack(self):
        for address in ("aws_s3_bucket.other", 'aws_lambda_function.live["two"]', "aws_iam_role.other", "aws_budgets_budget.live_aws"):
            with self.subTest(address=address), self.assertRaises(deploy.Stop):
                deploy.changes(plan((address, ["create"], None, {})))

    def test_nothing_that_names_another_cloud(self):
        for value in ("https://ashy-bush-02adbbb10.8.azurestaticapps.net", "x.vault.azure.net", "x.postgres.database.azure.com", "https://x.run.app", "storage.googleapis.com"):
            with self.subTest(value=value), self.assertRaises(deploy.Stop) as said:
                deploy.changes(plan(('aws_lambda_function.live["one"]', ["create"], None, {"environment": [{"variables": {"X": value}}]})))
            self.assertIn("another cloud", str(said.exception))
        for part in ("prior_state", "configuration", "planned_values", "variables", "resource_drift", "output_changes"):
            with self.subTest(part=part), self.assertRaises(deploy.Stop):
                deploy.changes(plan(**{part: {"anything": {"value": "https://x.azurewebsites.net"}}}))

    def test_an_incomplete_plan_or_one_with_more_parts_stops(self):
        for wrong in (plan(complete=False), plan(errored=True), plan(deferred_changes=[])):
            with self.subTest(wrong=wrong), self.assertRaises(deploy.Stop):
                deploy.changes(wrong)

    def test_the_stack_lists_what_infra_declares(self):
        infra = "".join(path.read_text() for path in (deploy.LIVE / "infra").glob("*.tf"))
        declared = {f"{kind}.{name}" for kind, name in re.findall(r'^resource "([a-z_0-9]+)" "([a-z_]+)"', infra, re.M)}
        self.assertEqual(declared, {re.sub(r"\[.*\]$", "", address) for address in deploy.STACK})

    def test_apply_says_the_address(self):
        seen = []

        def run(command, **_):
            seen.append(command[2:])
            answer = {"address": {"value": "https://abc.lambda-url.eu-west-2.on.aws/"}} if command[2] == "output" else {}
            return subprocess.CompletedProcess(command, 0, json.dumps(answer), "")

        terraform = deploy.Terraform.__new__(deploy.Terraform)
        terraform.folder, terraform.work, terraform.run, terraform.env = deploy.LIVE / "infra", pathlib.Path("/w"), run, {}
        out = io.StringIO()
        with redirect_stdout(out):
            terraform.apply()
        self.assertEqual(seen, [["apply", "-no-color", "/w/tfplan"], ["output", "-no-color", "-json"]])
        self.assertIn("The function's address: https://abc.lambda-url.eu-west-2.on.aws/", out.getvalue())

    def test_the_mark_covers_the_settings_and_the_attempt(self):
        terraform = deploy.Terraform.__new__(deploy.Terraform)
        terraform.secret = "secret"
        one = terraform.mark(plan(), {"image": None}, ENV)
        self.assertNotEqual(one, terraform.mark(plan(), {"image": {"digest": DIGEST, "commit": COMMIT}}, ENV))
        self.assertNotEqual(one, terraform.mark(plan(), {"image": None}, ENV | {"GITHUB_RUN_ATTEMPT": "2"}))


class Switch(unittest.TestCase):
    def go(self, step, world):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            code = deploy.main([step], env=ENV, run=world.run, send=world.send, fetch=lambda path: None, sleep=lambda _: None)
        return code, out.getvalue()

    def test_stop_sets_the_concurrency_to_0_and_start_back(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"])
        code, out = self.go("stop", world)
        self.assertEqual((code, world.concurrency), (0, 0), out)
        self.assertIn("off: the address answers 429", out)
        code, out = self.go("start", world)
        self.assertEqual((code, world.concurrency), (0, 5), out)

    def test_stop_makes_the_same_change_as_the_automatic_stop(self):
        text = (deploy.LIVE / "infra/stop.tf").read_text()
        self.assertIn('inputs = { Service = "lambda", Api = "PutFunctionConcurrency", FunctionName = "live-receiver", ReservedConcurrentExecutions = 0 }', text)
        self.assertIn("reserved_concurrent_executions = local.live.on ? 5 : 0", (deploy.LIVE / "infra/main.tf").read_text())
        self.assertEqual((deploy.FUNCTION, deploy.CONCURRENCY), ("live-receiver", 5))

    def test_nothing_there_is_nothing_to_switch(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency=None)
        code, out = self.go("stop", world)
        self.assertEqual(code, 0, out)
        self.assertNotIn("put-function-concurrency", [command[2] for command in world.commands if len(command) > 2])

    def test_only_the_receivers_role_may_switch(self):
        for subject in (deploy.SUBJECTS["cloud-labs"]["plan"], deploy.SUBJECTS["cloud-labs"]["apply"], deploy.SUBJECTS["cloud-labs"]["destroy"], deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"].replace(":live-aws:", ":live:")):
            with self.subTest(subject=subject):
                world = World(subject)
                code, _ = self.go("stop", world)
                self.assertEqual((code, world.commands), (1, []))

    def test_broken_rules_on_github_stop_it_before_any_token(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"])
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: ["environment live-aws does not exist"]):
            self.assertEqual(deploy.main(["stop"], env=ENV, run=world.run, send=self.fail, fetch=lambda path: None), 1)
        self.assertEqual(world.commands, [])


class Apply(unittest.TestCase):
    def test_nobody_has_looked(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            self.assertEqual(deploy.main(["apply"], env=ENV, send=self.fail, fetch=lambda path: None), 1)
        self.assertIn("Nobody has looked", out.getvalue())

    def test_an_older_commit_is_not_deployed(self):
        def rules(path):
            return [{"sha": "c" * 40}] if "sha=main" in path else [{"sha": "d" * 40}]

        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            self.assertEqual(deploy.main(["apply"], env=ENV | {"FINGERPRINT": "f" * 64}, send=self.fail, fetch=rules), 1)
        self.assertIn("newer version", out.getvalue())

    def test_what_was_not_looked_at_is_not_applied(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"])
        terraform = mock.Mock()
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (None, terraform, plan(), "a" * 64)):
            code = deploy.main(["apply"], env=ENV | {"FINGERPRINT": "b" * 64}, run=world.run, send=world.send, fetch=lambda path: [{"sha": "c" * 40}])
        self.assertEqual(code, 1)
        self.assertIn("not what was looked at", out.getvalue())
        terraform.apply.assert_not_called()

    def test_each_step_has_its_identity(self):
        self.assertEqual(deploy.SUBJECT["look"], deploy.SUBJECTS["cloud-labs"]["plan"])
        self.assertEqual({deploy.SUBJECT[step] for step in ("apply", "stop", "start")}, {deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"]})
        self.assertTrue(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"].endswith(":environment:live-aws:ref:refs/heads/main"))


class Morning(unittest.TestCase):
    def look(self, the_plan):
        world = World(deploy.SUBJECTS["cloud-labs"]["plan"])
        out = io.StringIO()
        with tempfile.NamedTemporaryFile("r") as output, redirect_stdout(out), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (None, None, the_plan, "f" * 64)), \
                mock.patch.object(deploy, "check_image", lambda *a: None):
            code = deploy.main(["look"], env=ENV | {"GITHUB_EVENT_NAME": "schedule", "GITHUB_OUTPUT": output.name}, run=world.run, send=world.send, fetch=lambda path: None)
            written = pathlib.Path(output.name).read_text()
        return code, out.getvalue(), written

    def test_all_well_is_green_and_gives_no_fingerprint(self):
        self.assertEqual(self.look(plan())[0::2], (0, ""))

    def test_switched_off_or_changed_is_red(self):
        code, out, _ = self.look(plan(('aws_lambda_function.live["one"]', ["update"], {"reserved_concurrent_executions": 0}, {"reserved_concurrent_executions": 5})))
        self.assertEqual(code, 1)
        self.assertIn("not what main says", out)


class OneCloud(unittest.TestCase):
    """The owner's rule: no process goes from one cloud to another. This stack is AWS's alone."""

    def test_only_the_aws_site_may_read_live_json(self):
        main = (deploy.LIVE / "infra/main.tf").read_text()
        (origins,) = re.findall(r'(?m)^\s*PLATFORM_LIVE_ORIGINS\s*=\s*"([^"]*)"', main)
        places = json.loads((deploy.LIVE.parent / "site/packages/core/data/places.json").read_text())
        self.assertEqual(origins.split(","), [f"https://{places['aws']}"])
        for cloud, host in places.items():
            if cloud != "aws":
                self.assertNotIn(host, main)

    def test_nothing_of_the_stack_names_another_cloud(self):
        files = [path for path in deploy.LIVE.rglob("*") if path.is_file() and ".terraform" not in path.parts and path.suffix in (".tf", ".hcl", ".json", ".py", ".sh", ".yml", ".md")]
        files += [deploy.LIVE.parent / "bootstrap/aws/live.tf"]
        for path in files:
            text = path.read_text()
            if path.name == "test_deploy.py":
                text = text[: text.index("class Plans(")] + text[text.index("class Switch("):]
            if path.name == "deploy.py":
                text = text.replace(deploy.OTHER_CLOUD.pattern, "")
            with self.subTest(path=str(path.relative_to(deploy.LIVE.parent))):
                self.assertIsNone(deploy.OTHER_CLOUD.search(text))


if __name__ == "__main__":
    unittest.main()
