"""deploy.py against a pretended GitHub, Azure and Terraform. Nothing real is called."""

import base64
import hashlib
import http.server
import threading
import io
import json
import pathlib
import re
import subprocess
import tempfile
import urllib.parse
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
    """GitHub's token, Azure's answers, and what was sent. Azure says "busy" (409) to a change of the firewall right after another."""

    def __init__(self, subject, apps=None, addresses=("20.0.0.1", "20.0.0.2"), rules=None, servers=("psql-live-0a1b2c3d",), jobs=None, busy=0):
        self.subject, self.sent = subject, []
        self.apps = apps if apps is not None else {"ca-live": {"external": True, "min": 1}}
        self.addresses, self.servers = list(addresses), list(servers)
        self.jobs = jobs if jobs is not None else {"job-live-migrate": list(addresses), "job-live-roles": list(addresses)}
        self.rules, self.busy = dict(rules or {}), busy

    def send(self, method, url, headers=None, body=None):
        self.sent.append((method, url, body))
        if "example.invalid/token" in url:
            return 200, {}, json.dumps({"value": jwt(self.subject)}).encode()
        if "login.microsoftonline.com" in url:
            return 200, {}, json.dumps({"access_token": "key"}).encode()
        found = re.search(r"/firewallRules(?:/([^?]+))?\?", url)
        if found:
            name = urllib.parse.unquote(found.group(1) or "")
            if method == "GET":
                return 200, {}, json.dumps({"value": [{"name": n, "properties": {"startIpAddress": a, "endIpAddress": b}} for n, (a, b) in self.rules.items()]}).encode()
            if self.busy:
                self.busy -= 1
                return 409, {}, b'{"error": {"code": "ServerBusy"}}'
            if method == "PUT":
                rule = json.loads(body)["properties"]
                self.rules[name] = (rule["startIpAddress"], rule["endIpAddress"])
                return 202, {}, b""
            if method == "DELETE":
                self.rules.pop(name, None)
                return 202, {}, b""
        if re.search(r"/flexibleServers\?", url):
            return 200, {}, json.dumps({"value": [{"name": name} for name in self.servers]}).encode()
        found = re.search(r"/jobs/([a-z-]+)\?", url)
        if found:
            if found.group(1) not in self.jobs:
                return 404, {}, b"{}"
            return 200, {}, json.dumps({"properties": {"outboundIpAddresses": self.jobs[found.group(1)]}}).encode()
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
            return 200, {}, json.dumps({"properties": {"configuration": {"ingress": ingress}, "template": {"scale": {"minReplicas": app["min"]}}, "outboundIpAddresses": self.addresses}}).encode()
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
        # Its values change with the release (the image, then on), so only that it is one that a deploy takes.
        self.assertEqual(set(deploy.read_settings()), {"image", "on", "stop_after_requests_in_5_minutes", "stop_after_requests_in_a_day"})

    def test_an_image_is_named_by_its_fingerprint_and_whole_commit(self):
        good = {"image": {"digest": DIGEST, "commit": COMMIT}, "on": True, "stop_after_requests_in_5_minutes": 50000, "stop_after_requests_in_a_day": 300000}
        self.assertEqual(self.read(good), good)
        for image in ({"digest": "latest", "commit": COMMIT}, {"digest": DIGEST, "commit": COMMIT[:12]}, {"digest": DIGEST}, "ghcr.io/oplf-svg/webhook-platform:latest", {"digest": DIGEST.upper(), "commit": COMMIT}):
            with self.subTest(image=image), self.assertRaises(deploy.Stop):
                self.read(good | {"image": image})

    def test_wrong_numbers_and_names_are_refused(self):
        good = {"image": None, "on": False, "stop_after_requests_in_5_minutes": 50000, "stop_after_requests_in_a_day": 300000}
        self.assertEqual(self.read(good), good)
        for wrong in ({"stop_after_requests_in_5_minutes": 0}, {"stop_after_requests_in_5_minutes": 200_000}, {"stop_after_requests_in_5_minutes": True},
                      {"stop_after_requests_in_a_day": 0}, {"stop_after_requests_in_a_day": 2_000_000}, {"stop_after_requests_in_a_day": None},
                      {"on": True}, {"on": "false"}, {"on": 0},
                      {"stop_after_requests_in_5_minutes": 1.5}, {"passwords": 1}, {"other": 1}):
            with self.subTest(wrong=wrong), self.assertRaises(deploy.Stop):
                self.read(good | wrong)
        with self.assertRaises(deploy.Stop):
            self.read("{not json")
        with self.assertRaises(deploy.Stop):
            self.read({"image": None, "passwords": 1})


