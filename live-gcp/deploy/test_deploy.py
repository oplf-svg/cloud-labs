"""deploy.py of the Google receiver against a pretended GitHub, Google, gh and Terraform. Nothing real is called."""

import base64
import hashlib
import http.client
import io
import json
import pathlib
import re
import subprocess
import tempfile
import time
import unittest
import urllib.parse
from contextlib import redirect_stdout
from unittest import mock

import deploy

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
    "GCP_LIVE_PROJECT_ID": "example-live-1",
    "GCP_STATE_BUCKET": "tfstate-0a1b2c3d",
    "GCP_WORKLOAD_IDENTITY_PROVIDER": "projects/1/locations/global/workloadIdentityPools/github/providers/github",
    "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.invalid/token?x=1",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request",
}
DIGEST = "sha256:" + "1" * 64
COMMIT = "2" * 40
GOOD = {"image": {"digest": DIGEST, "commit": COMMIT}, "on": True, "origin": "https://example.web.app",
        "stop_after_requests_in_5_minutes": 50000, "stop_after_requests_in_a_day": 300000, "tearing_down": False}
LOOK, LIVE = deploy.SUBJECT["look"], deploy.SUBJECT["apply"]


def jwt(subject):
    part = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode()).decode().rstrip("=")
    return f"e30.{part}.c2ln"


def plan(*changes, **extra):
    return {"format_version": "1.2", "complete": True, "resource_changes": [
        {"address": address, "mode": "managed", "change": {"actions": actions, "before": before, "after": after, "after_unknown": {}}}
        for address, actions, before, after in changes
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


# Firestore's document of run 41, as the receiver writes it, about whose one delivery it knows.
RUN_41 = {"name": "projects/p/databases/(default)/documents/runs/" + hashlib.sha256(b"oplf-svg/cloud-labs#41").hexdigest(),
          "fields": {"seen": {"integerValue": "1"}, "repository": {"stringValue": "oplf-svg/cloud-labs"}, "run": {"integerValue": "41"},
                     "attempt": {"integerValue": "1"}, "status": {"stringValue": "completed"}}}
ABOUT_41 = {"name": "projects/p/databases/(default)/documents/deliveries/" + "a" * 64, "fields": {"about": {"stringValue": "oplf-svg/cloud-labs#41"}}}


class World:
    """GitHub's token, Google's answers, gh and terraform."""

    def __init__(self, subject, ingress=deploy.PUBLIC, calls=0, bindings=(), triggers=("live-stop",), signed=True,
                 refuse_account=False, plan_json=None, state=True, refuse_policy=False, receiver=None, store=None):
        self.subject, self.ingress, self.calls = subject, ingress, calls if isinstance(calls, dict) else {300: calls, 86400: calls}
        self.bindings, self.triggers, self.signed, self.refuse_account, self.state = list(bindings), triggers, signed, refuse_account, state
        self.plan = plan_json or plan()
        self.refuse_policy = refuse_policy
        self.requests, self.commands, self.account = [], [], None
        # The receiver's answers, as lists of what each try gets, for the wrongly signed and the unsigned delivery.
        self.receiver = receiver or Receiver()
        self.deliveries = []
        # What the service says of its versions, one for each question, where it is not simply ready.
        self.ready = []
        # Firestore's two collections, as once.py reads them: one page each.
        self.store = store if store is not None else {"runs": [], "deliveries": []}

    def send(self, method, url, headers=None, body=None):
        self.requests.append((method, url))
        host = urllib.parse.urlsplit(url).netloc
        reply = lambda value, status=200: (status, {}, json.dumps(value).encode())
        if host == "example.invalid":
            return reply({"value": jwt(self.subject)})
        if host == "sts.googleapis.com":
            assert json.loads(body)["subjectToken"] == jwt(self.subject)
            return reply({"access_token": "federated"})
        if host == RECEIVER_HOST:
            assert method == "POST" and urllib.parse.urlsplit(url).path == "/hooks/github-cloud-labs", url
            assert "Authorization" not in headers, "a stranger has no token"
            self.deliveries.append((dict(headers), body))
            return self.receiver(headers, body)
        if host == "iamcredentials.googleapis.com":
            self.account = urllib.parse.unquote(url.split("/serviceAccounts/")[1].split(":")[0])
            return reply({"error": {"status": "PERMISSION_DENIED"}}, 403) if self.refuse_account else reply({"accessToken": "account"})
        assert headers["Authorization"] == "Bearer account", url
        # Each API answers only the methods that its discovery document gives (Cloud Run v2: getIamPolicy is GET), as Google does:
        # any other method is 404.
        allowed = {"run.googleapis.com": {"GET", "PATCH"}}.get(host, {"GET"})
        if method not in allowed or (host == "run.googleapis.com" and method == "PATCH" and ":" in url.rsplit("/", 1)[-1]):
            return reply({"error": {"code": 404}}, 404)
        if host == "run.googleapis.com":
            if self.ingress is None:
                return reply({"error": {"status": "NOT_FOUND"}}, 404)
            if url.endswith(":getIamPolicy") and self.refuse_policy:
                return reply({"error": {"status": "PERMISSION_DENIED"}}, 403)
            if url.endswith(":getIamPolicy"):
                return reply({"bindings": self.bindings} if self.bindings else {})
            if method == "PATCH":
                assert url.endswith("?updateMask=ingress")
                self.ingress = json.loads(body)["ingress"]
            return reply({"ingress": self.ingress, "reconciling": False, "latestCreatedRevision": "r-2", "latestReadyRevision": "r-2"} | (self.ready.pop(0) if self.ready else {}))
        if host == "monitoring.googleapis.com":
            seconds = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["aggregation.alignmentPeriod"][0].rstrip("s"))
            return reply({"timeSeries": [{"points": [{"value": {"int64Value": str(self.calls[seconds])}}]}]})
        if host == "eventarc.googleapis.com":
            return reply({"triggers": [{"name": f"projects/p/locations/l/triggers/{name}"} for name in self.triggers]})
        if host == "firestore.googleapis.com":
            return reply({"documents": self.store[urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1]]})
        if host == "storage.googleapis.com":
            return reply({"size": "120"}) if self.state else reply({"error": {"status": "NOT_FOUND"}}, 404)
        raise AssertionError(f"Not pretended: {url}")

    def run(self, command, env=None, **_):
        self.commands.append(command)
        if command[:3] == ["gh", "attestation", "verify"]:
            return subprocess.CompletedProcess(command, 0 if self.signed else 1, "", "")
        if command[0] == "bash":
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[0] == "terraform":
            assert "GITHUB_TOKEN" not in env and env["GOOGLE_OAUTH_ACCESS_TOKEN"] == "account"
            out = {"show": json.dumps(self.plan), "output": json.dumps({"address": {"value": "https://live-receiver-abc-nw.a.run.app"}})}
            return subprocess.CompletedProcess(command, 0, out.get(command[2], ""), "")
        raise AssertionError(f"Not pretended: {command}")


