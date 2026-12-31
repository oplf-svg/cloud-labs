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
import time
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
    "GITHUB_OUTPUT": "/dev/null",
    "GITHUB_TOKEN": "token-of-the-job",
    "AZURE_CLIENT_ID": "00000000-0000-0000-0000-000000000001",
    "AZURE_TENANT_ID": "00000000-0000-0000-0000-000000000002",
    "AZURE_SUBSCRIPTION_ID": SUBSCRIPTION,
    "AZURE_STATE_ACCOUNT": "tfstate0a1b2c3d",
    "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.invalid/token",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request",
}
DIGEST = "sha256:" + "1" * 64
LIMITS = {"stop_after_requests_in_5_minutes": 100, "stop_after_requests_in_a_day": 1000}
ON = {"on": True, "image": {"digest": DIGEST, "commit": "2" * 40}} | LIMITS
COMMIT = "2" * 40


def jwt(subject):
    part = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode()).decode().rstrip("=")
    return f"e30.{part}.c2ln"


def plan(*changes, **extra):
    return {"format_version": "1.2", "complete": True, "resource_changes": [
        {"address": address, "change": {"actions": actions, "before": before, "after": after, "after_unknown": {}}} for address, actions, before, after in changes
    ], **extra}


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
    """GitHub's token, Azure's answers, and what was sent. Azure says "busy" (409) to a change of the firewall right after another."""

    def __init__(self, subject, apps=None, addresses=("20.0.0.1", "20.0.0.2"), rules=None, servers=("psql-live-0a1b2c3d",), jobs=None, busy=0):
        self.subject, self.sent = subject, []
        self.apps = apps if apps is not None else {"ca-live": {"external": True, "min": 1}}
        self.addresses, self.servers = list(addresses), list(servers)
        self.jobs = jobs if jobs is not None else {"job-live-migrate": list(addresses), "job-live-roles": list(addresses)}
        self.rules, self.busy = dict(rules or {}), busy
        # What Azure counted, by the length of the window in seconds, and what it says of each alert. Quiet, unless a test says so.
        self.counted = {300: 0, 86400: 0}
        self.alerts = {"alert-live-requests-five-minutes": ["Healthy"], "alert-live-requests-day": ["Healthy"]}
        self.metric = {"name": {"value": "Requests"}, "errorCode": "Success"}
        self.unreadable = set()  # "metrics", or an alert's name
        self.versions = [{"name": "ca-live--0000001", "properties": {"active": True, "createdTime": "2026-12-28T00:30:00+00:00"}}]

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
        if "/providers/Microsoft.Insights/metrics?" in url:
            if "metrics" in self.unreadable:
                return 403, {}, b'{"error": {"code": "AuthorizationFailed"}}'
            first, last = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["timespan"][0].split("/")
            seconds = round((deploy.when(last) - deploy.when(first)).total_seconds())
            total = self.counted[seconds]
            # A minute without requests has no total, and an app that was off has no series at all.
            points = [{"timeStamp": first, "total": total - total // 2}, {"timeStamp": first}, {"timeStamp": last, "total": total // 2}]
            series = [{"metadatavalues": [], "data": points}] if total else []
            return 200, {}, json.dumps({"value": [self.metric | {"timeseries": series}]}).encode()
        found = re.search(r"/metricAlerts/([a-z-]+)/status\?", url)
        if found:
            name = found.group(1)
            if name in self.unreadable:
                return 403, {}, b'{"error": {"code": "AuthorizationFailed"}}'
            if name not in self.alerts:
                return 404, {}, b"{}"
            return 200, {}, json.dumps({"value": [{"properties": {"status": status}} for status in self.alerts[name]]}).encode()
        found = re.search(r"/jobs/([a-z-]+)\?", url)
        if found:
            if found.group(1) not in self.jobs:
                return 404, {}, b"{}"
            return 200, {}, json.dumps({"properties": {"outboundIpAddresses": self.jobs[found.group(1)]}}).encode()
        if "/containerApps/ca-live/revisions?" in url:
            return 200, {}, json.dumps({"value": self.versions if "ca-live" in self.apps else []}).encode()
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
            return 200, {}, json.dumps({"properties": {"latestRevisionName": self.versions[-1]["name"], "configuration": {"ingress": ingress}, "template": {"scale": {"minReplicas": app["min"]}}, "outboundIpAddresses": self.addresses}}).encode()
        if "/providers/Microsoft." in url and method == "GET":
            return 200, {}, json.dumps({"registrationState": "Registered"}).encode()
        return 500, {}, b""


def fine_rules(path):
    """GitHub's answers about the repo, for check_environments, and the newest commit of live/."""
    if "/commits?path=live" in path:
        return [{"sha": "c" * 40}]
    if "/actions/workflows/live.yml/runs?" in path:
        return {"workflow_runs": []}
    return None


class Settings(unittest.TestCase):
    def read(self, value):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "live.json"
            path.write_text(json.dumps(value) if not isinstance(value, str) else value)
            return deploy.read_settings(path)

    def test_the_one_in_the_repo_is_read(self):
        # Its values change with the release (the image, then on), so only that it is one that a deploy takes.
        self.assertEqual(set(deploy.read_settings()) - {"rehearsal"}, {"image", "on", "stop_after_requests_in_5_minutes", "stop_after_requests_in_a_day"})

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


class Rehearsal(unittest.TestCase):
    """What a look and a deploy let through as a rehearsal of the undo."""

    ONE = {"on": True, "image": {"digest": DIGEST, "commit": COMMIT}, "rehearsal": {"number": 1, "digest": DIGEST}}
    HAS = [{"name": "A", "value": "1"}, {"name": "B", "value": "2"}]

    def ordered(self, before=None, after=None, unknown=None, more=(), actions=("update",), scale=1, image="a"):
        """The plan as Terraform makes it: one setting more, and Azure's answer that is not known yet."""
        def app(env, image="a", scale=1):
            return {"type": "Microsoft.App/containerApps@2024-03-01", "body": {"properties": {"template": {"containers": [{"image": image, "env": env}], "scale": {"minReplicas": scale}}}}}
        after = [*self.HAS, {"name": "REHEARSAL", "value": "1"}] if after is None else after
        made = plan(("azapi_resource.app[0]", list(actions), app(before or self.HAS) | {"output": {"host": "h"}}, app(after, image, scale)), *more)
        made["resource_changes"][0]["change"]["after_unknown"] = {"output": True, "body": {"properties": {"template": {"containers": [{"env": [{}, {}, {}]}]}}}} | (unknown or {})
        return made

    def test_it_comes_alone_and_once(self):
        deploy.only_a_rehearsal(self.ordered(), self.ONE)
        deploy.only_a_rehearsal(plan(), {"on": True, "image": None})
        # Null on one side and nothing on the other is no change, and the look would show none.
        silent = self.ordered()
        silent["resource_changes"][0]["change"]["before"] |= {"locks": None, "timeouts": {}}
        deploy.only_a_rehearsal(silent, self.ONE)
        last = {"name": "REHEARSAL", "value": "1"}
        for wrong, settings in {
            "deployed already": (plan(), self.ONE),
            "a value": (self.ordered(after=[self.HAS[0], {"name": "B", "value": "3"}, last]), self.ONE),
            "one more setting": (self.ordered(after=[*self.HAS, {"name": "C", "value": "3"}, last]), self.ONE),
            "one setting less": (self.ordered(after=[self.HAS[0], last]), self.ONE),
            "no number": (self.ordered(after=self.HAS), self.ONE),
            "no settings": (self.ordered(after=[]), self.ONE),
            "another number": (self.ordered(after=[*self.HAS, last | {"value": "2"}]), self.ONE),
            "after another one": (self.ordered(before=[*self.HAS, last | {"value": "2"}]), self.ONE),
            "another image": (self.ordered(image="b"), self.ONE),
            "the scale": (self.ordered(scale=0), self.ONE),
            "made again": (self.ordered(actions=("delete", "create")), self.ONE),
            "not known": (self.ordered(unknown={"body": {"properties": {"template": {"containers": [{"image": True}]}}}}), self.ONE),
            "all of it not known": (self.ordered(unknown={"body": True}), self.ONE),
            "another resource": (self.ordered(more=[("azapi_resource.logs", ["update"], {"a": 1}, {"a": 2})]), self.ONE),
            "switched off": (self.ordered(), self.ONE | {"on": False}),
            "for another image": (self.ordered(), self.ONE | {"image": {"digest": "sha256:" + "9" * 64, "commit": COMMIT}}),
        }.values():
            with self.subTest(wrong=wrong, settings=settings), self.assertRaisesRegex(deploy.Stop, "rehearsal"):
                deploy.only_a_rehearsal(wrong, settings)
        # And it is what makes the new version, so that the undo has something to take back.
        self.assertTrue(deploy.brings_another_program(self.ordered()))

    def test_whoever_approves_is_told(self):
        for ordered, said, other in (({}, "takes what GitHub sends for missing", "stops on purpose"), ({"fails": "deploy"}, "stops on purpose", "for missing"), (None, None, "ehearsal")):
            settings = self.ONE | {"rehearsal": self.ONE["rehearsal"] | ordered} if ordered is not None else {"on": True, "image": self.ONE["image"]}
            out, terraform = io.StringIO(), mock.Mock()
            terraform.return_value.plan.return_value = self.ordered() if ordered is not None else plan()
            with redirect_stdout(out), mock.patch.object(deploy, "Terraform", terraform), mock.patch.object(deploy, "has_state", lambda *a: True), mock.patch.object(deploy, "refuse_what_was_undone", lambda *a: None):
                deploy.prepare("t", ENV, None, World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"]).send, pathlib.Path("/w"), settings, False)
                if ordered is not None:
                    terraform.return_value.plan.return_value = plan()
                    with self.assertRaisesRegex(deploy.Stop, "rehearsal"):
                        deploy.prepare("t", ENV, None, World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"]).send, pathlib.Path("/w"), settings, True)
            if said:
                self.assertRegex(out.getvalue(), rf"(?m)^This is rehearsal 1 of the undo: .*{said}")
            self.assertNotIn(other, out.getvalue())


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

    def test_only_the_azure_site_and_the_front_door_may_read_live_json(self):
        apps = (deploy.LIVE / "infra/apps.tf").read_text()
        (origins,) = re.findall(r'(?m)^\s*live_origins\s*=\s*"([^"]*)"', apps)
        # The site's own list of its copies: only the one on Azure. And the front door and the Azure copy's own name under it,
        # exactly as a browser sends them: https, the domain of dns/names.json, no port, no path, no other copy's name.
        places = json.loads((deploy.LIVE.parent / "site/packages/core/data/places.json").read_text())
        domain = json.loads((deploy.LIVE.parent / "dns/names.json").read_text())["domain"]
        self.assertEqual(origins.split(","), [f"https://{places['azure']}", f"https://{domain}", f"https://azure.{domain}"])
        self.assertEqual(domain, "oplf.dev")
        for other in ("aws", "gcp"):
            self.assertNotIn(f"{other}.{domain}", apps)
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

    def roles(self, ids, before=None, env=None, command=("a", "b")):
        """The job roles as Terraform shows it while its image changes: two identities, which the provider reads out of an unordered map."""
        def side(identities, image):
            return {"identity": [{"type": "UserAssigned", "identity_ids": identities}], "body": {"image": image, "command": list(command)}}
        return plan(("azapi_resource.roles[0]", ["update"], side(before or ids, "one"), side(ids, "two")))

    def test_the_order_of_a_jobs_identities_is_no_part_of_the_mark(self):
        terraform = deploy.Terraform.__new__(deploy.Terraform)
        terraform.secret = "secret"
        looked = self.roles(["id-a", "id-b"])
        swapped = self.roles(["id-b", "id-a"])
        unchanged = json.dumps(swapped)
        self.assertEqual(terraform.mark(looked, {}, ENV), terraform.mark(swapped, {}, ENV))
        self.assertEqual(terraform.handed(looked, {}, ENV), terraform.handed(swapped, {}, ENV))
        # The plan itself is left as Terraform gave it.
        self.assertEqual(json.dumps(swapped), unchanged)

    def test_other_identities_or_another_order_of_a_command_are_another_plan(self):
        terraform = deploy.Terraform.__new__(deploy.Terraform)
        terraform.secret = "secret"
        one = terraform.mark(self.roles(["id-a", "id-b"]), {}, ENV)
        for other in (self.roles(["id-a", "id-c"]), self.roles(["id-a"]), self.roles(["id-a", "id-b"], before=["id-a", "id-c"]),
                      self.roles(["id-a", "id-b"], command=("b", "a")), self.roles(["id-a", None])):
            with self.subTest(other=other):
                self.assertNotEqual(one, terraform.mark(other, {}, ENV))

    def test_the_mark_covers_the_settings(self):
        terraform = deploy.Terraform.__new__(deploy.Terraform)
        terraform.secret = "secret"
        one = terraform.mark(plan(), {"image": None}, ENV)
        self.assertNotEqual(one, terraform.mark(plan(), {"image": {"digest": DIGEST, "commit": COMMIT}}, ENV))
        self.assertNotEqual(one, terraform.mark(plan(), {"image": None}, ENV | {"GITHUB_RUN_ATTEMPT": "2"}))



class Switch(unittest.TestCase):
    def go(self, step, world, rules=fine_rules):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), mock.patch.object(deploy, "read_settings", lambda: ON):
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


# The one sentence of a refusal, and the one line of a look. Job logs are public: neither says what is not quiet.
NOT_QUIET = "Stopped. It is not quiet yet, or that could not be told, so nothing is switched on: look in Azure Monitor, and start later."
ALL_QUIET = "The start check: both request counts and both alerts read, all quiet."

# What makes a start come too early.
TOO_EARLY = {
    "five minutes over": lambda world: world.counted.update({300: 101}),
    "day over": lambda world: world.counted.update({86400: 1001}),
    "five minutes alert fired": lambda world: world.alerts.update({"alert-live-requests-five-minutes": ["Unhealthy"]}),
    "day alert fired": lambda world: world.alerts.update({"alert-live-requests-day": ["Healthy", "Unhealthy"]}),
    "no status": lambda world: world.alerts.update({"alert-live-requests-day": []}),
    "no alert": lambda world: world.alerts.pop("alert-live-requests-day"),
    "metrics unreadable": lambda world: world.unreadable.add("metrics"),
    "alert unreadable": lambda world: world.unreadable.add("alert-live-requests-five-minutes"),
    "no metric": lambda world: world.metric.update({"errorCode": "Throttled"}),
}


class Quiet(unittest.TestCase):
    """A start is refused while the stop's windows are over, or one of its alerts still stands: it would not call the stop again."""

    OFF = {"external": False, "min": 0}

    def start(self, busy=None, app=None):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"], {"ca-live": dict(app or self.OFF)}, rules={"app-20-0-0-1": ("20.0.0.1", "20.0.0.1")})
        if busy:
            busy(world)
        out = io.StringIO()
        limits = {"on": True, "image": {"digest": DIGEST, "commit": COMMIT}} | LIMITS
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), mock.patch.object(deploy, "read_settings", lambda: limits):
            code = deploy.main(["start"], env=ENV, send=world.send, fetch=fine_rules, sleep=lambda _: None, now=lambda: 1_800_000_000)
        return code, world, out.getvalue()

    def test_too_early_and_nothing_is_changed(self):
        for name, busy in TOO_EARLY.items():
            with self.subTest(name):
                code, world, out = self.start(busy)
                self.assertEqual((code, out), (1, NOT_QUIET + "\n"))
                self.assertEqual(world.apps["ca-live"], self.OFF)
                self.assertNotIn("PATCH", [method for method, _, _ in world.sent])

    def test_at_the_limits_it_starts(self):
        code, world, out = self.start(lambda world: world.counted.update({300: 100, 86400: 1000}))
        self.assertEqual(code, 0, out)
        self.assertEqual(world.apps["ca-live"], {"external": True, "min": 1})

    def test_half_off_is_off(self):
        for app in ({"external": True, "min": 0}, {"external": False, "min": 1}, {"external": None, "min": 1}):
            with self.subTest(app=app):
                code, world, out = self.start(TOO_EARLY["day alert fired"], app=app)
                self.assertEqual(code, 1, out)
                self.assertNotIn("PATCH", [method for method, _, _ in world.sent])

    def test_a_receiver_that_is_on_is_still_repaired(self):
        code, world, out = self.start(TOO_EARLY["day alert fired"], app={"external": True, "min": 1})
        self.assertEqual(code, 0, out)
        self.assertEqual(world.rules, Firewall.ONE)

    def test_live_json_off_is_not_started(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"], {"ca-live": dict(self.OFF)})
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), mock.patch.object(deploy, "read_settings", lambda: ON | {"on": False}):
            code = deploy.main(["start"], env=ENV, send=world.send, fetch=fine_rules, sleep=lambda _: None)
        self.assertEqual((code, world.sent), (1, []), out.getvalue())
        self.assertEqual(out.getvalue(), "Stopped. live.json says on false. A pull request that sets it to true, then deploy.\n")

    def test_what_is_asked(self):
        _, world, _ = self.start()
        asked = [urllib.parse.urlsplit(url) for _, url, _ in world.sent if "Microsoft.Insights" in url]
        metrics = [urllib.parse.parse_qs(one.query) for one in asked if one.path.endswith("/metrics")]
        self.assertTrue(all(one.path.endswith("/containerApps/ca-live/providers/Microsoft.Insights/metrics") for one in asked if one.path.endswith("/metrics")))
        self.assertEqual([one["timespan"] for one in metrics], [["2027-01-15T07:55:00Z/2027-01-15T08:00:00Z"], ["2027-01-14T08:00:00Z/2027-01-15T08:00:00Z"]])
        for one in metrics:
            self.assertEqual((one["metricnames"], one["aggregation"], one["interval"]), (["Requests"], ["Total"], ["PT1M"]))
        # The same names as stop.tf gives the alerts.
        stop = (deploy.LIVE / "infra/stop.tf").read_text()
        self.assertIn('name      = "alert-live-requests-${each.key}"', stop)
        self.assertEqual([one.path.split("/")[-2] for one in asked if one.path.endswith("/status")], [f"alert-live-requests-{key}" for key in ("five-minutes", "day")])
        for key in ("five-minutes", "day"):
            self.assertRegex(stop, rf"(?m)^    {key} += \{{")


class Said(unittest.TestCase):
    """Every look says whether a start would find it quiet, so that the reading is seen to work while the receiver is on. One
    line, which tells nothing about the traffic or the alerts, and never turns a look red."""

    def look(self, busy=None, event="push", settings=ON):
        world = World(deploy.SUBJECTS["cloud-labs"]["plan"])
        world.counted = {300: 7, 86400: 70}
        if busy:
            busy(world)

        def prepare(*arguments, **options):
            return deploy.Azure("token", ENV, world.send), None, plan(), "f" * 64

        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "read_settings", lambda: settings), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "prepare", prepare), mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(deploy, "look_at_once", lambda *a: None), mock.patch.object(deploy, "look_at_lost", lambda *a: None), \
                mock.patch.object(deploy, "firewall_state", lambda azure: "fits"), mock.patch.object(deploy.lost, "check", lambda *a, **k: None):
            code = deploy.main(["look"], env=ENV | {"GITHUB_EVENT_NAME": event}, send=world.send, fetch=fine_rules, sleep=lambda _: None,
                               now=lambda: 1_800_000_000)
        lines = [line for line in out.getvalue().splitlines() if line.startswith("The start check")]
        return code, lines, out.getvalue()

    def test_both_looks_say_it(self):
        for event in ("push", "schedule"):
            with self.subTest(event):
                code, lines, out = self.look(event=event)
                self.assertEqual((code, lines), (0, [ALL_QUIET]), out)

    def test_not_quiet_is_said_without_a_word_of_why_and_stays_green(self):
        for name, busy in TOO_EARLY.items():
            for event in ("push", "schedule"):
                with self.subTest(name, event=event):
                    code, lines, out = self.look(busy, event)
                    code_of = {"metrics unreadable": " (HTTP 403)", "alert unreadable": " (HTTP 403)", "no alert": " (HTTP 404)"}.get(name, "")
                    self.assertEqual((code, lines), (0, [f"The start check: not quiet, or not readable{code_of}."]), out)
                    for told in ("alert-live", "requests in", "Healthy", "101", "1001"):
                        self.assertNotIn(told, out)

    def test_without_an_image_there_is_nothing_to_read(self):
        code, lines, out = self.look(settings=ON | {"image": None, "on": False})
        self.assertEqual((code, lines), (0, []), out)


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
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), mock.patch.object(deploy, "read_settings", lambda: ON):
            self.assertEqual(deploy.main(["start"], env=ENV, send=world.send, fetch=fine_rules, sleep=lambda _: None), 0, out.getvalue())
        self.assertEqual(world.rules, self.ONE)