class NoPassword(unittest.TestCase):
    """The database takes Entra tokens only: no password may be in a plan, the state it shows, or the configuration."""

    def test_a_clean_plan_passes(self):
        clean = plan(("azapi_resource.server", ["create"], None, {"body": {"properties": {"authConfig": {"activeDirectoryAuth": "Enabled", "passwordAuth": "Disabled"}}}}),
                     planned_values={"root_module": {"resources": [{"values": {"body": {"properties": {"template": {"containers": [{"env": [{"name": "PLATFORM_DATABASE", "value": "Host=x;Username=id-live-app;SSL Mode=VerifyFull"}], "command": ["bash", "-c", 'PGPASSWORD="$token" psql']}]}}}}}]}})
        self.assertEqual(deploy.changes(clean), ["create azapi_resource.server"])

    def test_any_password_stops_it(self):
        server = "azapi_resource.server"
        for part, value in (
            ("after", {"body": {"properties": {"administratorLoginPassword": "x"}}}),
            ("after", {"body": {"properties": {"administratorLogin": "live_owner"}}}),
            ("after", {"body": {"properties": {"authConfig": {"passwordAuth": "Enabled"}}}}),
            ("after", {"body": {"properties": {"template": {"containers": [{"env": [{"name": "PLATFORM_DATABASE", "value": "Host=x;Password=abc"}]}]}}}}),
            ("after", {"body": {"properties": {"template": {"containers": [{"env": [{"name": "X", "value": "host=x pwd = abc"}]}]}}}}),
            ("before", {"body": {"properties": {"administratorLoginPassword": "x"}}}),
        ):
            change = plan((server, ["update"], value if part == "before" else {}, value if part == "after" else {}))
            with self.subTest(value=value), self.assertRaises(deploy.Stop) as said:
                deploy.changes(change)
            self.assertNotIn("abc", str(said.exception))
        for value in (
            {"body": {"properties": {"template": {"containers": [{"env": [{"name": "PGPASSWORD", "value": "x"}]}]}}}},
            {"name": "db-password", "body": {}},
            {"body": {"properties": {"template": {"containers": [{"env": [{"name": "PLATFORM_DATABASE", "value": "Host=x;Psw=abc"}]}]}}}},
        ):
            with self.subTest(value=value), self.assertRaises(deploy.Stop):
                deploy.changes(plan((server, ["update"], {}, value)))
        for value in (
            {"body": {"properties": {"template": {"containers": [{"env": [{"name": "DB_PASS", "value": "x"}]}]}}}},
            {"body": {"properties": {"template": {"containers": [{"env": [{"name": "URL", "value": "postgresql://u:secret@host/db"}]}]}}}},
            {"body": {"properties": {"template": {"containers": [{"env": [{"name": "X", "value": "Password: secret"}]}]}}}},
        ):
            with self.subTest(value=value), self.assertRaises(deploy.Stop):
                deploy.changes(plan((server, ["update"], {}, value)))
        # A server that does not say it is Entra only takes passwords.
        for auth in ({}, {"activeDirectoryAuth": "Enabled"}, {"activeDirectoryAuth": "Disabled", "passwordAuth": "Disabled"}):
            planned = {"root_module": {"resources": [{"address": server, "values": {"body": {"properties": {"authConfig": auth}}}}]}}
            with self.subTest(auth=auth), self.assertRaises(deploy.Stop):
                deploy.changes(plan(planned_values=planned))
        good = {"root_module": {"resources": [{"address": server, "values": {"body": {"properties": {"authConfig": {"activeDirectoryAuth": "Enabled", "passwordAuth": "Disabled"}}}}}]}}
        self.assertEqual(deploy.changes(plan(planned_values=good)), ["nothing to change"])
        for part in ("prior_state", "configuration", "planned_values", "variables", "resource_drift", "output_changes"):
            with self.subTest(part=part), self.assertRaises(deploy.Stop):
                deploy.changes(plan(**{part: {"anything": {"value": "Server=x;Password=secret"}}}))

    def test_no_file_of_the_stack_holds_one(self):
        for path in [*(deploy.LIVE / "infra").glob("*.tf"), *(deploy.LIVE / "infra/samples").glob("*.json"), deploy.LIVE / "live.json"]:
            text = re.sub(r"(?m)^\s*(#|--).*$", "", path.read_text())
            with self.subTest(path=path.name):
                self.assertIsNone(deploy.PASSWORD_VALUE.search(text))
                self.assertNotRegex(text, r"(?i)administratorlogin|random_password|ephemeral|passwordAuth\s*=\s*\"Enabled\"")


