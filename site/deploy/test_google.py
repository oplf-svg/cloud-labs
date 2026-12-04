"""Runs deploy.py's copy on Google against stand-ins for GitHub, Google's sign-in, Firebase Hosting and the public site."""

import gzip
import hashlib
import json
import pathlib
import re
import sys
import tempfile
import unittest
import unittest.mock
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deploy
import test_deploy as base
from test_deploy import FILES, TOKENS, World, headers, jwt, kept, with_list

PROJECT, NUMBER = "showcase-site-4f2a", "123456789012"
PROVIDER = f"projects/{NUMBER}/locations/global/workloadIdentityPools/github/providers/github"
FEDERATED, KEY = "google-federated-token", "site-deploy-access-token"
GOOGLE = {"GCP_SITE_PROJECT_ID": PROJECT, "GCP_WORKLOAD_IDENTITY_PROVIDER": PROVIDER}
FIRST, SECOND = deploy.GCP_SITES
HOST = f"{FIRST}--preview-a1b2c3d4.web.app"


def error(status, code, message=f"Permission denied on projects/{PROJECT} for site-deploy@{PROJECT}.iam.gserviceaccount.com"):
    return status, {}, json.dumps({"error": {"code": status, "message": message, "status": code}}).encode()


class GoogleWorld(World):
    """Google as it should answer to site-deploy. The project has its default site, named after the project, as Firebase makes it."""

    def __init__(self, **changes):
        super().__init__("aws", **changes)
        self.cloud = "gcp"
        self.sites, self.taken, self.stored, self.versions = {PROJECT}, set(), set(), {}
        self.channel, self.released, self.uploads, self.order, self.ignored = None, None, [], [], []

    def ask(self, url, method="GET"):
        """As Firebase Hosting answers: any method like a GET, unless a test says otherwise."""
        parts = urllib.parse.urlsplit(url)
        if method != "GET" and (method, parts.path) not in self.extra:
            self.ignored.append((method, parts.path))
            return super().ask(url)
        return super().ask(url, method)

    def send(self, method, url, headers=None, body=None):
        parts = urllib.parse.urlsplit(url)
        path, query = parts.path, urllib.parse.parse_qs(parts.query)
        self.sent.append((method, path))
        for part, reply in self.changes.items():
            if part in url:
                return reply
        if url.startswith("https://token.example/"):
            assert query["audience"] == [f"https://iam.googleapis.com/{PROVIDER}"], query
            return 200, {}, json.dumps({"value": self.token or TOKENS[self.tier]}).encode()
        if url == "https://sts.googleapis.com/v1/token":
            form = json.loads(body)
            assert form["audience"] == f"//iam.googleapis.com/{PROVIDER}" and form["scope"] == deploy.SCOPE
            assert form["subjectToken"] == TOKENS["apply"], "only the deploy's subject may become site-deploy"
            return 200, {}, json.dumps({"access_token": FEDERATED}).encode()
        if parts.netloc == "iamcredentials.googleapis.com":
            assert headers["Authorization"] == f"Bearer {FEDERATED}"
            assert path == f"/v1/projects/-/serviceAccounts/site-deploy@{PROJECT}.iam.gserviceaccount.com:generateAccessToken", path
            assert json.loads(body) == {"scope": [deploy.SCOPE], "lifetime": "1800s"}
            return 200, {}, json.dumps({"accessToken": KEY}).encode()
        assert headers["Authorization"] == f"Bearer {KEY}", url
        self.order.append(f"{method} {path}")
        if parts.netloc == "upload-firebasehosting.googleapis.com":
            wanted = path.rpartition("/")[2]
            assert hashlib.sha256(body).hexdigest() == wanted and headers["Content-Type"] == "application/octet-stream"
            self.stored.add(wanted)
            self.uploads.append(wanted)
            return 200, {}, b""
        assert parts.netloc == "firebasehosting.googleapis.com" and path.startswith("/v1beta1/"), url
        rest = path.removeprefix("/v1beta1/")
        if rest == f"projects/{PROJECT}/sites":
            if method == "GET":
                return 200, {}, json.dumps({"sites": [{"name": f"projects/{PROJECT}/sites/{name}"} for name in sorted(self.sites)]}).encode()
            name = query["siteId"][0]
            if name in self.taken or name in self.sites:
                return error(409, "ALREADY_EXISTS", f"Site {name} already exists in another project")
            self.sites.add(name)
            return 200, {}, json.dumps({"name": f"projects/{PROJECT}/sites/{name}"}).encode()
        site, _, tail = rest.removeprefix("sites/").partition("/")
        assert site in self.sites and site != PROJECT, "never the project's default site"
        if (method, tail) == ("POST", "versions"):
            name = f"sites/{site}/versions/v{len(self.versions) + 1}"
            self.versions[name] = {"config": json.loads(body)["config"], "status": "CREATED", "files": None}
            return 200, {}, json.dumps({"name": name, "status": "CREATED"}).encode()
        if tail.endswith(":populateFiles"):
            version = self.versions[rest.removesuffix(":populateFiles")]
            version["files"] = json.loads(body)["files"]
            needed = sorted(set(version["files"].values()) - self.stored)
            return 200, {}, json.dumps({"uploadRequiredHashes": needed, "uploadUrl": f"https://upload-firebasehosting.googleapis.com/upload/{rest.removesuffix(':populateFiles')}/files"}).encode()
        if method == "PATCH" and tail.startswith("versions/"):
            assert query["updateMask"] == ["status"] and json.loads(body) == {"status": "FINALIZED"}
            version = self.versions[rest]
            assert set(version["files"].values()) <= self.stored, "a file is missing"
            version["status"] = "FINALIZED"
            return 200, {}, json.dumps({"name": rest, "status": "FINALIZED"}).encode()
        if (method, tail) == ("POST", "channels"):
            assert query["channelId"] == [deploy.CHANNEL]
            if self.channel:
                return error(409, "ALREADY_EXISTS", f"Channel exists in {PROJECT}")
            self.channel = json.loads(body)["ttl"]
            return 200, {}, b"{}"
        if (method, tail) == ("PATCH", f"channels/{deploy.CHANNEL}"):
            assert query["updateMask"] == ["ttl"]
            self.channel = json.loads(body)["ttl"]
            return 200, {}, b"{}"
        if (method, tail) == ("POST", f"channels/{deploy.CHANNEL}/releases"):
            version = query["versionName"][0]
            assert self.versions[version]["status"] == "FINALIZED"
            self.released = version
            return 200, {}, b"{}"
        assert (method, tail) == ("GET", f"channels/{deploy.CHANNEL}"), (method, rest)
        return 200, {}, json.dumps({"url": f"https://{site}--preview-a1b2c3d4.web.app", "expireTime": "2026-12-05T18:00:00Z"}).encode()


