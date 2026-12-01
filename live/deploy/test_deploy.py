"""deploy.py against a pretended GitHub, Azure and Terraform. Nothing real is called."""

import base64
import io
import json
import pathlib
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import deploy

SUBSCRIPTION = "11111111-2222-3333-4444-555555555555"
ENV = {
    "PATH": "/usr/bin:/bin",
    "GITHUB_REPOSITORY": "oplf-svg/cloud-labs",
    "GITHUB_SHA": "a" * 40,
    "GITHUB_RUN_ID": "7",
    "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_TOKEN": "token-of-the-job",
    "AZURE_CLIENT_ID": "00000000-0000-0000-0000-000000000001",
    "AZURE_TENANT_ID": "00000000-0000-0000-0000-000000000002",
    "AZURE_SUBSCRIPTION_ID": SUBSCRIPTION,
    "AZURE_STATE_ACCOUNT": "tfstate0a1b2c3d",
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
    """GitHub's token, Azure's answers, and what was sent."""

    def __init__(self, subject, apps=None):
        self.subject, self.sent = subject, []
        self.apps = apps if apps is not None else {"ca-live-api": {"external": True, "min": 1}, "ca-live-worker": {"external": None, "min": 1}}

    def send(self, method, url, headers=None, body=None):
        self.sent.append((method, url, body))
        if "example.invalid/token" in url:
            return 200, {}, json.dumps({"value": jwt(self.subject)}).encode()
        if "login.microsoftonline.com" in url:
            return 200, {}, json.dumps({"access_token": "key"}).encode()
        found = re.search(r"/containerApps/([a-z-]+)\?", url)
        if found:
            name = found.group(1)
            if name not in self.apps:
                return 404, {}, b"{}"
            app = self.apps[name]
            if method == "PATCH":
                change = json.loads(body)["properties"]
                app["min"] = change["template"]["scale"]["minReplicas"]
                if "configuration" in change:
                    app["external"] = change["configuration"]["ingress"]["external"]
                return 202, {}, b""
            ingress = None if app["external"] is None else {"external": app["external"]}
            return 200, {}, json.dumps({"properties": {"configuration": {"ingress": ingress}, "template": {"scale": {"minReplicas": app["min"]}}}}).encode()
        if "/providers/Microsoft." in url and method == "GET":
            return 200, {}, json.dumps({"registrationState": "Registered"}).encode()
        return 500, {}, b""


def fine_rules(path):
    """GitHub's answers about the repo, for check_environments, and the newest commit of live/."""
    if "/commits?path=live" in path:
        return [{"sha": "c" * 40}]
    return None


class Settings(unittest.TestCase):
    def read(self, value):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "live.json"
            path.write_text(json.dumps(value) if not isinstance(value, str) else value)
            return deploy.read_settings(path)

    def test_the_one_in_the_repo_is_read(self):
        self.assertEqual(set(deploy.read_settings()), {"image", "stop_after_requests_in_5_minutes", "stop_after_requests_in_a_day", "passwords"})

    def test_an_image_is_named_by_its_fingerprint_and_whole_commit(self):
        good = {"image": {"digest": DIGEST, "commit": COMMIT}, "stop_after_requests_in_5_minutes": 50000, "stop_after_requests_in_a_day": 300000, "passwords": 1}
        self.assertEqual(self.read(good), good)
        for image in ({"digest": "latest", "commit": COMMIT}, {"digest": DIGEST, "commit": COMMIT[:12]}, {"digest": DIGEST}, "ghcr.io/oplf-svg/webhook-platform:latest", {"digest": DIGEST.upper(), "commit": COMMIT}):
            with self.subTest(image=image), self.assertRaises(deploy.Stop):
                self.read(good | {"image": image})

    def test_wrong_numbers_and_names_are_refused(self):
        good = {"image": None, "stop_after_requests_in_5_minutes": 50000, "stop_after_requests_in_a_day": 300000, "passwords": 1}
        self.assertEqual(self.read(good), good)
        for wrong in ({"stop_after_requests_in_5_minutes": 0}, {"stop_after_requests_in_5_minutes": 200_000}, {"stop_after_requests_in_5_minutes": True},
                      {"stop_after_requests_in_a_day": 0}, {"stop_after_requests_in_a_day": 2_000_000}, {"stop_after_requests_in_a_day": None},
                      {"stop_after_requests_in_5_minutes": 1.5}, {"passwords": 0}, {"passwords": "1"}, {"other": 1}):
            with self.subTest(wrong=wrong), self.assertRaises(deploy.Stop):
                self.read(good | wrong)
        with self.assertRaises(deploy.Stop):
            self.read("{not json")
        with self.assertRaises(deploy.Stop):
            self.read({"image": None, "passwords": 1})


class Image(unittest.TestCase):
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

    def test_an_image_without_that_signature_stops_it(self):
        def run(command, **_):
            return subprocess.CompletedProcess(command, 1, "", "no matching attestation")

        with self.assertRaises(deploy.Stop):
            deploy.check_image({"digest": DIGEST, "commit": COMMIT}, ENV, run, pathlib.Path("/tmp"))

    def test_without_an_image_nothing_is_asked(self):
        with redirect_stdout(io.StringIO()):
            deploy.check_image(None, ENV, lambda *a, **k: self.fail("asked"), pathlib.Path("/tmp"))


class Plans(unittest.TestCase):
    def test_creating_and_adjusting_the_stack_is_shown_by_name(self):
        lines = deploy.changes(plan(
            ("azapi_resource.server", ["create"], None, {"body": {}}),
            ("azapi_resource.api[0]", ["update"], {"body": {"a": 1}, "tags": {}}, {"body": {"a": 2}, "tags": {}}),
        ))
        self.assertEqual(lines, ["update azapi_resource.api[0]: body.a", "create azapi_resource.server"])

    def test_whoever_approves_sees_that_a_deploy_turns_it_on_again(self):
        off = {"body": {"properties": {"configuration": {"ingress": {"external": False}}, "template": {"containers": [{"image": "x@sha256:1"}]}}}}
        on = {"body": {"properties": {"configuration": {"ingress": {"external": True}}, "template": {"containers": [{"image": "x@sha256:2"}]}}}}
        line, = deploy.changes(plan(("azapi_resource.api[0]", ["update"], off, on)))
        self.assertEqual(line, "update azapi_resource.api[0]: body.properties.configuration.ingress.external, body.properties.template.containers[0].image")

    def test_values_are_never_printed(self):
        line, = deploy.changes(plan(("azapi_resource.action_group[0]", ["update"], {"body": {"url": "old-signature"}}, {"body": {"url": "new-signature"}})))
        self.assertNotIn("signature", line)

    def test_nothing_is_deleted_or_replaced(self):
        for actions in (["delete"], ["delete", "create"], ["create", "delete"]):
            with self.subTest(actions=actions), self.assertRaises(deploy.Stop):
                deploy.changes(plan(("azapi_resource.server", actions, {}, None)))

    def test_nothing_outside_the_stack(self):
        for address in ("azapi_resource.other", "azapi_resource.api[1]", "azapi_resource.secret[\"other\"]", "azapi_resource.reads[\"worker/feeds-json\"]", "azurerm_resource_group.live"):
            with self.subTest(address=address), self.assertRaises(deploy.Stop):
                deploy.changes(plan((address, ["create"], None, {})))

    def test_an_incomplete_plan_or_one_with_more_parts_stops(self):
        for wrong in (plan(complete=False), plan(errored=True), plan(deferred_changes=[])):
            with self.subTest(wrong=wrong), self.assertRaises(deploy.Stop):
                deploy.changes(wrong)

    def test_the_stack_lists_what_infra_declares(self):
        infra = "".join(path.read_text() for path in (deploy.LIVE / "infra").glob("*.tf"))
        declared = set(re.findall(r'^resource "([a-z_]+)" "([a-z_]+)"', infra, re.M))
        listed = {re.sub(r"\[.*\]$", "", address) for address in deploy.STACK}
        self.assertEqual({f"{kind}.{name}" for kind, name in declared}, listed)

    def test_the_mark_covers_the_settings_and_the_roles(self):
        terraform = deploy.Terraform.__new__(deploy.Terraform)
        terraform.secret = "secret"
        one = terraform.mark(plan(), {"image": None}, ENV)
        self.assertNotEqual(one, terraform.mark(plan(), {"image": {"digest": DIGEST, "commit": COMMIT}}, ENV))
        self.assertNotEqual(one, terraform.mark(plan(), {"image": None}, ENV | {"GITHUB_RUN_ATTEMPT": "2"}))
        with mock.patch.object(deploy, "ROLES", pathlib.Path(__file__)):
            self.assertNotEqual(one, terraform.mark(plan(), {"image": None}, ENV))


class Switch(unittest.TestCase):
    def go(self, step, world, rules=fine_rules):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            code = deploy.main([step], env=ENV, send=world.send, fetch=rules, sleep=lambda _: None)
        return code, out.getvalue()

    def test_stop_takes_the_api_off_the_internet_and_both_to_0(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"])
        code, out = self.go("stop", world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.apps, {"ca-live-api": {"external": False, "min": 0}, "ca-live-worker": {"external": None, "min": 0}})
        patches = [json.loads(body) for method, _, body in world.sent if method == "PATCH"]
        self.assertEqual(patches[0], {"properties": {"template": {"scale": {"minReplicas": 0, "maxReplicas": 1}}, "configuration": {"ingress": {"external": False}}}})
        self.assertIn("ca-live-api: off the internet, at least 0 replicas", out)

    def test_stop_makes_the_same_change_as_the_automatic_stop(self):
        stop = (deploy.LIVE / "infra/stop.tf").read_text()
        self.assertRegex(stop, r"configuration = \{ ingress = \{ external = false \} \}")
        self.assertRegex(stop, r"template      = \{ scale = \{ minReplicas = 0, maxReplicas = 1 \} \}")
        self.assertEqual(deploy.OFF["ca-live-api"], (False, 0))

    def test_start_puts_back_what_infra_declares(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"], {"ca-live-api": {"external": False, "min": 0}, "ca-live-worker": {"external": None, "min": 0}})
        code, out = self.go("start", world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.apps, {"ca-live-api": {"external": True, "min": 1}, "ca-live-worker": {"external": None, "min": 1}})
        apps = (deploy.LIVE / "infra/apps.tf").read_text()
        self.assertEqual(apps.count("scale   = { minReplicas = 1, maxReplicas = 1 }") + apps.count("scale = { minReplicas = 1, maxReplicas = 1 }"), 2)
        self.assertIn("external      = true", apps)

    def test_nothing_there_is_nothing_to_switch(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"], {})
        code, out = self.go("stop", world)
        self.assertEqual(code, 0, out)
        self.assertNotIn("PATCH", [method for method, _, _ in world.sent])

    def test_only_the_live_identity_may_switch(self):
        for subject in (deploy.SUBJECTS["cloud-labs"]["plan"], deploy.SUBJECTS["cloud-labs"]["apply"], deploy.SUBJECTS["cloud-labs"]["destroy"]):
            with self.subTest(subject=subject):
                world = World(subject)
                code, out = self.go("stop", world)
                self.assertEqual(code, 1)
                self.assertNotIn("PATCH", [method for method, _, _ in world.sent])

    def test_broken_rules_on_github_stop_it_before_any_token(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"])
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: ["environment live does not exist"]):
            code = deploy.main(["stop"], env=ENV, send=world.send, fetch=fine_rules, sleep=lambda _: None)
        self.assertEqual(code, 1)
        self.assertEqual(world.sent, [])
        self.assertIn("environment live does not exist", out.getvalue())

    def test_another_repo_is_refused(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"])
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            code = deploy.main(["stop"], env=ENV | {"GITHUB_REPOSITORY": "someone/cloud-labs"}, send=world.send, fetch=fine_rules, sleep=lambda _: None)
        self.assertEqual(code, 1)
        self.assertEqual(world.sent, [])


class Apply(unittest.TestCase):
    def test_nobody_has_looked(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            self.assertEqual(deploy.main(["apply"], env=ENV, send=self.fail, fetch=fine_rules), 1)
        self.assertIn("Nobody has looked", out.getvalue())

    def test_an_older_commit_is_not_deployed(self):
        def rules(path):
            return [{"sha": "c" * 40}] if "sha=main" in path else [{"sha": "d" * 40}]

        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            self.assertEqual(deploy.main(["apply"], env=ENV | {"FINGERPRINT": "f" * 64}, send=self.fail, fetch=rules), 1)
        self.assertIn("newer version", out.getvalue())

    def test_each_step_has_its_identity(self):
        self.assertEqual(deploy.SUBJECT["look"], deploy.SUBJECTS["cloud-labs"]["plan"])
        self.assertEqual({deploy.SUBJECT[step] for step in ("apply", "stop", "start")}, {deploy.LIVE_SUBJECTS["cloud-labs"]["live"]})
        self.assertTrue(deploy.LIVE_SUBJECTS["cloud-labs"]["live"].endswith(":environment:live:ref:refs/heads/main"))


class Words(unittest.TestCase):
    def test_errors_keep_no_ids(self):
        said = deploy.harmless("Error: creating Server (Subscription: \"11111111-2222-3333-4444-555555555555\"): StatusCode=409 ResourceGroupNotFound")
        self.assertNotIn(SUBSCRIPTION, "\n".join(said))
        self.assertIn("HTTP 409", "\n".join(said))


if __name__ == "__main__":
    unittest.main()
