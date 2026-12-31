"""Runs deploy.py against stand-ins for GitHub, Terraform, AWS, Azure and the public site. Nothing real is called."""

import contextlib
import copy
import datetime
import email.message
import hashlib
import http.server
import io
import json
import pathlib
import re
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deploy

sys.path.insert(0, str(deploy.SCRIPTS))
from test_check_sign_in import jwt
from test_github_checks import GOOD

ACCOUNT, BUCKET = "111122223333", "tfstate-0a1b2c3d"
CLIENT_ID, SUBSCRIPTION, TENANT, STORAGE, LOOKING_ID = (f"{digit * 8}-{digit * 4}-{digit * 4}-{digit * 4}-{digit * 12}" for digit in "12345")
SECRET, SESSION, BEARER, UPLOAD_KEY, ASKING = "aws-secret-of-the-session", "aws-session-token", "azure-bearer-token", "azure-upload-key", "github-asking-token"
STORE_BEARER = "azure-storage-token"
# Where Terraform keeps the state on Azure, from the stack itself.
BACKEND = dict(re.findall(r'^ +(container_name|key) += "(.*)"$', (deploy.SITE / "infra/azure/versions.tf").read_text(), re.M))
AZURE_STATE = f"{BACKEND['container_name']}/{BACKEND['key']}"
# Each environment gives its jobs an identity of their own.
ROLES = {tier: f"arn:aws:iam::{ACCOUNT}:role/github-actions/gha-cloud-labs-{tier}" for tier in ("plan", "apply")}
CLIENTS = {"plan": LOOKING_ID, "apply": CLIENT_ID}
# The deploy of production, which may carry out any plan. What the site's own identity may is tried in SiteIdentity.
TOKENS = {tier: jwt(deploy.SUBJECTS["cloud-labs"][tier]) for tier in ROLES}
# The rules as they should be. What GitHub says about the night run and the commits has a question mark in it.
RULES = {path: answer for path, answer in GOOD.items() if "?" not in path}
GITHUB = "github-token-of-the-job"
HIDDEN = [ACCOUNT, BUCKET, *ROLES.values(), *CLIENTS.values(), SUBSCRIPTION, TENANT, STORAGE, SECRET, SESSION, BEARER, STORE_BEARER, *TOKENS.values(), ASKING, GITHUB]

FILES = {
    "404.html": b"<h1>not here</h1>",
    "_astro/Page.abc.css": b"body{}",
    "builds/react/main.js": b"1",
    "es/index.html": b"<h1>hola</h1>",
    "favicon.svg": b"<svg/>",
    "index.html": b"<h1>hello</h1>",
    "proof/index.html": b"<h1>proof</h1>",
    "robots.txt": b"User-agent: *",
}
FILES[deploy.LIST] = deploy.listing(FILES)
SAFE = {
    "referrer-policy": "strict-origin-when-cross-origin",
    "strict-transport-security": "max-age=31536000",
    "x-content-type-options": "nosniff",
    "x-frame-options": "SAMEORIGIN",
}
CLIENT = b"the upload client"
AWS_PLACE = {"bucket": "cloud-labs-site-20261124134512345600000001", "distribution": "EEXAMPLE0123", "host": "dexample0123.cloudfront.net"}
AZURE_PLACE = {"host": "lively-example-0a1b2c3d4.5.azurestaticapps.net"}


def with_list(files):
    return files | {deploy.LIST: deploy.listing(files)}


def state_of(cloud, place, more=None):
    """What Terraform says about the resources that exist."""
    if not place:
        return {"format_version": "1.0"}
    values = dict(more or {})
    # What else a test says of a resource of the place (the distribution's names) is kept beside it.
    for address, value in {
        "aws": {"aws_s3_bucket.site": {"bucket": place.get("bucket")}, "aws_cloudfront_distribution.site": {"id": place.get("distribution"), "domain_name": place.get("host")}},
        "azure": {"azapi_resource.site": {"output": {"host": place.get("host")}}},
    }[cloud].items():
        values[address] = values.get(address, {}) | value
    return {"format_version": "1.0", "values": {"root_module": {"resources": [{"address": address, "values": value} for address, value in values.items()]}}}


def change(address, *actions, before=None, after=None, unknown=None):
    return {"address": address, "change": {"actions": list(actions), "before": before, "after": after, "after_unknown": unknown or {}}}


NEW = {
    "aws": [change(address, "create", after={"name": address}, unknown={"id": True}) for address in sorted(deploy.STACK["aws"])],
    "azure": [change("azapi_resource.site", "create", after={"location": "centralus"}, unknown={"output": True})],
}
SWITCHED_ON = change("aws_cloudfront_distribution.site", "update", before={"enabled": False, "etag": "A"}, after={"enabled": True}, unknown={"etag": True, "origin": [{}]})


def kept(name):
    """What every copy tells browsers: keep what has its fingerprint in its name, and ask again for the rest."""
    return deploy.KEEP if name.startswith("_astro/") else "public, max-age=0, must-revalidate"


def headers(values):
    message = email.message.Message()
    for name, value in values.items():
        message[name] = value
    return message


class World:
    """GitHub, Terraform, both clouds and the public site, as they should answer. Whoever signs in as plan can only look."""

    def __init__(self, cloud, plan=None, place=None, token=None, **changes):
        self.cloud, self.token, self.changes, self.place = cloud, token, changes, place
        # Which identity the job's environment stands for, and whether Azure has a state of the site.
        self.tier, self.state = None, True
        self.plan = {"format_version": "1.2", "complete": True, "errored": False, "resource_changes": NEW[cloud] if plan is None else plan}
        self.ran, self.sent, self.asked, self.environments, self.slept = [], [], [], [], 0
        self.there, self.plans, self.registered, self.night, self.nights = {}, [], "Registered", "success", {}
        self.rules = copy.deepcopy(RULES)
        self.site, self.extra, self.visits, self.newest = dict(FILES), {}, 0, "c0ffee"
        # The site's own name on Azure, as Azure keeps it, and how many tries Azure takes to give a new name its token.
        self.domain, self.token_after = None, 0
        # More of the state, such as the certificate of the copy's own name.
        self.more = {}

    # What is started on the machine.
    def run(self, command, env, **options):
        line = " ".join(command)
        assert "web-identity" in line or not pathlib.Path(env["HOME"], "token").exists(), "the token is still there"
        self.ran.append(line)
        self.environments.append((line, env))
        done = lambda output="", code=0, error="": subprocess.CompletedProcess(command, code, output, error)
        for part, reply in self.changes.items():
            if part in line:
                return done(*reply)
        if command[0] == "bash":
            assert command[1].endswith("install-terraform.sh")
            return done()
        if command[0] == "terraform":
            if self.cloud == "azure" and command[2] == "init" and not self.init_on_azure(pathlib.Path(command[1].removeprefix("-chdir=")), command[3:]):
                return done("", 1, f"Error: failed to lock azure state: unexpected status 403 AuthorizationPermissionMismatch in {STORAGE}")
            return done(self.terraform(command[2:], env))
        if command[0] == "aws":
            return done(json.dumps(self.aws(command[1:], env)))
        assert command[0].endswith("/StaticSitesClient"), command
        self.uploaded = {path.relative_to(env["APP_LOCATION"]).as_posix(): path.read_bytes() for path in pathlib.Path(env["APP_LOCATION"]).rglob("*") if path.is_file()}
        assert pathlib.Path(command[0]).read_bytes() == CLIENT
        return done("Finished. " + env["DEPLOYMENT_TOKEN"])

    def init_on_azure(self, folder, arguments):
        """Terraform's backend writes an empty state if there is none, and says no if it may not."""
        remote, local = f"-backend-config=storage_account_name={STORAGE}" in arguments, (folder / "local_override.tf").exists()
        assert remote != local and not (deploy.SITE / "infra" / "azure" / "local_override.tf").exists(), "either Azure keeps the state or this copy does"
        assert local == (folder != deploy.SITE / "infra" / "azure") and (folder / "main.tf").read_text() == (deploy.SITE / "infra" / "azure" / "main.tf").read_text()
        if remote and not self.state and self.tier == "plan":
            return False
        self.state = self.state or remote
        return True

    def terraform(self, arguments, env):
        self.variables = {name: value for name, value in env.items() if name.startswith("TF_VAR_")}
        if arguments == ["show", "-json"]:
            return json.dumps(state_of(self.cloud, self.place, self.more))
        if arguments[0] == "show":
            return json.dumps(self.plan)
        if arguments[0] == "apply":
            self.place = {"aws": AWS_PLACE, "azure": AZURE_PLACE}[self.cloud]
        else:
            assert arguments[0] in ("init", "plan"), arguments
        return ""

    def aws(self, arguments, env):
        action = arguments[:2]
        given = dict(zip(arguments[2::2], arguments[3::2]))
        if action == ["sts", "assume-role-with-web-identity"]:
            assert pathlib.Path(given["--web-identity-token"].removeprefix("file://")).read_text() == TOKENS[self.tier] and given["--role-arn"] == ROLES[self.tier]
            return {"Credentials": {"AccessKeyId": "ASIAEXAMPLE", "SecretAccessKey": SECRET, "SessionToken": SESSION}}
        assert env["AWS_SESSION_TOKEN"] == SESSION
        assert self.tier == "apply" or action[1].startswith("list-"), "plan may only look"
        if action == ["pricing-plan-manager", "list-subscriptions"]:
            assert given["--region"] == "us-east-1"
            return {"subscriptionSummaries": self.plans}
        if action == ["s3api", "list-objects-v2"]:
            return {"Contents": [{"Key": name, "ETag": f'"{etag}"'} for name, etag in self.there.items()]} if self.there else {}
        if action == ["s3api", "put-object"]:
            body = pathlib.Path(given["--body"]).read_bytes()
            self.there[given["--key"]] = hashlib.md5(body).hexdigest()
            return {}
        if action == ["s3api", "delete-object"]:
            del self.there[given["--key"]]
            return {}
        if action == ["cloudfront", "create-invalidation"]:
            return {"Invalidation": {"Id": "I1"}}
        assert action == ["cloudfront", "wait"], arguments
        return {}

    # What is sent to GitHub, Azure and Microsoft.
    def send(self, method, url, headers=None, body=None):
        path = urllib.parse.urlsplit(url).path
        self.sent.append((method, path))
        for part, reply in self.changes.items():
            if part in url:
                return reply
        if url.startswith("https://token.example/"):
            return 200, {}, json.dumps({"value": self.token or TOKENS[self.tier]}).encode()
        if "login.microsoftonline.com" in url:
            form = urllib.parse.parse_qs(body.decode())
            assert form["client_id"] == [CLIENTS[self.tier]] and form["client_assertion"] == [TOKENS[self.tier]]
            return 200, {}, json.dumps({"access_token": {"https://management.azure.com/.default": BEARER, "https://storage.azure.com/.default": STORE_BEARER}[form["scope"][0]]}).encode()
        if url == deploy.CLIENT:
            return 200, {}, CLIENT
        if url == f"https://{STORAGE}.blob.core.windows.net/{AZURE_STATE}":
            assert method == "HEAD" and headers["Authorization"] == f"Bearer {STORE_BEARER}"
            return (200, {"Content-Length": "181"}, b"") if self.state else (404, {"x-ms-error-code": "BlobNotFound"}, b"")
        assert headers["Authorization"] == f"Bearer {BEARER}"
        if self.tier == "plan":
            # It may read its own resource group, and nothing here asks for that.
            return 403, {}, b'{"error": {"code": "AuthorizationFailed"}}'
        if method == "GET" and path.endswith("/providers/Microsoft.Web"):
            return 200, {}, json.dumps({"registrationState": self.registered}).encode()
        if path.endswith("/providers/Microsoft.Web/register"):
            self.registered = "Registered"
            return 200, {}, b"{}"
        if "/customDomains/" in path:
            assert path.endswith("/Microsoft.Web/staticSites/cloud-labs-site/customDomains/azure.oplf.dev"), path
            if method == "GET":
                if self.domain is None:
                    return 404, {}, b'{"error": {"code": "NotFound"}}'
                self.token_after -= 1
                given = self.domain if self.token_after < 0 else {"properties": {"status": "Validating"}}
                return 200, {}, json.dumps(given).encode()
            assert method == "PUT" and json.loads(body) == {"properties": {"validationMethod": "dns-txt-token"}}, (method, body)
            self.domain = {"name": "azure.oplf.dev", "properties": {"status": "Validating", "validationToken": TXT_TOKEN}}
            return 202, {}, b""
        if path.endswith("/listSecrets"):
            return 200, {}, json.dumps({"properties": {"apiKey": UPLOAD_KEY}}).encode()
        assert path.endswith("/resetapikey") and json.loads(body) == {"properties": {"shouldUpdateRepository": False}}, url
        return 200, {}, b""

    # What a visitor gets.
    missing = "public, max-age=0, must-revalidate"

    def ask(self, url, method="GET"):
        parts = urllib.parse.urlsplit(url)
        self.visits += 1
        self.asked.append(url)
        if parts.scheme == "https" and (method, parts.path) in self.extra:
            return self.extra[method, parts.path]
        if parts.scheme == "http":
            return self.extra.get(("GET", "/unencrypted")) or (301, headers({"Location": f"https://{parts.netloc}/"}), b"")
        if method != "GET":
            return 405, headers(SAFE), b""
        name = parts.path[1:] + "index.html" if parts.path.endswith("/") else parts.path[1:]
        if name in self.site and name != "404.html":
            kind = deploy.TYPES[pathlib.Path(name).suffix]
            # Each copy says which one it is, as its settings make it (test_copy_says_which_it_is).
            return 200, headers(SAFE | {"Content-Type": kind, "Cache-Control": kept(name), "x-copy": self.cloud}), self.site[name]
        if name + "/index.html" in self.site:
            return 301, headers(SAFE | {"Location": parts.path + "/"}), b""
        return 404, headers(SAFE | {"Content-Type": "text/html", "Cache-Control": self.missing}), self.site["404.html"]

    # What GitHub says about the night run, and about the rules.
    def fetch(self, path):
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if path in self.rules:
            return self.rules[path]
        if "/jobs?" in path:
            # The night run's jobs, as nightly-destroy.yml names them; a cloud's own may differ from the run's.
            return {"jobs": [{"name": name, "conclusion": self.nights[name] if name in self.nights else "success" if self.nights else self.night} for name in ("github", "aws", "azure", "gcp", "tell")]}
        if "/runs?" in path:
            return {"workflow_runs": [{"id": 1, "created_at": now, "status": "completed", "conclusion": self.night}]}
        if "/commits?path=site" in path:
            return [{"sha": self.newest if "sha=main" in path else "c0ffee"}]
        if "/commits?" in path:
            return [{"commit": {"committer": {"date": now}}}]
        return {"workflows": [{"id": 1, "path": ".github/workflows/nightly-destroy.yml", "state": "active"}]}

    def sleep(self, seconds):
        self.slept += 1


