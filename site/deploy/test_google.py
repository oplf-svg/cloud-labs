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


def described(site, name, ownership="OWNERSHIP_MISSING", host="HOST_UNHOSTED", cert="CERT_PREPARING"):
    """A custom domain as Firebase Hosting describes it right after it is added (firebasehosting v1beta1 CustomDomain)."""
    return {
        "name": f"projects/{PROJECT}/sites/{site}/customDomains/{name}", "ownershipState": ownership, "hostState": host,
        "cert": {"type": "GROUPED", "state": cert, "verification": {"dns": {"desired": [{"domainName": f"_acme-challenge.{name}.", "records": [
            {"domainName": f"_acme-challenge.{name}.", "type": "TXT", "rdata": '"Ab3_dE-f9"', "requiredAction": "ADD"}]}]}}},
        "requiredDnsUpdates": {"desired": [{"domainName": f"{name}.", "records": [
            {"domainName": f"{name}.", "type": "CNAME", "rdata": f"{site}.web.app.", "requiredAction": "ADD"},
            {"domainName": f"{name}.", "type": "A", "rdata": "203.0.113.9", "requiredAction": "REMOVE"}]}]},
    }


class GoogleWorld(World):
    """Google as it should answer to site-deploy. The project has its default site, named after the project, as Firebase makes it."""

    def __init__(self, **changes):
        super().__init__("aws", **changes)
        self.cloud = "gcp"
        self.sites, self.taken, self.stored, self.versions = {PROJECT}, set(), set(), {}
        self.channel, self.released, self.uploads, self.order, self.ignored = None, None, [], [], []
        # The step to the live channel, and what that channel shows.
        self.live, self.on_live = False, None
        self.adds = deploy.FIREBASE_ADDS
        # The site's custom domains, and how Firebase describes one once it is added.
        self.domains, self.domain_answer = set(), None
        # What the live channel sends at the copy's own name otherwise than hosting.json says. None: it does not send it.
        self.otherwise = {}

    def ask(self, url, method="GET"):
        """As Firebase Hosting answers: any method like a GET, unless a test says otherwise."""
        parts = urllib.parse.urlsplit(url)
        if method != "GET" and (method, parts.path) not in self.extra:
            self.ignored.append((method, parts.path))
            return self.as_hosting_says(url, super().ask(url))
        return self.as_hosting_says(url, super().ask(url, method))

    def as_hosting_says(self, url, answer):
        """At the copy's own name the live channel sends the headers of hosting.json."""
        parts = urllib.parse.urlsplit(url)
        if parts.netloc != deploy.gcp_name() or parts.scheme != "https":
            return answer
        status, sent, body = answer
        pages, astro = (rule["headers"] for rule in json.loads(deploy.HOSTING.read_text())["headers"])
        said = {name.lower(): value for name, value in sent.items()} | (astro if parts.path.startswith("/_astro/") else pages) | self.otherwise
        # As Firebase answers for a file of /_astro/ that is not there.
        if status == 404 and parts.path.startswith("/_astro/"):
            said["cache-control"] = "public, max-age=0, must-revalidate"
        return status, headers({name: value for name, value in said.items() if value is not None}), body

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
        if rest.startswith(f"projects/{PROJECT}/sites/") and "/customDomains" in rest:
            site, _, tail = rest.removeprefix(f"projects/{PROJECT}/sites/").partition("/")
            assert site in self.sites and site != PROJECT, "never the project's default site"
            if (method, tail) == ("POST", "customDomains"):
                assert json.loads(body) == {}
                self.domains.add(query["customDomainId"][0])
                return 200, {}, json.dumps({"name": f"projects/{PROJECT}/sites/{site}/customDomains/x/operations/1"}).encode()
            assert method == "GET", (method, rest)
            name = tail.removeprefix("customDomains/")
            if name not in self.domains:
                return error(404, "NOT_FOUND", f"customDomain {name} in {PROJECT}")
            return 200, {}, json.dumps(self.domain_answer or described(site, name)).encode()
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
            asked = json.loads(body)
            assert set(asked) == {"config", "labels"}, asked
            self.versions[name] = {"config": asked["config"], "labels": asked["labels"], "status": "CREATED", "files": None}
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
        if (method, tail) == ("POST", "channels/live/releases"):
            version = query["versionName"][0]
            assert self.versions[version]["status"] == "FINALIZED"
            self.on_live = version
            return 200, {}, b"{}"
        if method == "GET" and tail.startswith("versions/") and tail.endswith("/files"):
            # A few at a time, so that every page is read.
            # As Firebase lists them: with the two files that it adds to every version by itself (run 47434258561).
            listed = sorted([*self.versions[rest.removesuffix("/files")]["files"].items(), *((path, "9" * 64) for path in self.adds)])
            start = int(query.get("pageToken", ["0"])[0])
            page = {"files": [{"path": path, "hash": digest, "status": "ACTIVE"} for path, digest in listed[start:start + 4]]}
            if start + 4 < len(listed):
                page["nextPageToken"] = str(start + 4)
            return 200, {}, json.dumps(page).encode()
        assert (method, tail) == ("GET", f"channels/{deploy.CHANNEL}"), (method, rest)
        shown = {"url": f"https://{site}--preview-a1b2c3d4.web.app", "expireTime": "2026-12-05T18:00:00Z"}
        if self.released:
            shown["release"] = {"name": f"sites/{site}/channels/preview/releases/r1", "version": {"name": self.released} | {key: value for key, value in self.versions[self.released].items() if key in ("labels", "status")}}
        return 200, {}, json.dumps(shown).encode()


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
        self.assertIn(f"all to the channel {deploy.CHANNEL}, which ends after a day. The live channel takes them only in a step of its own, once that channel answers with exactly them.", output)
        self.assertIn(f"The settings: hosting.json, {hashlib.sha256(deploy.HOSTING.read_bytes()).hexdigest()}", output)
        self.assertIn("Not set: GCP_WORKLOAD_IDENTITY_PROVIDER.", self.go("look", GoogleWorld(), GCP_WORKLOAD_IDENTITY_PROVIDER="")[1])
        # Nor does the clock's look: what is live it asks as a visitor does.
        world = GoogleWorld()
        code, output = self.go("look", world, GITHUB_EVENT_NAME="schedule")
        self.assertEqual((code, world.sent), (0, []), output)

    def test_puts_the_site_on_a_preview_channel_of_its_own(self):
        world, code, output = self.deployed()
        self.assertEqual(code, 0, output)
        self.assertEqual(world.sites, {PROJECT, FIRST})
        (name, version), = world.versions.items()
        self.assertEqual(version["config"], json.loads(deploy.HOSTING.read_text()))
        # The mark of this step, cut to what a label may hold, so that the live channel takes no other run's version.
        self.assertEqual(version["labels"], {"mark": self.looked()[:32]})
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
        self.assertIsNone(world.on_live)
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
            self.assertEqual((code, output.splitlines()[-1]), (1, "Stopped. GitHub's subject is not this repo's site."))
            self.assertFalse([path for _, path in world.sent if "googleapis" in path or path.startswith("/v1")])
        world = GoogleWorld()
        code, output = self.go("apply", world, "0" * 64)
        self.assertEqual((code, output.splitlines()[-1]), (1, "Stopped. This is not what was looked at. Run all jobs again."))
        self.assertEqual([path for _, path in world.sent], ["/"], "nothing but GitHub's token was asked for")
        # Another set of files, or other settings, is something else than what was looked at.
        mark = self.looked()
        mismatch = "Stopped. This is not what was looked at. Run all jobs again."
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


