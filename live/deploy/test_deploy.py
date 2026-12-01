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
        self.assertEqual(set(deploy.read_settings()), {"image", "on", "stop_after_requests_in_5_minutes", "stop_after_requests_in_a_day"})
        self.assertIs(deploy.read_settings()["on"], False)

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
        for path in [*(deploy.LIVE / "infra").glob("*.tf"), *(deploy.LIVE / "infra/samples").glob("*.json"), deploy.LIVE / "live.json", *deploy.JOB]:
            text = re.sub(r"(?m)^\s*(#|--).*$", "", path.read_text())
            with self.subTest(path=path.name):
                self.assertIsNone(deploy.PASSWORD_VALUE.search(text))
                self.assertNotRegex(text, r"(?i)administratorlogin|random_password|ephemeral|passwordAuth\s*=\s*\"Enabled\"")


class Roles(unittest.TestCase):
    def test_the_administrator_only_makes_the_two_roles(self):
        sql = re.sub(r"(?m)--.*$", "", (deploy.LIVE / "roles-admin.sql").read_text())
        self.assertEqual(re.findall(r"pgaadauth_create_principal_with_oid\('([a-z-]+)', :'([a-z_]+)', 'service', false, false\)", sql),
                         [("id-live-migrate", "migrate_oid"), ("id-live-app", "app_oid")])
        self.assertNotRegex(sql, r"(?i)\balter role\b|superuser|createrole|createdb|true\)")
        self.assertIn("select 'create database platform' where not exists", sql)
        self.assertEqual(re.findall(r"(?i)\bgrant\s+(.*?);", sql), ['usage, create on schema public to "id-live-migrate"', 'usage on schema public to "id-live-app"'])

    def test_the_owner_gives_the_app_what_it_needs_and_no_more(self):
        sql = re.sub(r"(?m)--.*$", "", (deploy.LIVE / "roles.sql").read_text())
        grants = [(rights, tables) for rights, tables in re.findall(r"(?is)'grant ([a-z, ]+) on public\.%I to %I', name, 'id-live-app'\)\s+from unnest\(array\[(.*?)\]\)", sql)]
        self.assertEqual(grants, [("select, insert, update", "'inbox', 'conflicts', 'runs', 'totals'"), ("select, insert", "'orders'")])
        # Only the schema's owner, the administrator, can let the app use it; given here it would do nothing.
        self.assertNotRegex(sql, r"(?i)\bon schema\b")
        self.assertNotRegex(sql, r"(?i)\b(delete|truncate|all privileges|schema_files|createrole|create database)\b")

    def test_the_job_brings_azures_roots(self):
        roots = (deploy.LIVE / "postgres-roots.pem").read_text()
        self.assertEqual(roots.count("-----BEGIN CERTIFICATE-----"), 2)
        for fingerprint in ("CB:3C:CB:B7:60:31:E5:E0:13:8F:8D:D3:9A:23:F9:DE:47:FF:C3:5E:43:C1:14:4C:EA:27:D4:6A:5A:B1:CB:5F",
                            "C7:41:F7:0F:4B:2A:8D:88:BF:2E:71:C1:41:22:EF:53:EF:10:EB:A0:CF:A5:E6:4C:FA:20:F4:18:85:30:73:E0"):
            self.assertIn(fingerprint, roots)
        blocks = re.findall(r"-----BEGIN CERTIFICATE-----\n(.*?)-----END CERTIFICATE-----", roots, re.S)
        found = {hashlib.sha256(base64.b64decode("".join(block.split()))).hexdigest().upper() for block in blocks}
        self.assertEqual(found, {"CB3CCBB76031E5E0138F8DD39A23F9DE47FFC35E43C1144CEA27D46A5AB1CB5F", "C741F70F4B2A8D88BF2E71C14122EF53EF10EBA0CFA5E64CFA20F418853073E0"})