TXT_TOKEN = "_abc123def456ghi789jkl012mno345pq"


class Deploy(unittest.TestCase):
    def setUp(self):
        patch = unittest.mock.patch.object(deploy, "CLIENT_SHA256", hashlib.sha256(CLIENT).hexdigest())
        patch.start()
        self.addCleanup(patch.stop)

    def go(self, step, world, fingerprint=None, files=FILES, **env):
        world.tier = {"look": "plan", "apply": "apply"}[step]
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            out = folder / "out"
            for name, body in files.items():
                (out / name).parent.mkdir(parents=True, exist_ok=True)
                (out / name).write_bytes(body)
            (folder / "runner").mkdir()
            github = {
                "PATH": "/usr/bin",
                "HOME": "/home/runner",
                "RUNNER_TEMP": str(folder / "runner"),
                "GITHUB_OUTPUT": str(folder / "output"),
                "GITHUB_REPOSITORY": "oplf-svg/cloud-labs",
                "GITHUB_RUN_ATTEMPT": "1",
                "GITHUB_RUN_ID": "45383236941",
                "GITHUB_SHA": "c0ffee",
                "GITHUB_TOKEN": GITHUB,
                "ACTIONS_ID_TOKEN_REQUEST_URL": "https://token.example/?x=1",
                "ACTIONS_ID_TOKEN_REQUEST_TOKEN": ASKING,
                "AWS_ACCOUNT_ID": ACCOUNT,
                "AWS_ROLE_ARN": ROLES[world.tier],
                "AWS_STATE_BUCKET": BUCKET,
                "AZURE_CLIENT_ID": CLIENTS[world.tier],
                "AZURE_STATE_ACCOUNT": STORAGE,
                "AZURE_SUBSCRIPTION_ID": SUBSCRIPTION,
                "AZURE_TENANT_ID": TENANT,
            }
            if fingerprint:
                github["FINGERPRINT"] = fingerprint
            screen = io.StringIO()
            with contextlib.redirect_stdout(screen):
                code = deploy.main([step, world.cloud, *(["live"] if getattr(world, "live", False) else [])], env=github | env, run=world.run, send=world.send, ask=world.ask, fetch=world.fetch, sleep=world.sleep, folder=out)
            self.assertEqual(list((folder / "runner").iterdir()), [], "something was left behind")
            written = (folder / "output").read_text() if (folder / "output").exists() else ""
        output = screen.getvalue()
        for value in HIDDEN:
            self.assertNotIn(value, output)
        self.assertLessEqual(output.count(UPLOAD_KEY), 1)
        if UPLOAD_KEY in output:
            self.assertIn(f"::add-mask::{UPLOAD_KEY}\n", output)
        said = dict(line.split("=", 1) for line in written.splitlines())
        self.mark, self.same = said.pop("fingerprint", ""), said.pop("same", "")
        self.assertEqual(said, {})
        return code, output

    def looked(self, cloud, **options):
        world = World(cloud, **options)
        code, output = self.go("look", world)
        self.assertEqual(code, 0, output)
        return self.mark

    def changed(self, world):
        """Everything that was done to a cloud, not counting what was only asked."""
        started = [line for line in world.ran if " apply " in line or re.search("put-object|delete-object|create-invalidation|StaticSitesClient", line)]
        return started + [path for method, path in world.sent if method == "POST" and "oauth2" not in path]

    def test_looking_changes_nothing(self):
        for cloud in ("aws", "azure"):
            with self.subTest(cloud):
                world = World(cloud)
                code, output = self.go("look", world)
                self.assertEqual((code, self.changed(world)), (0, []), output)
                for line in NEW[cloud]:
                    self.assertIn(f"     create {line['address']}\n", output)
                self.assertTrue(output.startswith(f"9 files, {hashlib.sha256(FILES['files.txt']).hexdigest()}\n"))
                self.assertIn("The files: 9 new, 0 changed, 0 removed.\n" + "".join(f"     new {name}\n" for name in sorted(FILES)), output)
                self.assertRegex(self.mark, "^[0-9a-f]{64}$")
                self.assertTrue(all("-lock=false" in line for line in world.ran if " plan " in line))
                self.assertTrue(all("-lockfile=readonly" in line for line in world.ran if " init " in line))
                self.assertEqual(f"The settings: staticwebapp.config.json, {hashlib.sha256(deploy.SETTINGS.read_bytes()).hexdigest()}\n" in output, cloud == "azure")

    def bumpy_look(self, *bad):
        """A look at Azure's copy as it was built, where the list of files answers as said first."""
        world = World("azure", plan=[], place=AZURE_PLACE)
        world.published = dict(FILES)
        bad, ask, asked = list(bad), world.ask, []

        def bumpy(url, method="GET"):
            if url.endswith("/files.txt"):
                asked.append(url)
                if bad:
                    return bad.pop(0), {}, b""
            return ask(url, method)

        world.ask, self.waits = bumpy, []
        world.sleep = self.waits.append
        code, output = self.go("look", world)
        self.assertEqual(code, 0, output)
        return output, asked, world

    def test_one_bad_answer_to_a_visit_is_not_a_missing_file(self):
        good, once, _ = self.bumpy_look()
        same = self.same
        for bad in (502, 503, 0):
            output, asked, world = self.bumpy_look(bad)
            self.assertEqual((self.same, len(asked), output), (same, len(once) + 1, good), bad)

    def test_visits_that_stay_bad_are_asked_for_about_a_minute_and_a_404_once(self):
        _, once, _ = self.bumpy_look()
        output, asked, world = self.bumpy_look(*[502] * 40)
        self.assertTrue(0 < sum(self.waits) <= 60, self.waits)
        self.assertIn("files.txt", output)
        output, asked, world = self.bumpy_look(404)
        self.assertEqual((len(asked), self.waits), (len(once), []))

    def test_one_bad_answer_while_applying_is_not_another_site_than_was_looked_at(self):
        world = World("azure", plan=[], place=AZURE_PLACE)
        world.published = dict(FILES)
        self.assertEqual(self.go("look", world)[0], 0)
        mark, ask, bad = self.mark, world.ask, [502]
        world.ask = lambda url, method="GET": (bad.pop(), {}, b"") if bad and url.endswith("azurestaticapps.net/") else ask(url, method)
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, bad), (0, []), output)

    def test_looking_does_not_turn_anything_on(self):
        # Whoever looks may not ask whether they are on. They are where a site exists, and may not be where one is made:
        # the first time, or again after someone deleted it by hand.
        line = "     turn on static sites (Microsoft.Web) in the subscription"
        adjusted = [change("azapi_resource.site", "update", before={"x": "a"}, after={"x": "b"})]
        for registered in ("NotRegistered", "Registered"):
            for plan, place, expected in ((None, None, [line + ", if they are off"]), (None, AZURE_PLACE, [line + ", if they are off"]), ([], AZURE_PLACE, []), (adjusted, AZURE_PLACE, [])):
                world = World("azure", plan=plan, place=place)
                world.registered = registered
                code, output = self.go("look", world)
                self.assertEqual((code, self.changed(world), world.registered), (0, [], registered), output)
                self.assertEqual([text for text in output.splitlines() if "static sites" in text], expected)
                self.assertFalse([path for _, path in world.sent if "Microsoft.Web" in path])
        # Whoever deploys may ask, and says what is so.
        mark = self.looked("azure")
        for registered, expected in (("NotRegistered", [line]), ("Registered", [])):
            world = World("azure")
            world.registered = registered
            code, output = self.go("apply", world, mark)
            self.assertEqual((code, world.registered, [text for text in output.splitlines() if "static sites" in text]), (0, "Registered", expected), output)

    def test_looking_at_azure_writes_no_state(self):
        # With a state it is read where it is. Without one, or with an empty file, Terraform would write one.
        world = World("azure")
        code, output = self.go("look", world)
        mark = self.mark
        self.assertEqual((code, world.state), (0, True), output)
        self.assertTrue(any(f" init -no-color -lockfile=readonly -backend-config=storage_account_name={STORAGE}" in line for line in world.ran))
        for reply in (None, (200, {"Content-Length": "0"}, b"")):
            world = World("azure", **({"/site/terraform.tfstate": reply} if reply else {}))
            world.state = False
            code, output = self.go("look", world)
            self.assertEqual((code, world.state, self.changed(world)), (0, False, []), output)
            self.assertTrue(any(line.endswith(" init -no-color -lockfile=readonly") for line in world.ran))
            # It comes to the same, so the deploy that follows does what was looked at, and writes the state.
            self.assertEqual(self.mark, mark)
            world = World("azure")
            world.state = False
            code, output = self.go("apply", world, mark)
            self.assertEqual((code, world.state), (0, True), output)

    def test_stops_if_azure_does_not_say_whether_there_is_a_state(self):
        for reply in ((403, {"x-ms-error-code": "AuthorizationPermissionMismatch"}, b""), (404, {"x-ms-error-code": "ContainerNotFound"}, b""), (404, {}, b""), (500, {}, b""), (304, {}, b"")):
            with self.subTest(reply):
                world = World("azure", **{"/site/terraform.tfstate": reply})
                code, output = self.go("look", world)
                self.assertEqual((code, self.changed(world), any(line.startswith("terraform") for line in world.ran)), (1, [], False))
                self.assertEqual(output.splitlines()[-1], f"Stopped. Azure refused to say whether there is a state: HTTP {reply[0]}.")

    def test_looking_says_what_would_change_for_visitors(self):
        expected = "The files: 1 new, 2 changed, 2 removed.\n     new robots.txt\n     changed files.txt\n     changed index.html\n     removed (a name that the site does not use)\n     removed old/index.html\n"
        before = with_list({name: body for name, body in FILES.items() if name not in ("robots.txt", "files.txt")} | {"index.html": b"before", "old/index.html": b"old"})
        world = World("aws", plan=[], place=AWS_PLACE)
        world.there = {name: hashlib.md5(body).hexdigest() for name, body in before.items()} | {"::error::pwned": "0" * 32}
        code, output = self.go("look", world)
        self.assertIn(expected, output)
        self.assertIn("The stack:\n     nothing to change\n", output)
        self.assertNotIn("pwned", output)
        world = World("azure", plan=[], place=AZURE_PLACE)
        world.site = dict(before)
        code, output = self.go("look", world)
        self.assertIn(expected.replace("2 removed", "1 removed").replace("     removed (a name that the site does not use)\n", ""), output)
        # A list that says something else is not repeated.
        world.site[deploy.LIST] = b"0" * 64 + b"  ::error::pwned\n"
        code, output = self.go("look", world)
        self.assertEqual((code, "pwned" in output, [url for url in world.asked if "pwned" in url]), (0, False, []))

    def test_a_look_by_the_clock_is_red_if_there_is_anything_to_do(self):
        place = {"aws": AWS_PLACE, "azure": AZURE_PLACE}
        adjusted = {"aws": SWITCHED_ON, "azure": change("azapi_resource.site", "update", before={"x": "a"}, after={"x": "b"})}

        def look(cloud, plan, live, **env):
            world = World(cloud, plan=plan, place=live and place[cloud])
            world.there = {name: hashlib.md5(body).hexdigest() for name, body in (live or {}).items()}
            world.site = dict(live or {})
            code, output = self.go("look", world, **env)
            self.assertEqual(self.changed(world), [])
            return code, output

        for cloud in place:
            by_clock = {"GITHUB_EVENT_NAME": "schedule"}
            code, output = look(cloud, [], FILES, **by_clock)
            self.assertEqual((code, self.mark), (0, ""), output)
            self.assertTrue(output.endswith("\nWhat is live is what main says.\n"), output)
            # A push says so to quiet.py, with a mark all the same: the deploy may still be wanted.
            code, output = look(cloud, [], FILES, GITHUB_EVENT_NAME="push")
            self.assertEqual((code, self.same), (0, "1"), output)
            self.assertRegex(self.mark, "^[0-9a-f]{64}$")
            for what, plan, live in (
                ("create ", None, None),
                (f"update {adjusted[cloud]['address']}", [adjusted[cloud]], FILES),
                ("9 new, 0 changed, 0 removed", [], {"404.html": FILES["404.html"]} if cloud == "azure" else {}),
                ("0 new, 1 changed, 0 removed", [], FILES | {"index.html": b"by hand"}),
                ("0 new, 1 changed, 0 removed", [], FILES | {"404.html": b"by hand"}),
                ("0 new, 2 changed, 1 removed", [], with_list(FILES | {"index.html": b"before", "old/index.html": b"old"})),
                ("1 new, 1 changed, 0 removed", [], with_list({name: body for name, body in FILES.items() if name not in ("robots.txt", deploy.LIST)})),
                # Azure has no list of its own, so what its own list does not name is not seen there.
                *([("0 new, 0 changed, 1 removed", [], FILES | {"old/index.html": b"old"})] if cloud == "aws" else []),
            ):
                with self.subTest(cloud=cloud, what=what):
                    code, output = look(cloud, plan, live, **by_clock)
                    self.assertEqual((code, self.mark), (1, ""), output)
                    self.assertIn(what, output)
                    self.assertTrue(output.endswith("\nStopped. What is live is not what main says: somebody has changed it, or a deploy has still to run.\n"), output)
                    # Whoever starts it wants to see that, and may deploy it.
                    for env in ({}, {"GITHUB_EVENT_NAME": "push"}, {"GITHUB_EVENT_NAME": "workflow_dispatch"}):
                        code, output = look(cloud, plan, live, **env)
                        self.assertEqual(code, 0, output)
                        self.assertRegex(self.mark, "^[0-9a-f]{64}$")
                        self.assertEqual(self.same, "0", output)
                        self.assertNotIn("What is live", output)

    def test_does_what_was_looked_at_on_aws(self):
        old = {"old/index.html": "0" * 32}
        first = World("aws")
        first.there = dict(old)
        self.go("look", first)
        world = World("aws")
        code, output = self.go("apply", world, self.mark)
        self.assertEqual(code, 0, output)
        self.assertEqual(world.there, {name: hashlib.md5(body).hexdigest() for name, body in FILES.items()})
        puts = {re.search("--key (.+?) --body", line).group(1): line for line in world.ran if "put-object" in line}
        self.assertEqual(set(puts), set(FILES))
        self.assertTrue(all(f"--bucket {AWS_PLACE['bucket']} " in line for line in puts.values()))
        self.assertIn("--content-type text/html; charset=utf-8 --cache-control public, max-age=0, s-maxage=31536000, must-revalidate", puts["proof/index.html"])
        self.assertIn("--content-type text/css; charset=utf-8 --cache-control public, max-age=31536000, immutable", puts["_astro/Page.abc.css"])
        self.assertIn("--cache-control public, max-age=0,", puts["files.txt"])
        # Nobody keeps the page of what does not exist: the front door would, for the year that the others say.
        self.assertIn("--cache-control public, max-age=0, must-revalidate", puts["404.html"])
        self.assertNotIn("s-maxage", puts["404.html"])
        verbs = [line.split()[2] for line in world.ran if line.startswith("terraform")]
        self.assertEqual(verbs, ["init", "show", "plan", "show", "apply", "show"])
        self.assertLess(max(i for i, line in enumerate(world.ran) if " apply " in line), min(i for i, line in enumerate(world.ran) if "put-object" in line))
        self.assertEqual(json.loads(world.variables["TF_VAR_addresses"]), ["/", "/_astro/Page.abc.css", "/builds/react/main.js", "/es/", "/favicon.svg", "/files.txt", "/proof/", "/robots.txt"])
        # It is off, so nobody is told that it works.
        self.assertEqual((world.variables["TF_VAR_on_free_plan"], world.visits), ("false", 0))
        self.assertIn("9 files are there, 0 were removed.\nThe distribution is off until it is on the free plan, so nothing is public yet. See site/README.md.\naws.oplf.dev: there is no certificate yet.\noplf.dev and aws.oplf.dev: there is no certificate yet.\n", output)

    def test_removes_what_was_shown_to_be_removed(self):
        def world():
            here = World("aws", plan=[], place=AWS_PLACE)
            here.there = {"old/index.html": "0" * 32}
            return here

        self.go("look", world())
        now = world()
        code, output = self.go("apply", now, self.mark)
        self.assertEqual((code, set(now.there)), (0, set(FILES)))
        self.assertIn("9 files are there, 1 were removed.\n", output)

    def test_the_name_is_said_last_and_never_holds_up_the_pages(self):
        free = {"planTier": "FREE", "status": "ACTIVE", "resourceArns": [f"arn:aws:cloudfront::{ACCOUNT}:distribution/{AWS_PLACE['distribution']}"]}
        for status, code in (("PENDING_VALIDATION", 0), ("VALIDATION_TIMED_OUT", 1)):
            with self.subTest(status=status):
                world = World("aws", plan=[SWITCHED_ON], place=AWS_PLACE)
                world.plans, world.more = [free], certificate(status)
                self.go("look", world)
                world = World("aws", plan=[SWITCHED_ON], place=AWS_PLACE)
                world.plans, world.more = [free], certificate(status)
                got, output = self.go("apply", world, self.mark)
                self.assertEqual(got, code, output)
                # The files, their invalidation and their check come first, whatever ACM says.
                self.assertEqual(len([line for line in world.ran if "put-object" in line]), len(FILES))
                self.assertTrue(any("create-invalidation" in line for line in world.ran))
                self.assertIn("ok   8 addresses with the bytes that were built: all\n", output)
                after = output.split("ok   8 addresses with the bytes that were built: all\n", 1)[1]
                if code == 0:
                    self.assertIn("aws.oplf.dev: ACM waits for its record. In the dns stack's DNS_PROOFS: ", after)
                    # The front door comes after the copy's own name, and says that it was not asked.
                    self.assertTrue(after.endswith("\noplf.dev: not the front door yet, so it is not asked.\n"), after)
                else:
                    self.assertIn("ACM's certificate is VALIDATION_TIMED_OUT. A person looks at it.", after)

    def test_the_copys_name_is_asked_once_the_distribution_has_it(self):
        free = {"planTier": "FREE", "status": "ACTIVE", "resourceArns": [f"arn:aws:cloudfront::{ACCOUNT}:distribution/{AWS_PLACE['distribution']}"]}
        served = certificate("ISSUED") | serving("aws.oplf.dev")

        def apply(more, name=None):
            world = World("aws", plan=[SWITCHED_ON], place=AWS_PLACE)
            world.plans, world.more = [free], more
            self.go("look", world)
            world = World("aws", plan=[SWITCHED_ON], place=AWS_PLACE)
            world.plans, world.more = [free], more
            if name:
                real = world.ask
                world.ask = lambda url, method="GET", real=real: name(url) if url.startswith("https://aws.oplf.dev/") else real(url, method)
            return world, *self.go("apply", world, self.mark)

        world, code, output = apply(served)
        self.assertIn("https://aws.oplf.dev/files.txt", world.asked)
        self.assertIn("aws.oplf.dev: the same files.txt as was built, from the copy on aws.\n", output)
        # After what is said of the certificates.
        self.assertLess(output.index("aws.oplf.dev: ACM's certificate is issued, and the distribution answers for the name."), output.index("aws.oplf.dev: the same files.txt"))

        # Another copy, or none, answers for it: red, after the pages and their check.
        listing = FILES[deploy.LIST]
        for answer, wrong in ((lambda url: (200, headers(SAFE | {"x-copy": "azure"}), listing), "x-copy says azure"),
                              (lambda url: (200, headers(SAFE), listing), "no x-copy"),
                              (lambda url: (200, headers(SAFE | {"x-copy": "<script>attacker"}), listing), "no x-copy")):
            with self.subTest(wrong=wrong):
                world, code, output = apply(served, answer)
                self.assertEqual(code, 1, output)
                self.assertIn("ok   8 addresses with the bytes that were built: all\n", output)
                self.assertIn(f"aws.oplf.dev does not answer as the copy on aws: {wrong}.", output)
                # The front door is still asked, and said, before it stops.
                self.assertLess(output.index("oplf.dev: not the front door yet"), output.index("Stopped. aws.oplf.dev does not answer"))
                self.assertNotIn("attacker", output)

        # Before the distribution has the name, nobody asks it.
        for more in (certificate(), certificate("ISSUED")):
            world, code, output = apply(more)
            self.assertNotIn("https://aws.oplf.dev/files.txt", world.asked)

    def test_is_on_only_while_it_is_on_the_free_plan(self):
        free = {"planTier": "FREE", "status": "ACTIVE", "resourceArns": [f"arn:aws:cloudfront::{ACCOUNT}:distribution/{AWS_PLACE['distribution']}", f"arn:aws:wafv2:us-east-1:{ACCOUNT}:global/webacl/x/y"]}

        def at(plans, fingerprint=None):
            world = World("aws", plan=[SWITCHED_ON], place=AWS_PLACE)
            world.plans = plans
            return world, *self.go("apply" if fingerprint else "look", world, fingerprint)

        world, code, output = at([free])
        self.assertIn("The distribution is on the free plan.\nThe stack:\n     update aws_cloudfront_distribution.site: enabled, then also etag\n", output)
        world, code, output = at([free], self.mark)
        self.assertEqual((code, world.variables["TF_VAR_on_free_plan"]), (0, "true"), output)
        order = [[index for index, line in enumerate(world.ran) if word in line] for word in ("put-object", "create-invalidation --distribution-id EEXAMPLE0123 --paths /* ", "wait invalidation-completed --distribution-id EEXAMPLE0123 --id I1 ")]
        self.assertEqual([len(found) for found in order], [len(FILES), 1, 1])
        self.assertEqual(sum(order, []), sorted(sum(order, [])))
        self.assertIn("https://dexample0123.cloudfront.net/\nok   8 addresses with the bytes that were built: all\n", output)
        self.assertNotIn("FAIL", output)

        for plans in ([], [free | {"resourceArns": [f"arn:aws:cloudfront::{ACCOUNT}:distribution/ANOTHER"]}]):
            world, code, output = at(plans)
            self.assertEqual((code, world.variables["TF_VAR_on_free_plan"]), (0, "false"))
            self.assertIn("The distribution is not on the free plan.", output)
        for wrong, said in (({"planTier": "PRO"}, "a plan that costs money"), ({"status": "SYNC_IN_PROGRESS"}, "not active yet"), ({"status": "FAILED"}, "not active yet")):
            world, code, output = at([free | wrong])
            self.assertEqual((code, self.changed(world), any(" plan " in line for line in world.ran)), (1, [], False))
            self.assertIn(said, output)

    def test_stops_if_aws_does_not_say_which_plan(self):
        # On the very first look too, because without an answer it could never be switched on.
        for place in (None, AWS_PLACE):
            for reply in (("", 254, "An error occurred (AccessDeniedException) when calling the ListSubscriptions operation: no"), ("", 252, "Invalid choice: pricing-plan-manager")):
                world = World("aws", place=place, **{"pricing-plan-manager": reply})
                code, output = self.go("look", world)
                self.assertEqual((code, self.changed(world), any(" plan " in line for line in world.ran)), (1, [], False))
                self.assertIn("Stopped. AWS refused pricing-plan-manager list-subscriptions: ", output)

    def test_azure_answers_as_its_own_name_proven_by_a_txt(self):
        proofs = 'For DNS_PROOFS: {"_dnsauth.azure": {"content": "%s", "type": "TXT"}}\n' % TXT_TOKEN
        # The look says so, and its mark stands for the name too.
        world = World("azure")
        code, output = self.go("look", world)
        self.assertIn("The deploy also has the site answer as azure.oplf.dev, beside its azurestaticapps.net address, unless it does already.\n", output)
        self.assertFalse([path for _, path in world.sent if "customDomains" in path])
        with unittest.mock.patch.object(deploy, "azure_name", lambda: ("azure.example.org", "_dnsauth.azure")):
            self.go("look", World("azure"))
        self.assertNotEqual(self.mark, self.looked("azure"))
        # The first deploy adds it with TXT validation, never waits for Azure's operation, and prints the TXT for the zone.
        world = World("azure")
        world.token_after = 2
        code, output = self.go("apply", world, self.looked("azure"))
        self.assertEqual(code, 0, output)
        calls = [(method, path.rsplit("/", 1)[1]) for method, path in world.sent if "customDomains" in path]
        self.assertEqual(calls, [("GET", "azure.oplf.dev"), ("PUT", "azure.oplf.dev"), ("GET", "azure.oplf.dev"), ("GET", "azure.oplf.dev"), ("GET", "azure.oplf.dev")])
        self.assertTrue(output.endswith("azure.oplf.dev was added to the site.\nazure.oplf.dev: Validating.\n" + proofs), output)
        self.assertNotIn("DNS_COPIES", output)
        # The next ones add nothing. Each says how the name stands: the same until Azure has seen the TXT, then the CNAME.
        mark = self.looked("azure", plan=[], place=AZURE_PLACE)
        for state, ending in (
            ("Validating", "azure.oplf.dev: Validating.\n" + proofs),
            ("Ready", 'azure.oplf.dev: Ready.\nFor DNS_COPIES: {"azure": "%s"}\n' % AZURE_PLACE["host"]),
            # A name that failed stays as it is, for a person to look at: never added again, never deleted.
            ("Failed", "azure.oplf.dev: Failed.\nAzure gave up on azure.oplf.dev. A person deletes it in the portal (cloud-labs-site, Custom domains); the next deploy adds it again, with a new TXT.\n"),
            ("Adding", "azure.oplf.dev: Adding.\n" + proofs),
            ("Unhealthy", f"azure.oplf.dev: Unhealthy.\nAzure had azure.oplf.dev and says it is unhealthy: the CNAME in DNS_COPIES must point at {AZURE_PLACE['host']}, and the TXT stay in DNS_PROOFS.\n"),
            # Being deleted by a person: nothing to ask of the zone.
            ("Deleting", "azure.oplf.dev: Deleting.\n"),
        ):
            with self.subTest(state):
                again = World("azure", plan=[], place=AZURE_PLACE)
                again.domain = {"name": "azure.oplf.dev", "properties": {"status": state, "validationToken": TXT_TOKEN}}
                again.token_after = -1
                code, output = self.go("apply", again, mark)
                self.assertEqual(code, 0, output)
                self.assertEqual([method for method, path in again.sent if "customDomains" in path], ["GET"])
                self.assertTrue(output.endswith("something sent to it: refused\n" + ending), output)
                self.assertFalse([method for method, _ in again.sent if method == "DELETE"])

    def test_the_name_on_azure_waits_a_minute_for_its_token_and_no_more(self):
        world = World("azure")
        world.token_after = 99
        code, output = self.go("apply", world, self.looked("azure"))
        self.assertEqual(code, 0, output)
        self.assertTrue(output.endswith("azure.oplf.dev was added to the site.\nazure.oplf.dev: Validating.\nAzure has not given the TXT yet; the next deploy prints it.\n"), output)
        self.assertEqual([method for method, path in world.sent if "customDomains" in path], ["GET", "PUT", *["GET"] * 12])
        self.assertNotIn("DNS_PROOFS", output)

    def test_the_name_on_azure_stops_on_what_it_cannot_print(self):
        for given, expected in (
            ({"properties": {"status": "Validating", "validationToken": "a b"}}, "not a state or a token"),
            ({"properties": {"status": "::error::x", "validationToken": TXT_TOKEN}}, "not a state or a token"),
            ({"properties": {"status": "Validating", "validationToken": "x" * 201}}, "not a state or a token"),
        ):
            with self.subTest(given):
                world = World("azure")
                world.domain, world.token_after = given, -1
                code, output = self.go("apply", world, self.looked("azure"))
                self.assertEqual(code, 1, output)
                self.assertIn(expected, output)
                self.assertNotIn("DNS_PROOFS", output)
        for body in (b"not json", b"[1]"):
            with self.subTest(body):
                world = World("azure", customDomains=(200, {}, body))
                code, output = self.go("apply", world, self.looked("azure"))
                self.assertEqual(code, 1, output)
                self.assertIn("Azure says something of the name that is not an object.", output)
        for reply, expected in (((403, {}, b""), "Azure refused to say how azure.oplf.dev stands: HTTP 403. The site is live; the next deploy asks again."), ((409, {}, b""), "Azure refused to add azure.oplf.dev to the site: HTTP 409.")):
            with self.subTest(reply):
                world = World("azure", **({"customDomains": reply} if reply[0] == 403 else {}))
                if reply[0] == 409:
                    real = world.send
                    world.send = lambda method, url, headers=None, body=None: reply if method == "PUT" and "customDomains" in url else real(method, url, headers, body)
                code, output = self.go("apply", world, self.looked("azure"))
                self.assertEqual(code, 1, output)
                self.assertIn(expected, output)

    def test_the_name_on_azure_is_the_one_of_the_dns_stack(self):
        self.assertEqual(deploy.azure_name(), ("azure.oplf.dev", "_dnsauth.azure"))

    def test_does_what_was_looked_at_on_azure(self):
        world = World("azure")
        world.registered = "NotRegistered"
        code, output = self.go("apply", world, self.looked("azure"))
        self.assertEqual(code, 0, output)
        self.assertEqual(world.uploaded, FILES)
        own = next(env for line, env in world.environments if "StaticSitesClient" in line)
        self.assertEqual(set(own), {"PATH", "HOME", "DEPLOYMENT_ACTION", "DEPLOYMENT_PROVIDER", "DEPLOYMENT_TOKEN", "REPOSITORY_BASE", "APP_LOCATION", "CONFIG_FILE_LOCATION", "SKIP_APP_BUILD", "SKIP_API_BUILD", "VERBOSE"})
        self.assertIn(f"::add-mask::{UPLOAD_KEY}\n", output)
        posts = [path.rsplit("/", 1)[1] for method, path in world.sent if method == "POST" and "oauth2" not in path]
        self.assertEqual(posts, ["register", "listSecrets", "resetapikey"])
        self.assertIn(f"https://{AZURE_PLACE['host']}/\nok   8 addresses with the bytes that were built: all\n", output)
        self.assertNotIn("FAIL", output)

    def test_the_key_for_uploads_is_replaced_even_if_the_upload_fails(self):
        world = World("azure", **{"/StaticSitesClient": ("", 1, f"Reason: No matching app: {SUBSCRIPTION} {UPLOAD_KEY}")})
        world.send = lambda method, url, headers=None, body=None, real=world.send: (200, {}, CLIENT) if url == deploy.CLIENT else real(method, url, headers, body)
        code, output = self.go("apply", world, self.looked("azure"))
        self.assertEqual((code, world.sent[-1][1].rsplit("/", 1)[1], world.visits), (1, "resetapikey", 0))
        self.assertTrue(output.endswith("Stopped. The upload failed.\nNo matching app\n"), output)

    def test_says_so_if_the_key_for_uploads_could_not_be_replaced(self):
        code, output = self.go("apply", World("azure", resetapikey=(500, {}, b"")), self.looked("azure"))
        self.assertEqual((code, output.splitlines()[-1]), (1, "Stopped. Azure refused to replace the key for uploads: HTTP 500."))

    def test_another_upload_client_never_runs(self):
        world = World("azure", **{"swalocaldeploy": (200, {}, b"another client")})
        code, output = self.go("apply", world, self.looked("azure"))
        self.assertEqual((code, output.splitlines()[-1]), (1, "Stopped. Microsoft's upload client is not the one that was checked."))
        self.assertFalse([path for _, path in world.sent if "listSecrets" in path])

    def test_gives_up_if_azure_never_turns_it_on(self):
        world = World("azure", **{"providers/Microsoft.Web?": (200, {}, b'{"registrationState": "Registering"}')})
        code, output = self.go("apply", world, self.looked("azure"))
        self.assertEqual((code, any(" apply " in line for line in world.ran)), (1, False))
        self.assertIn("Azure has not turned on static sites yet.", output)

    def test_does_nothing_that_nobody_looked_at(self):
        for cloud in ("aws", "azure"):
            for mark in (None, "", "0" * 64, "nonsense"):
                with self.subTest(cloud=cloud, mark=mark):
                    world = World(cloud)
                    code, output = self.go("apply", world, mark)
                    self.assertEqual((code, self.changed(world)), (1, []), output)

    def test_does_nothing_if_anything_is_different_by_then(self):
        def refused(world, mark, **options):
            code, output = self.go("apply", world, mark, **options)
            self.assertEqual((code, self.changed(world)), (1, []), output)
            self.assertIn("This is not what was looked at.", output)

        update = lambda before, after="b": [change({"aws": "aws_s3_bucket.site", "azure": "azapi_resource.site"}[cloud], "update", before={"x": before}, after={"x": after})]
        for cloud, place in (("aws", AWS_PLACE), ("azure", AZURE_PLACE)):
            with self.subTest(cloud):
                # What should come of it, and what the files are.
                mark = self.looked(cloud)
                refused(World(cloud, plan=update("a")), mark)
                refused(World(cloud), mark, files=with_list(FILES | {"index.html": b"<h1>something else</h1>"}))
                # Another run, or the same one started again: an old approval is not for now.
                for name, value in (("GITHUB_RUN_ID", "2"), ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_SHA", "decade")):
                    world = World(cloud)
                    world.newest = "decade" if name == "GITHUB_SHA" else "c0ffee"
                    world.fetch = lambda path, real=world.fetch: [{"sha": "same"}] if "path=site" in path else real(path)
                    refused(world, mark, **{name: value})
                # What is there now.
                mark = self.looked(cloud, plan=update("a"), place=place)
                refused(World(cloud, plan=update("another"), place=place), mark)
                refused(World(cloud, plan=update("a", "c"), place=place), mark)
                world = World(cloud, plan=update("a"), place=place)
                world.there, world.site = {"new/index.html": "0" * 32}, with_list(FILES | {"new/index.html": b"newer"})
                refused(world, mark)
                # What Azure is told about headers and redirects.
                with tempfile.TemporaryDirectory() as folder:
                    other = pathlib.Path(folder, "staticwebapp.config.json")
                    other.write_text("{}")
                    with unittest.mock.patch.object(deploy, "SETTINGS", other):
                        refused(World(cloud, plan=update("a"), place=place), mark)
                self.assertEqual(self.go("apply", World(cloud, plan=update("a"), place=place), mark)[0], 0)

    def test_deploys_only_the_newest_version(self):
        for cloud in ("aws", "azure"):
            mark = self.looked(cloud)
            for answer in ([{"sha": "newer"}], [], None):
                world = World(cloud)
                world.fetch = lambda path, real=world.fetch, answer=answer: answer if "path=site&sha=main" in path or answer is None and "path=site" in path else real(path)
                code, output = self.go("apply", world, mark)
                self.assertEqual((code, world.ran, world.sent), (1, [], []))
                self.assertIn("There is a newer version of the site on main.", output)

    def test_never_deletes_replaces_or_adds_something_of_its_own(self):
        bad = {
            "aws_s3_bucket.site would be deleted or replaced.": [change("aws_s3_bucket.site", "delete", before={})],
            "aws_cloudfront_distribution.site would be deleted or replaced.": [change("aws_cloudfront_distribution.site", "delete", "create", before={}, after={})],
            "aws_s3_bucket.site would be deleted": [change("aws_s3_bucket.site", "forget", before={})],
            "not part of the site": [change("aws_iam_role.admin", "create", after={})],
            "has something in it": [change("aws_s3_bucket.site2", "update", before={}, after={})],
            "in it that is not part": [change("data.external.anything", "read", after={})],
        }
        for said, plan in bad.items():
            for step, mark in (("look", None), ("apply", "0" * 64)):
                with self.subTest(said=said, step=step):
                    world = World("aws", plan=plan)
                    code, output = self.go(step, world, mark)
                    self.assertEqual((code, self.changed(world)), (1, []))
                    self.assertIn(said, output)
        hidden = "The plan has a part that nobody would be shown."
        cases = {"complete": (False, "The plan is not complete."), "errored": (True, "The plan is not complete."), "action_invocations": ([{"address": "action.x.y"}], hidden), "deferred_changes": ([], hidden)}
        cases |= {"output_changes": ({"bucket": {"actions": ["update"], "before": "a", "after": "b"}}, hidden), "something_new": ({}, hidden)}
        for part, (value, said) in cases.items():
            world = World("aws")
            world.plan[part] = value
            code, output = self.go("look", world)
            self.assertEqual((code, self.mark), (1, ""))
            self.assertIn(said, output)
        world = World("aws")
        world.plan["output_changes"] = {"x": {"actions": ["no-op"], "before": "a", "after": "a"}}
        self.assertEqual(self.go("look", world)[0], 0)

    def test_stops_if_the_state_names_something_else(self):
        for cloud, place in (
            ("aws", AWS_PLACE | {"bucket": "tfstate-0a1b2c3d"}),
            ("aws", AWS_PLACE | {"bucket": "cloud-labs-site-x"}),
            ("aws", AWS_PLACE | {"distribution": "E1/../.."}),
            ("aws", AWS_PLACE | {"host": "evil.example"}),
            ("azure", {"host": "evil.example"}),
            ("azure", {"host": "evil.example/x.azurestaticapps.net"}),
        ):
            with self.subTest(place=place):
                world = World(cloud, plan=[], place=place)
                code, output = self.go("look", world)
                self.assertEqual((code, self.changed(world), world.asked), (1, [], []))
                self.assertIn("The state names something that is not part of the site.", output)

    def test_waits_until_the_rules_on_github_are_there(self):
        base = "/repos/oplf-svg/cloud-labs"
        changes = {
            "environment production must have a required reviewer": lambda rules: rules[f"{base}/environments"]["environments"][0].update(protection_rules=[{"type": "branch_policy"}]),
            "environment site must not have a required reviewer": lambda rules: next(one for one in rules[f"{base}/environments"]["environments"] if one["name"] == "site").update(protection_rules=[{"type": "required_reviewers"}]),
            "environment plan allows more or less than the main branch": lambda rules: rules[f"{base}/environments/plan/deployment-branch-policies"]["branch_policies"].append({"name": "*", "type": "branch"}),
            "GitHub's subject does not end with the branch": lambda rules: rules[f"{base}/actions/oidc/customization/sub"].update(use_default=True),
            "main does not need the check ci from everyone": lambda rules: rules[f"{base}/branches/main"].update(protected=False),
            "repo is not public": lambda rules: rules[base].update(private=True),
        }
        for cloud in ("aws", "azure"):
            mark = self.looked(cloud)
            for problem, change_rules in changes.items():
                with self.subTest(cloud=cloud, problem=problem):
                    world = World(cloud)
                    change_rules(world.rules)
                    code, output = self.go("apply", world, mark)
                    # Before there is a token of any kind.
                    self.assertEqual((code, world.ran, world.sent), (1, [], []))
                    self.assertIn(f"Not deployed, because of the rules on GitHub: {problem}.", output)

    def test_waits_until_the_night_run_works(self):
        for cloud in ("aws", "azure"):
            world = World(cloud)
            world.night, world.nights = "failure", {cloud: "failure"}
            code, output = self.go("apply", world, self.looked(cloud))
            self.assertEqual((code, world.ran, world.sent), (1, [], []))
            self.assertIn(f"Not deployed, because of the night run: last nightly destroy of {cloud} ended with failure.", output)

    def test_another_clouds_red_night_holds_back_only_that_cloud(self):
        for cloud, other in (("aws", "azure"), ("azure", "gcp")):
            world = World(cloud)
            world.night, world.nights = "failure", {other: "failure"}
            code, output = self.go("apply", world, self.looked(cloud))
            self.assertNotIn("because of the night run", output)
            self.assertEqual(code, 0, output)

    def test_a_night_whose_own_job_has_no_conclusion_is_red(self):
        world = World("aws")
        world.nights = {"aws": None}
        code, output = self.go("apply", world, self.looked("aws"))
        self.assertEqual((code, world.ran, world.sent), (1, [], []))
        self.assertIn("Not deployed, because of the night run: last nightly destroy of aws ended with no conclusion.", output)

    def test_each_step_has_an_identity_of_its_own(self):
        tiers = deploy.SUBJECTS["cloud-labs"]
        others = {"look": [tiers["apply"], tiers["destroy"], deploy.SUBJECT["apply"]], "apply": [tiers["plan"], tiers["destroy"]]}
        for step, own in (("look", "plan"), ("apply", "apply")):
            subjects = others[step]
            # A pull request's, one without an environment, and another repo's.
            subjects += [subjects[0].partition(":environment:")[0] + end for end in (":pull_request", ":ref:refs/heads/main")] + [deploy.SUBJECTS["ai-ops-agent"][own]]
            for subject in subjects:
                for cloud in ("aws", "azure"):
                    with self.subTest(step=step, subject=subject, cloud=cloud):
                        world = World(cloud, token=jwt(subject))
                        code, output = self.go(step, world, "0" * 64 if step == "apply" else None)
                        self.assertEqual((code, output.splitlines()[-1]), (1, f"Stopped. GitHub's subject is not this repo's {deploy.ENVIRONMENT[step]}."))
                        self.assertEqual((world.ran, self.changed(world)), ([], []))
        self.assertIn("This is not the repo", self.go("look", World("aws"), GITHUB_REPOSITORY="oplf-svg/ai-ops-agent")[1])
        self.assertIn("Not set: AWS_ROLE_ARN.", self.go("look", World("aws"), AWS_ROLE_ARN="")[1])

    def test_tools_get_only_what_they_need(self):
        for cloud in ("aws", "azure"):
            world = World(cloud)
            self.go("apply", world, self.looked(cloud))
            for line, env in world.environments:
                self.assertNotIn("GITHUB_TOKEN", env, line)
                self.assertNotIn(GITHUB, env.values(), line)
                self.assertEqual(ASKING in env.values(), line.startswith("terraform") and cloud == "azure", line)
                self.assertNotIn("/home/runner", env.values(), line)

    def test_stops_when_a_sign_in_is_refused(self):
        world = World("aws", **{"assume-role-with-web-identity": ("", 254, f"An error occurred (AccessDenied) when calling it for {ACCOUNT}")})
        self.assertEqual(self.go("look", world)[1].splitlines()[-1], "Stopped. AWS refused sts assume-role-with-web-identity: AccessDenied.")
        world = World("azure", **{"login.microsoftonline.com": (400, {}, b"AADSTS700213: no match for " + TENANT.encode())})
        self.assertEqual(self.go("look", world)[1].splitlines()[-1], "Stopped. Azure refused the sign-in: AADSTS700213.")

    def test_an_error_is_shown_without_ids(self):
        error = f"\x1b[31m╷\n│ Error: creating S3 Bucket (E2JWU1TLDA6YRS): https response error StatusCode: 403, api error AccessDenied: {ROLES['plan']} in {ACCOUNT}\n│ with {BUCKET} of My Company\n╵"
        code, output = self.go("look", World("aws", **{"terraform -chdir": ("", 1, error)}))
        self.assertEqual(output.splitlines()[-3:], ["Stopped. Terraform init failed.", "creating S3 Bucket", "AccessDenied, HTTP 403"])
        self.assertEqual(deploy.harmless('Error: Failed to get "0a1b" of tenant Contoso Ltd'), ["Failed to get"])
        self.assertEqual(deploy.harmless("Reason: No matching Static Web App was found or the api key was invalid."), ["No matching Static Web App was found or the api key was"])

    def test_notices_what_visitors_should_not_get(self):
        ok = {"Content-Type": "text/html", "Cache-Control": kept("index.html")} | SAFE
        page = FILES["index.html"]
        cases = {
            "with the bytes that were built: not /, should be all": {("GET", "/"): (200, headers(ok), b"<h1>other</h1>")},
            "with the bytes that were built: not /proof/, should be all": {("GET", "/proof/"): (500, headers(ok), FILES["proof/index.html"])},
            "each with its own type: not /, should be all": {("GET", "/"): (200, headers(ok | {"Content-Type": "text/plain"}), page)},
            "headers that protect visitors: not x-frame-options, should be all": {("GET", "/"): (200, headers({k: v for k, v in ok.items() if k != "x-frame-options"}), page)},
            "headers that protect visitors: not strict-transport-security, should be all": {("GET", "/"): (200, headers(ok | {"strict-transport-security": "max-age=60"}), page)},
            "cookies: 1, should be none": {("GET", "/"): (200, headers(ok | {"Set-Cookie": "a=b"}), page)},
            "headers that protect visitors: not cache-control, should be all": {("GET", "/"): (200, headers(ok | {"Cache-Control": "public, max-age=3600"}), page)},
            "a page without its last slash: HTTP 200, should be moved there": {("GET", "/es"): (200, headers(ok), b"")},
            "a page without its last slash: HTTP 301, should be moved there": {("GET", "/es"): (301, headers(ok | {"Location": "/elsewhere/"}), b"")},
            "a page without its last slash: HTTP 302, should be moved there": {("GET", "/es"): (302, headers(ok | {"Location": "https://evil.example/es/"}), b"")},
            "a visit without TLS: HTTP 301, should be moved to TLS": {("GET", "/unencrypted"): (301, headers({"Location": "https://evil.example/"}), b"")},
            "something sent to it: HTTP 200, should be refused": {("POST", "/"): (200, headers(ok), b"")},
            "sign-in pages: /.auth/login/github, should be none": {("GET", "/.auth/login/github"): (302, headers({"Location": "https://github.com/"}), b"")},
        }
        for line, extra in cases.items():
            with self.subTest(line):
                world = World("azure")
                world.extra = extra
                code, output = self.go("apply", world, self.looked("azure"))
                self.assertEqual(code, 1)
                self.assertEqual([entry for entry in output.splitlines() if entry.startswith("FAIL") and entry.endswith(line)].__len__(), 1, output)
                self.assertTrue(output.endswith("Stopped. What visitors get is not what was built.\n"))
        # Kept too long, or asked for again although its name says it never changes.
        for extra in (
            {("GET", "/proof/"): (200, headers(ok | {"Cache-Control": deploy.KEEP}), FILES["proof/index.html"])},
            {("GET", "/_astro/Page.abc.css"): (200, headers(ok | {"Content-Type": "text/css", "Cache-Control": "public, max-age=0, must-revalidate"}), FILES["_astro/Page.abc.css"])},
            {("GET", "/_astro/Page.abc.css"): (200, headers(ok | {"Content-Type": "text/css", "Cache-Control": "public, max-age=60, immutable"}), FILES["_astro/Page.abc.css"])},
            {("GET", "/robots.txt"): (200, headers({k: v for k, v in ok.items() if k != "Cache-Control"} | {"Content-Type": "text/plain"}), FILES["robots.txt"])},
        ):
            world = World("azure")
            world.extra = extra
            code, output = self.go("apply", world, self.looked("azure"))
            self.assertEqual(code, 1)
            self.assertIn("FAIL headers that protect visitors: not cache-control, should be all\n", output)
        there = lambda body: (lambda url: "/nowhere-" in url, body, "an address that does not exist: HTTP 200")
        for part, body, line in (there(b""), there(FILES["404.html"]), (lambda url: url.startswith("http:"), b"", "a visit without TLS: HTTP 200")):
            world = World("azure")
            world.ask = lambda url, method="GET", real=world.ask, part=part, body=body: (200, headers(ok), body) if part(url) else real(url, method)
            code, output = self.go("apply", world, self.looked("azure"))
            self.assertEqual(code, 1)
            self.assertIn(f"FAIL {line}", output)

    def test_a_missing_script_must_not_be_kept_by_anybody(self):
        for missing in (deploy.ALWAYS_ASK, deploy.KEEP, "public, max-age=60", ""):
            world = World("azure")
            world.missing = missing
            code, output = self.go("apply", world, self.looked("azure"))
            self.assertEqual(code, 1)
            self.assertIn("FAIL headers that protect visitors: not cache-control of a missing script, should be all\n", output)
        world = World("azure")
        world.ask = lambda url, method="GET", real=world.ask: (200, headers({"Cache-Control": deploy.NEVER_KEPT}), b"") if "/_astro/nowhere-" in url else real(url, method)
        self.assertIn("FAIL headers that protect visitors: not cache-control of a missing script, should be all\n", self.go("apply", world, self.looked("azure"))[1])

    def test_waits_for_a_new_version_to_be_everywhere(self):
        world = World("azure")
        world.site["index.html"] = b"before"

        def sleep(seconds):
            world.slept += 1
            if world.slept == 3:
                world.site["index.html"] = FILES["index.html"]

        world.sleep = sleep
        code, output = self.go("apply", world, self.looked("azure"))
        self.assertEqual((code, world.slept, output.count("with the bytes")), (0, 3, 1))

    def test_refuses_files_that_the_site_does_not_use(self):
        for name in ("index.php", ".env", "a/.git/config", "run.sh", "a b.html", "es/..%2f.html", "x.HTML"):
            with self.subTest(name):
                world = World("aws")
                code, output = self.go("look", world, files=with_list(FILES | {name: b"x"}))
                self.assertEqual((code, world.ran, world.sent), (1, [], []), output)
                self.assertTrue("something strange among the files" in output or "a kind of file that the site does not use" in output, output)
        for files in ({k: v for k, v in FILES.items() if k != "404.html"}, {k: v for k, v in FILES.items() if k != "files.txt"}, FILES | {"big.txt": b"x" * 8_000_001}, FILES | {f"{n}.txt": b"" for n in range(200)}):
            self.assertIn("not the whole site, or it is far too big", self.go("look", World("aws"), files=files)[1])
        for files in (FILES | {"extra.txt": b"x"}, FILES | {"index.html": b"x"}, {k: v for k, v in FILES.items() if k != "robots.txt"}):
            self.assertIn("The list of the files is not the list of these files.", self.go("look", World("aws"), files=files)[1])
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            for name, body in with_list({"index.html": b"x", "404.html": b"x"}).items():
                (folder / name).write_bytes(body)
            self.assertEqual(set(deploy.read_site(folder)), {"index.html", "404.html", "files.txt"})
            (folder / "linked.txt").symlink_to("/etc/hosts")
            (folder / deploy.LIST).write_bytes(deploy.listing({"index.html": b"x", "404.html": b"x", "linked.txt": pathlib.Path("/etc/hosts").read_bytes()}))
            with self.assertRaisesRegex(deploy.Stop, "something strange"):
                deploy.read_site(folder)


class SiteIdentity(unittest.TestCase):
    """What the site's own identity may carry out of a plan, and who is told to use production."""

    setUp, go, looked, changed = Deploy.setUp, Deploy.go, Deploy.looked, Deploy.changed

    def as_site(self, cloud, plan):
        subject = jwt(deploy.SUBJECT["apply"])
        looked = self.go("look", World(cloud, plan=plan))[1]
        world = World(cloud, plan=plan)
        fingerprint = self.looked(cloud, plan=plan)
        with unittest.mock.patch.dict(TOKENS, {"apply": subject}):
            code, output = self.go("apply", world, fingerprint)
        return looked, code, output, world

    def test_a_plan_that_makes_something_is_for_production(self):
        for cloud in ("aws", "azure"):
            with self.subTest(cloud=cloud):
                looked, code, output, world = self.as_site(cloud, NEW[cloud])
                self.assertIn("Only production may do this", looked)
                self.assertEqual(code, 1)
                self.assertIn("with as-production ticked", output.splitlines()[-1])
                self.assertEqual(self.changed(world), [])
                self.assertEqual(self.go("apply", World(cloud), self.looked(cloud))[0], 0)

    def test_the_code_of_a_function_is_the_sites_to_change(self):
        for address in ("aws_cloudfront_function.edge", "aws_cloudfront_function.headers"):
            plan = [change(address, "update", before={"code": "a"}, after={"code": "b"})]
            self.assertEqual(deploy.beyond_the_site({"resource_changes": plan}, "aws"), [], address)
            tagged = [change(address, "update", before={"tags": {}}, after={"tags": {"a": "b"}})]
            self.assertEqual(deploy.beyond_the_site({"resource_changes": tagged}, "aws"), [address])
        for address in ("aws_cloudfront_distribution.site", "aws_s3_bucket_policy.site", "aws_acm_certificate.front"):
            plan = {"resource_changes": [change(address, "update", before={"comment": "a"}, after={"comment": "b"})]}
            self.assertEqual(deploy.beyond_the_site(plan, "aws"), [address])
        plan = {"resource_changes": [change("azapi_resource.site", "update", before={"tags": {}}, after={"tags": {"a": "b"}})]}
        self.assertEqual(deploy.beyond_the_site(plan, "azure"), ["azapi_resource.site"])

    def test_a_usual_deploy_is_the_sites_own(self):
        for cloud in ("aws", "azure"):
            with self.subTest(cloud=cloud):
                looked, code, output, _ = self.as_site(cloud, [])
                self.assertNotIn("Only production", looked)
                self.assertEqual(code, 0, output)


class Consistent(unittest.TestCase):
    def test_the_list_of_resources_is_the_stack(self):
        for cloud, expected in deploy.STACK.items():
            text = "".join(path.read_text() for path in (deploy.SITE / "infra" / cloud).glob("*.tf"))
            self.assertEqual({".".join(found) for found in re.findall(r'^resource "(\w+)" "(\w+)"', text, re.M)}, expected)

    def test_azure_is_told_to_send_the_headers(self):
        config = json.loads((deploy.SITE / "deploy" / "staticwebapp.config.json").read_text())
        for header, fine in deploy.HEADERS.items():
            self.assertTrue(fine(config["globalHeaders"][header].lower()), header)
        self.assertEqual(config["responseOverrides"], {"404": {"rewrite": "/404.html"}})
        self.assertEqual(config["mimeTypes"], deploy.TYPES)
        # "always" sends a file to the same address with a slash first, and the check of what visitors get counts that as wrong.
        self.assertEqual(config["trailingSlash"], "auto")
        self.assertEqual(config["routes"][-1], {"route": "/_astro/*", "headers": {"cache-control": deploy.KEEP}})
        closed = {rule["route"] for rule in config["routes"][:-1] if rule.get("statusCode") == 404}
        self.assertLessEqual({*deploy.SIGN_IN, "/.auth/*"}, closed)

    def test_no_deploy_waits_for_an_approval_and_the_clock_starts_none(self):
        text = (deploy.SITE.parent / ".github/workflows/site.yml").read_text()
        jobs = dict(re.findall(r"^  ([a-z-]+):\n((?:(?:    .*)?\n)+)", text.partition("\njobs:\n")[2] + "\n", re.M))
        self.assertEqual(set(jobs), {"supersede", "build", "look-azure", "look-aws", "look-gcp", "deploy-azure", "newer-aws", "deploy-aws", "newer-gcp", "deploy-gcp", "release-gcp", "seen", "cleared-build"})
        cleared = jobs.pop("cleared-build")
        self.assertNotRegex(cleared, "environment:|id-token|secrets\\.")
        self.assertIn("    needs: build\n", cleared)
        # Each look and deploy holds its own download against the hash that both builds gave, before anything of a cloud.
        self.assertEqual(text.count("run: python3 .github/scripts/packages_cleared.py check\n"), 7)
        for name, job in jobs.items():
            if "download-artifact" in job:
                self.assertLess(job.index("download-artifact"), job.index("packages_cleared.py check"), name)
                self.assertLess(job.index("packages_cleared.py check"), job.index("deploy.py"), name)
        build = jobs.pop("build")
        self.assertNotRegex(build, "environment:|id-token|secrets\\.")
        # The tests run on a push and by hand on what was just built, before it is handed on: red means no deploy.
        self.assertIn("      - if: ${{ github.event_name == 'push' || github.event_name == 'workflow_dispatch' }}\n        run: bash site/deploy/built.sh\n", build)
        self.assertLess(build.index("built.sh"), build.index("upload-artifact"))
        # A newer push ends the older runs that wait; it needs no environment, no token of a cloud and no line of its own.
        supersede = jobs.pop("supersede")
        self.assertIn("    if: ${{ github.event_name == 'push' && github.ref == 'refs/heads/main' }}\n", supersede)
        self.assertIn("    permissions:\n      actions: write\n      contents: read\n    env:\n", supersede)
        self.assertNotRegex(supersede, "environment:|id-token|concurrency:|secrets\\.|needs:")
        self.assertEqual(re.findall("run: (.*)$", supersede, re.M), ["python3 .github/scripts/superseded.py cancel"])
        self.assertEqual(text.count("actions: write"), 1)
        self.assertEqual([text.count(one) for one in ("superseded.py check", "superseded.py look", ".outputs.newer != 'true'")], [4, 5, 5])
        # Asked again before the second and third deploy: no environment, no token of a cloud, and nothing taken from the deploy.
        for cloud, before in (("aws", "azure"), ("gcp", "aws")):
            gate = jobs.pop(f"newer-{cloud}")
            self.assertIn(f"    needs: deploy-{before}\n", gate)
            self.assertIn("    permissions:\n      actions: read\n      contents: read\n    outputs:\n      newer: ${{ steps.newer.outputs.newer }}\n", gate)
            self.assertNotRegex(gate, "environment:|id-token|secrets\\.|needs\\.")
            self.assertEqual(re.findall("run: (.*)$", gate, re.M), ["python3 .github/scripts/superseded.py look"])
        # The look at the live copies comes last, holds nothing back, and has no environment, token of a cloud or secret.
        seen = jobs.pop("seen")
        self.assertIn("    needs: release-gcp\n", seen)
        self.assertNotRegex(seen, "environment:|id-token|secrets\\.|needs\\.")
        self.assertNotRegex(text, r"needs:.*\bseen\b")
        # A person can start the deploys to Azure and AWS as production, for what only that identity may do.
        by_hand = "${{ inputs.as-production && 'production' || 'site' }}"
        self.assertEqual([name for name, job in jobs.items() if by_hand in job], ["deploy-azure", "deploy-aws"])
        for name, job in jobs.items():
            job = job.replace(by_hand, "site")
            step, _, cloud = name.partition("-")
            self.assertEqual(re.findall("^    environment: (.*)$", job, re.M), ["plan" if step == "look" else "site"], name)
            self.assertEqual(re.findall("deploy.py (.*)$", job, re.M), [f"{'look' if step == 'look' else 'apply'} {cloud}" + (" live" if step == "release" else "")], name)
            # The secrets of its own step and cloud, and no others.
            used = re.findall(r"^      (\w+): \$\{\{ secrets\.(\w+) \}\}$", job, re.M)
            self.assertEqual(sorted(used), sorted((secret, secret) for secret in deploy.NEEDED["look" if step == "look" else "apply", cloud]), name)
            self.assertEqual(job.count("secrets."), len(used), name)
        # What the clock starts has a lane of its own, so it never stands in front of a deploy, or pushes one out that waits.
        # A run on main has no line of its own, so one that waits never holds back the next, nor its job supersede.
        self.assertIn("\nconcurrency:\n  group: site-${{ github.event.pull_request.number || github.event_name == 'schedule' && 'morning' || github.run_id }}\n", text)
        # A deploy does only what its own look has shown, one cloud after the other.
        for cloud, needs, newer in (("azure", "[look-azure, look-aws]", "look-azure"), ("aws", "[look-aws, newer-aws]", "newer-aws"), ("gcp", "[look-gcp, newer-gcp]", "newer-gcp")):
            first = f"needs.{newer}.outputs.newer != 'true' && " if newer.startswith("newer-") else ""
            # Each deploy reads its own look: deploy-aws runs even when deploy-azure was skipped. Whether a newer push exists,
            # each reads from its look, and the second and third also from the job right before them.
            self.assertIn(f"    if: ${{{{ !cancelled() && github.event_name != 'schedule' && needs.look-{cloud}.result == 'success' && needs.look-{cloud}.outputs.changes != '0' && {first}needs.look-{cloud}.outputs.newer != 'true' }}}}\n    needs: {needs}\n", jobs[f"deploy-{cloud}"])
            self.assertIn(f"      FINGERPRINT: ${{{{ needs.look-{cloud}.outputs.fingerprint }}}}\n", jobs[f"deploy-{cloud}"])
            # One deploy of each cloud at a time, never cancelled by the next one.
            self.assertIn(f"    concurrency:\n      group: site-deploy-{cloud}\n      cancel-in-progress: false\n", jobs[f"deploy-{cloud}"])
            # An older run stops before any sign-in once a newer one exists: the first thing it runs.
            self.assertEqual(re.findall("run: (.*)$", jobs[f"deploy-{cloud}"], re.M)[0], "python3 .github/scripts/superseded.py check")
            self.assertLess(jobs[f"deploy-{cloud}"].index("superseded.py check"), jobs[f"deploy-{cloud}"].index("download-artifact"))
            self.assertIn("    if: ${{ github.event_name != 'pull_request' }}\n    needs: cleared-build\n", jobs[f"look-{cloud}"])
            # Its last step: whether a newer push on main exists. Then the look stays green and its deploys are skipped. The look may
            # read runs, nothing more.
            look = jobs[f"look-{cloud}"]
            self.assertTrue(look.endswith("      - id: newer\n        run: python3 .github/scripts/superseded.py look\n        env:\n          GITHUB_TOKEN: ${{ github.token }}\n\n"), cloud)
            self.assertIn("    outputs:\n      changes: ${{ steps.quiet.outputs.changes }}\n      fingerprint: ${{ steps.look.outputs.fingerprint }}\n      newer: ${{ steps.newer.outputs.newer }}\n", look)
            # Before it, right after the look: whether the deploy would certainly change nothing.
            self.assertIn(f"        run: python3 site/deploy/deploy.py look {cloud}\n      # Whether the deploy would certainly change nothing. Then it is skipped.\n      - id: quiet\n        run: python3 site/deploy/quiet.py {cloud}\n        env:\n          GITHUB_TOKEN: ${{{{ github.token }}}}\n          SAME: ${{{{ steps.look.outputs.same }}}}\n", look)
            # Only the steps that ask GitHub hold its token: deploy.py look does not need it.
            self.assertEqual(look.count("GITHUB_TOKEN"), 2 if cloud == "gcp" else 3, cloud)
            # Google's look signs in nowhere, so GitHub gives it no token for a cloud.
            self.assertIn("    permissions:\n      actions: read\n      contents: read\n" + ("" if cloud == "gcp" else "      id-token: write\n") + "    outputs:\n", look)
            self.assertNotRegex(look, "concurrency:")
        # Google's live channel: only after its deploy to the preview channel has succeeded, in a job of its own, and
        # with the mark of the same look. It takes nothing else from any job.
        release = jobs["release-gcp"]
        self.assertIn("    if: ${{ !cancelled() && github.event_name != 'schedule' && needs.deploy-gcp.result == 'success' }}\n    needs: deploy-gcp\n", release)
        self.assertEqual(re.findall(r"needs\.([a-z-]+)\.", release), ["deploy-gcp", "deploy-gcp", "deploy-gcp"])
        self.assertIn("      FINGERPRINT: ${{ needs.deploy-gcp.outputs.fingerprint }}\n", release)
        # deploy-gcp passes the look's mark on as it came, and nothing of its own.
        self.assertIn("    outputs:\n      fingerprint: ${{ needs.look-gcp.outputs.fingerprint }}\n      digest: ${{ needs.look-gcp.outputs.digest }}\n    env:\n", jobs["deploy-gcp"])
        self.assertEqual([job for job in jobs if "    outputs:" in jobs[job]], ["look-azure", "look-aws", "look-gcp", "deploy-gcp"])
        self.assertIn("    concurrency:\n      group: site-release-gcp\n      cancel-in-progress: false\n", release)
        self.assertEqual(re.findall("run: (.*)$", release, re.M), ["python3 .github/scripts/superseded.py check", "python3 .github/scripts/packages_cleared.py check", "python3 site/deploy/deploy.py apply gcp live"])
        self.assertLess(release.index("superseded.py check"), release.index("download-artifact"))

    def test_the_night_run_knows_the_stack(self):
        sys.path.insert(0, str(deploy.SCRIPTS))
        import night

        self.assertEqual({cloud: night.declared(cloud).get("site") for cloud in night.NIGHTS}, {"aws": "stays", "azure": "stays", "gcp": None})


class Visit(unittest.TestCase):
    def test_follows_nothing_and_survives_a_dead_host(self):
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path)
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = socketserver.TCPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            status, headers, body = deploy.visit(f"http://127.0.0.1:{server.server_address[1]}/start")
            self.assertEqual((status, headers.get("location"), body, seen), (302, "/elsewhere", b"", ["/start"]))
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(deploy.visit(f"http://127.0.0.1:{server.server_address[1]}/"), (0, {}, b""))