class Morning(unittest.TestCase):
    """What the clock's look says about the live channel."""

    setUp, run_deploy, go = base.Deploy.setUp, base.Deploy.go, Google.go

    RED = "\nStopped. What is live is not what main says: somebody has changed it, or a deploy has still to run.\n"

    def look(self, world, event="schedule"):
        code, output = self.go("look", world, GITHUB_EVENT_NAME=event)
        # It asks as a visitor does: nothing is signed in to, and nothing is sent to anyone.
        self.assertEqual((world.sent, world.ran, world.ignored), ([], [], []), output)
        return code, output

    def test_is_green_only_after_asking_the_live_channel_for_every_file(self):
        world = GoogleWorld()
        code, output = self.look(world)
        self.assertEqual((code, self.mark), (0, ""), output)
        self.assertTrue(output.endswith("\nWhat is live is what main says.\n"), output)
        for address in deploy.addresses(FILES):
            self.assertIn(f"https://{deploy.gcp_name()}{address}", world.asked)

    def test_is_red_while_the_live_channel_serves_something_else(self):
        for what, live, otherwise in (
            ("0 new, 2 changed, 0 removed", with_list(FILES | {"index.html": b"an older build"}), {}),
            ("0 new, 1 changed, 0 removed", FILES | {"index.html": b"by hand"}, {}),
            ("0 new, 1 changed, 0 removed", FILES | {"404.html": b"by hand"}, {}),
            ("1 new, 1 changed, 0 removed", with_list({name: body for name, body in FILES.items() if name not in ("robots.txt", deploy.LIST)}), {}),
            ("0 new, 1 changed, 1 removed", with_list(FILES | {"old/index.html": b"old"}), {}),
            # The same files, sent as an older hosting.json said.
            ("not as hosting.json says: x-copy", FILES, {"x-copy": None}),
            ("not as hosting.json says: content-security-policy", FILES, {"content-security-policy": "connect-src 'self'"}),
        ):
            with self.subTest(what):
                world = GoogleWorld()
                world.site, world.otherwise = dict(live), otherwise
                code, output = self.look(world)
                self.assertEqual((code, self.mark), (1, ""), output)
                self.assertIn(what, output)
                self.assertTrue(output.endswith(self.RED), output)

    def test_a_file_that_is_not_live_yet_is_not_taken_for_a_setting_that_differs(self):
        world = GoogleWorld()
        world.site = with_list({name: body for name, body in FILES.items() if name not in ("_astro/Page.abc.css", deploy.LIST)})
        code, output = self.look(world)
        self.assertEqual(code, 1, output)
        self.assertIn("\nThe settings on the live channel: as hosting.json says.\n", output)

    def test_is_red_if_the_live_channel_cannot_be_asked(self):
        world = GoogleWorld()
        world.ask = lambda url, method="GET": (0, {}, b"")
        code, output = self.look(world)
        self.assertEqual(code, 1, output)
        self.assertTrue(output.endswith(self.RED), output)

    def test_a_look_that_a_person_starts_shows_the_difference_and_gives_the_same_mark(self):
        same = GoogleWorld()
        self.assertEqual(self.look(same, "workflow_dispatch")[0], 0)
        mark = self.mark
        self.assertRegex(mark, "^[0-9a-f]{64}$")
        # What is live is no part of the mark, or the deploy, which does not ask for it, could never come to the same.
        for event in ("push", "workflow_dispatch"):
            older = GoogleWorld()
            older.site = with_list(FILES | {"index.html": b"an older build"})
            code, output = self.look(older, event)
            self.assertEqual((code, self.mark), (0, mark), output)
            self.assertIn("changed index.html", output)
            self.assertNotIn("What is live", output)