class Morning(unittest.TestCase):
    """The look that the clock starts: no fingerprint, red if what is live is not what main says or the firewall does not fit."""

    HOST = "https://ca-live.example.uksouth.azurecontainerapps.io"

    def look(self, the_plan, fits, stored=(41,), address=HOST, fetch=None, event="schedule", prepare=None, on=True, step="look", job=None, since_success=True, **env):
        world = World(deploy.SUBJECTS["cloud-labs"]["plan"])

        def send(method, url, headers=None, body=None):
            if url != f"{self.HOST}/live.json":
                return world.send(method, url, headers, body)
            self.assertNotIn("Authorization", headers)
            return 200, {}, json.dumps({"repository": "oplf-svg/cloud-labs", "runs": [
                {"run": number, "attempt": 1, "status": "completed", "created_at": "2026-12-20T00:00:00Z"} for number in stored]}).encode()

        def looked(azure):
            print("lost: the job looked.")
            if job:
                raise deploy.once.Failed(job)

        out = io.StringIO()
        with tempfile.NamedTemporaryFile("r") as output, redirect_stdout(out), \
                mock.patch.object(deploy.once, "covered", lambda *a, **k: since_success), \
                mock.patch.object(deploy, "prepare", prepare or (lambda *a, **k: (None, None, the_plan, "f" * 64))), \
                mock.patch.object(deploy.Azure, "address", lambda self: address), \
                mock.patch.object(deploy, "firewall_state", lambda azure: fits), \
                mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(deploy, "read_settings", lambda: {"on": on, "image": {"digest": DIGEST, "commit": COMMIT}} | LIMITS), \
                mock.patch.object(deploy, "look_at_once", lambda *a: print("once: the job counted.")), \
                mock.patch.object(deploy, "look_at_lost", looked):
            code = deploy.main([step], env=ENV | {"GITHUB_EVENT_NAME": event, "GITHUB_OUTPUT": output.name} | env, send=send,
                               fetch=fetch or github((41, 1)), sleep=lambda _: None)
            written = pathlib.Path(output.name).read_text()
        return code, out.getvalue(), written

    def test_all_well_is_green_and_gives_no_fingerprint(self):
        code, out, written = self.look(plan(), "fits")
        self.assertEqual((code, written), (0, ""), out)
        self.assertIn("lost: runs at GitHub 1, stored 1, missing 0, not seen 0\n", out)
        self.assertIn("What is live is what main says, and the database's firewall is its one rule.", out)

    def test_a_lost_event_is_red(self):
        code, out, _ = self.look(plan(), "fits", stored=(42,))
        self.assertEqual(code, 1)
        self.assertIn("Stopped. Events were lost. Finished runs of GitHub's that are not in the store: 41.\n", out)
        self.assertNotIn("What is live is what main says", out)

    def test_a_lost_event_is_passed_on_only_while_resend_is_on(self):
        today = self.look(plan(), "fits", stored=(42,))
        self.assertEqual(today[2], "")
        self.assertEqual(self.look(plan(), "fits", stored=(42,), RESEND="on"), (*today[:2], "missing=41:1\n"))
        self.assertEqual(self.look(plan(), "fits", stored=(42,), RESEND="true"), today)
        self.assertEqual(self.look(plan(), "fits", stored=(42,), RESEND="on", on=False)[2], "")

    FAILED = "Whether events were lost could not be checked, or some were: the newest run of the job job-live-lost says Failed."

    def test_a_loss_is_left_to_the_job_proof_only_where_the_workflow_says_it_follows(self):
        code, out, written = self.look(plan(), "fits", stored=(42,), RESEND="on", PROOF="follows")
        self.assertEqual((code, written), (0, "missing=41:1\npassed=1\n"), out)
        self.assertIn("passed on to be asked for again: 41.", out)
        # What the job beside the database found is judged after the request too.
        code, out, _ = self.look(plan(), "fits", stored=(42,), RESEND="on", PROOF="follows", job=self.FAILED, since_success=False)
        self.assertEqual(code, 0, out)
        self.assertNotIn("Stopped", out)

    def test_a_clean_morning_says_that_nothing_was_passed_on(self):
        self.assertEqual(self.look(plan(), "fits", PROOF="follows")[2], "passed=0\n")
        self.assertEqual(self.proof(MISSING="", PASSED="2")[0], 1)
        self.assertEqual(self.proof(MISSING="", PASSED="0")[:2], (0, "proof: the morning's look left no loss to this job.\n"))

    def test_a_failed_job_is_over_only_when_all_since_its_last_success_is_shown(self):
        code, out, _ = self.look(plan(), "fits", job=self.FAILED)
        self.assertEqual(code, 0, out)
        self.assertIn("lost: that Failed is over", out)
        code, out, _ = self.look(plan(), "fits", job=self.FAILED, since_success=False)
        self.assertEqual(code, 1)
        self.assertIn(f"Stopped. {self.FAILED}\n", out)

    def proof(self, **more):
        def fetch(path):
            return {"total_count": 0, "workflow_runs": []} if "/actions/workflows/live.yml/runs?" in path else None

        more = {"MISSING": "41:1", "PASSED": "1", "RESENT": "success", "GITHUB_RUN_ID": "7"} | more
        return self.look(plan(), "fits", step="proof", fetch=fetch, **more)

    def test_the_job_proof_is_green_only_when_the_lost_runs_are_in_the_list(self):
        code, out, _ = self.proof()
        self.assertEqual(code, 0, out)
        self.assertIn("healed: 1 lost event is in the store now: 41.\n", out)
        code, out, _ = self.proof(stored=(42,))
        self.assertEqual(code, 1)
        self.assertIn("Stopped. Events were lost. Finished runs of GitHub's that are not in the store: 41.\n", out)
        code, out, _ = self.proof(address=None)
        self.assertEqual(code, 1)
        self.assertIn("Stopped. Whether events were lost could not be checked: the receiver is off the internet.\n", out)

    def test_the_job_proof_judges_a_failed_job_too(self):
        self.assertEqual(self.proof(job=self.FAILED)[0], 0)
        code, out, _ = self.proof(job=self.FAILED, since_success=False)
        self.assertEqual(code, 1)
        self.assertIn(f"Stopped. {self.FAILED}\n", out)
        self.assertNotIn("healed:", out)

    def test_a_receiver_that_is_off_is_red(self):
        self.assertIn("Stopped. Whether events were lost could not be checked: the receiver is off the internet.\n", self.look(plan(), "fits", address=None)[1])

    def test_github_that_does_not_answer_is_red(self):
        code, out, _ = self.look(plan(), "fits", fetch=lambda path: None)
        self.assertEqual(code, 1)
        self.assertIn("Stopped. Whether events were lost could not be checked", out)

    def test_every_reason_is_said(self):
        def stops(*_, **__):
            raise deploy.Stop("Terraform stopped.")

        out = self.look(plan(), "differs", stored=(), prepare=stops)[1]
        self.assertEqual([line.split(" ")[1] for line in out.splitlines() if line.startswith("Stopped")], ["Events", "Terraform", "The"])

    def test_a_look_before_a_deploy_does_not_ask(self):
        # Else a lost event would block the deploy that repairs what lost it.
        asked = []
        code, out, written = self.look(plan(), "fits", stored=(), event="push", fetch=github((41, 1), asked=asked))
        self.assertEqual((code, written, asked), (0, f"fingerprint={'f' * 64}\n", []), out)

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