RECORD = "_0123456789abcdef0123456789abcdef.aws.oplf.dev."
VALUE = "_fedcba9876543210fedcba9876543210.xdtvxvqtdh.acm-validations.aws."
APEX_RECORD = "_00112233445566778899aabbccddeeff.oplf.dev."
APEX_VALUE = "_ffeeddccbbaa99887766554433221100.xdtvxvqtdh.acm-validations.aws."
PROOF = '"_0123456789abcdef0123456789abcdef.aws": {"content": "_fedcba9876543210fedcba9876543210.xdtvxvqtdh.acm-validations.aws", "type": "CNAME"}'
APEX_PROOF = '"_00112233445566778899aabbccddeeff": {"content": "_ffeeddccbbaa99887766554433221100.xdtvxvqtdh.acm-validations.aws", "type": "CNAME"}'


class FrontDoor(unittest.TestCase):
    """The domain itself, asked after AWS's deploy once domain.json says it is the front door."""

    HSTS = {"strict-transport-security": "max-age=31536000; includeSubDomains", "content-type": "text/plain", "x-copy": "aws"}

    def setUp(self):
        folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [path.unlink() for path in folder.iterdir()] and folder.rmdir())
        self.file = folder / "domain.json"
        self.asked, self.slept = [], []

    def door(self, front, answers, tries=3, domain="oplf.dev"):
        self.file.write_text(json.dumps({"domain": domain, "copies": {}, "front": front}))

        def ask(url, method="GET"):
            self.asked.append(url)
            answer = answers(url)
            return answer if answer[0] else (0, {}, b"")

        return deploy.front_door(FILES, ask, self.slept.append, tries=tries, domain_file=self.file)

    def right(self, url):
        name = deploy.LIST if url.endswith("/files.txt") else "index.html"
        return 200, headers(self.HSTS), FILES[name]

    def test_is_not_asked_before_it_is_the_front_door(self):
        for front in (False, None, "true", 1):
            with self.subTest(front=front):
                self.assertEqual(self.door(front, self.right), "oplf.dev: not the front door yet, so it is not asked.")
        self.assertEqual(self.asked, [])
        # The site's own file says so today, and the deploy reads that one.
        self.assertIs(json.loads(deploy.DOMAIN.read_text())["front"], False)

    def test_says_what_it_got_when_it_serves_what_was_built(self):
        said = self.door(True, self.right)
        self.assertEqual(said, "oplf.dev: the same files.txt and home page as were built, no cookie, HSTS for a year, from the copy on aws.")
        self.assertEqual(self.asked, ["https://oplf.dev/files.txt", "https://oplf.dev/"])
        self.assertEqual(self.slept, [])
        # Nothing it prints can be read as one of the copies' own lines.
        self.assertNotRegex(said, r"^(?:ok  |FAIL)|^https://")

    def test_waits_for_a_cache_that_catches_up(self):
        calls = []

        def late(url):
            calls.append(url)
            return (200, headers(self.HSTS), b"the old list") if len(calls) <= 2 and url.endswith("/files.txt") else self.right(url)

        self.assertIn("the same files.txt", self.door(True, late))
        self.assertEqual(self.slept, [15])

    def test_is_red_unless_it_is_exactly_what_was_built(self):
        cases = {
            "/files.txt HTTP 200, other bytes": lambda url: (200, headers(self.HSTS), b"the old list") if url.endswith("/files.txt") else self.right(url),
            "/ HTTP 503": lambda url: (503, headers(self.HSTS), b"") if url.endswith("dev/") else self.right(url),
            "/files.txt HTTP 0": lambda url: (0, {}, b""),
            "/files.txt sets a cookie; / sets a cookie": lambda url: (200, headers(self.HSTS | {"set-cookie": "__cf_bm=x; HttpOnly"}), self.right(url)[2]),
            "/files.txt without HSTS for a year": lambda url: (200, headers({"strict-transport-security": "max-age=86400", "x-copy": "aws"}), self.right(url)[2]),
            # Which copy answered is what the front door's evidence is about: a copy that does not say so is red.
            "/files.txt does not say which copy it is; / does not say which copy it is": lambda url: (200, headers({k: v for k, v in self.HSTS.items() if k != "x-copy"}), self.right(url)[2]),
            "/ does not say which copy it is": lambda url: (200, headers(self.HSTS | ({"x-copy": "oci"} if url.endswith("dev/") else {})), self.right(url)[2]),
        }
        for wrong, answers in cases.items():
            with self.subTest(wrong=wrong):
                self.slept = []
                with self.assertRaises(deploy.Stop) as stopped:
                    self.door(True, answers)
                self.assertIn(wrong, str(stopped.exception))
                self.assertTrue(str(stopped.exception).startswith("oplf.dev does not serve what was built: "))
                self.assertEqual(self.slept, [15, 15])

    def test_names_each_copy_that_answered(self):
        flip = lambda url: (200, headers(self.HSTS | {"x-copy": "azure" if url.endswith("dev/") else "aws"}), self.right(url)[2])
        self.assertTrue(self.door(True, flip).endswith("from the copy on aws and azure."))

    def test_a_copys_own_name_answers_as_that_copy(self):
        plain = {k: v for k, v in self.HSTS.items() if k != "x-copy"}
        name = lambda copy, body=None: lambda url: (200, headers(plain | ({"x-copy": copy} if copy else {})), body or FILES[deploy.LIST])
        ask = lambda answers: lambda url, method="GET": (self.asked.append(url), answers(url))[1]
        self.assertEqual(deploy.copy_by_name("gcp.oplf.dev", "gcp", FILES, ask(name("gcp")), self.slept.append, tries=2), "gcp.oplf.dev: the same files.txt as was built, from the copy on gcp.")
        self.assertEqual(self.asked, ["https://gcp.oplf.dev/files.txt"])
        for answers, wrong in ((name("aws"), "x-copy says aws"), (name(None), "no x-copy"), (name("gcp", b"old"), "HTTP 200, other bytes"), (lambda url: (0, {}, b""), "HTTP 0")):
            with self.subTest(wrong=wrong), self.assertRaises(deploy.Stop) as stopped:
                deploy.copy_by_name("gcp.oplf.dev", "gcp", FILES, ask(answers), self.slept.append, tries=2)
            self.assertEqual(str(stopped.exception), f"gcp.oplf.dev does not answer as the copy on gcp: {wrong}.")

    def test_asks_only_a_host_name(self):
        for domain in ("oplf.dev/x", "https://oplf.dev", "oplf.dev@example.com", "Oplf.dev"):
            with self.subTest(domain=domain), self.assertRaises(deploy.Stop):
                self.door(True, self.right, domain=domain)
        self.assertEqual(self.asked, [])