RECEIVER_HOST = "live-receiver-abc-nw.a.run.app"
REFUSED, MALFORMED = (401, {}, b'{"result":"refused"}'), (400, {}, b'{"result": "malformed"}')


class Receiver:
    """Webhook-platform's receiver as orders made it: a wrong signature is refused, none is malformed. Or, given lists, answers each
    try with the next answer of the list for that kind of delivery (an exception is no answer)."""

    def __init__(self, wrong=None, unsigned=None):
        self.answers = {True: list(wrong or []), False: list(unsigned or [])}

    def __call__(self, headers, body):
        signed = "X-Hub-Signature-256" in headers
        if self.answers[signed]:
            answer = self.answers[signed].pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return REFUSED if signed else MALFORMED


def go(step, world, settings=GOOD, extra=None, **options):
    env = ENV | (extra or {})
    with tempfile.TemporaryDirectory() as folder, mock.patch.object(deploy, "check_environments", return_value=[]), \
            mock.patch.object(deploy, "SETTINGS", pathlib.Path(folder) / "live-gcp.json"):
        deploy.SETTINGS.write_text(json.dumps(settings))
        out = io.StringIO()
        with redirect_stdout(out):
            code = deploy.main([step], env=env, run=world.run, send=world.send, fetch=options.get("fetch", lambda _: [{"sha": "b" * 40}]),
                               sleep=lambda _: None, now=lambda: 1_800_000_000)
    return code, out.getvalue()


class Settings(unittest.TestCase):
    def read(self, value):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "live-gcp.json"
            path.write_text(json.dumps(value))
            return deploy.read_settings(path)

    def test_the_one_in_the_repo_is_read(self):
        # On, with orders' signed image and the site's own address: the receiver answers the internet, and the stop stands by.
        settings = deploy.read_settings()
        self.assertTrue(settings["on"])
        self.assertEqual(settings["origin"], "https://oplf-cloud-labs.web.app")
        self.assertIsNotNone(settings["image"])

    def test_good_ones_are_read(self):
        self.assertEqual(self.read(GOOD), GOOD)
        self.assertEqual(self.read(GOOD | {"image": None, "on": False, "origin": None})["image"], None)

    def test_wrong_ones_are_refused(self):
        for wrong in (
            GOOD | {"more": 1},
            GOOD | {"image": {"digest": "latest", "commit": COMMIT}},
            GOOD | {"image": {"digest": DIGEST, "commit": "2" * 12}},
            GOOD | {"origin": "https://example.com"},
            GOOD | {"origin": "http://example.web.app"},
            GOOD | {"origin": None},
            GOOD | {"image": None},
            GOOD | {"on": "yes"},
            GOOD | {"tearing_down": True},
            GOOD | {"stop_after_requests_in_5_minutes": 0},
            GOOD | {"stop_after_requests_in_a_day": 10_000_000},
        ):
            with self.subTest(wrong=wrong), self.assertRaises(deploy.Stop):
                self.read(wrong)