RIGHT = [
    "The receiver, asked as a stranger:",
    "ok   a delivery with a wrong signature: refused",
    "ok   a delivery without a signature: malformed",
]
SIGNATURE = re.compile("sha256=[0-9a-f]{64}")
GUID = re.compile("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class Receiver:
    """A receiver as webhook-platform should be: 401 refused to a wrong signature, 400 malformed without one. `wrong` answers
    everything with one (status, body) instead; `script` gives the answers in turn, None for no answer. Anything that is not a
    delivery goes to the pretended GitHub and Azure."""

    def __init__(self, wrong=None, script=None):
        self.wrong, self.script, self.deliveries = wrong, list(script) if script is not None else None, []
        self.world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"])

    def send(self, method, url, headers=None, body=None):
        if not url.endswith(deploy.HOOK):
            return self.world.send(method, url, headers, body)
        self.deliveries.append((method, url, dict(headers), body))
        if self.script is not None:
            answer = self.script.pop(0)
            if answer is None:
                raise OSError("no answer")
            return answer[0], {}, answer[1]
        if self.wrong is not None:
            return self.wrong[0], {}, self.wrong[1]
        if "X-Hub-Signature-256" in headers:
            return 401, {}, b'{"result":"refused"}'
        return 400, {}, b'{ "result" : "malformed" }'


class Stranger(unittest.TestCase):
    BASE = "https://ca-live.example.uksouth.azurecontainerapps.io"

    def ask(self, receiver, key=b"k" * 32):
        out, slept = io.StringIO(), []
        with redirect_stdout(out):
            try:
                deploy.ask_as_stranger(self.BASE, receiver.send, slept.append, key=key)
                stopped = False
            except deploy.Stop:
                stopped = True
        return out.getvalue().splitlines(), stopped, slept

    def test_a_receiver_that_turns_strangers_away(self):
        lines, stopped, slept = self.ask(Receiver())
        self.assertEqual((lines, stopped, slept), (RIGHT, False, []))

    def test_what_is_sent(self):
        receiver = Receiver()
        self.ask(receiver, key=b"x" * 32)
        (first, second) = receiver.deliveries
        for method, url, headers, body in (first, second):
            self.assertEqual((method, url), ("POST", self.BASE + "/hooks/github-cloud-labs"))
            self.assertEqual((headers["Content-Type"], headers["X-GitHub-Event"]), ("application/json", "workflow_run"))
            self.assertRegex(headers["X-GitHub-Delivery"], GUID)
            self.assertEqual(len(headers["X-GitHub-Delivery"]), 36)
            event = json.loads(body)
            self.assertEqual((event["repository"]["full_name"], event["workflow_run"]["id"]), ("oplf-svg/cloud-labs", 1))
        self.assertNotEqual(first[2]["X-GitHub-Delivery"], second[2]["X-GitHub-Delivery"])
        self.assertTrue(SIGNATURE.fullmatch(first[2]["X-Hub-Signature-256"]))
        # Signed with the key of this run, over exactly the body sent.
        self.assertEqual(first[2]["X-Hub-Signature-256"], "sha256=" + deploy.hmac.new(b"x" * 32, first[3], "sha256").hexdigest())
        self.assertNotIn("X-Hub-Signature-256", second[2])
        self.assertEqual(first[3], second[3])

    def test_each_run_signs_with_a_new_key(self):
        signatures = []
        for _ in range(2):
            receiver = Receiver()
            out = io.StringIO()
            with redirect_stdout(out):
                deploy.ask_as_stranger(self.BASE, receiver.send, lambda s: None)
            signatures.append(receiver.deliveries[0][2]["X-Hub-Signature-256"])
        self.assertNotEqual(*signatures)

    def test_no_secret_is_read(self):
        source = pathlib.Path(deploy.__file__).read_text()
        part = source[source.index("# The receiver, asked as a stranger."):source.index("# Terraform")]
        self.assertNotRegex(part, r"env\[|environ|SECRET|vault|token")

    def test_a_receiver_that_takes_everything(self):
        lines, stopped, _ = self.ask(Receiver(wrong=(202, b'{"result":"accepted"}')))
        self.assertTrue(stopped)
        self.assertEqual(lines, [RIGHT[0], "FAIL a delivery with a wrong signature: HTTP 202, should be refused",
                                 "FAIL a delivery without a signature: HTTP 202, should be malformed"])

    def test_the_right_status_with_another_answer(self):
        lines, stopped, _ = self.ask(Receiver(script=[(401, b'{"result":"refused","why":"x"}'), (400, b"malformed")]))
        self.assertTrue(stopped)
        self.assertEqual(lines[1:], ["FAIL a delivery with a wrong signature: HTTP 401, another answer, should be refused",
                                     "FAIL a delivery without a signature: HTTP 400, another answer, should be malformed"])

    def test_the_answers_swapped(self):
        lines, stopped, _ = self.ask(Receiver(script=[(400, b'{"result":"malformed"}'), (401, b'{"result":"refused"}')]))
        self.assertTrue(stopped)
        self.assertEqual(lines[1:], ["FAIL a delivery with a wrong signature: HTTP 400, should be refused",
                                     "FAIL a delivery without a signature: HTTP 401, should be malformed"])

    def test_one_wrong_is_enough_and_both_lines_are_printed(self):
        lines, stopped, _ = self.ask(Receiver(script=[(401, b'{"result":"refused"}'), (200, b"")]))
        self.assertTrue(stopped)
        self.assertEqual(lines, [*RIGHT[:2], "FAIL a delivery without a signature: HTTP 200, should be malformed"])

    def test_a_receiver_that_wakes(self):
        script = [None, (503, b""), (502, b""), (401, b'{"result":"refused"}'), (504, b""), (400, b'{"result":"malformed"}')]
        lines, stopped, slept = self.ask(Receiver(script=script))
        self.assertEqual((lines, stopped), (RIGHT, False))
        self.assertEqual(slept, [10, 10, 10, 10])

    def test_a_receiver_that_never_answers(self):
        lines, stopped, slept = self.ask(Receiver(script=[None] * 12))
        self.assertTrue(stopped)
        self.assertEqual(lines[1:], ["FAIL a delivery with a wrong signature: no answer, should be refused",
                                     "FAIL a delivery without a signature: no answer, should be malformed"])
        self.assertEqual(slept, [10] * 10)

    def test_a_receiver_that_stays_asleep(self):
        lines, stopped, _ = self.ask(Receiver(script=[(503, b"")] * 12))
        self.assertTrue(stopped)
        self.assertEqual(lines[1], "FAIL a delivery with a wrong signature: HTTP 503, should be refused")

    def test_another_answer_is_final(self):
        receiver = Receiver(script=[(500, b""), (401, b'{"result":"refused"}'), (400, b'{"result":"malformed"}')])
        lines, stopped, slept = self.ask(receiver)
        self.assertEqual((lines[1], stopped, slept), ("FAIL a delivery with a wrong signature: HTTP 500, should be refused", True, []))

    def test_the_lines_hold_no_address_and_no_body(self):
        lines, _, _ = self.ask(Receiver(wrong=(200, b'{"secret":"ca-live.example"}')))
        self.assertFalse(any("example" in line or "secret" in line for line in lines))

    def test_a_receiver_that_is_off(self):
        out = io.StringIO()
        with redirect_stdout(out):
            deploy.ask_as_stranger(None, self.fail, self.fail)
        self.assertEqual(out.getvalue(), "The receiver is off, so it was not asked as a stranger.\n")


class OverTheWire(unittest.TestCase):
    """The real way of sending, against a receiver on this machine that answers wrongly, and against one that is not there."""

    def test_a_wrong_receiver_over_http(self):
        seen = []

        class Wrong(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, self.headers.get("X-Hub-Signature-256"), self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"result":"accepted"}')

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Wrong)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            out = io.StringIO()
            with redirect_stdout(out), self.assertRaises(deploy.Stop):
                deploy.ask_as_stranger(f"http://127.0.0.1:{server.server_port}", deploy.direct, lambda s: None)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(out.getvalue().splitlines()[1:], ["FAIL a delivery with a wrong signature: HTTP 200, should be refused",
                                                           "FAIL a delivery without a signature: HTTP 200, should be malformed"])
        self.assertEqual([path for path, _, _ in seen], ["/hooks/github-cloud-labs"] * 2)
        self.assertTrue(SIGNATURE.fullmatch(seen[0][1]))
        self.assertIsNone(seen[1][1])

    def test_nobody_there(self):
        import socket
        with socket.socket() as place:
            place.bind(("127.0.0.1", 0))
            port = place.getsockname()[1]
        out, slept = io.StringIO(), []
        with redirect_stdout(out), self.assertRaises(deploy.Stop):
            deploy.ask_as_stranger(f"http://127.0.0.1:{port}", deploy.direct, slept.append)
        self.assertIn("FAIL a delivery with a wrong signature: no answer, should be refused", out.getvalue())
        self.assertEqual(len(slept), 10)

    def test_a_redirect_is_not_followed(self):
        seen = []

        class Elsewhere(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(self.path)
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(302)
                self.send_header("Location", "/somewhere-that-says-refused")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                seen.append(self.path)
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"result":"refused"}')

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Elsewhere)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            out = io.StringIO()
            with redirect_stdout(out), self.assertRaises(deploy.Stop):
                deploy.ask_as_stranger(f"http://127.0.0.1:{server.server_port}", deploy.direct, lambda s: None)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(seen, ["/hooks/github-cloud-labs"] * 2)
        self.assertIn("FAIL a delivery with a wrong signature: HTTP 302, should be refused", out.getvalue())

    def test_no_proxy_is_taken(self):
        with mock.patch.dict("os.environ", {"http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}):
            self.test_a_wrong_receiver_over_http()


class Bodies(unittest.TestCase):
    def test_only_exactly_the_word(self):
        for body in (b'{"result":"refused","result":"refused"}', b'{"result":"x","result":"refused"}', b'"refused"', b'["refused"]',
                     b'{"result":true}', b"\xff", b"", b"[" * 100000 + b"]" * 100000, b'{"result":"refused"} x'):
            self.assertEqual(deploy.judged((401, body), 401, "refused"), "HTTP 401, another answer", body[:40])
        for body in (b'{"result":"refused"}', b' { "result" :\n "refused" } '):
            self.assertEqual(deploy.judged((401, body), 401, "refused"), "refused")


class Address(unittest.TestCase):
    def address(self, ingress):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"])
        azure = deploy.Azure.__new__(deploy.Azure)
        azure.key, azure.env = "key", ENV

        def send(method, url, headers=None, body=None):
            if "/containerApps/ca-live?" in url:
                return 200, {}, json.dumps({"properties": {"configuration": {"ingress": ingress}}}).encode()
            return world.send(method, url, headers, body)

        azure.send = send
        return azure.address()

    def test_on_the_internet(self):
        self.assertEqual(self.address({"external": True, "fqdn": "ca-live.blue-1.uksouth.azurecontainerapps.io"}), "https://ca-live.blue-1.uksouth.azurecontainerapps.io")

    def test_off_the_internet(self):
        self.assertIsNone(self.address({"external": False, "fqdn": "ca-live.internal.blue-1.uksouth.azurecontainerapps.io"}))
        self.assertIsNone(self.address(None))

    def test_an_app_that_is_not_there_is_not_called_off(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"], apps={})
        azure = deploy.Azure.__new__(deploy.Azure)
        azure.key, azure.env, azure.send = "key", ENV, world.send
        with self.assertRaises(deploy.Stop):
            azure.address()

    def test_an_address_that_is_not_azures_is_not_asked(self):
        for host in ("evil.example.com", "ca-live.internal.blue-1.uksouth.azurecontainerapps.io", None, "x.azurecontainerapps.io/@evil"):
            with self.assertRaises(deploy.Stop):
                self.address({"external": True, "fqdn": host})


class Apply(unittest.TestCase):
    def apply(self, fails, receiver=None, send=None, rehearsal=None, back=True):
        fitted, terraform, self.waited = [], mock.Mock(), []
        if fails:
            terraform.apply.side_effect = deploy.Stop("Terraform apply failed.")
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"])
        out = io.StringIO()
        with redirect_stdout(out), tempfile.NamedTemporaryFile("r+") as output, mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (deploy.Azure("token", ENV, world.send), terraform, plan(), "f" * 64)), \
                mock.patch.object(deploy, "check_image", lambda *a: None), mock.patch.object(deploy, "register", lambda *a: None), \
                mock.patch.object(deploy, "fit_firewall", lambda azure, sleep: fitted.append(True)), \
                mock.patch.object(deploy.Azure, "standing", lambda self: {"ca-live": (receiver is not None, 1)}), \
                mock.patch.object(deploy, "newest_answers", lambda azure, sleep: self.waited.append(receiver)), \
                mock.patch.object(deploy, "read_settings", lambda: {"on": receiver is not None, "image": {"digest": DIGEST, "commit": COMMIT}} | ({"rehearsal": rehearsal} if rehearsal else {})), \
                mock.patch.object(deploy, "say_way_back", lambda *a: back and rehearsal is not None), \
                mock.patch.object(deploy.Azure, "address", lambda self: receiver):
            code = deploy.main(["apply"], env=ENV | {"FINGERPRINT": "f" * 64, "GITHUB_OUTPUT": output.name}, send=send or world.send, fetch=lambda path: {"workflow_runs": []} if "/live.yml/runs?" in path else [{"sha": "c" * 40}], sleep=lambda s: None)
            self.said = output.read()
        if rehearsal and not back:
            self.assertFalse(terraform.apply.called)
            return code, fitted, out.getvalue()
        self.assertTrue(self.said.startswith("began=1\nbefore=ca-live--0000001\n" + ("back=yes\n" if rehearsal else "") + "after=ca-live--0000001\n"), self.said)
        self.said = self.said.partition("after=ca-live--0000001\n")[2]
        return code, fitted, out.getvalue()

    HERE = "https://ca-live.example.uksouth.azurecontainerapps.io"

    def test_a_rehearsal_can_order_the_deploy_itself_to_fail(self):
        code, fitted, out = self.apply(fails=False, receiver=self.HERE, send=Receiver().send, rehearsal={"number": 2, "digest": DIGEST, "fails": "deploy"})
        # The new version answers, the firewall is right, and nobody was asked: the site keeps every answer that a stranger got.
        self.assertEqual((code, self.said, fitted, self.waited), (1, "", [True], [self.HERE]), out)
        self.assertEqual(out.splitlines()[-1], "Stopped. Rehearsal 2 of the undo lets this deploy fail here, on purpose.")
        self.assertNotIn("stranger", out)

    def test_the_other_rehearsal_leaves_the_deploy_green(self):
        code, _, out = self.apply(fails=False, receiver=self.HERE, send=Receiver().send, rehearsal={"number": 1, "digest": DIGEST})
        self.assertEqual((code, self.said), (0, "receiver=on\n"), out)

    def test_a_rehearsal_hides_no_real_failure_of_its_deploy(self):
        code, _, out = self.apply(fails=True, receiver=self.HERE, send=Receiver().send, rehearsal={"number": 2, "digest": DIGEST, "fails": "deploy"})
        self.assertEqual((code, out.splitlines()[-1]), (1, "Stopped. Terraform apply failed."))

    def test_without_a_way_back_there_is_nothing_to_rehearse(self):
        code, _, out = self.apply(fails=False, receiver=self.HERE, send=Receiver().send, rehearsal={"number": 1, "digest": DIGEST}, back=False)
        self.assertEqual((code, out.splitlines()[-1]), (1, "Stopped. The undo could not go back, so there is nothing to rehearse."))

    def test_only_a_receiver_that_is_on_and_right_is_said_to_be_on(self):
        # The arrival test starts on this word.
        here = "https://ca-live.example.uksouth.azurecontainerapps.io"
        for more, said in (({"receiver": here, "send": Receiver().send}, "receiver=on\n"), ({}, ""),
                           ({"receiver": here, "send": Receiver(wrong=(200, b"{}")).send}, "")):
            self.apply(fails=False, **more)
            self.assertEqual(self.said, said)
        self.assertEqual(self.waited, [here])
        self.apply(fails=True, receiver=here, send=Receiver().send)
        self.assertEqual((self.said, self.waited), ("", []))

    def test_the_one_before_is_not_asked_in_the_newest_ones_place(self):
        fine = {"latestRevisionName": "v2", "latestReadyRevisionName": "v2", "provisioningState": "Succeeded"}
        waits = [fine | {"latestReadyRevisionName": "v1"}, fine | {"provisioningState": "InProgress"}, {}, {"provisioningState": "Succeeded"}]
        said, slept = iter([*waits, fine]), []
        deploy.newest_answers(lambda *a, **k: {"properties": next(said)}, slept.append)
        self.assertEqual(slept, [15] * 4)
        slept.clear()
        with self.assertRaisesRegex(deploy.Stop, "newest version did not become ready in ten minutes"):
            deploy.newest_answers(lambda *a, **k: {"properties": waits[0]}, slept.append)
        self.assertEqual(sum(slept), 600)

    def test_a_deploy_waits_for_the_other_runs_before_it_does_anything(self):
        out = io.StringIO()
        with redirect_stdout(out), tempfile.NamedTemporaryFile("r") as output, mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "after_the_other_runs", mock.Mock(side_effect=deploy.Stop("Another run is at work."))):
            code = deploy.main(["apply"], env=ENV | {"FINGERPRINT": "f" * 64, "GITHUB_OUTPUT": output.name}, send=self.fail, fetch=lambda path: [{"sha": "c" * 40}], sleep=self.fail)
        self.assertEqual(code, 1)
        self.assertIn("Another run is at work.", out.getvalue())

    def test_the_firewall_is_fitted_after_an_apply(self):
        self.assertEqual(self.apply(fails=False)[:2], (0, [True]))

    def test_an_apply_of_a_receiver_that_is_off_says_so_and_asks_nothing(self):
        code, _, out = self.apply(fails=False)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[-2:], ["ca-live: off the internet, at least 1 replica", "The receiver is off, so it was not asked as a stranger."])

    def test_the_lines_come_right_after_the_final_state(self):
        code, _, out = self.apply(fails=False, receiver="https://ca-live.example.uksouth.azurecontainerapps.io", send=Receiver().send)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[-4:], ["ca-live: on the internet, at least 1 replica", *RIGHT])

    def test_a_receiver_that_lets_a_stranger_in_makes_the_deploy_red(self):
        code, _, out = self.apply(fails=False, receiver="https://ca-live.example.uksouth.azurecontainerapps.io", send=Receiver(wrong=(200, b"{}")).send)
        self.assertEqual(code, 1)
        lines = out.splitlines()
        self.assertEqual(lines[-4:-1], ["The receiver, asked as a stranger:", "FAIL a delivery with a wrong signature: HTTP 200, should be refused",
                                         "FAIL a delivery without a signature: HTTP 200, should be malformed"])
        self.assertTrue(lines[-1].startswith("Stopped. "))

    def test_no_lines_when_the_apply_broke_off(self):
        out = self.apply(fails=True, receiver="https://ca-live.example.uksouth.azurecontainerapps.io", send=Receiver().send)[2]
        self.assertNotIn("stranger", out)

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
                self.assertIn(f"the workflow live, step deploy", out)

    def test_with_the_undo_on_or_started_by_hand_it_goes_on(self):
        for env in ({"GITHUB_EVENT_NAME": "push", "UNDO": "on"}, {"GITHUB_EVENT_NAME": "workflow_dispatch", "UNDO": "off"}, {"GITHUB_EVENT_NAME": "workflow_dispatch"}):
            with self.subTest(env=env):
                code, said, out = self.apply(**env)
                # As far as the next thing that it asks: nobody has looked at this here.
                self.assertEqual((code, said), (1, "began=1\n"))
                self.assertIn("Nobody has looked", out)