class OneCloud(unittest.TestCase):
    """The owner's rule: no process goes from AWS to Azure or back. This stack is Azure's alone."""

    def test_only_the_azure_site_may_read_live_json(self):
        apps = (deploy.LIVE / "infra/apps.tf").read_text()
        (origins,) = re.findall(r'(?m)^\s*live_origins\s*=\s*"([^"]*)"', apps)
        # The site's own list of its two copies: only the one on Azure.
        places = json.loads((deploy.LIVE.parent / "site/packages/core/data/places.json").read_text())
        self.assertEqual(origins.split(","), [f"https://{places['azure']}"])
        # Every other copy that has an address; one that is "off" (until its first release is on file) has none.
        others = [host for cloud, host in places.items() if cloud != "azure" and host != "off"]
        self.assertTrue(others)
        for host in others:
            self.assertNotIn(host, apps)

    def test_nothing_of_the_stack_names_another_cloud(self):
        files = [path for path in deploy.LIVE.rglob("*") if path.is_file() and ".terraform" not in path.parts and path.suffix in (".tf", ".hcl", ".json", ".py", ".sh", ".sql", ".yml", ".md")]
        files += [deploy.LIVE.parent / "bootstrap/azure/live.tf", deploy.LIVE.parent / "bootstrap/live.json"]
        other = re.compile(r"(?i)cloudfront|amazonaws|\baws\b|\bs3\b|dynamodb|googleapis|\bgcp\b|google cloud|\.run\.app")
        for path in files:
            text = path.read_text()
            if path.name == "test_deploy.py":
                text = text[: text.index("class OneCloud")] + text[text.index("class Image(unittest.TestCase):"):]
            with self.subTest(path=str(path.relative_to(deploy.LIVE.parent))):
                self.assertIsNone(other.search(text))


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
            ("azapi_resource.app[0]", ["update"], {"body": {"a": 1}, "tags": {}}, {"body": {"a": 2}, "tags": {}}),
        ))
        self.assertEqual(lines, ["update azapi_resource.app[0]: body.a", "create azapi_resource.server"])

    def test_whoever_approves_sees_that_a_deploy_turns_it_on_again(self):
        off = {"body": {"properties": {"configuration": {"ingress": {"external": False}}, "template": {"containers": [{"image": "x@sha256:1"}]}}}}
        on = {"body": {"properties": {"configuration": {"ingress": {"external": True}}, "template": {"containers": [{"image": "x@sha256:2"}]}}}}
        line, = deploy.changes(plan(("azapi_resource.app[0]", ["update"], off, on)))
        self.assertEqual(line, "update azapi_resource.app[0]: body.properties.configuration.ingress.external, body.properties.template.containers[0].image")

    def test_values_are_never_printed(self):
        line, = deploy.changes(plan(("azapi_resource.action_group[0]", ["update"], {"body": {"url": "old-signature"}}, {"body": {"url": "new-signature"}})))
        self.assertNotIn("signature", line)

    def test_nothing_that_holds_data_is_deleted_or_replaced(self):
        for address in ("azapi_resource.server", "azapi_resource.administrator", "azapi_resource.vault", "azapi_resource.feeds", 'azapi_resource.identity["admin"]', 'azapi_resource.identity["app"]', "azapi_resource.environment", "azapi_resource.app[0]"):
            for actions in (["delete"], ["delete", "create"], ["create", "delete"]):
                if address == "azapi_resource.app[0]" and actions != ["delete"]:
                    continue
                with self.subTest(address=address, actions=actions), self.assertRaises(deploy.Stop):
                    deploy.changes(plan((address, actions, {}, None)))

    def test_what_holds_nothing_may_be_made_again(self):
        # For example an app that Azure did not finish making, which Terraform then makes anew.
        self.assertEqual(deploy.changes(plan(("azapi_resource.app[0]", ["delete", "create"], {"body": {}}, {"body": {}}))), ["replace azapi_resource.app[0]"])

    def test_nothing_outside_the_stack(self):
        for address in ("azapi_resource.other", "azapi_resource.app[1]", "azapi_resource.secret[\"other\"]", "azapi_resource.reads[\"migrate/feeds-json\"]", "azurerm_resource_group.live"):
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

    def test_the_mark_covers_the_settings(self):
        terraform = deploy.Terraform.__new__(deploy.Terraform)
        terraform.secret = "secret"
        one = terraform.mark(plan(), {"image": None}, ENV)
        self.assertNotEqual(one, terraform.mark(plan(), {"image": {"digest": DIGEST, "commit": COMMIT}}, ENV))
        self.assertNotEqual(one, terraform.mark(plan(), {"image": None}, ENV | {"GITHUB_RUN_ATTEMPT": "2"}))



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
        self.assertEqual(world.apps, {"ca-live": {"external": False, "min": 0}})
        patches = [json.loads(body) for method, _, body in world.sent if method == "PATCH"]
        self.assertEqual(patches[0], {"properties": {"template": {"scale": {"minReplicas": 0, "maxReplicas": 1}}, "configuration": {"ingress": {"external": False}}}})
        self.assertIn("ca-live: off the internet, at least 0 replicas", out)

    def test_stop_makes_the_same_change_as_the_automatic_stop(self):
        stop = (deploy.LIVE / "infra/stop.tf").read_text()
        self.assertRegex(stop, r"configuration = \{ ingress = \{ external = false \} \}")
        self.assertRegex(stop, r"template      = \{ scale = \{ minReplicas = 0, maxReplicas = 1 \} \}")
        self.assertEqual(deploy.OFF, {"ca-live": (False, 0)})

    def test_start_puts_back_what_infra_declares(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"], {"ca-live": {"external": False, "min": 0}})
        code, out = self.go("start", world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.apps, {"ca-live": {"external": True, "min": 1}})
        apps = (deploy.LIVE / "infra/apps.tf").read_text()
        self.assertIn("scale   = { minReplicas = local.live.on ? 1 : 0, maxReplicas = 1 }", apps)
        self.assertIn("external      = local.live.on", apps)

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


class Firewall(unittest.TestCase):
    def azure(self, world):
        azure = deploy.Azure.__new__(deploy.Azure)
        azure.key, azure.env, azure.send = "key", ENV, world.send
        return azure

    def fit(self, world):
        out = io.StringIO()
        with redirect_stdout(out):
            deploy.fit_firewall(self.azure(world), lambda _: None)
        return out.getvalue()

    ONE = {"azure-services": ("0.0.0.0", "0.0.0.0")}

    def test_it_holds_the_one_rule_and_takes_out_every_other(self):
        world = World("x", rules={"app-20-0-0-1": ("20.0.0.1", "20.0.0.1"), "AllowAllAzureServicesAndResourcesWithinAzureIps": ("0.0.0.0", "0.0.0.0"),
                                  "a name, by hand": ("1.1.1.1", "1.1.1.1"), "wide": ("0.0.0.0", "255.255.255.255")})
        out = self.fit(world)
        self.assertEqual(world.rules, self.ONE)
        self.assertEqual(deploy.FIREWALL, self.ONE)
        self.assertEqual(deploy.firewall_state(self.azure(world)), "fits")
        self.assertIn("4 other rules taken out", out)
        # Counts only: the log is public.
        self.assertNotRegex(out, r"\d+\.\d+\.\d+\.\d+")

    def test_the_rule_is_put_right_whatever_it_was(self):
        for there in ({}, {"azure-services": ("0.0.0.0", "255.255.255.255")}, {"azure-services": ("20.0.0.1", "20.0.0.1")}):
            world = World("x", rules=there)
            with self.subTest(there=there):
                self.fit(world)
                self.assertEqual(world.rules, self.ONE)

    def test_the_app_and_its_addresses_play_no_part(self):
        # Azure shares the app's outbound addresses among its customers; the rule is the same before and after the app exists.
        for world in (World("x", apps={}, addresses=(), jobs={}), World("x", addresses=[f"20.0.{n // 250}.{n % 250 + 1}" for n in range(161)])):
            self.fit(world)
            self.assertEqual(world.rules, self.ONE)
            self.assertFalse([path for _, path, _ in world.sent if "/containerApps/" in path or "/jobs/" in path])

    def test_nothing_but_the_rule_is_ever_put(self):
        world = World("x", rules={"other": ("9.9.9.9", "9.9.9.9")})
        self.fit(world)
        puts = [(path, json.loads(body)) for method, path, body in world.sent if method == "PUT"]
        self.assertEqual(len(puts), 1)
        self.assertTrue(puts[0][0].endswith("/firewallRules/azure-services?api-version=2024-08-01"), puts[0][0])
        self.assertEqual(puts[0][1], {"properties": {"startIpAddress": "0.0.0.0", "endIpAddress": "0.0.0.0"}})

    def test_it_waits_while_azure_is_busy(self):
        world = World("x", busy=3, rules={"other": ("9.9.9.9", "9.9.9.9")})
        self.fit(world)
        self.assertEqual(world.rules, self.ONE)
        with self.assertRaises(deploy.Stop):
            self.fit(World("x", busy=1000))

    def test_the_look_says_when_it_differs(self):
        for there in ({}, {"wide": ("0.0.0.0", "255.255.255.255")}, self.ONE | {"another": ("0.0.0.0", "0.0.0.0")}, {"azure-services": ("0.0.0.0", "0.0.0.1")}, {"other-name": ("0.0.0.0", "0.0.0.0")}):
            with self.subTest(there=there):
                self.assertEqual(deploy.firewall_state(self.azure(World("x", rules=there))), "differs")
        self.assertEqual(deploy.firewall_state(self.azure(World("x", rules=self.ONE, apps={}))), "fits")
        self.assertEqual(deploy.firewall_state(self.azure(World("x", servers=()))), "none")

    def test_no_database_yet_changes_nothing(self):
        world = World("x", servers=())
        out = self.fit(world)
        self.assertEqual([method for method, _, _ in world.sent if method in ("PUT", "DELETE")], [])
        self.assertIn("no database yet", out)

    def test_more_than_one_database_stops_it(self):
        with self.assertRaises(deploy.Stop):
            self.fit(World("x", servers=("psql-live-0a1b2c3d", "psql-live-11111111")))

    def test_start_puts_it_right_again(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"], {"ca-live": {"external": False, "min": 0}}, rules={"app-20-0-0-1": ("20.0.0.1", "20.0.0.1")})
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            self.assertEqual(deploy.main(["start"], env=ENV, send=world.send, fetch=fine_rules, sleep=lambda _: None), 0, out.getvalue())
        self.assertEqual(world.rules, self.ONE)


class Morning(unittest.TestCase):
    """The look that the clock starts: no fingerprint, red if what is live is not what main says or the firewall does not fit."""

    def look(self, the_plan, fits):
        world = World(deploy.SUBJECTS["cloud-labs"]["plan"])
        out = io.StringIO()
        with tempfile.NamedTemporaryFile("r") as output, redirect_stdout(out), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (None, None, the_plan, "f" * 64)), \
                mock.patch.object(deploy, "firewall_state", lambda azure: fits), \
                mock.patch.object(deploy, "check_image", lambda *a: None):
            code = deploy.main(["look"], env=ENV | {"GITHUB_EVENT_NAME": "schedule", "GITHUB_OUTPUT": output.name}, send=world.send, fetch=fine_rules)
            written = pathlib.Path(output.name).read_text()
        return code, out.getvalue(), written

    def test_all_well_is_green_and_gives_no_fingerprint(self):
        code, out, written = self.look(plan(), "fits")
        self.assertEqual((code, written), (0, ""), out)
        self.assertIn("What is live is what main says", out)

    def test_switched_off_or_changed_is_red(self):
        code, out, _ = self.look(plan(("azapi_resource.app[0]", ["update"], {"body": {"a": 1}}, {"body": {"a": 2}})), "fits")
        self.assertEqual(code, 1)
        self.assertIn("not what main says", out)

    def test_a_firewall_that_does_not_fit_is_red(self):
        code, out, _ = self.look(plan(), "differs")
        self.assertEqual(code, 1)
        self.assertIn("step start", out)

    def test_before_there_is_an_app_it_is_green(self):
        self.assertEqual(self.look(plan(), "none")[0], 0)



class Apply(unittest.TestCase):
    def apply(self, fails):
        fitted, terraform = [], mock.Mock()
        if fails:
            terraform.apply.side_effect = deploy.Stop("Terraform apply failed.")
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"])
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (deploy.Azure.__new__(deploy.Azure), terraform, plan(), "f" * 64)), \
                mock.patch.object(deploy, "check_image", lambda *a: None), mock.patch.object(deploy, "register", lambda *a: None), \
                mock.patch.object(deploy, "fit_firewall", lambda azure, sleep: fitted.append(True)), \
                mock.patch.object(deploy.Azure, "standing", lambda self: {}):
            code = deploy.main(["apply"], env=ENV | {"FINGERPRINT": "f" * 64}, send=world.send, fetch=lambda path: [{"sha": "c" * 40}])
        return code, fitted, out.getvalue()

    def test_the_firewall_is_fitted_after_an_apply(self):
        self.assertEqual(self.apply(fails=False)[:2], (0, [True]))

    def test_and_also_when_the_apply_broke_off(self):
        code, fitted, out = self.apply(fails=True)
        self.assertEqual((code, fitted), (1, [True]))
        self.assertIn("Terraform apply failed", out)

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
