"""deploy.py of the AWS receiver against a pretended GitHub, AWS, docker and Terraform. Nothing real is called."""

import base64
import hashlib
import io
import json
import pathlib
import re
import subprocess
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stdout
from unittest import mock

import deploy
import once


# The real sender, and the real wait, for the tests of them alone.
REAL_POST = deploy.post
REAL_WAIT = deploy.after_the_other_runs


def setUpModule():
    """No test sends anything to a real receiver: one that forgets to pretend one is stopped here. And no other run is at work
    but where a test says so (OtherRuns)."""
    for patcher in (mock.patch.object(deploy, "post", side_effect=AssertionError("a test reached the real sender")),
                    mock.patch.object(deploy, "after_the_other_runs", lambda env, fetch, sleep: None)):
        patcher.start()
        unittest.addModuleCleanup(patcher.stop)


# Where a runner keeps a job's files. Each job's folder in it is removed at its end.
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


# The function's policy as Lambda gives it back for the two permissions of main.tf.
STATEMENTS = [
    {"Sid": "public-address", "Effect": "Allow", "Principal": "*", "Action": "lambda:InvokeFunctionUrl",
     "Condition": {"StringEquals": {"lambda:FunctionUrlAuthType": "NONE"}}},
    {"Sid": "through-the-public-address", "Effect": "Allow", "Principal": "*", "Action": "lambda:InvokeFunction",
     "Condition": {"Bool": {"lambda:InvokedViaFunctionUrl": "true"}}},
]
# And the two that Terraform's AWS provider adds by itself to a public address: the same rights under the console's names.
PROVIDER_STATEMENTS = [
    {**STATEMENTS[0], "Sid": "FunctionURLAllowPublicAccess"},
    {**STATEMENTS[1], "Sid": "FunctionURLAllowInvokeAction"},
]


FUNCTION_ARN = "arn:aws:lambda:eu-west-2:111122223333:function:live-receiver"
POINTER = {"AliasArn": f"{FUNCTION_ARN}:live", "Name": "live", "FunctionVersion": "3", "RevisionId": "r"}
# What the function is, as Lambda says it: the newest files and settings, which each published version keeps as they were.
MADE = {"CodeSha256": "new", "Role": "r", "Runtime": "dotnet10", "Handler": "h", "MemorySize": 256, "Timeout": 10, "Architectures": ["arm64"],
        "Environment": {"Variables": {"PLATFORM_LIVE_TABLE": "live"}}, "LoggingConfig": {"LogFormat": "JSON"}, "Version": "$LATEST", "RevisionId": "x"}
OLD_ADDRESS = {"FunctionArn": FUNCTION_ARN, "AuthType": "NONE"}
ADDRESSES = [{"FunctionArn": f"{FUNCTION_ARN}:live", "AuthType": "NONE"}]


def github(*runs, asked=None):
    """GitHub's list of runs, for lost.py: each (number, attempt) was made and over two hours ago."""
    then = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 7200))

    def fetch(path):
        if asked is not None:
            asked.append(path)
        if "/actions/runs?" not in path:
            return None
        first, last = path.split("created=")[1].split("&")[0].split("..")
        those = [{"id": number, "run_attempt": attempt, "status": "completed", "conclusion": "success", "created_at": then, "updated_at": then,
                  "head_repository": {"full_name": "oplf-svg/cloud-labs"}} for number, attempt in runs if first <= then[:10] <= last]
        return {"total_count": len(those), "workflow_runs": those}
    return fetch