class Signature(unittest.TestCase):
    def test_the_signature_is_checked_with_every_condition(self):
        world = World(LIVE)
        deploy.check_image(GOOD["image"], ENV, world.run, pathlib.Path(RUNNER))
        (command,) = world.commands
        self.assertEqual(command, ["gh", "attestation", "verify", f"oci://ghcr.io/oplf-svg/webhook-platform@{DIGEST}",
                                   "--repo", "oplf-svg/webhook-platform", "--signer-workflow", "oplf-svg/webhook-platform/.github/workflows/image.yml",
                                   "--source-ref", "refs/heads/main", "--source-digest", COMMIT])

    def test_an_unsigned_image_is_never_planned_or_applied(self):
        for step in ("look", "apply"):
            world = World(LIVE if step == "apply" else LOOK, signed=False)
            code, out = go(step, world, extra={"FINGERPRINT": "f" * 64})
            with self.subTest(step=step):
                self.assertEqual(code, 1)
                self.assertIn("not the one that webhook-platform built and signed", out)
                # Before any sign-in: neither GitHub's token nor Google was asked, and Terraform never ran.
                self.assertEqual(world.requests, [])
                self.assertFalse([c for c in world.commands if c[0] == "terraform"])

    def test_no_image_needs_no_signature(self):
        world = World(LOOK, ingress=None)
        code, out = go("look", world, settings=GOOD | {"image": None, "on": False, "origin": None}, extra={"GITHUB_OUTPUT": "/dev/null"})
        self.assertEqual(code, 0, out)
        self.assertFalse([c for c in world.commands if c[0] == "gh"])


class SignIn(unittest.TestCase):
    def test_each_step_becomes_its_own_account(self):
        for step, subject, account in (("look", LOOK, "live-look"), ("stop", LIVE, "live-deploy"), ("start", LIVE, "live-deploy")):
            world = World(subject)
            code, out = go(step, world, extra={"GITHUB_OUTPUT": "/dev/null"})
            with self.subTest(step=step):
                self.assertEqual(code, 0, out)
                self.assertEqual(world.account, f"{account}@example-live-1.iam.gserviceaccount.com")

    def test_a_wrong_subject_gets_nothing(self):
        world = World(LOOK)
        code, out = go("stop", world)
        self.assertEqual(code, 1)
        self.assertIn("subject is not the one", out)
        self.assertFalse([url for _, url in world.requests if urllib.parse.urlsplit(url).netloc.endswith("googleapis.com")])

    def test_a_refused_account_stops_and_names_no_value(self):
        world = World(LIVE, refuse_account=True)
        code, out = go("stop", world)
        self.assertEqual(code, 1)
        self.assertIn("act as live-deploy: PERMISSION_DENIED", out)
        self.assertNotIn("example-live-1", out)

    def test_missing_ids_stop_before_a_token(self):
        world = World(LIVE)
        code, out = go("stop", world, extra={"GCP_LIVE_PROJECT_ID": ""})
        self.assertEqual(code, 1)
        self.assertEqual(world.requests, [])