class Live(unittest.TestCase):
    """The step that puts on the live channel what the preview one holds and answers with."""

    setUp, run_deploy, go, looked = base.Deploy.setUp, base.Deploy.go, Google.go, Google.looked

    def previewed(self):
        world = GoogleWorld()
        world.site = dict(FILES)
        mark = self.looked()
        code, output = self.go("apply", world, mark)
        self.assertEqual(code, 0, output)
        world.sent_paths = [path for _, path in world.sent]
        world.asked.clear()
        world.order.clear()
        world.live = True
        return world, mark

    def test_takes_exactly_the_version_on_the_preview_channel_and_checks_it_where_visitors_come(self):
        world, mark = self.previewed()
        code, output = self.go("apply", world, mark)
        self.assertEqual(code, 0, output)
        self.assertEqual(world.on_live, world.released)
        self.assertEqual(world.on_live, f"sites/{FIRST}/versions/v1")
        # Nothing is made or uploaded: the live channel gets the version that was seen, and nothing else is changed.
        self.assertEqual(([line for line in world.order if "/upload/" in line], world.uploads[len(FILES):]), ([], []))
        made = [line for line in world.order if line.startswith(("POST", "PATCH")) and not line.endswith("/channels/live/releases")]
        # Besides the release, only the copy's own name is added to the site.
        self.assertEqual((made, len(world.versions), world.channel), ([f"POST /v1beta1/projects/{PROJECT}/sites/{FIRST}/customDomains"], 1, "86400s"))
        self.assertEqual([line for line in world.order if line.endswith("/files")], [f"GET /v1beta1/sites/{FIRST}/versions/v1/files"] * 3)
        self.assertIn(f"The site: {FIRST}.\nFirebase lists each file by the SHA-256 of the packed bytes.\nSet aside: 2 of Firebase's own files, which it adds to every version (/__/firebase/init.js, /__/firebase/init.json).\nAsked first: ", output)
        self.assertIn(f"The version that was on the channel preview is live.\nhttps://{FIRST}.web.app/\n", output)
        self.assertIn("ok   something sent to it: ignored\n", output)
        # First the preview channel, every page of it, and only then the live release; after it, where visitors come.
        preview = f"{FIRST}--preview-a1b2c3d4.web.app"
        self.assertIn(f"Asked first: https://{preview}/\n", output)
        self.assertLess(output.index("Asked first:"), output.index("is live."))
        hosts = [urllib.parse.urlsplit(url).netloc for url in world.asked]
        self.assertEqual(sorted(set(hosts), key=hosts.index), [preview, f"{FIRST}.web.app"])
        self.assertLessEqual({f"https://{preview}{address}" for address in deploy.addresses(FILES)}, set(world.asked))

    def test_nothing_goes_live_while_the_preview_channel_answers_otherwise_than_what_was_built(self):
        preview = f"{FIRST}--preview-a1b2c3d4.web.app"
        pages = list(deploy.addresses(FILES))
        # Every address in turn, so that no page can be left out of what is asked.
        for wrong in pages:
            with self.subTest(wrong):
                world, mark = self.previewed()
                real = world.ask

                def ask(url, method="GET", real=real, wrong=wrong):
                    status, sent, body = real(url, method)
                    return (status, sent, b"something else") if url == f"https://{preview}{wrong}" else (status, sent, body)

                world.ask = ask
                code, output = self.go("apply", world, mark)
                self.assertEqual((code, world.on_live, output.splitlines()[-1]), (1, None, "Stopped. What visitors get is not what was built."))
                self.assertFalse([line for line in world.order if "/channels/live" in line or "customDomains" in line])
        # And an address of the channel that is not of this site is never asked.
        world, mark = self.previewed()
        real = world.send

        def send(method, url, headers=None, body=None):
            status, sent, answered = real(method, url, headers, body)
            if method == "GET" and url.endswith(f"/channels/{deploy.CHANNEL}"):
                answered = json.dumps(json.loads(answered) | {"url": "https://evil.example/"}).encode()
            return status, sent, answered

        world.send = send
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, world.on_live, world.asked, output.splitlines()[-1]), (1, None, [], "Stopped. Google gave the channel an address that is not of this site."))

    def test_the_live_step_adds_the_copys_own_name_and_says_what_the_zone_needs(self):
        world, mark = self.previewed()
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, world.domains), (0, {"gcp.oplf.dev"}), output)
        self.assertIn("gcp.oplf.dev was added to the site.\n"
                      "gcp.oplf.dev: ownership OWNERSHIP_MISSING, host HOST_UNHOSTED, certificate CERT_PREPARING.\n"
                      f"Firebase wants: gcp.oplf.dev CNAME {FIRST}.web.app\n"
                      "Firebase wants: _acme-challenge.gcp.oplf.dev TXT Ab3_dE-f9\n"
                      'For DNS_PROOFS: {"_acme-challenge.gcp": {"content": "Ab3_dE-f9", "type": "TXT"}}\n'
                      'For DNS_COPIES now, as it is also Firebase\'s proof: {"gcp": "' + FIRST + '.web.app"}\n', output)
        # Nothing is ever offered as a proof at the copy's own name: only its CNAME may stand there.
        self.assertNotIn('"gcp": {', output)
        self.assertNotIn("also asks for a record at", output)
        # A record to remove is not asked of the zone, and the name stays out of the preview step.
        self.assertNotIn("203.0.113.9", output)

    def test_a_name_already_there_is_only_described(self):
        world, mark = self.previewed()
        world.domains.add("gcp.oplf.dev")
        world.domain_answer = described(FIRST, "gcp.oplf.dev", "OWNERSHIP_ACTIVE", "HOST_ACTIVE", "CERT_ACTIVE")
        code, output = self.go("apply", world, mark)
        self.assertEqual(code, 0, output)
        self.assertNotIn("customDomains", " ".join(line for line in world.order if line.startswith("POST")))
        self.assertIn("gcp.oplf.dev: ownership OWNERSHIP_ACTIVE, host HOST_ACTIVE, certificate CERT_ACTIVE.\n", output)
        # Once Firebase serves the name, it is asked as a visitor: this build, from the copy on Google. Then the front door.
        self.assertIn("gcp.oplf.dev: the same files.txt as was built, from the copy on gcp.\noplf.dev: not the front door yet, so it is not asked.\n", output)
        self.assertIn("https://gcp.oplf.dev/files.txt", world.asked)

    def test_the_preview_step_adds_no_name(self):
        world, _ = self.previewed()
        self.assertEqual(world.domains, set())
        self.assertNotIn("customDomains", " ".join(world.sent_paths))

    def test_a_record_of_another_form_or_place_stops_it(self):
        for record in ({"domainName": "oplf.dev.", "type": "A", "rdata": "199.36.158.100"},
                       {"domainName": "gcp.oplf.dev.", "type": "MX", "rdata": "10 mail.example.com."},
                       {"domainName": "gcp.oplf.dev.", "type": "TXT", "rdata": '"a value with spaces <b>"'}):
            with self.subTest(record=record):
                world, mark = self.previewed()
                world.domains.add("gcp.oplf.dev")
                world.domain_answer = described(FIRST, "gcp.oplf.dev")
                world.domain_answer["requiredDnsUpdates"]["desired"][0]["records"].append(record | {"requiredAction": "ADD"})
                code, output = self.go("apply", world, mark)
                self.assertEqual((code, output.splitlines()[-1]), (1, "Stopped. Firebase asks for a record of another form than a proof or an address under the copy's name."))

    def test_any_other_answer_about_the_name_stops_it_with_the_code_alone(self):
        world, mark = self.previewed()
        world.changes["/customDomains"] = error(403, "PERMISSION_DENIED")
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, output.splitlines()[-1]), (1, "Stopped. Google refused to say how gcp.oplf.dev stands: PERMISSION_DENIED."))

    def test_the_name_comes_from_the_dns_stack(self):
        names = json.loads(deploy.DNS_NAMES.read_text())
        self.assertEqual(deploy.gcp_name(), f"{names['copies']['gcp']['name']}.{names['domain']}")
        self.assertEqual((names["copies"]["gcp"]["type"], names["copies"]["gcp"]["ends"]), ("CNAME", ".web.app"))
        self.assertEqual(names["copies"]["gcp"]["home"], f"{deploy.GCP_SITES[0]}.web.app")

    def test_a_record_at_the_name_other_than_its_cname_is_said_and_not_offered(self):
        world, mark = self.previewed()
        world.domains.add("gcp.oplf.dev")
        world.domain_answer = described(FIRST, "gcp.oplf.dev")
        world.domain_answer["requiredDnsUpdates"]["desired"][0]["records"].append(
            {"domainName": "gcp.oplf.dev.", "type": "TXT", "rdata": f'"hosting-site={FIRST}"', "requiredAction": "ADD"})
        code, output = self.go("apply", world, mark)
        self.assertEqual(code, 0, output)
        self.assertIn("Firebase also asks for a record at gcp.oplf.dev itself that the dns stack does not make beside its CNAME.\n", output)

    def test_two_cnames_at_the_name_are_said_and_neither_is_offered(self):
        world, mark = self.previewed()
        world.domains.add("gcp.oplf.dev")
        world.domain_answer = described(FIRST, "gcp.oplf.dev")
        world.domain_answer["requiredDnsUpdates"]["desired"][0]["records"].append(
            {"domainName": "gcp.oplf.dev.", "type": "CNAME", "rdata": "other.web.app.", "requiredAction": "ADD"})
        code, output = self.go("apply", world, mark)
        self.assertEqual(code, 0, output)
        self.assertIn("Firebase asks for 2 CNAMEs at gcp.oplf.dev; the dns stack makes one, so a person decides which.\n", output)
        self.assertNotIn("For DNS_COPIES", output)
        self.assertNotIn('"gcp": {', output)

    def test_takes_nothing_but_this_runs_version_with_these_files(self):
        def other_mark(world):
            world.versions[world.released]["labels"] = {"mark": "0" * 32}

        def other_files(world):
            files = world.versions[world.released]["files"]
            files["/index.html"] = "0" * 64

        def fewer_files(world):
            del world.versions[world.released]["files"]["/files.txt"]

        def unfinished(world):
            world.versions[world.released]["status"] = "CREATED"

        def nothing_shown(world):
            world.released = None

        another = "Stopped. The preview channel shows a version of another deploy. Run all jobs again."
        files = "Stopped. The version on the preview channel holds other files than were looked at: {}. Run all jobs again."
        cases = {other_mark: another, unfinished: another, other_files: files.format("0 missing, 0 more, 1 with other bytes (/index.html)"), fewer_files: files.format("1 missing (/files.txt), 0 more, 0 with other bytes"), nothing_shown: "Stopped. The preview channel shows no version of this site. Run all jobs again."}
        for change, said in cases.items():
            with self.subTest(change.__name__):
                world, mark = self.previewed()
                change(world)
                code, output = self.go("apply", world, mark)
                self.assertEqual((code, output.splitlines()[-1], world.on_live, world.asked), (1, said, None, []))
        # A channel that has ended, or a version of another site.
        world, mark = self.previewed()
        world.changes[f"channels/{deploy.CHANNEL}"] = error(404, "NOT_FOUND")
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, output.splitlines()[-1], world.on_live), (1, "Stopped. The preview channel has ended, a day after its deploy. Run all jobs again.", None))
        world, mark = self.previewed()
        world.changes[f"channels/{deploy.CHANNEL}"] = error(403, "PERMISSION_DENIED")
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, output.splitlines()[-1], world.on_live), (1, "Stopped. Google refused to say what is on the preview channel: PERMISSION_DENIED.", None))
        world, mark = self.previewed()
        world.released = world.released.replace(FIRST, SECOND)
        world.versions[world.released] = world.versions[f"sites/{FIRST}/versions/v1"]
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, output.splitlines()[-1], world.on_live), (1, "Stopped. The preview channel shows no version of this site. Run all jobs again.", None))

    def test_takes_the_files_listed_by_the_hash_of_their_bytes_as_built_too(self):
        # Firebase takes the hash of the packed bytes, and its list says only "the SHA256 content hash": the first real run
        # (4 Dec, run 47430909346) stopped at this comparison. Either hash stands for exactly the bytes that were built.
        world, mark = self.previewed()
        listed = world.versions[world.released]["files"]
        for path in listed:
            listed[path] = hashlib.sha256(FILES[path[1:]]).hexdigest().upper()
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, world.on_live), (0, world.released), output)
        self.assertIn("Firebase lists each file by the SHA-256 of the bytes as built.\n", output)
        # A hash of other bytes, in either form, is still other bytes.
        world, mark = self.previewed()
        world.versions[world.released]["files"]["/index.html"] = hashlib.sha256(b"<h1>other</h1>").hexdigest()
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, world.on_live), (1, None))
        self.assertIn("1 with other bytes (/index.html)", output)

    def test_names_what_differs_and_nothing_that_google_could_have_written(self):
        # Paths of the site by name, at most five of each, with how many; never a hash; a path in another form not at all.
        world, mark = self.previewed()
        listed = world.versions[world.released]["files"]
        stored = dict(listed)
        listed.clear()
        listed.update({"/" + f"x{n}.html": "0" * 64 for n in range(7)})
        listed["/a b<script>"] = "1" * 64
        listed["/index.html"] = stored["/index.html"]
        code, output = self.go("apply", world, mark)
        last = output.splitlines()[-1]
        self.assertEqual((code, world.on_live), (1, None))
        self.assertIn(f": {len(FILES) - 1} missing (", last)
        self.assertIn("8 more ((a path of another form), /x0.html, /x1.html, /x2.html, /x3.html, …)", last)
        self.assertIn(", 0 with other bytes. Run all jobs again.", last)
        self.assertNotIn("<script>", output)
        # One file more than was built, and nothing else different, is still not what was looked at.
        world, mark = self.previewed()
        world.versions[world.released]["files"]["/extra.html"] = "2" * 64
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, world.on_live, output.splitlines()[-1]), (1, None, "Stopped. The version on the preview channel holds other files than were looked at: 0 missing, 1 more (/extra.html), 0 with other bytes. Run all jobs again."))
        self.assertNotRegex(last, "[0-9a-f]{32}")

    def test_sets_aside_exactly_the_two_files_that_firebase_adds_and_nothing_else(self):
        self.assertEqual(deploy.FIREBASE_ADDS, ("/__/firebase/init.js", "/__/firebase/init.json"))
        # Without them, as a version may also be listed, it goes live as well, and says nothing about them.
        world, mark = self.previewed()
        world.adds = ()
        code, output = self.go("apply", world, mark)
        self.assertEqual((code, world.on_live), (0, world.released), output)
        self.assertNotIn("Set aside", output)
        # Any other path under /__/, or anywhere, still stops it, also beside Firebase's two.
        for other in ("/__/firebase/8.10.1/firebase-app.js", "/__/firebase/init.js.map", "/__/auth/handler", "/__/firebase/INIT.js", "/firebase/init.js", "/__/firebase/init.json/"):
            with self.subTest(other):
                world, mark = self.previewed()
                world.adds = (*deploy.FIREBASE_ADDS, other)
                code, output = self.go("apply", world, mark)
                self.assertEqual((code, world.on_live), (1, None))
                self.assertIn("0 missing, 1 more (", output.splitlines()[-1])

    def test_a_file_of_the_site_under_firebases_own_addresses_stops_both_steps_before_any_sign_in(self):
        for name in ("__/firebase/init.js", "__/firebase/init.json", "__/x.html"):
            files = with_list(FILES | {name: b"mine"})
            for live in (False, True):
                with self.subTest(name=name, live=live):
                    world = GoogleWorld()
                    world.live = live
                    code, output = self.go("apply", world, self.looked_at(files), files=files)
                    self.assertEqual((code, output.splitlines()[-1]), (1, f"Stopped. Firebase keeps /__/ for its own files, and the site has 1 there (/{name})."))
                    self.assertEqual((world.versions, world.on_live, [path for _, path in world.sent if path != "/"]), ({}, None, []))

    def looked_at(self, files):
        world = GoogleWorld()
        self.assertEqual(self.go("look", world, files=files)[0], 0)
        return self.mark

    def test_makes_no_site_and_takes_only_what_was_looked_at(self):
        world = GoogleWorld()
        world.live = True
        code, output = self.go("apply", world, self.looked())
        self.assertEqual((code, output.splitlines()[-1], world.sites), (1, "Stopped. There is no site on Google yet. Its deploy to the preview channel makes it.", {PROJECT}))
        world, mark = self.previewed()
        code, output = self.go("apply", world, "0" * 64)
        self.assertEqual((code, output.splitlines()[-1], world.on_live), (1, "Stopped. This is not what was looked at. Run all jobs again.", None))
        # Another attempt of the run is another step: the version that the first one made is not its own.
        code, output = self.go("apply", world, mark, GITHUB_RUN_ATTEMPT="2")
        self.assertEqual((code, world.on_live), (1, None))

    def test_the_live_address_is_the_sites_own_never_a_channels(self):
        # The pages check places.json against the same form (pages/test/places.test.ts).
        for name in deploy.GCP_SITES:
            self.assertRegex(f"{name}.web.app", f"^{deploy.GCP_HOST}$")
        for host in (HOST, f"{FIRST}--live-a1b2.web.app", f"-{FIRST}.web.app", f"{FIRST}.web.app.example.com", f"{FIRST}.firebaseapp.com"):
            self.assertIsNone(re.fullmatch(deploy.GCP_HOST, host), host)

    def test_only_apply_gcp_has_a_live_channel(self):
        for argv in (["look", "gcp", "live"], ["apply", "aws", "live"], ["apply", "azure", "live"], ["apply", "gcp", "preview"]):
            with self.subTest(argv), self.assertRaises(SystemExit), unittest.mock.patch("sys.stderr"):
                deploy.main(argv, env={})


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
            # Each copy names its own receiver and says which copy it is; all else is the same.
            same = {name: value for name, value in self.azure.items() if name not in ("cache-control", "content-security-policy", "x-copy")}
            self.assertEqual({name: value for name, value in sent.items() if name in same}, same)
            self.assertEqual((sent["x-copy"], self.azure["x-copy"]), ("gcp", "azure"))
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