class RolesScript(unittest.TestCase):
    """live/roles.sh against a pretended identity endpoint and a pretended psql. Nothing real is called."""

    def run_script(self, status=200):
        asked = []

        class Endpoint(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append((self.path, self.headers.get("X-IDENTITY-HEADER"), self.request_version))
                client = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("client_id", [""])[0]
                body = json.dumps({"access_token": f"token-of-{client}", "expires_in": "3600"}).encode() if status == 200 else b'{"error":"no"}'
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Endpoint)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            (folder / "psql").write_text('#!/bin/sh\n{ echo "user=$PGUSER db=$PGDATABASE password=$PGPASSWORD ssl=$PGSSLMODE"; echo "args=$*"; head -c 40 "$PGSSLROOTCERT"; echo; cat; } >> "$CALLS"\n')
            (folder / "psql").chmod(0o755)
            (folder / "tmp").mkdir()
            env = {
                "PATH": f"{folder}:/usr/bin:/bin",
                "CALLS": str(folder / "calls"),
                "TMPDIR": str(folder / "tmp"),
                "IDENTITY_ENDPOINT": f"http://127.0.0.1:{server.server_port}/msi/token",
                "IDENTITY_HEADER": "header-of-the-platform",
                "AUDIENCE": urllib.parse.quote("https://ossrdbms-aad.database.windows.net", safe=""),
                "ADMIN_CLIENT_ID": "admin-client",
                "MIGRATE_CLIENT_ID": "migrate-client",
                "MIGRATE_OBJECT_ID": "migrate-oid",
                "APP_OBJECT_ID": "app-oid",
                "ADMIN_SQL": "-- admin part",
                "OWNER_SQL": "-- owner part",
                "ROOTS": "-----BEGIN CERTIFICATE-----\nroots\n",
            }
            done = subprocess.run(["bash", str(deploy.LIVE / "roles.sh")], env=env, capture_output=True, text=True, timeout=60)
            calls = (folder / "calls").read_text() if (folder / "calls").exists() else ""
            self.left = sorted(path.name for path in (folder / "tmp").iterdir())
        server.shutdown()
        return done, asked, calls

    def test_each_part_signs_in_with_its_own_token(self):
        done, asked, calls = self.run_script()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([path for path, _, _ in asked], [
            f"/msi/token?api-version=2019-08-01&resource=https%3A%2F%2Fossrdbms-aad.database.windows.net&client_id={client}"
            for client in ("admin-client", "migrate-client")
        ])
        self.assertEqual({header for _, header, _ in asked}, {"header-of-the-platform"})
        self.assertIn("user=id-live-admin db=postgres password=token-of-admin-client ssl=verify-full", calls)
        self.assertIn("args=--no-psqlrc --set=migrate_oid=migrate-oid --set=app_oid=app-oid --file=-", calls)
        self.assertIn("user=id-live-migrate db=platform password=token-of-migrate-client ssl=verify-full", calls)
        self.assertEqual(calls.count("-----BEGIN CERTIFICATE-----"), 2)
        self.assertIn("-- admin part", calls)
        self.assertIn("-- owner part", calls)
        self.assertNotIn("token-of", done.stdout + done.stderr)
        self.assertEqual(self.left, [], "the job leaves nothing behind")

    def test_without_a_token_nothing_is_signed_in_and_nothing_secret_is_said(self):
        done, asked, calls = self.run_script(status=400)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(calls, "")
        self.assertIn("No token for the database: HTTP/1.0 400", done.stderr)
        self.assertNotIn("header-of-the-platform", done.stdout + done.stderr)

    def test_the_script_never_prints_a_token(self):
        script = (deploy.LIVE / "roles.sh").read_text()
        self.assertIn("set -euo pipefail", script)
        self.assertNotRegex(script, r"set -x|echo[^\n]*\$(admin|owner)\b")
        self.assertIn("HTTP/1.0", script)