class NotWhatWasLookedAt(unittest.TestCase):
    """The deploy's plan against the fingerprint of another look."""

    def apply(self, looked, now):
        terraform = deploy.Terraform.__new__(deploy.Terraform)
        terraform.secret, terraform.apply = "secret", mock.Mock()
        mark = lambda plan: f"{terraform.mark(plan, ON, ENV)}.{terraform.handed(plan, ON, ENV)}"
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(deploy, "read_settings", lambda: ON), mock.patch.object(deploy, "say_way_back", lambda *a: False), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (None, terraform, now, mark(now))):
            code = deploy.main(["apply"], env=ENV | {"FINGERPRINT": looked(mark)}, send=World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"]).send,
                               fetch=lambda path: {"workflow_runs": []} if "/live.yml/runs?" in path else [{"sha": "c" * 40}], sleep=lambda _: None)
        terraform.apply.assert_not_called()
        return code, out.getvalue()

    @staticmethod
    def changed(image):
        return plan(("azapi_resource.app[0]", ["update"], {"body": {"image": "old"}}, {"body": {"image": image}}))

    def test_the_log_names_the_resource_and_the_path_and_no_value(self):
        code, out = self.apply(lambda mark: mark(self.changed("looked-at")), self.changed("now-another"))
        self.assertEqual(code, 1, out)
        self.assertIn("azapi_resource.app[0]: differs at after.body.image\nStopped. This is not what was looked at.", out)
        for value in ("looked-at", "now-another"):
            self.assertNotIn(value, out)

    def test_hashes_that_cannot_be_read_stop_it_all_the_same(self):
        for paths in ("", ".", ".no json", '.{"a": 1}'):
            with self.subTest(paths=paths):
                code, out = self.apply(lambda mark: "e" * 64 + paths, self.changed("now"))
                self.assertEqual(code, 1, out)
                self.assertIn("Stopped. This is not what was looked at.", out)

    def test_the_mark_alone_lets_it_go_on(self):
        for paths in ("", ".", ".no json", '.{"a": 1}'):
            # The next step after the comparison. It ends the run here.
            with self.subTest(paths=paths), mock.patch.object(deploy, "before_the_apply_is_read", side_effect=deploy.Stop("It went on.")) as after:
                code, out = self.apply(lambda mark: mark(self.changed("now")).partition(".")[0] + paths, self.changed("now"))
                after.assert_called_once()
                self.assertIn("It went on.", out)
                self.assertNotIn("not what was looked at", out)