class Google(unittest.TestCase):
    # The same run of deploy.py as for the other clouds, without running their tests again here.
    setUp, run_deploy = base.Deploy.setUp, base.Deploy.go

    def go(self, step, world, fingerprint=None, files=FILES, **env):
        code, output = self.run_deploy(step, world, fingerprint, files, **(GOOGLE | env))
        for value in (PROJECT, NUMBER, PROVIDER, FEDERATED, KEY):
            self.assertNotIn(value, output)
        return code, output

    def looked(self, **env):
        world = GoogleWorld()
        code, output = self.go("look", world, **env)
        self.assertEqual((code, world.sent), (0, []), output)
        return self.mark

    def deployed(self, world=None, files=FILES):
        world = world or GoogleWorld()
        code, output = self.go("apply", world, self.looked(), files=files)
        return world, code, output

    def test_the_look_signs_in_nowhere_and_needs_only_the_provider(self):
        world = GoogleWorld()
        code, output = self.go("look", world, GCP_SITE_PROJECT_ID="")
        self.assertEqual((code, world.sent, world.ran), (0, [], []), output)
        self.assertRegex(self.mark, "^[0-9a-f]{64}$")
        self.assertIn(f"all to the channel {deploy.CHANNEL}, which ends after a day. What is live on Google does not change.", output)
        self.assertIn(f"The settings: hosting.json, {hashlib.sha256(deploy.HOSTING.read_bytes()).hexdigest()}", output)
        self.assertIn("Not set: GCP_WORKLOAD_IDENTITY_PROVIDER.", self.go("look", GoogleWorld(), GCP_WORKLOAD_IDENTITY_PROVIDER="")[1])
        # The clock has nothing on Google to compare yet, so it is never red there.
        world = GoogleWorld()
        code, output = self.go("look", world, GITHUB_EVENT_NAME="schedule")
        self.assertEqual((code, world.sent), (0, []), output)

    def test_puts_the_site_on_a_preview_channel_of_its_own(self):
        world, code, output = self.deployed()
        self.assertEqual(code, 0, output)
        self.assertEqual(world.sites, {PROJECT, FIRST})
        (name, version), = world.versions.items()
        self.assertEqual(version["config"], json.loads(deploy.HOSTING.read_text()))
        self.assertEqual(version["status"], "FINALIZED")
        self.assertEqual(world.released, name)
        self.assertEqual(world.channel, "86400s")
        # Each file as built, by its address, packed as Firebase wants it.
        stored = {hashlib.sha256(gzip.compress(body, mtime=0)).hexdigest(): body for body in FILES.values()}
        self.assertEqual({path: stored[digest] for path, digest in version["files"].items()}, {"/" + name: body for name, body in FILES.items()})
        self.assertEqual(sorted(world.uploads), sorted(stored))
        # Finished before it is released, and nothing else is released: the live channel is never touched.
        steps = [re.sub(r"/v1beta1/|https?://[^/]+", "", line) for line in world.order]
        self.assertLess(steps.index(f"PATCH {name}"), steps.index(f"POST sites/{FIRST}/channels/preview/releases"))
        self.assertFalse([line for line in world.order if "/channels/live" in line or re.search(r"/sites/[^/]+/releases", line)])
        self.assertIn(f"The site {FIRST} was made.", output)
        self.assertIn(f"https://{HOST}/\n", output)
        self.assertIn("ok   headers that protect visitors: all", output)
        self.assertIn(f"{len(FILES)} files are in the version, {len(FILES)} of them were uploaded.", output)
        self.assertTrue(all(url.startswith(f"https://{HOST}/") or url.startswith(f"http://{HOST}/") for url in world.asked))

    def test_a_second_deploy_finds_its_site_and_uploads_only_what_changed(self):
        world, code, _ = self.deployed()
        world.uploads.clear()
        # A channel that is still there gets one more day from now.
        world.channel = "3600s"
        files = with_list(FILES | {"index.html": b"<h1>hello again</h1>"})
        world.site = dict(files)
        world.changes.clear()
        code, output = self.go("apply", world, self.looked_at(files), files=files)
        self.assertEqual(code, 0, output)
        self.assertIn(f"The site: {FIRST}.", output)
        self.assertEqual(world.sites, {PROJECT, FIRST})
        # The new page and the new list.
        self.assertEqual(len(world.uploads), 2)
        self.assertEqual(world.channel, "86400s")
        self.assertEqual(world.released, f"sites/{FIRST}/versions/v2")

    def looked_at(self, files):
        world = GoogleWorld()
        self.assertEqual(self.go("look", world, files=files)[0], 0)
        return self.mark

    def test_takes_the_second_name_if_the_first_is_someone_elses(self):
        world = GoogleWorld()
        world.taken = {FIRST}
        world.site = dict(FILES)
        code, output = self.deployed(world)[1:]
        self.assertEqual(code, 0, output)
        self.assertEqual(world.sites, {PROJECT, SECOND})
        self.assertIn(f"The name {FIRST} is someone else's.\nThe site {SECOND} was made.", output)
        world = GoogleWorld()
        world.taken = {FIRST, SECOND}
        code, output = self.deployed(world)[1:]
        self.assertEqual((code, world.versions), (1, {}))
        self.assertTrue(output.endswith("Stopped. Both names for the site are someone else's. A person chooses another in deploy.py.\n"), output)

    def test_any_other_answer_to_making_the_site_stops_it_with_the_code_alone(self):
        for code_name, status in (("PERMISSION_DENIED", 403), ("FAILED_PRECONDITION", 400), ("RESOURCE_EXHAUSTED", 429)):
            with self.subTest(code_name):
                world = GoogleWorld(**{"sites?siteId=": error(status, code_name)})
                code, output = self.deployed(world)[1:]
                self.assertEqual((code, world.versions, world.channel), (1, {}, None))
                self.assertEqual(output.splitlines()[-1], f"Stopped. Google refused to make the site: {code_name}.")

    def test_any_other_answer_to_opening_the_channel_stops_it_before_a_release(self):
        world = GoogleWorld(**{"channels?channelId=": error(403, "PERMISSION_DENIED")})
        code, output = self.deployed(world)[1:]
        self.assertEqual((code, world.released), (1, None))
        self.assertEqual(output.splitlines()[-1], "Stopped. Google refused to open the channel: PERMISSION_DENIED.")

    def test_stops_when_a_sign_in_is_refused(self):
        world = GoogleWorld(**{"sts.googleapis.com": (400, {}, json.dumps({"error": "invalid_grant", "error_description": f"subject of {PROVIDER} rejected"}).encode())})
        self.assertEqual(self.deployed(world)[2].splitlines()[-1], "Stopped. Google refused the sign-in: invalid_grant.")
        world = GoogleWorld(**{"generateAccessToken": error(403, "PERMISSION_DENIED")})
        self.assertEqual(self.deployed(world)[2].splitlines()[-1], "Stopped. Google refused to let the deploy act as site-deploy: PERMISSION_DENIED.")
        world = GoogleWorld(**{"populateFiles": (500, {}, f"<html>{PROJECT} broke</html>".encode())})
        self.assertEqual(self.deployed(world)[2].splitlines()[-1], "Stopped. Google refused to take the list of the files: HTTP 500.")

    def test_only_the_deploys_subject_signs_in_and_only_to_what_was_looked_at(self):
        for subject in (deploy.SUBJECTS["cloud-labs"]["plan"], deploy.SUBJECTS["cloud-labs"]["destroy"], deploy.SUBJECTS["ai-ops-agent"]["apply"]):
            world = GoogleWorld(token=jwt(subject))
            code, output = self.go("apply", world, self.looked())
            self.assertEqual((code, output.splitlines()[-1]), (1, "Stopped. GitHub's subject is not this repo's apply."))
            self.assertFalse([path for _, path in world.sent if "googleapis" in path or path.startswith("/v1")])
        world = GoogleWorld()
        code, output = self.go("apply", world, "0" * 64)
        self.assertEqual((code, output.splitlines()[-1]), (1, "Stopped. This is not what was looked at. Run all jobs again, so that someone can look at it."))
        self.assertEqual([path for _, path in world.sent], ["/"], "nothing but GitHub's token was asked for")
        # Another set of files, or other settings, is something else than what was looked at.
        mark = self.looked()
        mismatch = "Stopped. This is not what was looked at. Run all jobs again, so that someone can look at it."
        world = GoogleWorld()
        code, output = self.go("apply", world, mark, files=with_list(FILES | {"robots.txt": b"Disallow: /"}))
        self.assertEqual((code, output.splitlines()[-1], world.versions), (1, mismatch, {}))
        with tempfile.TemporaryDirectory() as folder:
            other = pathlib.Path(folder) / "hosting.json"
            other.write_text(deploy.HOSTING.read_text().replace("SAMEORIGIN", "DENY"))
            with unittest.mock.patch.object(deploy, "HOSTING", other):
                world = GoogleWorld()
                code, output = self.go("apply", world, mark)
            self.assertEqual((code, output.splitlines()[-1], world.versions), (1, mismatch, {}))
        # The mark is public, so it depends on a value that is not: with another one it is another mark.
        self.assertNotEqual(self.looked(GCP_WORKLOAD_IDENTITY_PROVIDER=PROVIDER.replace("github", "other")), mark)
        self.assertIn("Not set: GCP_SITE_PROJECT_ID.", self.go("apply", GoogleWorld(), mark, GCP_SITE_PROJECT_ID="")[1])

    def test_stops_where_google_names_something_that_is_not_of_this_site(self):
        cases = {
            "versions": (200, {}, json.dumps({"name": f"sites/{SECOND}/versions/v1"}).encode()),
            "populateFiles": (200, {}, json.dumps({"uploadRequiredHashes": ["0" * 64], "uploadUrl": "https://upload-firebasehosting.googleapis.com/upload/x"}).encode()),
            f"channels/{deploy.CHANNEL}?": None,
        }
        lines = {
            "versions": "Stopped. Google named a version that is not one of this site.",
            "populateFiles": "Stopped. Google asked for a file that is not part of the site.",
            f"channels/{deploy.CHANNEL}?": "Stopped. Google gave the channel an address that is not of this site.",
        }
        for part, reply in cases.items():
            with self.subTest(part):
                world = GoogleWorld()
                if reply:
                    world.changes[part] = reply
                else:
                    real = world.send
                    world.send = lambda method, url, headers=None, body=None: (200, {}, b'{"url": "https://evil.example/"}') if method == "GET" and url.endswith(f"/channels/{deploy.CHANNEL}") else real(method, url, headers, body)
                code, output = self.go("apply", world, self.looked())
                self.assertEqual((code, output.splitlines()[-1]), (1, lines[part]))
        world = GoogleWorld(**{"populateFiles": (200, {}, json.dumps({"uploadRequiredHashes": [hashlib.sha256(gzip.compress(FILES["index.html"], mtime=0)).hexdigest()], "uploadUrl": "https://upload-firebasehosting.googleapis.com/upload/sites/other/versions/v1/files"}).encode())})
        code, output = self.go("apply", world, self.looked())
        self.assertEqual((code, output.splitlines()[-1], world.uploads), (1, "Stopped. Google gave an address for uploads that is not of this version.", []))

    def test_what_is_sent_to_the_copy_on_google_comes_to_nothing(self):
        # Firebase cannot refuse a method, so each one has to answer exactly as a GET does, on a page and on the list of files.
        world, code, output = self.deployed()
        self.assertEqual(code, 0, output)
        self.assertIn("ok   something sent to it: ignored\n", output)
        self.assertEqual(sorted(world.ignored), sorted((method, path) for method in deploy.IGNORED for path in ("/", "/files.txt")))
        cookie = headers({"Content-Type": "text/html", "Set-Cookie": "a=b", "Cache-Control": kept("index.html")} | base.SAFE)
        same = headers({"Content-Type": "text/html", "Cache-Control": kept("index.html")} | base.SAFE)
        cases = {
            "POST / HTTP 200, other bytes": {("POST", "/"): (200, same, b"stored")},
            "PUT / HTTP 201": {("PUT", "/"): (201, same, FILES["index.html"])},
            "DELETE /files.txt HTTP 200, a cookie": {("DELETE", "/files.txt"): (200, cookie, FILES["files.txt"])},
            "PATCH / HTTP 405, other bytes": {("PATCH", "/"): (405, same, b"")},
        }
        for said, extra in cases.items():
            with self.subTest(said):
                world = GoogleWorld()
                world.extra = extra
                code, output = self.deployed(world)[1:]
                self.assertEqual(code, 1)
                self.assertIn(f"FAIL something sent to it: {said}, should be ignored\n", output)
        # AWS and Azure still refuse.
        self.assertEqual(deploy.WRITES, {"aws": "refused", "azure": "refused", "gcp": "ignored"})

    def test_what_visitors_get_on_the_channel_is_checked(self):
        world = GoogleWorld()
        world.extra = {("GET", "/"): (200, headers({"Content-Type": "text/html", "Cache-Control": "max-age=3600"}), FILES["index.html"])}
        code, output = self.deployed(world)[1:]
        self.assertEqual(code, 1)
        self.assertIn("FAIL headers that protect visitors: not cache-control, referrer-policy, strict-transport-security, x-content-type-options, x-frame-options, should be all", output)