def certificate(status="PENDING_VALIDATION", **option):
    found = {"domain_name": "aws.oplf.dev", "resource_record_name": RECORD, "resource_record_type": "CNAME", "resource_record_value": VALUE} | option
    return {"aws_acm_certificate.site": {"status": status, "domain_validation_options": [found]}}


def front(status="PENDING_VALIDATION", **option):
    apex = {"domain_name": "oplf.dev", "resource_record_name": APEX_RECORD, "resource_record_type": "CNAME", "resource_record_value": APEX_VALUE} | option
    copy = {"domain_name": "aws.oplf.dev", "resource_record_name": RECORD, "resource_record_type": "CNAME", "resource_record_value": VALUE}
    return {"aws_acm_certificate.front": {"status": status, "domain_validation_options": [apex, copy]}}


def serving(*names):
    return {"aws_cloudfront_distribution.site": {"aliases": list(names)}}


class NameOnAws(unittest.TestCase):
    """aws.oplf.dev and the front door oplf.dev: the records that ACM waits for, in the form of the dns stack's DNS_PROOFS, until
    the names are served."""

    def test_the_names_are_the_ones_of_the_stack_and_of_the_zone(self):
        names = json.loads((deploy.SITE.parent / "dns" / "names.json").read_text())
        main = (deploy.SITE / "infra" / "aws" / "main.tf").read_text()
        self.assertEqual(deploy.NAME_ON_AWS, f"{names['copies']['aws']['name']}.{names['domain']}")
        self.assertEqual(deploy.FRONT_DOOR, names["domain"])
        self.assertRegex(main, rf'(?m)^\s*name\s*=\s*"{re.escape(deploy.NAME_ON_AWS)}"$')
        self.assertRegex(main, rf'(?m)^\s*front\s*=\s*"{re.escape(deploy.FRONT_DOOR)}"$')
        self.assertTrue(set(names["caa"]["aws"]) >= {"amazon.com", "amazontrust.com", "awstrust.com", "amazonaws.com"})
        # Every certificate of the stack is one that the deploy reads, and may be made.
        self.assertEqual(set(re.findall(r'(?m)^resource "aws_acm_certificate" "([a-z_]+)"', main)), {a.split(".")[1] for a in deploy.CERTIFICATES})
        self.assertTrue(set(deploy.CERTIFICATES) <= deploy.STACK["aws"])

    def test_pending_certificates_give_the_proofs_for_dns_proofs(self):
        said = deploy.names_on_aws(certificate() | front())
        self.assertEqual(said.splitlines(), [
            "aws.oplf.dev: ACM waits for its record. In the dns stack's DNS_PROOFS: {" + PROOF + "}",
            "oplf.dev and aws.oplf.dev: ACM waits for its records. In the dns stack's DNS_PROOFS: {" + APEX_PROOF + ", " + PROOF + "}",
        ])
        for line in said.splitlines():
            proofs = json.loads(line.split("DNS_PROOFS: ", 1)[1])
            # What the dns stack takes: a CNAME under a lower-case name below the domain, never at a copy's own name.
            for name, proof in proofs.items():
                self.assertRegex(name, r"^[a-z0-9_]([a-z0-9_.-]*[a-z0-9])?$")
                self.assertNotIn(name, ("aws", "azure", "gcp"))
                self.assertEqual(proof["type"], "CNAME")
                self.assertFalse(proof["content"].endswith("."))

    def test_issued_says_whether_the_names_are_served(self):
        self.assertEqual(deploy.names_on_aws({}).splitlines(), ["aws.oplf.dev: there is no certificate yet.", "oplf.dev and aws.oplf.dev: there is no certificate yet."])
        self.assertEqual(deploy.names_on_aws(certificate("ISSUED") | front() | serving("aws.oplf.dev")).splitlines()[0],
                         "aws.oplf.dev: ACM's certificate is issued, and the distribution answers for the name.")
        self.assertIn("The next deploy gives the name to the distribution.", deploy.names_on_aws(certificate("ISSUED")))
        self.assertEqual(deploy.names_on_aws(certificate("ISSUED") | front("ISSUED") | serving("aws.oplf.dev")).splitlines(), [
            "aws.oplf.dev: ACM's certificate is issued, and the distribution answers for the name.",
            "oplf.dev and aws.oplf.dev: ACM's certificate is issued. The next deploy gives both names to the distribution.",
        ])

    def test_once_the_front_door_serves_both_the_first_certificate_may_end(self):
        for first in (certificate("ISSUED"), certificate("EXPIRED"), certificate("INACTIVE"), {}):
            with self.subTest(first=first):
                self.assertEqual(deploy.names_on_aws(first | front("ISSUED") | serving("oplf.dev", "aws.oplf.dev")).splitlines(), [
                    "aws.oplf.dev: served with the certificate of oplf.dev. The first one is no longer used.",
                    "oplf.dev and aws.oplf.dev: ACM's certificate is issued, and the distribution answers for both names.",
                ])
        # Not before: while the distribution still uses the first, its end is red.
        with self.assertRaises(deploy.Stop):
            deploy.names_on_aws(certificate("EXPIRED") | front("ISSUED") | serving("aws.oplf.dev"))

    def test_anything_else_is_red(self):
        for known in (certificate("EXPIRED"), certificate("FAILED"), certificate("REVOKED"), certificate(None), certificate("x; rm -rf"),
                      certificate(domain_name="oplf.dev"), certificate(domain_name="*.oplf.dev"), certificate(resource_record_type="TXT"),
                      certificate(resource_record_name="_0123456789abcdef0123456789abcdef.azure.oplf.dev."),
                      certificate(resource_record_name="www.aws.oplf.dev."), certificate(resource_record_value="attacker.example.com."),
                      certificate(resource_record_value="_fedcba9876543210fedcba9876543210.xdtvxvqtdh.acm-validations.aws.example.com."),
                      {"aws_acm_certificate.site": {"status": "PENDING_VALIDATION", "domain_validation_options": []}},
                      {"aws_acm_certificate.site": {"status": "PENDING_VALIDATION", "domain_validation_options": certificate()["aws_acm_certificate.site"]["domain_validation_options"] + certificate(resource_record_name="_" + "a" * 32 + ".aws.oplf.dev.")["aws_acm_certificate.site"]["domain_validation_options"]}},
                      certificate("VALIDATION_TIMED_OUT"), certificate(resource_record_name=None), front(resource_record_value=None),
                      # The front door's: the same, and both names, each with its own record, and no other.
                      front("FAILED"), front("x; rm -rf"), front(domain_name="*.oplf.dev"), front(domain_name="attacker.example.com"),
                      front(resource_record_name="_00112233445566778899aabbccddeeff.aws.oplf.dev."),
                      front(resource_record_name="_00112233445566778899aabbccddeeff.oplf.dev.attacker.example.com."),
                      front(resource_record_value="attacker.example.com."), front(resource_record_type="TXT"),
                      front(domain_name="aws.oplf.dev", resource_record_name=RECORD),
                      {"aws_acm_certificate.front": {"status": "PENDING_VALIDATION", "domain_validation_options": front()["aws_acm_certificate.front"]["domain_validation_options"][:1]}}):
            with self.subTest(known=known), self.assertRaises(deploy.Stop) as stopped:
                deploy.names_on_aws(certificate("ISSUED") | serving("aws.oplf.dev") | known)
            self.assertNotIn("rm -rf", str(stopped.exception))
            self.assertNotIn("attacker", str(stopped.exception))


if __name__ == "__main__":
    unittest.main()