class OneCloud(unittest.TestCase):
    """The owner's rule: no process goes from AWS to Azure or back. This stack is Azure's alone."""

    def test_only_the_azure_site_may_read_live_json(self):
        apps = (deploy.LIVE / "infra/apps.tf").read_text()
        (origins,) = re.findall(r'(?m)^\s*live_origins\s*=\s*"([^"]*)"', apps)
        # The site's own list of its two copies: only the one on Azure.
        places = json.loads((deploy.LIVE.parent / "site/packages/core/data/places.json").read_text())
        self.assertEqual(origins.split(","), [f"https://{places['azure']}"])
        self.assertNotIn(places["aws"], apps)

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

    def test_the_mark_covers_the_settings_and_the_roles(self):
        terraform = deploy.Terraform.__new__(deploy.Terraform)
        terraform.secret = "secret"
        one = terraform.mark(plan(), {"image": None}, ENV)
        self.assertNotEqual(one, terraform.mark(plan(), {"image": {"digest": DIGEST, "commit": COMMIT}}, ENV))
        self.assertNotEqual(one, terraform.mark(plan(), {"image": None}, ENV | {"GITHUB_RUN_ATTEMPT": "2"}))
        # Each file of the job roles is part of it.
        for number in range(len(deploy.JOB)):
            other = list(deploy.JOB)
            other[number] = pathlib.Path(__file__)
            with self.subTest(file=deploy.JOB[number].name), mock.patch.object(deploy, "JOB", other):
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

    def test_it_lets_in_exactly_the_app_and_takes_out_the_rest(self):
        world = World("x", rules={"app-20-0-0-1": ("20.0.0.1", "20.0.0.1"), "app-9-9-9-9": ("9.9.9.9", "9.9.9.9"), "AllowAllAzureServicesAndResourcesWithinAzureIps": ("0.0.0.0", "0.0.0.0"), "a name, by hand": ("1.1.1.1", "1.1.1.1")})
        out = self.fit(world)
        self.assertEqual(world.rules, {"app-20-0-0-1": ("20.0.0.1", "20.0.0.1"), "app-20-0-0-2": ("20.0.0.2", "20.0.0.2")})
        self.assertEqual(deploy.firewall_state(self.azure(world)), "fits")
        # Counts only: the log is public.
        self.assertNotRegex(out, r"\d+\.\d+\.\d+\.\d+")

    def test_the_jobs_addresses_are_let_in_too(self):
        world = World("x", jobs={"job-live-migrate": ["20.0.0.1", "20.0.0.3"], "job-live-roles": None})
        self.fit(world)
        self.assertEqual(set(world.rules), {"app-20-0-0-1", "app-20-0-0-2", "app-20-0-0-3"})

    def test_it_waits_while_azure_is_busy(self):
        world = World("x", busy=3)
        self.fit(world)
        self.assertEqual(len(world.rules), 2)
        world = World("x", busy=1000)
        with self.assertRaises(deploy.Stop):
            self.fit(world)

    def test_the_look_says_when_it_does_not_fit(self):
        self.assertEqual(deploy.firewall_state(self.azure(World("x", rules={"wide": ("0.0.0.0", "255.255.255.255")}))), "differs")
        self.assertEqual(deploy.firewall_state(self.azure(World("x", apps={}))), "none")
        self.assertEqual(deploy.firewall_state(self.azure(World("x", servers=()))), "none")
        self.assertEqual(deploy.firewall_state(self.azure(World("x", addresses=(), jobs={}))), "none")
        self.assertIn("more than", deploy.firewall_state(self.azure(World("x", addresses=[f"20.0.{n // 250}.{n % 250 + 1}" for n in range(101)]))))

    def test_no_address_yet_changes_nothing(self):
        world = World("x", addresses=(), jobs={}, rules={"app-20-0-0-1": ("20.0.0.1", "20.0.0.1")})
        self.fit(world)
        self.assertEqual(world.rules, {"app-20-0-0-1": ("20.0.0.1", "20.0.0.1")})
        self.assertNotIn("DELETE", [method for method, _, _ in world.sent])

    def test_only_single_public_addresses(self):
        for addresses in (["0.0.0.0"], ["10.1.2.3"], ["172.16.0.1"], ["192.168.1.1"], ["127.0.0.1"], ["169.254.1.1"], ["100.64.0.1"], ["255.255.255.255"],
                          ["20.0.0.0/24"], ["20.0.0.256"], ["020.0.0.1"], ["2001:db8::1"], [None], [f"20.0.{n // 250}.{n % 250 + 1}" for n in range(101)]):
            world = World("x", addresses=addresses, jobs={})
            with self.subTest(addresses=addresses[:2]), self.assertRaises(deploy.Stop):
                self.fit(world)
            self.assertNotIn("PUT", [method for method, _, _ in world.sent])

    def test_more_than_one_database_stops_it(self):
        with self.assertRaises(deploy.Stop):
            self.fit(World("x", servers=("psql-live-0a1b2c3d", "psql-live-11111111")))

    def test_start_fits_it_again(self):
        world = World(deploy.LIVE_SUBJECTS["cloud-labs"]["live"], {"ca-live": {"external": False, "min": 0}}, addresses=("20.0.0.9",), jobs={}, rules={"app-20-0-0-1": ("20.0.0.1", "20.0.0.1")})
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(deploy, "check_environments", lambda repo, fetch: []):
            self.assertEqual(deploy.main(["start"], env=ENV, send=world.send, fetch=fine_rules, sleep=lambda _: None), 0, out.getvalue())
        self.assertEqual(world.rules, {"app-20-0-0-9": ("20.0.0.9", "20.0.0.9")})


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

    def test_addresses_that_cannot_be_let_in_are_red(self):
        self.assertEqual(self.look(plan(), "Azure names 101 addresses for the app, more than the firewall should hold")[0], 1)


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