class Settings(unittest.TestCase):
    """What Firebase is told, held to what the other copies send."""

    def setUp(self):
        self.config = json.loads(deploy.HOSTING.read_text())
        self.azure = json.loads((deploy.SITE / "deploy" / "staticwebapp.config.json").read_text())["globalHeaders"]

    def test_says_only_headers(self):
        self.assertEqual(list(self.config), ["headers"])
        self.assertEqual([sorted(rule) for rule in self.config["headers"]], [["headers", "regex"], ["glob", "headers"]])

    def test_two_rules_that_never_match_one_path_together(self):
        # Firebase does not say which rule wins where two match, so no path is matched by both, and every path by one.
        pages, astro = re.compile(self.config["headers"][0]["regex"]), self.config["headers"][1]["glob"]
        self.assertEqual(astro, "/_astro/**")
        built = sorted({"/" + name for name in FILES} | {"/", "/how/", "/_astro", "/_astro.txt", "/_astr/x", "/_", "/_a/b", "/_astrox/y", "/builds/react/main.js"})
        for path in built:
            self.assertEqual(bool(pages.fullmatch(path)), not path.startswith("/_astro/"), path)
        for path in ("/_astro/", "/_astro/a.css", "/_astro/x/y.js"):
            self.assertIsNone(pages.fullmatch(path), path)
        # RE2 is what Firebase reads: no look-around, no back-references.
        self.assertNotRegex(pages.pattern, r"\(\?[=!<]|\\[1-9]")

    def test_every_answer_has_the_headers_of_the_other_copies(self):
        for rule in self.config["headers"]:
            sent = rule["headers"]
            for header, fine in deploy.HEADERS.items():
                self.assertTrue(fine(sent[header].lower()), header)
            same = {name: value for name, value in self.azure.items() if name not in ("cache-control", "content-security-policy")}
            self.assertEqual({name: value for name, value in sent.items() if name in same}, same)
            self.assertEqual(set(sent), set(self.azure))
        pages, astro = (rule["headers"]["cache-control"] for rule in self.config["headers"])
        self.assertEqual((pages, astro), (kept("index.html"), deploy.KEEP))
        self.assertTrue(deploy.kept_as_it_may_be("index.html", pages) and deploy.kept_as_it_may_be("_astro/a.css", astro))

    def test_the_copy_on_google_reaches_no_other_clouds_receiver(self):
        receivers = json.loads((deploy.SITE / "packages/core/data/receivers.json").read_text())
        for rule in self.config["headers"]:
            policy = rule["headers"]["content-security-policy"]
            own = [receivers["gcp"]] if "gcp" in receivers else []
            self.assertEqual(policy, " ".join(["connect-src 'self' https://api.github.com", *own]))
            for cloud, address in receivers.items():
                if cloud != "gcp":
                    self.assertNotIn(address, policy)


class Codes(unittest.TestCase):
    def test_only_googles_code_is_kept(self):
        self.assertEqual(deploy.google_code(403, error(403, "PERMISSION_DENIED")[2]), "PERMISSION_DENIED")
        self.assertEqual(deploy.google_code(400, b'{"error": "invalid_grant", "error_description": "x"}'), "invalid_grant")
        # Google's status first: ALREADY_EXISTS is what tells a name that is someone else's, whatever reason is given beside it.
        both = {"error": {"code": 409, "status": "ALREADY_EXISTS", "details": [{"reason": "SITE_EXISTS"}]}}
        self.assertEqual(deploy.google_code(409, json.dumps(both).encode()), "ALREADY_EXISTS")
        reason = {"error": {"code": 403, "message": PROJECT, "details": [{"reason": "IAM_PERMISSION_DENIED"}]}}
        self.assertEqual(deploy.google_code(403, json.dumps(reason).encode()), "IAM_PERMISSION_DENIED")
        for body in (b"", b"<html>", b'{"error": {"status": "projects/x is gone"}}', b'{"error": 5}', b"[]"):
            self.assertEqual(deploy.google_code(502, body), "HTTP 502", body)


if __name__ == "__main__":
    unittest.main()