class Plans(unittest.TestCase):
    def test_creating_and_adjusting_is_shown_by_path(self):
        lines = deploy.changes(plan(
            ('google_cloud_run_v2_service.receiver["one"]', ["update"], {"ingress": "A"}, {"ingress": "B"}),
            ("google_firestore_database.live", ["create"], None, {"name": "(default)"}),
        ))
        self.assertEqual(lines, ['update google_cloud_run_v2_service.receiver["one"]: ingress', "create google_firestore_database.live"])

    def test_nothing_that_holds_data_or_an_address_is_deleted_or_replaced(self):
        for address in ("google_firestore_database.live", 'google_cloud_run_v2_service.receiver["one"]'):
            for actions in (["delete"], ["delete", "create"]):
                with self.subTest(address=address, actions=actions), self.assertRaises(deploy.Stop):
                    deploy.changes(plan((address, actions, {}, None)))

    def test_what_holds_nothing_may_be_made_again(self):
        self.assertEqual(deploy.changes(plan(('google_workflows_workflow.stop["one"]', ["delete", "create"], {}, {}))),
                         ['replace google_workflows_workflow.stop["one"]'])

    def test_the_alerts_of_a_failed_stop_may_be_made_and_made_again(self):
        for name in ("stop_failed", "stop_not_started"):
            address = f'google_monitoring_alert_policy.{name}["one"]'
            with self.subTest(name=name):
                self.assertEqual(deploy.changes(plan((address, ["create"], None, {"display_name": "x"}))), [f"create {address}"])
                self.assertEqual(deploy.changes(plan((address, ["delete", "create"], {}, {}))), [f"replace {address}"])

    def test_nothing_outside_the_stack(self):
        for address in ("google_project_iam_member.x", "google_service_account.x", 'google_cloud_run_v2_service_iam_member.x["one"]'):
            with self.subTest(address=address), self.assertRaises(deploy.Stop):
                deploy.changes(plan((address, ["create"], None, {})))

    def test_nothing_that_names_another_cloud(self):
        for value in ("https://abc.lambda-url.eu-west-2.on.aws/", "arn:aws:iam::1:role/x", "https://x.azurecontainerapps.io", "https://x.blob.core.windows.net"):
            with self.subTest(value=value), self.assertRaises(deploy.Stop):
                deploy.changes(plan(('google_cloud_run_v2_service.receiver["one"]', ["create"], None, {"x": value})))

    def test_an_incomplete_plan_or_one_with_more_parts_stops(self):
        for wrong in (plan(complete=False), plan(errored=True), plan(surprise={})):
            with self.subTest(wrong=wrong), self.assertRaises(deploy.Stop):
                deploy.changes(wrong)

    def test_the_stack_lists_what_infra_declares(self):
        declared = set()
        for path in (deploy.LIVE / "infra").glob("*.tf"):
            for kind, name in re.findall(r'^resource "([a-z0-9_]+)" "([a-z0-9_]+)"', path.read_text(), re.M):
                declared.add(f"{kind}.{name}")
        self.assertEqual({re.sub(r"\[.*\]$", "", address) for address in deploy.STACK}, declared)

    def test_no_account_or_right_in_the_stack(self):
        text = "".join(path.read_text() for path in (deploy.LIVE / "infra").glob("*.tf"))
        self.assertNotRegex(text, r'resource "google_[a-z_]*(iam|service_account|custom_role|project_service)')

    def test_the_mark_covers_the_settings_and_the_attempt(self):
        terraform = object.__new__(deploy.Terraform)
        terraform.secret = "s"
        first = terraform.mark(plan(), GOOD, ENV)
        self.assertNotEqual(first, terraform.mark(plan(), GOOD | {"on": False}, ENV))
        self.assertNotEqual(first, terraform.mark(plan(), GOOD, ENV | {"GITHUB_RUN_ATTEMPT": "2"}))