class World:
    """GitHub's token, and the aws command: the role's keys and the function's concurrency."""

    def __init__(self, subject, concurrency=5, calls=0, statements=None, mappings=(), targets=1, off_after_arming=False,
                 pointers=(POINTER,), addresses=tuple(ADDRESSES), versions=("$LATEST", "2", "3"), policies=None, answers=None, publishes=True):
        self.subject, self.concurrency, self.commands = subject, concurrency, []
        # calls: one number for every window, or a number per window in seconds.
        self.calls = calls if isinstance(calls, dict) else {300: calls, 86400: calls}
        self.statements = STATEMENTS if statements is None else statements
        self.mappings, self.targets, self.off_after_arming = mappings, targets, off_after_arming
        # policies: the statements of a version or the pointer. The pointer's are the function's own unless named; a version has none.
        # answers: what the version that the pointer stands on differs in from the newest files and settings.
        self.answers, self.publishes = MADE | {"Version": "3", "RevisionId": "y"} | (answers or {}), publishes
        self.pointers, self.addresses, self.versions, self.policies = pointers, addresses, versions, {"live": self.statements} | (policies or {})

    def send(self, method, url, headers=None, body=None):
        return 200, {}, json.dumps({"value": jwt(self.subject)}).encode()

    def run(self, command, env=None, **_):
        self.commands.append(command)
        answer = {}
        if command[1:3] == ["sts", "assume-role-with-web-identity"]:
            answer = {"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}}
        elif command[1:3] == ["lambda", "get-function"]:
            if self.concurrency is None:
                return subprocess.CompletedProcess(command, 254, "", "An error occurred (ResourceNotFoundException) when calling")
            # AWS leaves Concurrency out when nothing is reserved.
            answer = {"Configuration": {}} | ({} if self.concurrency == "none" else {"Concurrency": {"ReservedConcurrentExecutions": self.concurrency}})
        elif command[1:3] == ["cloudwatch", "get-metric-statistics"]:
            answer = {"Datapoints": [{"Sum": float(self.calls[int(command[command.index("--period") + 1])])}]}
        elif command[1:3] == ["lambda", "get-policy"]:
            of = self.policies.get(command[command.index("--qualifier") + 1]) if "--qualifier" in command else self.statements
            if of is None:
                return subprocess.CompletedProcess(command, 254, "", "An error occurred (ResourceNotFoundException) when calling")
            answer = {"Policy": json.dumps({"Statement": of})}
        elif command[1:3] in (["lambda", "list-aliases"], ["lambda", "list-function-url-configs"], ["lambda", "list-versions-by-function"]):
            if self.concurrency is None:
                return subprocess.CompletedProcess(command, 254, "", "An error occurred (ResourceNotFoundException) when calling")
            answer = {"list-aliases": {"Aliases": list(self.pointers)}, "list-function-url-configs": {"FunctionUrlConfigs": list(self.addresses)},
                      "list-versions-by-function": {"Versions": [{"Version": version, "FunctionArn": f"{FUNCTION_ARN}:{version}"} for version in self.versions]}}[command[2]]
        elif command[1:3] == ["lambda", "get-function-configuration"]:
            if self.concurrency is None or "--qualifier" in command and not self.pointers:
                return subprocess.CompletedProcess(command, 254, "", "An error occurred (ResourceNotFoundException) when calling")
            answer = self.answers if "--qualifier" in command else MADE
        elif command[1:3] == ["lambda", "get-alias"]:
            if self.concurrency is None or not self.pointers:
                return subprocess.CompletedProcess(command, 254, "", "An error occurred (ResourceNotFoundException) when calling")
            answer = self.pointers[0]
        elif command[1:3] == ["lambda", "publish-version"]:
            if self.concurrency is None or not self.publishes:
                return subprocess.CompletedProcess(command, 254, "", "An error occurred (ResourceNotFoundException) when calling")
            # As Lambda does: a new number only if something differs from the newest published version.
            behind = any(self.answers[name] != MADE[name] for name in MADE if name not in ("Version", "RevisionId")) or not self.pointers[0]["FunctionVersion"].isdigit()
            answer = {"Version": "4" if behind else max("3", self.pointers[0]["FunctionVersion"])}
        elif command[1:3] == ["lambda", "update-alias"]:
            version = command[command.index("--function-version") + 1]
            words = {"Description": command[command.index("--description") + 1]} if "--description" in command else {}
            if "--revision-id" in command and command[command.index("--revision-id") + 1] != self.pointers[0]["RevisionId"]:
                return subprocess.CompletedProcess(command, 254, "", "An error occurred (PreconditionFailedException) when calling")
            if version != self.pointers[0]["FunctionVersion"]:
                self.answers = MADE | {"Version": version}
            self.pointers = [{**self.pointers[0], "FunctionVersion": version, "RevisionId": self.pointers[0]["RevisionId"] + "'"} | words]
            answer = self.pointers[0]
        elif command[1:3] == ["lambda", "list-event-source-mappings"]:
            if isinstance(self.mappings, dict):
                return subprocess.CompletedProcess(command, 0, json.dumps({"EventSourceMappings": self.mappings.get(command[command.index("--function-name") + 1], [])}), "")
            if self.mappings is None:
                return subprocess.CompletedProcess(command, 254, "", "An error occurred (ResourceNotFoundException) when calling")
            answer = {"EventSourceMappings": list(self.mappings)}
        elif command[1:3] == ["events", "list-targets-by-rule"]:
            rule = command[command.index("--rule") + 1]
            count = self.targets.get(rule, 1) if isinstance(self.targets, dict) else self.targets
            answer = {"Targets": [{"Id": str(n)} for n in range(count)]}
        elif command[1:3] == ["lambda", "put-function-concurrency"]:
            self.concurrency = int(command[command.index("--reserved-concurrent-executions") + 1])
        elif command[1:3] == ["cloudwatch", "set-alarm-state"]:
            assert command[command.index("--state-value") + 1] == "OK"
            if self.off_after_arming:
                self.concurrency = 0
        return subprocess.CompletedProcess(command, 0, json.dumps(answer), "")


class Settings(unittest.TestCase):
    def read(self, value):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "live-aws.json"
            path.write_text(json.dumps(value) if not isinstance(value, str) else value)
            return deploy.read_settings(path)

    def test_the_one_in_the_repo_is_read(self):
        # Its values change with the release (the image, then on), so only that it is one that a deploy takes.
        self.assertEqual(set(deploy.read_settings()) - {"rehearsal"}, {"image", "on", "stop_after_requests_in_5_minutes", "stop_after_requests_in_a_day"})

    def test_a_rehearsal_names_its_number_and_the_image_that_is_live(self):
        good = {"image": {"digest": DIGEST, "commit": COMMIT}, "on": True, "stop_after_requests_in_5_minutes": 50000, "stop_after_requests_in_a_day": 300000}
        right = good | {"rehearsal": {"number": 1, "digest": DIGEST}}
        self.assertEqual(self.read(right), right)
        # One that does not fit stops the look and the deploy, never the steps stop and start: see only_a_rehearsal.
        for stale in ({"image": {"digest": "sha256:" + "9" * 64, "commit": COMMIT}}, {"on": False}):
            self.assertEqual(self.read(right | stale), right | stale)
        self.assertEqual(self.read(right | {"rehearsal": right["rehearsal"] | {"fails": "deploy"}})["rehearsal"]["fails"], "deploy")
        for wrong in ({"rehearsal": None}, {"rehearsal": True}, {"rehearsal": 1},
                      *({"rehearsal": right["rehearsal"] | {"fails": other}} for other in (None, True, "", "arrived", "undo", ["deploy"])),
                      *({"rehearsal": right["rehearsal"] | more} for more in ({"number": 0}, {"number": True}, {"number": "1"}, {"number": 1000}, {"digest": None}, {"why": "x"}))):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(deploy.Stop, "rehearsal"):
                self.read(right | wrong)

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

    def portable(self, folder):
        self.files(folder)
        (folder / "Platform.Lambda.runtimeconfig.json").write_text(json.dumps({"runtimeOptions": {"tfm": "net10.0", "framework": {"name": "NETCore.App", "version": "10.0.0"}}}))
        return folder

    def test_the_files_run_on_arm64_whatever_the_image_is_built_for(self):
        # The image is built for one platform; the function runs on arm64, on Lambda's own .NET.
        self.assertIn('architectures                  = ["arm64"]', (deploy.LIVE / "infra/main.tf").read_text())
        self.assertIn('runtime                        = "dotnet10"', (deploy.LIVE / "infra/main.tf").read_text())
        self.assertNotIn("--platform", (deploy.LIVE / "deploy/deploy.py").read_text())
        with tempfile.TemporaryDirectory() as folder:
            deploy.any_processor(self.portable(pathlib.Path(folder) / "ok"))
            # What a build for one processor brings along.
            native = {
                "libe_sqlite3.so": b"anything",
                "runtimes/linux-x64/native/libz.dll": b"anything",
                "lib/a.dylib": b"anything",
                "bootstrap": b"\x7fELF\x02\x01\x01",
                "Platform.Lambda": b"\x7fELF",
            }
            for name, content in native.items():
                with self.subTest(name=name):
                    files = self.portable(pathlib.Path(folder) / name.replace("/", "_"))
                    (files / name).parent.mkdir(parents=True, exist_ok=True)
                    (files / name).write_bytes(content)
                    with self.assertRaises(deploy.Stop):
                        deploy.any_processor(files)
            configs = {
                "self-contained": {"runtimeOptions": {"tfm": "net10.0", "includedFrameworks": [{"name": "NETCore.App", "version": "10.0.0"}]}},
                "no framework": {"runtimeOptions": {"tfm": "net10.0"}},
                "not JSON": "{",
                "no options": {},
            }
            for name, config in configs.items():
                with self.subTest(config=name):
                    files = self.portable(pathlib.Path(folder) / name.replace(" ", "_"))
                    (files / "Platform.Lambda.runtimeconfig.json").write_text(config if isinstance(config, str) else json.dumps(config))
                    with self.assertRaises(deploy.Stop):
                        deploy.any_processor(files)
            for name in ("none", "two"):
                with self.subTest(configs=name):
                    files = self.portable(pathlib.Path(folder) / name)
                    if name == "none":
                        (files / "Platform.Lambda.runtimeconfig.json").unlink()
                    else:
                        (files / "Other.runtimeconfig.json").write_text((files / "Platform.Lambda.runtimeconfig.json").read_text())
                    with self.assertRaises(deploy.Stop):
                        deploy.any_processor(files)

    def test_the_files_come_out_of_the_image_by_its_fingerprint(self):
        seen = []

        def run(command, **_):
            seen.append(command)
            if command[:2] == ["docker", "cp"]:
                self.portable(pathlib.Path(command[3]))
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as work, redirect_stdout(io.StringIO()):
            zipped = deploy.package({"digest": DIGEST, "commit": COMMIT}, ENV, run, pathlib.Path(work))
            self.assertTrue(zipped.exists())
        reference = f"ghcr.io/oplf-svg/webhook-platform@{DIGEST}"
        self.assertEqual(seen, [
            ["docker", "pull", "--quiet", reference],
            ["docker", "create", "--name", "live-receiver-files", reference],
            ["docker", "cp", "live-receiver-files:/app/lambda", str(pathlib.Path(work) / "lambda")],
            ["docker", "rm", "live-receiver-files"],
        ])

        # Files for one processor never reach the zip.
        def native(command, **_):
            if command[:2] == ["docker", "cp"]:
                (self.portable(pathlib.Path(command[3])) / "libnative.so").write_bytes(b"\x7fELF")
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as work, self.assertRaises(deploy.Stop):
            deploy.package({"digest": DIGEST, "commit": COMMIT}, ENV, native, pathlib.Path(work))
        self.assertFalse((pathlib.Path(work) / "live-receiver.zip").exists())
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
        for address in ("aws_dynamodb_table.live", 'aws_lambda_function.live["one"]', 'aws_lambda_function_url.alias["one"]', 'aws_lambda_alias.live["one"]', "aws_iam_role.function", "aws_cloudwatch_log_group.live"):
            for actions in (["delete"], ["delete", "create"], ["create", "delete"]):
                with self.subTest(address=address, actions=actions), self.assertRaises(deploy.Stop):
                    deploy.changes(plan((address, actions, {}, None)))
        self.assertEqual(deploy.changes(plan(('aws_ssm_document.stop["one"]', ["delete", "create"], {}, {}))), ['replace aws_ssm_document.stop["one"]'])

    def test_the_old_address_may_go_while_the_new_one_stays(self):
        old = [(address, ["delete"], {}, None) for address in sorted(deploy.OLD_ADDRESS)]
        self.assertEqual(len(old), 3)
        self.assertEqual(deploy.changes(plan(*old)), [f"delete {address}" for address, *_ in old])
        # What is left of it after a deploy that stopped halfway.
        self.assertEqual(deploy.changes(plan(old[2])), [f"delete {old[2][0]}"])
        for address in sorted(deploy.NEW_ADDRESS):
            for actions in (["create"], ["update"], ["delete", "create"]):
                with self.subTest(address=address, actions=actions), self.assertRaises(deploy.Stop):
                    deploy.changes(plan(*old, (address, actions, {}, {})))
        for address in sorted(deploy.OLD_ADDRESS):
            for actions in (["create"], ["update"], ["delete", "create"], ["create", "delete"]):
                with self.subTest(address=address, actions=actions), self.assertRaises(deploy.Stop):
                    deploy.changes(plan((address, actions, {}, {})))
        with self.assertRaisesRegex(deploy.Stop, "another cloud"):
            deploy.changes(plan((old[0][0], ["delete"], {"x": "https://x.run.app"}, None)))

    def test_a_second_change_of_the_same_address_hides_nothing(self):
        # Terraform lists what a half-done replacement left (a deposed object) under the same address, as an entry of its own.
        one = 'aws_lambda_function.live["one"]'
        update, delete = (one, ["update"], {"timeout": 1}, {"timeout": 2}), (one, ["delete"], {}, None)
        for order in ((update, delete), (delete, update)):
            with self.subTest(first=order[0][1]), self.assertRaisesRegex(deploy.Stop, "would be deleted or replaced"):
                deploy.changes(plan(*order))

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

    def test_no_role_or_right_in_the_stack(self):
        text = "".join(path.read_text() for path in (deploy.LIVE / "infra").glob("*.tf"))
        self.assertNotRegex(text, r'(?m)^(resource|data) "aws_iam_')
        self.assertFalse([address for address in deploy.STACK if address.startswith("aws_iam_")])
        with self.assertRaises(deploy.Stop):
            deploy.changes(plan(('aws_iam_role_policy.function', ["update"], {"policy": "a"}, {"policy": "b"})))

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


ON = {"image": {"digest": DIGEST, "commit": COMMIT}, "on": True, "stop_after_requests_in_5_minutes": 50000, "stop_after_requests_in_a_day": 300000}


class Switch(unittest.TestCase):
    def go(self, step, world, settings=ON):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "read_settings", lambda: settings):
            code = deploy.main([step], env=ENV, run=world.run, send=world.send, fetch=lambda path: None, sleep=lambda _: None, now=lambda: 1_800_000_000)
        return code, out.getvalue()

    def test_start_only_while_live_aws_json_says_on(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency=0)
        code, out = self.go("start", world, settings=ON | {"on": False})
        self.assertEqual((code, world.commands, world.concurrency), (1, [], 0))
        self.assertIn("says on false", out)

    def test_start_switches_on_then_arms_the_automatic_stop_again(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency=0)
        code, out = self.go("start", world)
        self.assertEqual((code, world.concurrency), (0, 5), out)
        armed = [c[c.index("--alarm-name") + 1] for c in world.commands if c[2] == "set-alarm-state"]
        self.assertEqual(armed, ["live-requests-five-minutes", "live-requests-day"])
        self.assertEqual(sorted(armed), sorted(deploy.ALARMS))
        order = [c[2] for c in world.commands]
        # Armed after the switch: an alarm that turns in between would else find the function at 0, and leave it on, unarmed.
        self.assertGreater(min(i for i, c in enumerate(order) if c == "set-alarm-state"), order.index("put-function-concurrency"))
        self.assertIn("armed again", out)
        self.assertIn("after a minute and a half: on, at most 5 at once", out)

    def test_start_waits_while_the_old_calls_would_stop_it_again(self):
        # Each window by its own count: the last five minutes against their limit, the last day against its own.
        for calls, code in (({300: 0, 86400: 300_001}, 1), ({300: 0, 86400: 300_000}, 0), ({300: 50_001, 86400: 50_001}, 1), ({300: 50_000, 86400: 50_000}, 0)):
            with self.subTest(calls=calls):
                world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency=0, calls=calls)
                result, out = self.go("start", world)
                self.assertEqual((result, world.concurrency), (code, 0 if code else 5), out)
        asked = [c for c in world.commands if c[2] == "get-metric-statistics"]
        self.assertEqual([c[c.index("--period") + 1] for c in asked], ["300", "86400"])
        # Each window reaches back exactly as far as its period, up to now.
        for command, seconds in zip(asked, (300, 86400)):
            start, end = command[command.index("--start-time") + 1], command[command.index("--end-time") + 1]
            self.assertEqual((end, start), (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1_800_000_000)), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1_800_000_000 - seconds))))

    def test_start_is_red_when_it_is_off_again(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency=0, off_after_arming=True)
        code, out = self.go("start", world)
        self.assertEqual((code, world.concurrency), (1, 0), out)
        self.assertIn("It is not on", out)

    def test_nothing_reserved_is_switched_too(self):
        for step, wanted in (("stop", 0), ("start", 5)):
            with self.subTest(step=step):
                world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency="none")
                code, out = self.go(step, world)
                self.assertEqual((code, world.concurrency), (0, wanted), out)

    def test_the_alarms_are_the_ones_infra_makes(self):
        text = (deploy.LIVE / "infra/stop.tf").read_text()
        self.assertIn('alarm_name          = "live-requests-${each.key}"', text)
        self.assertEqual(set(re.findall(r"(?m)^    ([a-z-]+) += \{ period", text)), {name.removeprefix("live-requests-") for name in deploy.ALARMS})

    def test_stop_leaves_the_alarms(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"])
        self.assertEqual(self.go("stop", world)[0], 0)
        self.assertNotIn("set-alarm-state", [c[2] for c in world.commands])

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

    def test_the_first_word_is_that_it_has_begun(self):
        # Also when all else fails. A look, which nobody approves, does not say it.
        for step, said in (("apply", "began=2\n"), ("look", ""), ("stop", ""), ("start", "")):
            with self.subTest(step), tempfile.NamedTemporaryFile("r+") as output, redirect_stdout(io.StringIO()), mock.patch.object(deploy, "read_settings", side_effect=deploy.Stop("x")):
                self.assertEqual(deploy.main([step], env=ENV | {"GITHUB_OUTPUT": output.name, "GITHUB_RUN_ATTEMPT": "2"}), 1)
                self.assertEqual(output.read(), said)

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

    def test_what_was_undone_is_refused_until_main_says_something_else(self):
        undone = {**POINTER, "FunctionVersion": "2", "Description": "Run 5 moved it from 2 to 3, and undid that."}
        alias = lambda known: {"address": 'aws_lambda_alias.live["one"]', "change": {"actions": ["update"], "before": {"function_version": "2"},
                               "after": {"function_version": "3"} if known else {}, "after_unknown": {} if known else {"function_version": True}}}
        def refused(pointer, change, **answers):
            try:
                deploy.refuse_what_was_undone(found_or_none(World("x", pointers=[pointer] if pointer else [], **answers)), {"resource_changes": [change] if change else []})
            except deploy.Stop as stop:
                return str(stop)
        # The same files and settings, whatever else the plan changes.
        for change in (alias(known=True), None, {"address": "aws_dynamodb_table.live", "change": {"actions": ["update"], "after_unknown": {"function_version": True}}}):
            self.assertRegex(refused(undone, change), "^What main says was undone: run 5 brought version 3, and went back to 2")
        # New files or settings: the pointer's next version has no number yet. Or a deploy brought them, and stopped before it moved it.
        self.assertIsNone(refused(undone, alias(known=False)))
        self.assertIsNone(refused(undone, alias(known=True), answers={"CodeSha256": "bad"}))
        # One of the two cannot be read: they cannot be told apart, so nothing goes on.
        for gone in ("$LATEST", "3"):
            def aws(service, operation, *rest, missing=(), gone=gone):
                version = rest[rest.index("--qualifier") + 1] if "--qualifier" in rest else "$LATEST"
                if operation == "get-function-configuration":
                    return None if version == gone else {"CodeSha256": version}
                return {"Aliases": [undone]}
            with self.assertRaisesRegex(deploy.Stop, "What main says was undone"):
                deploy.refuse_what_was_undone(aws, {"resource_changes": []})
        # Nothing was undone.
        for pointer in (None, POINTER, POINTER | {"Description": ""}, POINTER | {"Description": deploy.FIRST_NOTE}, POINTER | {"Description": "Run 5 moved it from 2 to 3."}):
            self.assertIsNone(refused(pointer, alias(known=True)))
        self.assertIn("not one that a deploy or the undo writes", refused(POINTER | {"Description": "Run 5 moved it from 2 to 3, and undid that. "}, None))
        # Terraform leaves the note alone, or every plan would wipe out what the undo wrote.
        pointer = (deploy.LIVE / "infra/main.tf").read_text().partition('resource "aws_lambda_alias" "live" {')[2].partition("\n}\n")[0]
        self.assertIn("  lifecycle {\n    ignore_changes = [description]\n  }", pointer)
        # What Terraform writes at the start is what counts as no note.
        self.assertIn(f'description      = "{deploy.FIRST_NOTE}"', (deploy.LIVE / "infra/main.tf").read_text())

    def test_every_look_and_deploy_asks_whether_it_was_undone(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], pointers=[{**POINTER, "FunctionVersion": "2", "Description": "Run 5 moved it from 2 to 3, and undid that."}])
        terraform = mock.Mock()
        terraform.return_value.plan.return_value = plan()
        with redirect_stdout(io.StringIO()), mock.patch.object(deploy, "Terraform", terraform), mock.patch.object(deploy, "package", lambda *a: "zip"), \
                mock.patch.object(deploy, "sign_in_to_aws", lambda *a: ({}, found_or_none(world))):
            for lock in (True, False):
                with self.assertRaisesRegex(deploy.Stop, "What main says was undone"):
                    deploy.prepare("t", ENV, None, None, ON, lock)

    def test_every_look_and_deploy_of_a_push_asks_whether_it_was_switched_off(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency=0)
        terraform = mock.Mock()
        terraform.return_value.plan.return_value = plan()
        with mock.patch.object(deploy, "sign_in_to_aws", lambda *a: ({}, found_or_none(world))), mock.patch.object(deploy, "package", lambda *a: None), \
                mock.patch.object(deploy, "Terraform", terraform), redirect_stdout(io.StringIO()):
            for lock in (True, False):
                with self.assertRaisesRegex(deploy.Stop, "the receiver is switched off"):
                    deploy.prepare("t", ENV | {"GITHUB_EVENT_NAME": "push"}, None, None, ON, lock)

    def test_the_look_says_that_a_rehearsal_is_what_gets_approved(self):
        terraform = mock.Mock()
        one = ON | {"image": {"digest": DIGEST, "commit": COMMIT}, "rehearsal": {"number": 1, "digest": DIGEST}}
        for settings, said, planned in ((ON, False, plan()), (one, True, self.ordered())):
            out = io.StringIO()
            terraform.return_value.plan.return_value = planned
            with redirect_stdout(out), mock.patch.object(deploy, "Terraform", terraform), mock.patch.object(deploy, "package", lambda *a: "zip"), \
                    mock.patch.object(deploy, "sign_in_to_aws", lambda *a: ({}, found_or_none(World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"])))):
                deploy.prepare("t", ENV, None, None, settings, False)
                if said:
                    terraform.return_value.plan.return_value = plan()
                    with self.assertRaisesRegex(deploy.Stop, "rehearsal"):
                        deploy.prepare("t", ENV, None, None, settings, True)
            self.assertEqual(bool(re.search(r"(?m)^This is rehearsal 1 of the undo: ", out.getvalue())), said)

    def test_the_look_says_which_part_of_a_rehearsal_will_be_red(self):
        one = {"number": 2, "digest": DIGEST}
        for ordered, said, other in ((one, "takes what GitHub sends for missing", "stops on purpose"), (one | {"fails": "deploy"}, "stops on purpose", "for missing")):
            out, terraform = io.StringIO(), mock.Mock()
            terraform.return_value.plan.return_value = self.ordered()
            with redirect_stdout(out), mock.patch.object(deploy, "Terraform", terraform), mock.patch.object(deploy, "package", lambda *a: "zip"), \
                    mock.patch.object(deploy, "sign_in_to_aws", lambda *a: ({}, found_or_none(World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"])))):
                deploy.prepare("t", ENV, None, None, ON | {"image": {"digest": DIGEST, "commit": COMMIT}, "rehearsal": ordered}, False)
            self.assertRegex(out.getvalue(), rf"(?m)^This is rehearsal 2 of the undo: .*{said}")
            self.assertNotIn(other, out.getvalue())

    @staticmethod
    def ordered(function={}, version={"function_version": True}, more=()):
        """The plan of a rehearsal as Terraform makes it: one setting more, and the pointer to a version that is not known yet."""
        was = {"memory_size": 256, "source_code_hash": "a", "environment": [{"variables": {"A": "1"}}], "version": "1"}
        will = {"memory_size": 256, "source_code_hash": "a", "environment": [{"variables": {"A": "1", "REHEARSAL": "1"}}]} | function
        made = plan(('aws_lambda_alias.live["one"]', ["update"], {"function_version": "1"}, {}), ('aws_lambda_function.live["one"]', ["update"], was, will), *more)
        made["resource_changes"][0]["change"]["after_unknown"] = version
        made["resource_changes"][1]["change"]["after_unknown"] = {"version": True}
        return made

    def test_a_rehearsal_comes_alone_and_once(self):
        one = ON | {"image": {"digest": DIGEST, "commit": COMMIT}, "rehearsal": {"number": 1, "digest": DIGEST}}
        deploy.only_a_rehearsal(self.ordered(), one)
        deploy.only_a_rehearsal(plan(), ON)
        # A pointer that stays where it is gives the undo nothing to take back.
        alone = self.ordered()
        del alone["resource_changes"][0]
        with self.assertRaisesRegex(deploy.Stop, "rehearsal"):
            deploy.only_a_rehearsal(alone, one)
        # Anything real beside it would be taken back for nothing: also when it was forgotten in the file and another change follows.
        for wrong, settings in ((plan(), one), (self.ordered({"memory_size": 512}), one), (self.ordered({"source_code_hash": "b"}), one),
                                (self.ordered({"environment": [{"variables": {"A": "2", "REHEARSAL": "1"}}]}), one),
                                (self.ordered({"environment": [{"variables": {"A": "1"}}], "memory_size": 512}), one),
                                (self.ordered(more=[("aws_dynamodb_table.live", ["update"], {"a": 1}, {"a": 2})]), one),
                                (self.ordered(), one | {"on": False}), (self.ordered(), one | {"image": {"digest": "sha256:" + "9" * 64, "commit": COMMIT}})):
            with self.assertRaisesRegex(deploy.Stop, "rehearsal"):
                deploy.only_a_rehearsal(wrong, settings)

    def test_a_deploy_that_switches_on_waits_like_a_start(self):
        for standing, calls, code in ((0, 300_001, 1), (0, 0, 0), (5, 300_001, 0)):
            with self.subTest(standing=standing, calls=calls):
                world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency=standing, calls={300: 0, 86400: calls})
                aws = found_or_none(world)
                terraform = mock.Mock()
                terraform.apply.side_effect = lambda: setattr(world, "concurrency", 5) or URL  # As the real apply leaves it.
                out = io.StringIO()
                with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                        mock.patch.object(deploy, "read_settings", lambda: ON), mock.patch.object(deploy, "check_image", lambda *a: None), \
                        mock.patch.object(deploy, "sign_in_with_github", lambda *a: "token"), \
                        mock.patch.object(deploy, "prepare", lambda *a, **k: (aws, terraform, plan(), "a" * 64)):
                    result = deploy.main(["apply"], env=ENV | {"FINGERPRINT": "a" * 64}, fetch=lambda path: [{"sha": "c" * 40}], now=lambda: 1_800_000_000,
                                         deliver=Receiver(), sleep=lambda _: None)
                self.assertEqual(result, code, out.getvalue())
                self.assertEqual(terraform.apply.called, not code)

    def test_an_apply_that_is_on_arms_the_stop_again(self):
        for on, armed in ((True, 2), (False, 0)):
            with self.subTest(on=on):
                calls = []
                world = World("x")
                terraform = mock.Mock()
                terraform.apply.return_value = URL
                out = io.StringIO()
                with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                        mock.patch.object(deploy, "read_settings", lambda: ON | {"on": on}), \
                        mock.patch.object(deploy, "check_image", lambda *a: None), \
                        mock.patch.object(deploy, "sign_in_with_github", lambda *a: "token"), \
                        mock.patch.object(deploy, "prepare", lambda *a, **k: (lambda *c, **o: calls.append(c) or found_or_none(world)(*c), terraform, plan(), "a" * 64)):
                    code = deploy.main(["apply"], env=ENV | {"FINGERPRINT": "a" * 64}, fetch=lambda path: [{"sha": "c" * 40}], deliver=Receiver(), sleep=lambda _: None)
                self.assertEqual(code, 0, out.getvalue())
                terraform.apply.assert_called_once()
                self.assertEqual(len([c for c in calls if c[:2] == ("cloudwatch", "set-alarm-state")]), armed)

    def test_each_step_has_its_identity(self):
        self.assertEqual(deploy.SUBJECT["look"], deploy.SUBJECTS["cloud-labs"]["plan"])
        self.assertEqual({deploy.SUBJECT[step] for step in ("apply", "stop", "start")}, {deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"]})
        self.assertTrue(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"].endswith(":environment:live-aws:ref:refs/heads/main"))


URL = "https://abcdefghijklmnopqrstuvwxyz012345.lambda-url.eu-west-2.on.aws/"


def found_or_none(world):
    """The aws command of deploy.py, without its keys: None where AWS knows nothing of that name."""
    def aws(*arguments, **_):
        done = world.run(["aws", *arguments])
        return None if done.returncode else json.loads(done.stdout or "{}")
    return aws


class Receiver:
    """A pretended receiver: by default it answers as webhook-platform's does. answers: a list per request kind, taken in turn,
    of (status, body) or None for no answer."""

    def __init__(self, signed=None, unsigned=None):
        self.seen = []
        self.answers = {True: list(signed or [(401, b'{"result":"refused"}')]), False: list(unsigned or [(400, b'{"result":"malformed"}')])}

    def __call__(self, url, body, headers):
        self.seen.append((url, body, dict(headers)))
        queue = self.answers["X-Hub-Signature-256" in headers]
        return queue.pop(0) if len(queue) > 1 else queue[0]


class Stranger(unittest.TestCase):
    """The site's spec of the lines a receiver's deploy prints after asking its receiver as a stranger."""

    def ask(self, receiver, state=5, address=URL):
        naps = []
        out = io.StringIO()
        with redirect_stdout(out):
            right = deploy.ask_as_stranger(address, state, receiver, naps.append)
        return right, out.getvalue(), naps

    def test_a_receiver_that_answers_right(self):
        receiver = Receiver()
        right, out, naps = self.ask(receiver)
        self.assertTrue(right)
        self.assertEqual(out, "The receiver, asked as a stranger:\n"
                              "ok   a delivery with a wrong signature: refused\n"
                              "ok   a delivery without a signature: malformed\n")
        self.assertEqual(naps, [])
        self.assertEqual([url for url, _, _ in receiver.seen], [URL + "hooks/github-cloud-labs"] * 2)

    def test_the_two_deliveries_are_well_formed_and_signed_by_nobody(self):
        receiver = Receiver()
        self.ask(receiver)
        self.ask(receiver)
        (_, body, wrong), (_, same, unsigned), (_, _, again), _ = receiver.seen
        self.assertEqual(body, same)
        event = json.loads(body)
        self.assertEqual((event["repository"]["full_name"], event["workflow_run"]["id"]), ("oplf-svg/cloud-labs", 1))
        for headers in (wrong, unsigned):
            self.assertEqual((headers["Content-Type"], headers["X-GitHub-Event"]), ("application/json", "workflow_run"))
            self.assertRegex(headers["X-GitHub-Delivery"], r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
        self.assertRegex(wrong["X-Hub-Signature-256"], r"\Asha256=[0-9a-f]{64}\Z")
        self.assertNotIn("X-Hub-Signature-256", unsigned)
        # A key made in each run and thrown away: never the same twice, and not one anybody could know.
        self.assertNotEqual(wrong["X-Hub-Signature-256"], again["X-Hub-Signature-256"])
        self.assertNotEqual(wrong["X-GitHub-Delivery"], unsigned["X-GitHub-Delivery"])
        for known in (b"", *(value.encode() for value in ENV.values())):
            self.assertNotEqual(wrong["X-Hub-Signature-256"][7:], deploy.hmac.new(known, body, "sha256").hexdigest())

    def test_a_receiver_that_takes_what_nobody_signed_is_red(self):
        right, out, _ = self.ask(Receiver(signed=[(202, b'{"result":"stored"}')], unsigned=[(202, b'{"result":"stored"}')]))
        self.assertFalse(right)
        self.assertEqual(out, "The receiver, asked as a stranger:\n"
                              "FAIL a delivery with a wrong signature: HTTP 202, should be refused\n"
                              "FAIL a delivery without a signature: HTTP 202, should be malformed\n")

    def test_the_right_status_with_another_body(self):
        for body in (b'{"result":"malformed"}', b'{"result":"refused","more":1}', b"refused", b"", b"[]", b'{"result":"refused"} x'):
            with self.subTest(body=body):
                right, out, _ = self.ask(Receiver(signed=[(401, body)]))
                self.assertFalse(right)
                self.assertIn("FAIL a delivery with a wrong signature: HTTP 401, another answer, should be refused\n", out)
                self.assertIn("ok   a delivery without a signature: malformed\n", out)
        # Any spacing is the same answer.
        self.assertTrue(self.ask(Receiver(signed=[(401, b'{ "result" : "refused" }\n')]))[0])

    def test_one_line_fails_the_other_is_still_asked_and_printed(self):
        right, out, _ = self.ask(Receiver(unsigned=[(401, b'{"result":"refused"}')]))
        self.assertFalse(right)
        self.assertEqual(out.splitlines()[1:], ["ok   a delivery with a wrong signature: refused",
                                                "FAIL a delivery without a signature: HTTP 401, should be malformed"])

    def test_a_waking_function_is_asked_again_ten_seconds_apart(self):
        receiver = Receiver(signed=[None, (503, b""), (502, b""), (401, b'{"result":"refused"}')])
        right, out, naps = self.ask(receiver)
        self.assertTrue(right, out)
        self.assertEqual(naps, [10, 10, 10])
        self.assertEqual(len(receiver.seen), 5)

    def test_six_tries_without_an_answer(self):
        receiver = Receiver(signed=[None], unsigned=[(504, b"")])
        right, out, naps = self.ask(receiver)
        self.assertFalse(right)
        self.assertIn("FAIL a delivery with a wrong signature: no answer, should be refused\n", out)
        # The last answer was one, only a waking one: said as its status.
        self.assertIn("FAIL a delivery without a signature: HTTP 504, should be malformed\n", out)
        self.assertEqual((len(receiver.seen), naps), (12, [10] * 10))

    def test_no_answer_only_when_no_try_got_one(self):
        right, out, _ = self.ask(Receiver(signed=[(504, b""), None]))
        self.assertFalse(right)
        self.assertIn("FAIL a delivery with a wrong signature: HTTP 504, should be refused\n", out)

    def test_any_other_answer_is_final(self):
        for status in (429, 500, 404, 200):
            with self.subTest(status=status):
                receiver = Receiver(signed=[(status, b""), (401, b'{"result":"refused"}')])
                right, out, _ = self.ask(receiver)
                self.assertFalse(right)
                self.assertIn(f"FAIL a delivery with a wrong signature: HTTP {status}, should be refused\n", out)
                self.assertEqual(len(receiver.seen), 2)

    def test_off_is_not_asked(self):
        for state in (0, None):
            with self.subTest(state=state):
                receiver = Receiver()
                right, out, _ = self.ask(receiver, state=state)
                self.assertTrue(right)
                self.assertEqual(out, "The receiver is off, so it was not asked as a stranger.\n")
                self.assertEqual(receiver.seen, [])
        # Nothing reserved is on too.
        self.assertIn("ok   a delivery without", self.ask(Receiver(), state=deploy.UNLIMITED)[1])

    def test_only_the_functions_own_address_is_asked(self):
        for address in (None, "", "https://example.com/", "http://abcdefghijklmnopqrstuvwxyz012345.lambda-url.eu-west-2.on.aws/",
                        "https://abcdefghijklmnopqrstuvwxyz012345.lambda-url.us-east-1.on.aws/", URL + "x", URL.replace(".on.aws", ".on.aws.example.com")):
            with self.subTest(address=address):
                receiver = Receiver()
                with self.assertRaises(deploy.Stop):
                    self.ask(receiver, address=address)
                self.assertEqual(receiver.seen, [])
        self.assertTrue(self.ask(Receiver(), address=URL.rstrip("/"))[0])

    def test_the_lines_say_nothing_of_the_address_or_the_answer(self):
        _, out, _ = self.ask(Receiver(signed=[(401, b'{"result":"secret-looking"}')], unsigned=[(418, b"body")]))
        for word in ("lambda-url", "abcdefghij", "secret-looking", "body", "github-cloud-labs"):
            self.assertNotIn(word, out)

    def apply(self, receiver, on=True, standing=5, rehearsal=None, **options):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency=standing, **options)
        aws = found_or_none(world)
        terraform = mock.Mock()
        terraform.apply.return_value = URL
        out = io.StringIO()
        with redirect_stdout(out), tempfile.NamedTemporaryFile("r+") as output, mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "read_settings", lambda: ON | {"on": on} | ({"rehearsal": rehearsal} if rehearsal else {})), mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(deploy, "sign_in_with_github", lambda *a: "token"), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (aws, terraform, plan(), "a" * 64)):
            code = deploy.main(["apply"], env=ENV | {"FINGERPRINT": "a" * 64, "GITHUB_OUTPUT": output.name}, fetch=lambda path: [{"sha": "c" * 40}],
                               now=lambda: 1_800_000_000, sleep=lambda _: None, deliver=receiver)
            self.said = output.read()
        return code, out.getvalue()

    def test_only_a_receiver_that_is_on_and_right_is_said_to_be_on(self):
        # The arrival test starts on this word.
        for receiver, more, said in ((Receiver(), {}, "receiver=on\n"), (Receiver(), {"on": False, "standing": 0}, ""), (Receiver(), {"on": False, "standing": None}, ""),
                                     (Receiver(signed=[(202, b'{"result":"stored"}')]), {}, "")):
            self.apply(receiver, **more)
            self.assertEqual(self.said, "began=1\n" + said)

    def test_a_deploy_asks_right_after_its_final_state(self):
        code, out = self.apply(Receiver())
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        at = lines.index("live-receiver: on, at most 5 at once")
        self.assertEqual(lines[at + 1:], ["live points to version 3.",
                                          "The receiver, asked as a stranger:",
                                          "ok   a delivery with a wrong signature: refused",
                                          "ok   a delivery without a signature: malformed"])

    def test_a_deploy_finishes_what_one_before_it_left_half_done(self):
        # AWS took the files and then refused the publishing: Terraform's next plan says "nothing to change", or puts the pointer
        # on the files that have no number.
        for half in ({"answers": {"CodeSha256": "old"}}, {"answers": {"Environment": {"Variables": {}}}}, {"pointers": [{**POINTER, "FunctionVersion": "$LATEST"}]}):
            for on, standing in ((True, 5), (False, 0)):
                with self.subTest(half=half, on=on):
                    code, out = self.apply(Receiver(), on=on, standing=standing, **half)
                    self.assertEqual(code, 0, out)
                    self.assertIn("live points to version 4.\n", out)

    def release(self, world, during=lambda: None, before=lambda: None, dies=False, moves="4", known=False, run="7"):
        """What a deploy changes, with Terraform as it is: it moves the pointer, and sends the description again that it saw at its plan."""
        aws, saw = found_or_none(world), world.pointers[0].get("Description")
        change = {"address": 'aws_lambda_alias.live["one"]', "change": {"actions": ["update"], "after_unknown": {} if known else {"function_version": True}}}
        before()
        with redirect_stdout(io.StringIO()), deploy.written_down(aws, {"resource_changes": [change] if moves else []}, run):
            during()
            if moves:
                aws("lambda", "update-alias", "--function-version", moves, "--description", saw or "")
            if dies:
                raise deploy.Stop("AWS refused something")
            deploy.settle(aws)
        return world.pointers[0]

    def test_a_deploy_writes_down_what_it_moved(self):
        was = lambda **more: World("x", answers={"CodeSha256": "old"}, pointers=[{**POINTER, "Description": deploy.FIRST_NOTE} | more])
        self.assertEqual(self.release(was())["Description"], "Run 7 moved it from 3 to 4.")
        self.assertEqual(self.release(was(Description=""))["Description"], "Run 7 moved it from 3 to 4.")
        # Terraform leaves the publishing to settle.
        self.assertEqual(self.release(was(), moves=None)["Description"], "Run 7 moved it from 3 to 4.")
        # Nothing new: the note of the earlier run stays, without a word of this one.
        earlier = "Run 5 moved it from 2 to 3."
        self.assertEqual(self.release(World("x", pointers=[{**POINTER, "Description": earlier}]), moves=None)["Description"], earlier)
        self.assertEqual(self.release(World("x", pointers=[{**POINTER, "Description": earlier + " Run 6 is deploying."}]), moves=None)["Description"], earlier)
        # No number to go back to.
        self.assertEqual(self.release(was(FunctionVersion="$LATEST"))["Description"], deploy.FIRST_NOTE)

    def test_a_deploy_that_dies_after_the_move_has_written_it_down(self):
        world = World("x", answers={"CodeSha256": "old"})
        with self.assertRaisesRegex(deploy.Stop, "AWS refused something"):
            self.release(world, dies=True)
        self.assertEqual((world.pointers[0]["FunctionVersion"], world.pointers[0]["Description"]), ("4", "Run 7 moved it from 3 to 4."))

    def test_a_whole_deploy_writes_it_down(self):
        worlds, real = [], World.__init__
        with mock.patch.object(World, "__init__", lambda world, *a, **k: worlds.append(world) or real(world, *a, **k)):
            self.assertEqual(self.apply(Receiver(), answers={"CodeSha256": "old"})[0], 0)
        self.assertEqual(worlds[-1].pointers[0]["Description"], "Run 7 moved it from 3 to 4.")

    def test_an_undo_and_a_later_deploy_never_mix(self):
        import undo
        def world():
            return World("x", answers={"CodeSha256": "old"}, pointers=[{**POINTER, "Description": "Run 7 moved it from 2 to 3."}])
        # While run 8 is at work, the undo of run 7 changes nothing and calls the owner.
        one = world()
        def during():
            with self.assertRaisesRegex(deploy.Stop, "A deploy is at work"):
                undo.back(found_or_none(one), "7")
        self.assertEqual(self.release(one, during, run="8")["Description"], "Run 8 moved it from 3 to 4.")
        # After run 8's plan and before its first change: what it brings is new, so it goes on, and goes back to the version that is good.
        two = world()
        self.assertEqual(self.release(two, before=lambda: undo.back(found_or_none(two), "7"), run="8")["Description"], "Run 8 moved it from 2 to 4.")
        # The same, and run 8 brings no new version: it would put the undone one back.
        three = World("x", pointers=[{**POINTER, "Description": "Run 7 moved it from 2 to 3."}])
        with self.assertRaisesRegex(deploy.Stop, "What main says was undone"):
            self.release(three, before=lambda: undo.back(found_or_none(three), "7"), moves=None, run="8")
        self.assertEqual((three.pointers[0]["FunctionVersion"], three.pointers[0]["Description"]), ("2", "Run 7 moved it from 2 to 3, and undid that."))

    def test_the_pointer_never_goes_to_what_was_undone(self):
        world = World("x", pointers=[{**POINTER, "FunctionVersion": "2", "Description": "Run 7 moved it from 2 to 3, and undid that."}])
        with self.assertRaisesRegex(deploy.Stop, "Version 3 was undone"):
            deploy.settle(found_or_none(world))
        self.assertEqual(world.pointers[0]["FunctionVersion"], "2")

    def test_a_deploy_that_changed_nothing_leaves_the_pointer(self):
        world = World("x")
        with redirect_stdout(io.StringIO()):
            deploy.settle(found_or_none(world))
        self.assertNotIn("update-alias", [command[2] for command in world.commands])

    def test_a_deploy_is_red_while_the_pointer_does_not_stand_on_the_newest(self):
        real = World.run

        def deaf(world, command, **options):
            # AWS says yes to the move, and does not do it.
            return subprocess.CompletedProcess(command, 0, "{}", "") if command[1:3] == ["lambda", "update-alias"] else real(world, command, **options)

        for half in ({"answers": {"CodeSha256": "old"}}, {"pointers": [{**POINTER, "FunctionVersion": "$LATEST"}]}):
            receiver = Receiver()
            with mock.patch.object(World, "run", deaf):
                code, out = self.apply(receiver, **half)
            self.assertEqual((code, receiver.seen), (1, []), out)
            self.assertIn("Stopped. The pointer does not stand on the newest files", out)

    def test_a_deploy_with_a_fail_line_is_red_after_both_lines(self):
        code, out = self.apply(Receiver(signed=[(202, b'{"result":"stored"}')]))
        self.assertEqual(code, 1)
        self.assertIn("FAIL a delivery with a wrong signature: HTTP 202, should be refused\n"
                      "ok   a delivery without a signature: malformed\n"
                      "Stopped. The receiver did not answer a stranger as it should.\n", out)

    def test_a_rehearsal_can_order_the_deploy_itself_to_fail(self):
        worlds, real, receiver = [], World.__init__, Receiver()
        with mock.patch.object(World, "__init__", lambda world, *a, **k: worlds.append(world) or real(world, *a, **k)):
            code, out = self.apply(receiver, answers={"CodeSha256": "old"}, rehearsal={"number": 2, "digest": DIGEST, "fails": "deploy"})
        self.assertEqual((code, self.said), (1, "began=1\n"), out)
        self.assertEqual(out.splitlines()[-2:], ["live points to version 4.", "Stopped. Rehearsal 2 of the undo lets this deploy fail here, on purpose."])
        # The pointer has moved, and the undo can read by whom.
        self.assertEqual((worlds[-1].pointers[0]["FunctionVersion"], worlds[-1].pointers[0]["Description"]), ("4", "Run 7 moved it from 3 to 4."))
        # The site's importer keeps every answer that a stranger got, and stops at a red deploy whose answers were right. So nobody is asked.
        self.assertEqual(receiver.seen, [])
        self.assertNotIn("stranger", out)

    def test_the_other_rehearsal_leaves_the_deploy_green(self):
        code, out = self.apply(Receiver(), rehearsal={"number": 1, "digest": DIGEST})
        self.assertEqual((code, self.said), (0, "began=1\nreceiver=on\n"), out)

    def test_a_rehearsal_hides_no_real_failure_of_its_deploy(self):
        with mock.patch.object(deploy, "settle", mock.Mock(side_effect=deploy.Stop("AWS refused something."))):
            code, out = self.apply(Receiver(), rehearsal={"number": 2, "digest": DIGEST, "fails": "deploy"})
        self.assertEqual((code, out.splitlines()[-1]), (1, "Stopped. AWS refused something."))

    def test_a_deploy_that_leaves_it_off_says_so(self):
        receiver = Receiver()
        code, out = self.apply(receiver, on=False, standing=0)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[-3:], ["live-receiver: off: the address answers 429", "live points to version 3.", "The receiver is off, so it was not asked as a stranger."])
        self.assertEqual(receiver.seen, [])


class Post(unittest.TestCase):
    """post() against a real server on this machine: the answer of a refusal is read, and nothing is followed."""

    def serve(self, status, body, location=None):
        import http.server
        import threading

        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}", seen

    def test_a_refusal_is_read_as_status_and_body(self):
        base, seen = self.serve(401, b'{"result":"refused"}')
        self.assertEqual(REAL_POST(base + "/hooks/github-cloud-labs", b"{}", {"X-GitHub-Event": "workflow_run"}), (401, b'{"result":"refused"}'))
        self.assertEqual(seen[0][0], "/hooks/github-cloud-labs")
        self.assertEqual(seen[0][2], b"{}")

    def test_a_redirect_is_not_followed(self):
        base, seen = self.serve(307, b"", location="/elsewhere")
        self.assertEqual(REAL_POST(base + "/hooks/github-cloud-labs", b"{}", {})[0], 307)
        self.assertEqual(len(seen), 1)

    def test_a_broken_answer_is_no_answer(self):
        import socket
        import threading

        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)

        def garble():
            connection, _ = listener.accept()
            connection.recv(65536)
            connection.sendall(b"HTTP/1.1 401 Unauthorized\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nab")
            connection.close()

        threading.Thread(target=garble, daemon=True).start()
        self.assertIsNone(REAL_POST(f"http://127.0.0.1:{listener.getsockname()[1]}/hooks/github-cloud-labs", b"{}", {}, timeout=5))

    def test_nobody_there_is_no_answer(self):
        import socket

        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.assertIsNone(REAL_POST(f"http://127.0.0.1:{port}/hooks/github-cloud-labs", b"{}", {}, timeout=2))


class NothingElse(unittest.TestCase):
    """Terraform reads only what it made: another statement in the function's policy, a mapping that makes Lambda call it, or
    another target of the stop's rule would not show in a plan."""

    def check(self, world, **options):
        def aws(*arguments, missing=None):
            done = world.run(["aws", *arguments])
            if done.returncode:
                if missing and "ResourceNotFoundException" in done.stderr and "ResourceNotFoundException" in missing:
                    return None
                raise deploy.Refused("refused")
            return json.loads(done.stdout or "{}")

        deploy.nothing_else_reaches_it(aws, **options)

    def test_this_stacks_own_is_fine(self):
        self.check(World("x"))
        self.check(World("x", statements=[]))
        # As Lambda gave it back on 2 December: ours and the provider's copies.
        self.check(World("x", statements=STATEMENTS + PROVIDER_STATEMENTS))
        # Lambda may give a Bool as JSON true.
        self.check(World("x", statements=[STATEMENTS[0], {**STATEMENTS[1], "Condition": {"Bool": {"lambda:InvokedViaFunctionUrl": True}}}]))
        # No function yet: Lambda may answer that it knows none.
        self.check(World("x", mappings=None))
        self.check(World("x", concurrency=None, mappings=None, statements=[]))

    def test_the_function_itself_has_no_address_but_the_one_that_the_plan_drops(self):
        world = World("x", addresses=[OLD_ADDRESS, *ADDRESSES])
        with self.assertRaisesRegex(deploy.Stop, "an address that this stack does not say"):
            self.check(world)
        self.check(world, drops_it=True)
        with self.assertRaisesRegex(deploy.Stop, "an address that this stack does not say"):
            self.check(World("x", addresses=[OLD_ADDRESS, {**OLD_ADDRESS, "FunctionArn": f"{FUNCTION_ARN}:2"}]), drops_it=True)
        old = 'aws_lambda_function_url.live["one"]'
        for the_plan, drops in ((plan((old, ["delete"], {}, None)), True), (plan(), False), (plan((old, ["update"], {}, {})), False),
                                (plan(('aws_lambda_permission.url["one"]', ["delete"], {}, None)), False)):
            self.assertEqual(deploy.drops_the_old_address(the_plan), drops)

    def test_the_pointer_is_one_and_points_to_one_published_version(self):
        for pointers in (
            [],
            [{**POINTER, "Name": "other"}],
            [POINTER, {**POINTER, "Name": "other"}],
            [{**POINTER, "FunctionVersion": "$LATEST.PUBLISHED"}],
            [{**POINTER, "RoutingConfig": {"AdditionalVersionWeights": {"2": 0.1}}}],
        ):
            with self.subTest(pointers=pointers), self.assertRaisesRegex(deploy.Stop, "pointer"):
                self.check(World("x", pointers=pointers))
        # AWS may give the weights back as empty.
        self.check(World("x", pointers=[{**POINTER, "RoutingConfig": {"AdditionalVersionWeights": {}}}]))

    def test_only_a_plan_that_makes_the_pointer_may_find_none(self):
        self.check(World("x", pointers=[], addresses=[]), makes_it=True)
        with self.assertRaises(deploy.Stop):
            self.check(World("x", pointers=[{**POINTER, "Name": "other"}]), makes_it=True)
        make = ('aws_lambda_alias.live["one"]', ["create"], None, {})
        for the_plan, may in ((plan(make), True), (plan(), False), (plan((make[0], ["update"], {}, {"function_version": "4"})), False),
                              (plan(('aws_lambda_function_url.alias["one"]', ["create"], None, {})), False)):
            self.assertEqual(deploy.makes_the_pointer(the_plan), may)

    def test_newest_files_that_no_number_stands_for_are_noticed(self):
        self.assertFalse(deploy.behind(found_or_none(World("x"))))
        self.assertFalse(deploy.behind(found_or_none(World("x", concurrency=None))))
        self.assertFalse(deploy.behind(found_or_none(World("x", pointers=[])), makes_it=True))
        for name in deploy.PUBLISHED:
            self.assertTrue(deploy.behind(found_or_none(World("x", answers={name: "another"}))), name)
        self.assertTrue(deploy.behind(found_or_none(World("x", pointers=[{**POINTER, "FunctionVersion": "$LATEST"}]))))
        self.assertEqual({*deploy.PUBLISHED, "Version", "RevisionId"}, set(MADE))

    def test_nobody_reaches_a_version_or_the_pointer_another_way(self):
        public, through = STATEMENTS
        stranger = {"FunctionArn": f"{FUNCTION_ARN}:2", "AuthType": "NONE"}
        for world in (
            # The function's own policy is looked at beside a pointer's that is right, and the other way round.
            World("x", statements=[public, through, {**public, "Sid": "someone-else"}], policies={"live": STATEMENTS}),
            World("x", policies={"live": [public, through, {**public, "Sid": "someone-else"}]}),
            World("x", policies={"live": [{**through, "Condition": {}}]}),
            # Even what is right for an address is too much on a version: it has none.
            World("x", policies={"2": [through]}),
            World("x", policies={"3": [public]}),
            World("x", addresses=[*ADDRESSES, stranger]),
            World("x", addresses=[*ADDRESSES, {**ADDRESSES[0], "FunctionArn": f"{FUNCTION_ARN}:other"}]),
        ):
            with self.assertRaises(deploy.Stop):
                self.check(world)

    def test_anything_more_stops(self):
        public, through = STATEMENTS
        for world in (
            World("x", statements=[public, through, {**public, "Sid": "someone-else"}]),
            World("x", statements=[{**public, "Action": "lambda:UpdateFunctionCode"}]),
            World("x", statements=[{**public, "Principal": {"AWS": "arn:aws:iam::444455556666:root"}}]),
            World("x", statements=[{**through, "Condition": {}}]),
            World("x", statements=[{**through, "Condition": {"Bool": {"lambda:InvokedViaFunctionUrl": "false"}}}]),
            World("x", statements=[{**public, "Condition": {"StringEquals": {"lambda:FunctionUrlAuthType": "AWS_IAM"}}}]),
            World("x", statements=[{**public, "Condition": {"StringNotEquals": {"lambda:FunctionUrlAuthType": "NONE"}}}]),
            World("x", statements=[{**public, "Condition": {"StringEquals": {"lambda:FunctionUrlAuthType": "NONE"}, "Bool": {"aws:SecureTransport": "false"}}}]),
            # The provider's names hold no more than ours.
            World("x", statements=[{**PROVIDER_STATEMENTS[0], "Action": "lambda:UpdateFunctionCode"}]),
            World("x", statements=[{**PROVIDER_STATEMENTS[0], "Principal": {"AWS": "arn:aws:iam::444455556666:root"}}]),
            World("x", statements=[{**PROVIDER_STATEMENTS[1], "Condition": {}}]),
            World("x", statements=[{**PROVIDER_STATEMENTS[0], "Condition": {"StringEquals": {"lambda:FunctionUrlAuthType": "AWS_IAM"}}}]),
            World("x", statements=[{**PROVIDER_STATEMENTS[1], "Action": "lambda:InvokeFunctionUrl"}]),
            World("x", mappings=[{"UUID": "u"}]),
            World("x", mappings={"live-receiver": [{"UUID": "u"}]}),
            World("x", mappings={f"{FUNCTION_ARN}:live": [{"UUID": "u"}]}),
            World("x", mappings={f"{FUNCTION_ARN}:2": [{"UUID": "u"}]}),
            World("x", targets=2),
            World("x", targets={"live-stop-failed": 2}),
        ):
            with self.assertRaises(deploy.Stop):
                self.check(world)

    def test_every_look_checks(self):
        self.assertIn("    nothing_else_reaches_it(aws, makes_it=makes_the_pointer(plan), drops_it=drops_the_old_address(plan))\n", (deploy.LIVE / "deploy/deploy.py").read_text().split("def prepare(")[1].split("def ")[0])
        main = (deploy.LIVE / "infra/main.tf").read_text()
        self.assertEqual(sorted(re.findall(r'statement_id\s*=\s*"([^"]+)"', main)), sorted(deploy.POLICY))
        # The condition that each permission of main.tf makes Lambda write.
        self.assertRegex(main, r'statement_id\s*=\s*"public-address"[^}]*function_url_auth_type\s*=\s*"NONE"')
        self.assertRegex(main, r'statement_id\s*=\s*"through-the-public-address"[^}]*invoked_via_function_url\s*=\s*true')
        self.assertEqual({sid: held[1:] for sid, (_, held) in deploy.POLICY.items()},
                         {"public-address": ("lambda:FunctionUrlAuthType", "NONE"), "through-the-public-address": ("lambda:InvokedViaFunctionUrl", "true")})
        self.assertEqual(deploy.PROVIDER, {"FunctionURLAllowPublicAccess": deploy.POLICY["public-address"],
                                           "FunctionURLAllowInvokeAction": deploy.POLICY["through-the-public-address"]})
        for sid, (action, _) in deploy.POLICY.items():
            self.assertRegex(main, rf'statement_id\s*=\s*"{sid}"\s*action\s*=\s*"{action}"')


class Workplace(unittest.TestCase):
    """The zip's path is in the plan and in the state. A folder of another name in each job would make the apply refuse what
    was looked at, and the morning look red."""

    def test_the_same_folder_in_every_job(self):
        seen = []
        for _ in range(2):
            with deploy.workplace(ENV) as work:
                seen.append(work)
                self.assertTrue(work.is_dir())
            self.assertFalse(work.exists())
        self.assertEqual(seen, [pathlib.Path(RUNNER) / "live-aws"] * 2)

    def test_the_zip_is_named_by_the_folder_alone(self):
        with deploy.workplace(ENV) as work:
            (work / "lambda").mkdir()
            (work / "lambda" / "a.dll").write_bytes(b"x")
            (work / "lambda" / "a.runtimeconfig.json").write_text('{"runtimeOptions": {"framework": {"name": "NETCore.App"}}}')
            run = lambda command, **_: subprocess.CompletedProcess(command, 0, "", "")
            with redirect_stdout(io.StringIO()):
                zipped = deploy.package({"digest": DIGEST, "commit": COMMIT}, ENV, run, work)
            self.assertEqual(zipped, pathlib.Path(RUNNER) / "live-aws" / "live-receiver.zip")

    def test_no_runner_folder_or_one_already_there_stops(self):
        with self.assertRaises(deploy.Stop):
            with deploy.workplace({k: v for k, v in ENV.items() if k != "RUNNER_TEMP"}):
                pass
        with deploy.workplace(ENV):
            with self.assertRaises(deploy.Stop):
                with deploy.workplace(ENV):
                    pass


class State(unittest.TestCase):
    def aws(self, code, stderr):
        def run(command, **_):
            if command[1] == "sts":
                return subprocess.CompletedProcess(command, 0, json.dumps({"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}}), "")
            return subprocess.CompletedProcess(command, code, "", stderr)

        with deploy.workplace(ENV) as work:
            return deploy.sign_in_to_aws("token", ENV, run, work)[1]

    def test_no_state_yet_is_a_404(self):
        aws = self.aws(254, "\nAn error occurred (404) when calling the HeadObject operation: Not Found\n")
        self.assertFalse(deploy.has_state(aws, ENV))

    def test_a_refusal_is_not_taken_for_no_state(self):
        aws = self.aws(254, "\nAn error occurred (403) when calling the HeadObject operation: Forbidden\n")
        with self.assertRaises(deploy.Refused):
            deploy.has_state(aws, ENV)


TOPIC = "arn:aws:sns:eu-west-2:111122223333:live-aws-mail"
# The look must never print where a mail goes.
ADDRESS_OF_THE_OWNER = "owner@example.com"


def subscription(arn, endpoint=ADDRESS_OF_THE_OWNER):
    return {"SubscriptionArn": arn, "Owner": "111122223333", "Protocol": "email", "Endpoint": endpoint, "TopicArn": TOPIC}


CONFIRMED = subscription(f"{TOPIC}:0b1c2d3e-4f50-6172-8394-a5b6c7d8e9f0")


class Patience(unittest.TestCase):
    """AWS slows reading the whole table down. The CLI gives up after a few tries by itself; only that reading may ask more often."""

    def test_only_reading_the_whole_table_asks_more_often(self):
        world, tries = World(None), {}

        def run(command, env=None, **options):
            tries[" ".join(command[1:3])] = env.get("AWS_MAX_ATTEMPTS")
            return world.run(command, env=env, **options) if command[1] != "dynamodb" else subprocess.CompletedProcess(command, 0, '{"Items": []}', "")

        with deploy.workplace(ENV) as work:
            aws = deploy.sign_in_to_aws("token", ENV, run, work)[1]
            once.runs(aws, "a/b")
            once.scanned(aws)
            aws("lambda", "get-function", "--function-name", "x")
        self.assertEqual(tries, {"sts assume-role-with-web-identity": None, "dynamodb scan": "12", "lambda get-function": None})


class Mails(unittest.TestCase):
    """The stop mails through the topic live-aws-mail, and only a subscription that the owner confirmed by hand delivers them."""

    def ask(self, answer):
        asked = []

        def aws(*arguments, missing=None):
            asked.append((arguments, missing))
            if isinstance(answer, Exception):
                raise answer
            if answer is None:
                return None
            return {"Subscriptions": answer}

        out = io.StringIO()
        with redirect_stdout(out):
            try:
                deploy.someone_hears_the_mails(aws, "111122223333")
                problem = None
            except deploy.Stop as stopped:
                problem = stopped
        self.assertEqual(asked, [(("sns", "list-subscriptions-by-topic", "--topic-arn", TOPIC), {"NotFound"})])
        self.assertNotIn(ADDRESS_OF_THE_OWNER, out.getvalue() + str(problem))
        return problem, out.getvalue()

    def test_a_confirmed_subscription_is_counted_and_not_shown(self):
        self.assertEqual(self.ask([CONFIRMED]), (None, "live-aws-mail: 1 confirmed subscription.\n"))
        second = subscription(f"{TOPIC}:1b1c2d3e-4f50-6172-8394-a5b6c7d8e9f0", "other@example.com")
        self.assertEqual(self.ask([CONFIRMED, subscription("PendingConfirmation"), second])[1], "live-aws-mail: 2 confirmed subscriptions.\n")

    def test_none_confirmed_is_red(self):
        # As it was from 2 to 6 December 2026: no subscription at all. Then one made and never confirmed, one taken away, one of
        # another topic that AWS would never list here, and answers without a name.
        for subscriptions in ([], [subscription("PendingConfirmation")], [subscription("Deleted")],
                              [subscription("arn:aws:sns:eu-west-2:111122223333:live-aws-mail-other:0b1c2d3e")],
                              [subscription("arn:aws:sns:eu-west-2:444455556666:live-aws-mail:0b1c2d3e")], [{}], [subscription(None)]):
            with self.subTest(subscriptions=subscriptions):
                problem, out = self.ask(subscriptions)
                self.assertIsInstance(problem, deploy.Stop)
                self.assertIn("no confirmed subscription", str(problem))
                self.assertEqual(out, "live-aws-mail: 0 confirmed subscriptions.\n")

    def test_no_topic_is_red(self):
        problem, out = self.ask(None)
        self.assertIn("is not there", str(problem))
        self.assertEqual(out, "")

    def test_a_refusal_is_red_and_says_only_its_code(self):
        # Until the owner has applied bootstrap/aws, AWS refuses the plan role this read. Through the real helper: what AWS writes
        # besides the code is never shown, even if it held an address.
        def run(command, **_):
            if command[1] == "sts":
                return subprocess.CompletedProcess(command, 0, json.dumps({"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}}), "")
            return subprocess.CompletedProcess(command, 254, "", f"An error occurred (AuthorizationError) when calling ListSubscriptionsByTopic: {ADDRESS_OF_THE_OWNER}")

        out = io.StringIO()
        with deploy.workplace(ENV) as work, redirect_stdout(out), self.assertRaises(deploy.Refused) as refused:
            deploy.someone_hears_the_mails(deploy.sign_in_to_aws("token", ENV, run, work)[1], ENV["AWS_ACCOUNT_ID"])
        self.assertEqual(str(refused.exception), "AWS refused sns list-subscriptions-by-topic: AuthorizationError.")
        self.assertEqual(out.getvalue(), "")

    def test_the_real_aws_command_prints_nothing_of_the_answer(self):
        answer = json.dumps({"Subscriptions": [CONFIRMED]})

        def run(command, **_):
            if command[1] == "sts":
                return subprocess.CompletedProcess(command, 0, json.dumps({"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}}), "")
            self.assertEqual(command[1:5], ["sns", "list-subscriptions-by-topic", "--topic-arn", TOPIC])
            return subprocess.CompletedProcess(command, 0, answer, "")

        out = io.StringIO()
        with deploy.workplace(ENV) as work, redirect_stdout(out):
            deploy.someone_hears_the_mails(deploy.sign_in_to_aws("token", ENV, run, work)[1], ENV["AWS_ACCOUNT_ID"])
        self.assertEqual(out.getvalue(), "live-aws-mail: 1 confirmed subscription.\n")


class Morning(unittest.TestCase):
    def look(self, the_plan, once=None, subscriptions=(CONFIRMED,), event="schedule", fetch=None, stored=((41, 1, "completed"),), prepare=None, resend=None, on=True,
             step="look", extra=None, **options):
        world = World(deploy.SUBJECTS["cloud-labs"]["plan"], **options)
        once = once or (lambda aws, expected=False: print(deploy.once.line(1, 1, 0)))
        items = None if stored is None else {"Items": [
            {"pk": {"S": f"r#oplf-svg/cloud-labs#{number}"}, "attempt": {"N": str(attempt)}, "status": {"S": status}} for number, attempt, status in stored]}

        def aws(service, *more, **__):
            if service == "lambda":
                return found_or_none(world)(service, *more)
            return items if service == "dynamodb" else {"Subscriptions": list(subscriptions)}

        out = io.StringIO()
        with tempfile.NamedTemporaryFile("r") as output, redirect_stdout(out), \
                mock.patch.object(deploy, "sign_in_to_aws", lambda *a: ({}, aws)), \
                mock.patch.object(deploy, "prepare", prepare or (lambda *a, **k: (aws, None, the_plan, "f" * 64))), \
                mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(deploy.once, "check", once), \
                mock.patch.object(deploy, "read_settings", lambda read=deploy.read_settings: read() | {"on": on}):
            code = deploy.main([step], env=ENV | {"GITHUB_EVENT_NAME": event, "GITHUB_OUTPUT": output.name} | ({} if resend is None else {"RESEND": resend}) | (extra or {}),
                               run=world.run, send=world.send, fetch=fetch or github((41, 1)), sleep=lambda _: None)
            written = pathlib.Path(output.name).read_text()
        return code, out.getvalue(), written

    def test_every_look_counts_who_hears_the_mails(self):
        for event in ("schedule", "push"):
            with self.subTest(event=event):
                code, out, _ = self.look(plan(), event=event)
                self.assertEqual(code, 0)
                self.assertIn("live-aws-mail: 1 confirmed subscription.\n", out)
                code, out, written = self.look(plan(), subscriptions=[subscription("PendingConfirmation")], event=event)
                self.assertEqual((code, written), (1, ""))
                self.assertIn("Stopped. Nobody would get a mail of the stop", out)
                self.assertNotIn(ADDRESS_OF_THE_OWNER, out)

    def test_a_red_once_does_not_hide_the_mails(self):
        def broken(aws, expected=False):
            raise deploy.once.Broken("once does not hold: runs checked 1, seen==stored 0, mismatches 1.")

        code, out, _ = self.look(plan(), once=broken, subscriptions=[])
        self.assertEqual(code, 1)
        self.assertIn("Stopped. Nobody would get a mail of the stop", out)

    def test_all_well_is_green_and_gives_no_fingerprint(self):
        code, out, written = self.look(plan())
        self.assertEqual((code, written), (0, ""), out)
        self.assertIn("lost: runs at GitHub 1, stored 1, missing 0\n", out)

    def test_a_lost_event_is_red(self):
        for stored in ((), None, ((41, 1, "in_progress"),), ((42, 1, "completed"),)):
            with self.subTest(stored=stored):
                code, out, _ = self.look(plan(), stored=stored)
                self.assertEqual(code, 1)
                self.assertIn("lost: runs at GitHub 1, stored 0, missing 1\n", out)
                self.assertIn("Stopped. Events were lost. Finished runs of GitHub's that are not in the store: 41.\n", out)

    def test_a_lost_event_is_passed_on_only_while_resend_is_on(self):
        today = self.look(plan(), stored=())
        self.assertEqual(today[2], "")
        self.assertEqual(self.look(plan(), stored=(), resend="on"), (*today[:2], "missing=41:1\n"))
        self.assertEqual(self.look(plan(), stored=(), resend="On"), today)
        self.assertEqual(self.look(plan(), stored=(), resend="on", on=False)[2], "")

    def test_a_loss_is_left_to_the_job_proof_only_where_the_workflow_says_it_follows(self):
        code, out, written = self.look(plan(), stored=(), resend="on", extra={"PROOF": "follows"})
        self.assertEqual((code, written), (0, "missing=41:1\npassed=1\n"), out)
        self.assertIn("lost: 1 not in the store, passed on to be asked for again: 41. The job proof says whether they arrived.\n", out)
        # Nobody asks again: red as before.
        for resend, on in ((None, True), ("On", True), ("on", False)):
            self.assertEqual(self.look(plan(), stored=(), resend=resend, on=on, extra={"PROOF": "follows"})[0], 1, (resend, on))

    def test_a_loss_left_to_proof_hides_no_other_reason(self):
        code, out, written = self.look(plan(), stored=(), resend="on", extra={"PROOF": "follows"}, subscriptions=[])
        self.assertEqual((code, written), (1, "missing=41:1\npassed=1\n"), out)
        self.assertNotIn("Events were lost", out)

    def proof(self, **more):
        def fetch(path):
            return {"total_count": 0, "workflow_runs": []} if "/actions/workflows/live-aws.yml/runs?" in path else None

        extra = {"MISSING": "41:1", "PASSED": "1", "RESENT": "success", "GITHUB_RUN_ID": "7"} | more.pop("extra", {})
        return self.look(plan(), step="proof", fetch=fetch, extra=extra, **more)

    def test_the_job_proof_is_green_only_when_the_lost_runs_are_in_the_table(self):
        code, out, written = self.proof()
        self.assertEqual((code, written), (0, ""), out)
        self.assertIn("healed: 1 lost event is in the store now: 41.\n", out)
        for stored in ((), None, ((41, 1, "in_progress"),)):
            code, out, _ = self.proof(stored=stored)
            self.assertEqual(code, 1)
            self.assertIn("Stopped. Events were lost. Finished runs of GitHub's that are not in the store: 41.\n", out)
        self.assertEqual(self.proof(extra={"MISSING": "x"})[0], 1)

    def test_a_clean_morning_says_that_nothing_was_passed_on(self):
        self.assertEqual(self.look(plan(), extra={"PROOF": "follows"})[2], "passed=0\n")
        self.assertEqual(self.proof(extra={"MISSING": "", "PASSED": "2"})[0], 1)

    def test_with_nothing_passed_on_the_job_proof_signs_in_nowhere(self):
        code, out, _ = self.proof(extra={"MISSING": "", "PASSED": "0"}, stored=None)
        self.assertEqual(code, 0, out)
        self.assertEqual(out, "proof: the morning's look left no loss to this job.\n")

    def test_github_that_does_not_answer_is_red(self):
        self.assertIn("Stopped. Whether events were lost could not be checked", self.look(plan(), fetch=lambda path: None)[1])

    def test_every_reason_is_said(self):
        def broken(aws, expected=False):
            raise deploy.once.Broken("once does not hold: runs checked 1, seen==stored 0, mismatches 1.")

        def stops(*_, **__):
            raise deploy.Stop("Something else reaches it.")

        code, out, _ = self.look(plan(), once=broken, subscriptions=[], stored=(), prepare=stops)
        self.assertEqual(code, 1)
        self.assertEqual([line.split(" ")[1:3] for line in out.splitlines() if line.startswith("Stopped")],
                         [["Events", "were"], ["Nobody", "would"], ["once", "does"], ["Something", "else"]])

    def test_a_look_before_a_deploy_does_not_ask(self):
        # Else a lost event would block the deploy that repairs what lost it.
        asked = []
        code, out, written = self.look(plan(), event="push", stored=(), fetch=github((41, 1), asked=asked))
        self.assertEqual((code, written, asked), (0, f"fingerprint={'f' * 64}\n", []), out)
        self.assertNotIn("lost:", out)

    def test_the_look_says_once_from_the_store(self):
        self.assertIn("runs checked 1, seen==stored 1, mismatches 0", self.look(plan())[1])

    def test_only_the_morning_of_a_receiver_that_is_on_expects_runs(self):
        for event, on, expected in (("schedule", True, True), ("schedule", False, False), ("push", True, False), ("workflow_dispatch", True, False)):
            with self.subTest(event=event, on=on):
                said = []
                self.look(plan(), once=lambda aws, expected=False: said.append(expected), event=event, on=on)
                self.assertEqual(said, [expected])

    def test_once_broken_is_red(self):
        def broken(aws, expected=False):
            raise deploy.once.Broken("once does not hold: runs checked 1, seen==stored 0, mismatches 1.")

        code, out, _ = self.look(plan(), once=broken)
        self.assertEqual(code, 1)
        self.assertIn("Stopped. once does not hold", out)

    def test_switched_off_or_changed_is_red(self):
        code, out, _ = self.look(plan(('aws_lambda_function.live["one"]', ["update"], {"reserved_concurrent_executions": 0}, {"reserved_concurrent_executions": 5})))
        self.assertEqual(code, 1)
        self.assertIn("not what main says", out)

    def test_files_that_nobody_is_given_are_red(self):
        # Terraform has nothing to change then, and the receiver answers strangers rightly: with the version before.
        for half in ({"answers": {"CodeSha256": "old"}}, {"pointers": [{**POINTER, "FunctionVersion": "$LATEST"}]}):
            code, out, _ = self.look(plan(), **half)
            self.assertEqual(code, 1)
            self.assertIn("Stopped. The pointer does not stand on the newest files", out)


class SwitchedOff(unittest.TestCase):
    def test_a_push_never_switches_on_what_is_off(self):
        # Nobody approves a deploy, so the automatic stop must not be undone by the next merge.
        push, on = {"GITHUB_EVENT_NAME": "push"}, {"on": True}
        with self.assertRaisesRegex(deploy.Stop, "^What is live is not what main says: the receiver is switched off"):
            deploy.switched_off_stays_off(push, on, 0)
        # A receiver that is on or not there yet, one that main says is off, and a run that a person started, go on.
        for env, settings, state in ((push, on, 5), (push, on, None), (push, {"on": False}, 0), ({"GITHUB_EVENT_NAME": "workflow_dispatch"}, on, 0)):
            deploy.switched_off_stays_off(env, settings, state)


class OtherRuns(unittest.TestCase):
    def wait(self, *answers):
        """answers: the jobs of run 50, one list for each time it is asked."""
        left, slept = list(answers), []

        def fetch(path):
            if "/actions/workflows/live-aws.yml/runs?" in path:
                return {"workflow_runs": [{"id": 50, "event": "push"}, {"id": 7, "event": "push"}] if "status=in_progress" in path else []}
            self.assertIn("/actions/runs/50/jobs", path)
            return {"jobs": left.pop(0) if left else []}
        REAL_WAIT(ENV, fetch, slept.append)
        return slept

    def test_a_deploy_waits_while_another_run_is_at_work(self):
        busy = [{"name": "deploy", "status": "completed", "conclusion": "success"}, {"name": "undo", "status": "in_progress", "conclusion": None}]
        self.assertEqual(self.wait([]), [])
        self.assertEqual(self.wait(busy, busy), [30, 30])
        # Twenty minutes, and then it gives up.
        with self.assertRaisesRegex(deploy.Stop, "Another run of this workflow is still at work"):
            self.wait(*[busy] * 100)
        self.assertEqual((deploy.OTHER_TRIES - 1) * deploy.OTHER_PAUSE, 1200)
        with self.assertRaisesRegex(deploy.Stop, "GitHub did not say"):
            REAL_WAIT(ENV, lambda path: None, self.fail)

    def test_it_waits_before_there_is_a_token(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "after_the_other_runs", mock.Mock(side_effect=deploy.Stop("Another run is at work."))):
            code = deploy.main(["apply"], env=ENV | {"FINGERPRINT": "f" * 64}, send=self.fail, fetch=lambda path: [{"sha": "c" * 40}], sleep=self.fail)
        self.assertEqual(code, 1)
        self.assertIn("Another run is at work.", out.getvalue())


class OneCloud(unittest.TestCase):
    """The owner's rule: no process goes from one cloud to another. This stack is AWS's alone."""

    def test_only_the_aws_site_and_the_front_door_may_read_live_json(self):
        main = (deploy.LIVE / "infra/main.tf").read_text()
        (origins,) = re.findall(r'(?m)^\s*PLATFORM_LIVE_ORIGINS\s*=\s*"([^"]*)"', main)
        places = json.loads((deploy.LIVE.parent / "site/packages/core/data/places.json").read_text())
        # And the front door and the AWS copy's own name under it, exactly as a browser sends them: https, the domain of
        # dns/names.json, no port, no path, no other copy's name.
        domain = json.loads((deploy.LIVE.parent / "dns/names.json").read_text())["domain"]
        self.assertEqual(origins.split(","), [f"https://{places['aws']}", f"https://{domain}", f"https://aws.{domain}"])
        self.assertEqual(domain, "oplf.dev")
        # No other copy's name under the domain anywhere in the stack's main file.
        self.assertEqual(set(re.findall(r"[a-z0-9-]+\." + re.escape(domain), main)), {f"aws.{domain}"})
        # A copy that is "off" has no address yet (until its first release is on file): nothing to look for.
        others = [host for cloud, host in places.items() if cloud != "aws" and host != "off"]
        self.assertTrue(others)
        for host in others:
            self.assertNotIn(host, main)

    def test_hosts_of_other_clouds_are_noticed(self):
        for host in ("x.cloudfunctions.net", "x.appspot.com", "x.web.app", "x.firebaseapp.com", "europe-west2-docker.pkg.dev", "gcr.io/x",
                     "x.cloudapp.net", "login.microsoftonline.com", "x.blob.core.windows.net", "x.azurewebsites.net", "x.run.app", "storage.googleapis.com"):
            with self.subTest(host=host):
                self.assertIsNotNone(deploy.OTHER_CLOUD.search(f"https://{host}"))
        for host in ("https://abc.lambda-url.eu-west-2.on.aws/", "https://d1uid3ba1puocj.cloudfront.net", "arn:aws:dynamodb:eu-west-2:111122223333:table/live"):
            self.assertIsNone(deploy.OTHER_CLOUD.search(host))

    def test_nothing_of_the_stack_names_another_cloud(self):
        files = [path for path in deploy.LIVE.rglob("*") if path.is_file() and ".terraform" not in path.parts and path.suffix in (".tf", ".hcl", ".json", ".py", ".sh", ".yml", ".md")]
        files += [deploy.LIVE.parent / "bootstrap/aws/live.tf"]
        for path in files:
            text = path.read_text()
            if path.name == "test_deploy.py":
                text = text[: text.index("class Plans(")] + text[text.index("class Switch("):]
                # The hosts that the check has to notice.
                text = text[: text.index("    def test_hosts_of_other_clouds_are_noticed(")] + text[text.index("    def test_nothing_of_the_stack_names_another_cloud("):]
            if path.name == "deploy.py":
                text = text.replace(deploy.OTHER_CLOUD.pattern, "")
            with self.subTest(path=str(path.relative_to(deploy.LIVE.parent))):
                self.assertIsNone(deploy.OTHER_CLOUD.search(text))


class NoUndoNoDeploy(unittest.TestCase):
    def apply(self, **env):
        with tempfile.NamedTemporaryFile("r+") as output, redirect_stdout(io.StringIO()) as out, mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            code = deploy.main(["apply"], env=ENV | {"GITHUB_OUTPUT": output.name, "GITHUB_RUN_ATTEMPT": "1"} | env, send=self.fail, fetch=lambda path: None)
            return code, output.read(), out.getvalue()

    def test_a_push_deploys_nothing_while_the_undo_is_not_exactly_on(self):
        for value in (None, "", "off", "On", "ON", " on", "on "):
            with self.subTest(value=value):
                code, said, out = self.apply(GITHUB_EVENT_NAME="push", **({} if value is None else {"UNDO": value}))
                # Red, nothing sent anywhere, and no word that it began, so no job undo follows.
                self.assertEqual((code, said), (1, ""))
                self.assertIn("Stopped. What is live is not what main says: nothing was deployed, because the variable UNDO is not exactly on", out)
                self.assertIn(f"the workflow live-aws, step deploy", out)

    def test_with_the_undo_on_or_started_by_hand_it_goes_on(self):
        for env in ({"GITHUB_EVENT_NAME": "push", "UNDO": "on"}, {"GITHUB_EVENT_NAME": "workflow_dispatch", "UNDO": "off"}, {"GITHUB_EVENT_NAME": "workflow_dispatch"}):
            with self.subTest(env=env):
                code, said, out = self.apply(**env)
                # As far as the next thing that it asks: nobody has looked at this here.
                self.assertEqual((code, said), (1, "began=1\n"))
                self.assertIn("Nobody has looked", out)


class AStopDuringADeploy(unittest.TestCase):
    """live-aws.json says on. A stop sets the concurrency to 0 at one of four moments of a deploy, whose apply does not touch it."""

    def deploy(self, when, event="push", off_at_first=False):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live-aws"], concurrency=0 if off_at_first else 5)
        aws = found_or_none(world)

        def stop(moment):
            if when == moment:
                world.concurrency = 0

        def apply():
            stop("during")
            if off_at_first:
                world.concurrency = 5  # Only then does the plan set it.
            return URL

        terraform = mock.Mock()
        terraform.apply.side_effect = apply
        real = deploy.not_stopped_since

        def checked(env, settings, aws, was):
            stop("between")
            return real(env, settings, aws, was)

        def prepare(*arguments, **options):
            return aws, terraform, plan(), "a" * 64

        def standing(aws):
            found = original(aws)
            if when == "before" and not looked:
                looked.append(True)
                world.concurrency = found = 0
            return found

        looked, original = [], deploy.standing
        out = io.StringIO()
        with redirect_stdout(out), tempfile.NamedTemporaryFile("r+") as output, mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "read_settings", lambda: ON), mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(deploy, "sign_in_with_github", lambda *a: "token"), mock.patch.object(deploy, "prepare", prepare), \
                mock.patch.object(deploy, "not_stopped_since", checked), mock.patch.object(deploy, "standing", standing), \
                mock.patch.object(deploy, "quiet_enough", lambda *a: None), mock.patch.object(deploy, "settle", lambda *a: stop("after")), \
                mock.patch.object(deploy, "rearm", lambda aws: None):
            env = ENV | {"FINGERPRINT": "a" * 64, "GITHUB_OUTPUT": output.name, "GITHUB_EVENT_NAME": event, "UNDO": "on"}
            code = deploy.main(["apply"], env=env, fetch=lambda path: [{"sha": "c" * 40}], deliver=Receiver(), sleep=lambda _: None)
        return code, terraform.apply.called, world.concurrency, out.getvalue()

    def test_with_no_stop_it_is_on_and_green(self):
        self.assertEqual(self.deploy(None)[:3], (0, True, 5))

    def test_a_stop_before_the_apply_and_nothing_is_changed(self):
        for when, event in (("before", "push"), ("between", "push"), ("between", "workflow_dispatch")):
            with self.subTest(when=when, event=event), mock.patch.object(deploy, "after_the_other_runs", lambda *a: None):
                code, applied, state, out = self.deploy(when, event)
                self.assertEqual((code, applied, state), (1, False, 0), out)
                self.assertIn("switched off before this deploy changed anything", out)

    def test_a_stop_during_or_after_the_apply_stays_and_is_red(self):
        for when in ("during", "after"):
            for event in ("push", "workflow_dispatch"):
                with self.subTest(when=when, event=event):
                    code, applied, state, out = self.deploy(when, event)
                    self.assertEqual((code, applied, state), (1, True, 0), out)
                    self.assertIn("switched off while this deploy was at work", out)

    def test_a_run_by_hand_still_switches_on_what_was_off(self):
        self.assertEqual(self.deploy(None, "workflow_dispatch", off_at_first=True)[:3], (0, True, 5))


if __name__ == "__main__":
    unittest.main()