class AStopDuringADeploy(unittest.TestCase):
    """live.json says on. A stop, by hand or automatic, comes at one of four moments of a deploy; the world is Azure's."""

    def deploy(self, when, event="push", fails=False, off_at_first=False, stop_fails=False, busy=None):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"])
        if busy:
            busy(world)
        self.world = world
        for version in world.versions:
            version["properties"]["template"] = {"scale": {"minReplicas": 1}}
        app = world.apps["ca-live"]

        def version(replicas):
            number = len(world.versions) + 1
            world.versions.append({"name": f"ca-live--000000{number}", "properties": {"active": True, "createdTime": f"2026-12-28T0{number}:30:00+00:00",
                                                                                   "template": {"scale": {"minReplicas": replicas}}}})

        def stop():
            app.update(external=False, min=0)
            version(0)

        def apply():
            if when == "during":
                stop()
            # What Terraform declares wins over what was there: on, in a new version.
            app.update(external=True, min=1)
            version(1)
            if fails:
                raise deploy.Stop("Terraform apply failed.")

        def fit(azure, sleep):
            if when == "after" and app["min"]:
                stop()

        if off_at_first:
            stop()
        terraform = mock.Mock()
        terraform.apply.side_effect = apply

        def prepare(*arguments, **options):
            azure = deploy.Azure("token", ENV, world.send)
            return azure, terraform, plan(), "f" * 64

        def register(azure, sleep):
            if when == "between":
                stop()

        read = deploy.before_the_apply_is_read

        def seen(azure):
            if when == "before":
                stop()
            return read(azure)

        def switch(azure, wanted, sleep, tries=40):
            if stop_fails:
                raise deploy.Stop("Azure has not done it yet.")
            return real(azure, wanted, sleep, tries)

        real = deploy.switch
        out = io.StringIO()
        with redirect_stdout(out), tempfile.NamedTemporaryFile("r+") as output, mock.patch.object(deploy, "check_environments", lambda repo, fetch: []), \
                mock.patch.object(deploy, "prepare", prepare), mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(deploy, "register", register), mock.patch.object(deploy, "fit_firewall", fit), \
                mock.patch.object(deploy, "before_the_apply_is_read", seen), mock.patch.object(deploy, "switch", switch), \
                mock.patch.object(deploy, "newest_answers", lambda azure, sleep: None), mock.patch.object(deploy, "ask_as_stranger", lambda *a: None), \
                mock.patch.object(deploy.Azure, "address", lambda self: None), mock.patch.object(deploy, "say_way_back", lambda *a: False), \
                mock.patch.object(deploy, "read_settings", lambda: {"on": True, "image": {"digest": DIGEST, "commit": COMMIT}} | LIMITS):
            env = ENV | {"FINGERPRINT": "f" * 64, "GITHUB_OUTPUT": output.name, "GITHUB_EVENT_NAME": event, "UNDO": "on"}
            code = deploy.main(["apply"], env=env, send=world.send, fetch=lambda path: {"workflow_runs": []} if "/live.yml/runs?" in path else [{"sha": "c" * 40}], sleep=lambda s: None)
        return code, terraform.apply.called, (app["external"], app["min"]), out.getvalue()

    def test_with_no_stop_it_is_on_and_green(self):
        self.assertEqual(self.deploy(None)[:3], (0, True, (True, 1)))

    def test_a_stop_before_the_apply_and_nothing_is_changed(self):
        for when in ("before", "between"):
            for event in ("push", "workflow_dispatch"):
                if when == "before" and event == "workflow_dispatch":
                    continue  # What a person starts may switch on what was off when it looked.
                with self.subTest(when=when, event=event):
                    code, applied, state, out = self.deploy(when, event)
                    self.assertEqual((code, applied, state), (1, False, (False, 0)), out)
                    self.assertIn("switched off before this deploy changed anything", out)

    def test_a_stop_during_or_after_the_apply_leaves_it_off_and_red(self):
        for when in ("during", "after"):
            for event, fails in (("push", False), ("workflow_dispatch", False), ("push", True)):
                if when == "after" and fails:
                    continue  # fit() stands for the moment after a whole apply.
                with self.subTest(when=when, event=event, fails=fails):
                    code, applied, state, out = self.deploy(when, event, fails)
                    if when == "after":
                        # Nothing switches it on after the last look, so the stop holds by itself.
                        self.assertEqual(state, (False, 0), out)
                        continue
                    self.assertEqual((code, applied, state), (1, True, (False, 0)), out)
                    self.assertIn("switched off while this deploy was at work. It is off now", out)

    def test_it_says_so_when_it_cannot_put_it_off_again(self):
        code, _, _, out = self.deploy("during", stop_fails=True)
        self.assertEqual(code, 1)
        self.assertIn("could NOT be switched off again", out)

    def test_a_run_by_hand_still_switches_on_what_was_off(self):
        self.assertEqual(self.deploy(None, "workflow_dispatch", off_at_first=True)[:3], (0, True, (True, 1)))

    def test_a_run_by_hand_does_not_switch_on_too_early(self):
        for name, busy in TOO_EARLY.items():
            with self.subTest(name):
                code, applied, state, out = self.deploy(None, "workflow_dispatch", off_at_first=True, busy=busy)
                self.assertEqual((code, applied, state), (1, False, (False, 0)), out)
                self.assertIn(NOT_QUIET, out.splitlines())

    def test_a_push_that_a_stop_overtook_says_that_live_differs_also_when_it_is_busy(self):
        # The watcher knows the reason by these first words (.github/scripts/watch.py).
        code, applied, state, out = self.deploy("before", "push", busy=TOO_EARLY["day alert fired"])
        self.assertEqual((code, applied, state), (1, False, (False, 0)), out)
        self.assertTrue(out.splitlines()[-1].startswith("Stopped. What is live is not what main says"), out)

    def test_a_deploy_of_a_receiver_that_is_on_is_not_held_up(self):
        busy = TOO_EARLY["day alert fired"]
        self.assertEqual(self.deploy(None, "workflow_dispatch", busy=busy)[:3], (0, True, (True, 1)))
        self.assertEqual(self.deploy(None, "push", busy=busy)[:3], (0, True, (True, 1)))


if __name__ == "__main__":
    unittest.main()