class Steps(unittest.TestCase):
    def test_look_gives_a_fingerprint_and_apply_needs_the_same(self):
        with tempfile.NamedTemporaryFile("r") as output:
            code, out = go("look", World(LOOK), extra={"GITHUB_OUTPUT": output.name})
            self.assertEqual(code, 0, out)
            mark = re.fullmatch(r"fingerprint=([0-9a-f]{64})\n", output.read()).group(1)
        # The same run's deploy, with the same plan: applied.
        same = World(LIVE)
        self.assertEqual(go("apply", same, extra={"FINGERPRINT": mark})[0], 0)
        # Another attempt, or what changed since the look: not applied.
        for world, extra in ((World(LIVE), {"GITHUB_RUN_ATTEMPT": "2"}),
                             (World(LIVE, plan_json=plan(("google_firestore_database.live", ["create"], None, {}))), {})):
            self.assertEqual(go("apply", world, extra={"FINGERPRINT": mark} | extra)[0], 1)
            self.assertFalse([c for c in world.commands if c[0] == "terraform" and c[2] == "apply"])

    def test_what_was_looked_at_is_applied(self):
        world = World(LIVE)
        with mock.patch.object(deploy.Terraform, "mark", return_value="c" * 64):
            code, out = go("apply", world, extra={"FINGERPRINT": "c" * 64})
        self.assertEqual(code, 0, out)
        self.assertIn("https://live-receiver-abc-nw.a.run.app", out)
        self.assertTrue([c for c in world.commands if c[0] == "terraform" and c[2] == "apply"])

    def test_nobody_has_looked(self):
        world = World(LIVE)
        self.assertEqual(go("apply", world)[0], 1)
        self.assertEqual(world.requests, [])

    def test_an_older_commit_is_not_deployed(self):
        newer = iter([[{"sha": "b" * 40}], [{"sha": "c" * 40}]])
        world = World(LIVE)
        code, out = go("apply", world, extra={"FINGERPRINT": "c" * 64}, fetch=lambda _: next(newer))
        self.assertEqual(code, 1)
        self.assertIn("newer version", out)

    def test_a_deploy_that_switches_on_waits_like_a_start(self):
        world = World(LIVE, ingress=deploy.INTERNAL, calls={300: 60000, 86400: 60000})
        with mock.patch.object(deploy.Terraform, "mark", return_value="c" * 64):
            code, out = go("apply", world, extra={"FINGERPRINT": "c" * 64})
        self.assertEqual(code, 1)
        self.assertIn("the stop would fire again", out)
        self.assertFalse([c for c in world.commands if c[0] == "terraform" and c[2] == "apply"])

    def test_stop_makes_the_ingress_internal_and_start_public(self):
        world = World(LIVE)
        self.assertEqual(go("stop", world)[0], 0)
        self.assertEqual(world.ingress, deploy.INTERNAL)
        self.assertEqual(go("start", world)[0], 0)
        self.assertEqual(world.ingress, deploy.PUBLIC)

    def test_stop_makes_the_same_change_as_the_automatic_stop(self):
        workflow = (deploy.LIVE / "infra" / "stop.tf").read_text()
        self.assertIn("updateMask: ingress", workflow)
        self.assertIn(f"ingress: {deploy.INTERNAL}", workflow)

    def test_start_only_while_live_gcp_json_says_on(self):
        world = World(LIVE)
        code, out = go("start", world, settings=GOOD | {"on": False})
        self.assertEqual(code, 1)
        self.assertEqual(world.requests, [])

    def test_start_waits_while_the_old_requests_would_stop_it_again(self):
        for calls in ({300: 50001, 86400: 50001}, {300: 0, 86400: 300001}):
            world = World(LIVE, ingress=deploy.INTERNAL, calls=calls)
            code, out = go("start", world)
            with self.subTest(calls=calls):
                self.assertEqual(code, 1)
                self.assertEqual(world.ingress, deploy.INTERNAL)

    def test_nothing_there_is_nothing_to_switch(self):
        code, out = go("stop", World(LIVE, ingress=None))
        self.assertEqual(code, 0)
        self.assertIn("nothing to switch", out)

    def test_anything_more_stops(self):
        for world in (World(LOOK, bindings=[{"role": "roles/run.invoker", "members": ["allUsers"]}]), World(LOOK, triggers=("live-stop", "other"))):
            code, out = go("look", world, extra={"GITHUB_OUTPUT": "/dev/null"})
            with self.subTest(out=out):
                self.assertEqual(code, 1)

    def test_the_service_policy_is_read_with_get(self):
        world = World(LOOK, ingress=deploy.INTERNAL)
        code, out = go("look", world, extra={"GITHUB_OUTPUT": "/dev/null"})
        self.assertEqual(code, 0, out)
        policy = [method for method, url in world.requests if url.endswith(":getIamPolicy")]
        self.assertEqual(policy, ["GET"])

    def test_a_refused_call_names_its_method_and_path_but_no_id(self):
        code, out = go("look", World(LOOK, ingress=deploy.INTERNAL, refuse_policy=True), extra={"GITHUB_OUTPUT": "/dev/null"})
        self.assertEqual(code, 1)
        self.assertIn("Google refused GET run /v2/projects/{id}/locations/europe-west2/services/live-receiver:getIamPolicy: PERMISSION_DENIED.", out)
        self.assertNotIn(ENV["GCP_LIVE_PROJECT_ID"], out)

    def test_where_hides_every_id(self):
        self.assertEqual(deploy.where("https://storage.googleapis.com/storage/v1/b/state-bucket/o/a%2Fb.tfstate?alt=json"),
                         "storage /storage/v1/b/{id}/o/{id}")
        self.assertEqual(deploy.where("https://monitoring.googleapis.com/v3/projects/123456789012/timeSeries?filter=x"),
                         "monitoring /v3/projects/{id}/timeSeries")
        self.assertEqual(deploy.where("https://x.googleapis.com/v1/things/123456789012:do"), "x /v1/things/{id}:do")

    def test_broken_rules_on_github_stop_it_before_any_token(self):
        world = World(LIVE)
        with mock.patch.object(deploy, "check_environments", return_value=["no reviewer"]):
            with tempfile.TemporaryDirectory() as folder, mock.patch.object(deploy, "SETTINGS", pathlib.Path(folder) / "s.json"):
                deploy.SETTINGS.write_text(json.dumps(GOOD))
                with redirect_stdout(io.StringIO()):
                    code = deploy.main(["stop"], env=ENV, run=world.run, send=world.send, fetch=lambda _: [], sleep=lambda _: None)
        self.assertEqual(code, 1)
        self.assertEqual(world.requests, [])


class Stranger(unittest.TestCase):
    """After an apply that leaves the receiver on, it is asked as a stranger, and the lines are exactly the spec's."""

    HEAD = "The receiver, asked as a stranger:"
    OK = ["ok   a delivery with a wrong signature: refused", "ok   a delivery without a signature: malformed"]

    def apply(self, world, **more):
        with mock.patch.object(deploy.Terraform, "mark", return_value="c" * 64), tempfile.NamedTemporaryFile("r+") as output:
            done = go("apply", world, extra={"FINGERPRINT": "c" * 64, "GITHUB_OUTPUT": output.name}, **more)
            self.said = output.read()
        return done

    def test_only_a_receiver_that_is_on_and_right_is_said_to_be_on(self):
        # The arrival test starts on this word.
        for world, more, said in ((World(LIVE), {}, "receiver=on\n"), (World(LIVE, ingress=deploy.INTERNAL), {"settings": GOOD | {"on": False}}, ""),
                                  (World(LIVE, receiver=Receiver(unsigned=[(202, {}, b"{}")])), {}, "")):
            self.apply(world, **more)
            self.assertEqual(self.said, said)

    def test_the_one_before_is_not_asked_in_the_newest_ones_place(self):
        behind, busy = {"latestReadyRevision": "r-1"}, {"reconciling": True}
        world = World(LIVE)
        # The first two answers are for the questions before it: what the state is, before and after the apply.
        world.ready = [{}, {}, behind, busy]
        self.assertEqual(self.apply(world)[0], 0)
        self.assertEqual((world.ready, len(world.deliveries), self.said), ([], 2, "receiver=on\n"))
        world = World(LIVE)
        world.ready = [behind] * 99
        code, out = self.apply(world)
        self.assertEqual((code, world.deliveries, self.said), (1, [], ""))
        self.assertIn("Stopped. The newest version did not become ready in ten minutes", out)

    def tail(self, out):
        """The lines from the final state line on."""
        lines = out.splitlines()
        return lines[lines.index(f"{deploy.SERVICE}: on"):] if f"{deploy.SERVICE}: on" in lines else lines[-1:]

    def test_right_answers_are_two_ok_lines_and_green(self):
        world = World(LIVE)
        code, out = self.apply(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.tail(out), [f"{deploy.SERVICE}: on", self.HEAD, *self.OK])

    def test_the_deliveries_are_well_formed_and_carry_no_secret(self):
        world = World(LIVE)
        self.apply(world)
        (wrong, first), (unsigned, second) = world.deliveries
        self.assertEqual(first, second)
        event = json.loads(first)
        self.assertEqual(event["repository"]["full_name"], "oplf-svg/cloud-labs")
        self.assertEqual(event["workflow_run"]["id"], 1)
        for headers in (wrong, unsigned):
            self.assertEqual(headers["Content-Type"], "application/json")
            self.assertEqual(headers["X-GitHub-Event"], "workflow_run")
            self.assertRegex(headers["X-GitHub-Delivery"], r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
        self.assertNotEqual(wrong["X-GitHub-Delivery"], unsigned["X-GitHub-Delivery"])
        self.assertRegex(wrong["X-Hub-Signature-256"], r"\Asha256=[0-9a-f]{64}\Z")
        self.assertNotIn("X-Hub-Signature-256", unsigned)
        # The key is made in the run: two runs sign the same body differently.
        again = World(LIVE)
        self.apply(again)
        self.assertNotEqual(wrong["X-Hub-Signature-256"], again.deliveries[0][0]["X-Hub-Signature-256"])

    def test_a_receiver_that_answers_wrongly_makes_it_red_after_both_lines(self):
        accepted = (200, {}, b'{"result":"done"}')
        world = World(LIVE, receiver=Receiver(wrong=[accepted], unsigned=[accepted]))
        code, out = self.apply(world)
        self.assertEqual(code, 1)
        self.assertEqual(self.tail(out), [
            f"{deploy.SERVICE}: on", self.HEAD,
            "FAIL a delivery with a wrong signature: HTTP 200, should be refused",
            "FAIL a delivery without a signature: HTTP 200, should be malformed",
        ])
        self.assertNotIn("Stopped", out)

    def test_one_wrong_line_is_enough_for_red(self):
        world = World(LIVE, receiver=Receiver(unsigned=[(401, {}, b'{"result":"refused"}')]))
        code, out = self.apply(world)
        self.assertEqual(code, 1)
        self.assertEqual(self.tail(out)[2:], [self.OK[0], "FAIL a delivery without a signature: HTTP 401, should be malformed"])

    def test_the_right_status_with_another_body_is_another_answer(self):
        for body in (b'{"result":"refused","id":"x"}', b'{"result":"malformed"}', b"refused", b""):
            world = World(LIVE, receiver=Receiver(wrong=[(401, {}, body)]))
            code, out = self.apply(world)
            self.assertEqual(code, 1, body)
            self.assertEqual(self.tail(out)[2], "FAIL a delivery with a wrong signature: HTTP 401, another answer, should be refused")

    def test_waking_answers_are_tried_again_and_only_the_last_is_printed(self):
        waking = [OSError("refused"), (503, {}, b"warming"), (502, {}, b""), http.client.RemoteDisconnected("gone")]
        world = World(LIVE, receiver=Receiver(wrong=waking))
        code, out = self.apply(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.tail(out)[1:], [self.HEAD, *self.OK])
        self.assertEqual(len(world.deliveries), 5 + 1)

    def test_six_tries_at_most_ten_seconds_apart(self):
        waits, tries = [], []

        def send(*request):
            tries.append(request)
            return 504, {}, b""

        self.assertEqual(deploy.asked(send, "https://x/hooks/github-cloud-labs", {}, b"{}", waits.append), (504, b""))
        self.assertEqual((len(tries), waits), (6, [10] * 5))

    def test_no_answer_at_all_and_a_last_gateway_error(self):
        world = World(LIVE, receiver=Receiver(wrong=[TimeoutError()] * 6, unsigned=[(503, {}, b"")] * 6))
        code, out = self.apply(world)
        self.assertEqual(code, 1)
        self.assertEqual(self.tail(out)[2:], [
            "FAIL a delivery with a wrong signature: no answer, should be refused",
            "FAIL a delivery without a signature: HTTP 503, should be malformed",
        ])

    def test_any_other_answer_is_final(self):
        world = World(LIVE, receiver=Receiver(wrong=[(404, {}, b"no such address")]))
        code, out = self.apply(world)
        self.assertEqual(code, 1)
        self.assertEqual(self.tail(out)[2], "FAIL a delivery with a wrong signature: HTTP 404, should be refused")
        self.assertEqual(len(world.deliveries), 2)

    def test_off_it_is_not_asked(self):
        world = World(LIVE, ingress=deploy.INTERNAL)
        settings = GOOD | {"on": False}
        with mock.patch.object(deploy.Terraform, "mark", return_value="c" * 64):
            code, out = go("apply", world, settings=settings, extra={"FINGERPRINT": "c" * 64})
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        self.assertEqual(lines[-2:], [f"{deploy.SERVICE}: off: from the internet it answers 404",
                                      "The receiver is off, so it was not asked as a stranger."])
        self.assertEqual(world.deliveries, [])
        self.assertNotIn(self.HEAD, out)

    def test_look_stop_and_start_ask_nothing(self):
        for step in ("stop", "start"):
            world = World(LIVE)
            self.assertEqual(go(step, world)[0], 0)
            self.assertEqual(world.deliveries, [])
        with tempfile.NamedTemporaryFile("r") as output:
            world = World(LOOK)
            self.assertEqual(go("look", world, extra={"GITHUB_OUTPUT": output.name})[0], 0)
        self.assertEqual(world.deliveries, [])


class Morning(unittest.TestCase):
    def look(self, world=None, fetch=None, event="schedule", **settings):
        return go("look", world or World(LOOK, store={"runs": [RUN_41], "deliveries": [ABOUT_41]}), settings=GOOD | settings,
                  extra={"GITHUB_EVENT_NAME": event}, fetch=fetch or github((41, 1)))

    def test_all_well_is_green_and_gives_no_fingerprint(self):
        world = World(LOOK, store={"runs": [RUN_41], "deliveries": [ABOUT_41]})
        code, out = self.look(world)
        self.assertEqual(code, 0, out)
        self.assertIn("lost: runs at GitHub 1, stored 1, missing 0\n", out)
        self.assertIn("What is live is what main says.", out)
        self.assertNotIn("fingerprint", out)
        self.assertEqual(world.account.split("@")[0], "live-look")

    def test_the_look_says_once_from_the_store(self):
        self.assertIn("once: runs checked 1, seen==stored 1, mismatches 0", self.look()[1])

    def test_once_broken_is_red(self):
        twice = RUN_41 | {"fields": RUN_41["fields"] | {"seen": {"integerValue": "2"}}}
        code, out = self.look(World(LOOK, store={"runs": [twice], "deliveries": [ABOUT_41]}))
        self.assertEqual(code, 1)
        self.assertIn("Stopped. once does not hold: runs checked 1, seen==stored 0, mismatches 1.", out)

    def test_an_empty_database_is_red_in_the_morning_of_a_receiver_that_is_on(self):
        out = self.look(World(LOOK))[1]
        self.assertIn("Stopped. once was not counted: the database holds no run.\n", out)
        for settings in ({"on": False}, {"image": None, "on": False}, {"on": False, "tearing_down": True}):
            with self.subTest(settings=settings):
                out = self.look(World(LOOK), **settings)[1]
                self.assertIn("once: nothing was checked: the database holds no run.\n", out)
                self.assertNotIn("once was not counted", out)

    def test_an_empty_database_does_not_stop_the_look_before_a_deploy(self):
        with tempfile.NamedTemporaryFile("r") as output:
            code, out = go("look", World(LOOK), extra={"GITHUB_EVENT_NAME": "push", "GITHUB_OUTPUT": output.name})
            self.assertIn("fingerprint=", output.read())
        self.assertEqual(code, 0, out)
        self.assertIn("once: nothing was checked: the database holds no run.\n", out)

    def test_a_lost_event_is_red(self):
        code, out = self.look(World(LOOK))
        self.assertEqual(code, 1)
        self.assertIn("lost: runs at GitHub 1, stored 0, missing 1\n", out)
        self.assertIn("Stopped. Events were lost. Finished runs of GitHub's that are not in the store: 41.\n", out)

    def test_a_lost_event_is_passed_on_only_while_resend_is_on(self):
        def look(resend, **settings):
            with tempfile.NamedTemporaryFile("r") as output:
                code, out = go("look", World(LOOK), settings=GOOD | settings, fetch=github((41, 1)),
                               extra={"GITHUB_EVENT_NAME": "schedule", "GITHUB_OUTPUT": output.name, "RESEND": resend})
                return code, out, pathlib.Path(output.name).read_text()

        today = look("")
        self.assertEqual(today[2], "")
        self.assertEqual(look("on"), (*today[:2], "missing=41:1\n"))
        self.assertEqual(look("on "), today)
        self.assertEqual(look("on", on=False)[2], "")

    def test_github_that_does_not_answer_is_red(self):
        code, out = self.look(fetch=lambda path: None)
        self.assertEqual(code, 1)
        self.assertIn("Stopped. Whether events were lost could not be checked", out)

    def test_every_reason_is_said(self):
        # The image is not signed, which stops before the plan; a run is lost; and once does not hold.
        code, out = self.look(World(LOOK, signed=False, store={"runs": [], "deliveries": [ABOUT_41]}))
        self.assertEqual(code, 1)
        stopped = [line for line in out.splitlines() if line.startswith("Stopped")]
        self.assertEqual(len(stopped), 3, out)
        self.assertIn("Events were lost", stopped[0])
        self.assertIn("once does not hold", stopped[1])

    def test_while_the_stack_is_taken_down_nothing_can_be_lost(self):
        asked = []
        out = self.look(fetch=github((41, 1), asked=asked), on=False, tearing_down=True)[1]
        self.assertIn("lost: there is no receiver, so nothing to check.", out)
        self.assertEqual(asked, [])

    def morning(self, step, world, **extra):
        def fetch(path):
            if "/actions/workflows/live-gcp.yml/runs?" in path:
                return {"total_count": 0, "workflow_runs": []}
            return github((41, 1))(path)

        with tempfile.NamedTemporaryFile("r") as output:
            code, out = go(step, world, fetch=fetch, extra={"GITHUB_EVENT_NAME": "schedule", "GITHUB_OUTPUT": output.name} | extra)
            return code, out, pathlib.Path(output.name).read_text()

    def test_a_loss_is_left_to_the_job_proof_only_where_the_workflow_says_it_follows(self):
        code, out, written = self.morning("look", World(LOOK), RESEND="on", PROOF="follows")
        self.assertEqual(written, "missing=41:1\npassed=1\n", out)
        self.assertIn("passed on to be asked for again: 41.", out)
        self.assertNotIn("Events were lost", out)
        self.assertIn("Events were lost", self.morning("look", World(LOOK), RESEND="on")[1])

    def test_the_job_proof_is_green_only_when_the_lost_runs_are_in_the_database(self):
        extra = {"MISSING": "41:1", "PASSED": "1", "RESENT": "success", "GITHUB_RUN_ID": "7"}
        stored = World(LOOK, store={"runs": [RUN_41], "deliveries": [ABOUT_41]})
        self.assertEqual(self.morning("look", stored, PROOF="follows")[2], "passed=0\n")
        code, out, _ = self.morning("proof", World(LOOK, store={"runs": [RUN_41], "deliveries": [ABOUT_41]}), **extra)
        self.assertEqual(code, 0, out)
        self.assertIn("healed: 1 lost event is in the store now: 41.\n", out)
        code, out, _ = self.morning("proof", World(LOOK), **extra)
        self.assertEqual(code, 1, out)
        self.assertIn("Stopped. Events were lost. Finished runs of GitHub's that are not in the store: 41.\n", out)

    def test_a_look_before_a_deploy_does_not_ask(self):
        # Else a lost event would block the deploy that repairs what lost it.
        asked = []
        with tempfile.NamedTemporaryFile("r") as output:
            code, out = go("look", World(LOOK), extra={"GITHUB_EVENT_NAME": "push", "GITHUB_OUTPUT": output.name}, fetch=github((41, 1), asked=asked))
            self.assertIn("fingerprint=", output.read())
        self.assertEqual((code, asked), (0, []), out)
        self.assertNotIn("lost:", out)

    def test_switched_off_or_changed_is_red(self):
        world = World(LOOK, plan_json=plan(('google_cloud_run_v2_service.receiver["one"]', ["update"], {"ingress": "A"}, {"ingress": "B"})),
                      store={"runs": [RUN_41], "deliveries": [ABOUT_41]})
        code, out = self.look(world)
        self.assertEqual(code, 1)
        self.assertIn("not what main says", out)


class Files(unittest.TestCase):
    def test_nothing_of_the_stack_names_another_cloud(self):
        for path in [*(deploy.LIVE / "infra").rglob("*.tf"), deploy.LIVE / "live-gcp.json", deploy.LIVE / "deploy" / "workflow.yml"]:
            with self.subTest(path=path.name):
                self.assertIsNone(deploy.OTHER_CLOUD.search(path.read_text()))


if __name__ == "__main__":
    unittest.main()
