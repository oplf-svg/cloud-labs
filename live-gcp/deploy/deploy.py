#!/usr/bin/env python3
"""Deploys the live feed's receiver to Google Cloud, and switches it off and on.

  deploy.py look     says what would change, and changes nothing
  deploy.py apply    does that if it is still the same; then, if the receiver is on, asks it as a stranger would
  deploy.py stop     makes the service's ingress internal, as the automatic stop does: from the internet it answers 404
  deploy.py start    makes it public again, only while live-gcp.json says on, and only once the stop's windows are quiet

Runs in GitHub Actions on main, in the workflow live-gcp (live-gcp/deploy/workflow.yml, which the owner adds to
.github/workflows). Cloud Run takes no token of a federated identity directly, so each step becomes a service account of the
project showcase-live: a look, in the environment plan, becomes live-look, which can only read. The others, in the
environment live-gcp after a person has approved them, become live-deploy, which reaches the receiver's resources and nothing
else. Both accounts and what they may do are made by the bootstrap (bootstrap/gcp/showcase.tf). Nothing here names or
reaches another cloud. Job logs are public, so it prints its own words, the names of resources, and short error codes.
"""

import argparse
import contextlib
import datetime
import hashlib
import hmac
import http.client
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import uuid

LIVE = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = LIVE.parent / "bootstrap" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from check_sign_in import OWNER, SUBJECTS, Unusable, answer, github_token, subject_of
from github_checks import check_environments, get

import lost
import once
import proof
import resend

REPO = "cloud-labs"
SETTINGS = LIVE / "live-gcp.json"
LIVE_SUBJECTS = json.loads((LIVE.parent / "bootstrap" / "live-gcp.json").read_text())
STATE = "cloud-labs-live-gcp/live-gcp/default.tfstate"
REGION = "europe-west2"
SERVICE = "live-receiver"
PUBLIC, INTERNAL = "INGRESS_TRAFFIC_ALL", "INGRESS_TRAFFIC_INTERNAL_ONLY"
NEEDED = ["GCP_LIVE_PROJECT_ID", "GCP_STATE_BUCKET", "GCP_WORKLOAD_IDENTITY_PROVIDER"]

# Whose rights each step has: GitHub's subject, and the service account of showcase-live that it becomes.
SUBJECT = {
    "look": SUBJECTS[REPO]["plan"],
    "apply": LIVE_SUBJECTS[REPO]["live-gcp"],
    "stop": LIVE_SUBJECTS[REPO]["live-gcp"],
    "start": LIVE_SUBJECTS[REPO]["live-gcp"],
}
ACCOUNT = {"look": "live-look", "apply": "live-deploy", "stop": "live-deploy", "start": "live-deploy"}

# Everything the stack may consist of. Anything else in a plan stops the deploy: no account and no right, which are the
# bootstrap's.
STACK = {
    "google_cloud_run_v2_service.receiver[\"one\"]",
    "google_eventarc_trigger.stop[\"one\"]",
    "google_firestore_database.live",
    "google_firestore_index.newest",
    "google_monitoring_alert_policy.errors[\"one\"]",
    "google_monitoring_alert_policy.refused_all[\"one\"]",
    "google_monitoring_alert_policy.refused_many[\"one\"]",
    "google_monitoring_alert_policy.requests[\"day\"]",
    "google_monitoring_alert_policy.requests[\"five-minutes\"]",
    "google_monitoring_alert_policy.stop_failed[\"one\"]",
    "google_monitoring_alert_policy.stop_not_started[\"one\"]",
    "google_workflows_workflow.stop[\"one\"]",
}

# What holds no data and no address that someone else knows, and so may be made again. Never the database (the feed's data)
# or the service (GitHub's webhook and the site know its address).
REMADE = {
    "google_eventarc_trigger.stop", "google_firestore_index.newest", "google_monitoring_alert_policy.errors",
    "google_monitoring_alert_policy.requests", "google_monitoring_alert_policy.stop_failed",
    "google_monitoring_alert_policy.refused_all", "google_monitoring_alert_policy.refused_many",
    "google_monitoring_alert_policy.stop_not_started", "google_workflows_workflow.stop",
}

# The owner's rule: no process goes from one cloud to another. A plan that names another cloud is not carried out.
OTHER_CLOUD = re.compile(
    r"(?i)amazonaws|\baws\b|arn:aws|cloudfront|lambda-url|on\.aws\b|azure|microsoft|windows\.net|cloudapp\.net|azurewebsites|azurecontainerapps"
)

# webhook-platform's image, and who may have signed how it was built. Cloud Run takes public images of ghcr.io directly.
IMAGE = "ghcr.io/oplf-svg/webhook-platform"
SIGNER = "oplf-svg/webhook-platform/.github/workflows/image.yml"
ORIGIN = re.compile(r"https://[a-z0-9-]+\.(?:web\.app|firebaseapp\.com)")


class Stop(Exception):
    """Nothing more is done. The message contains no value."""


class Refused(Stop):
    pass


def harmless(text):
    """What a tool said about an error: the words before any detail, codes and statuses. Nothing that could be an id or a name."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    words = dict.fromkeys(found.strip(" ,") for found in re.findall(r"Error: ((?:[A-Za-z][A-Za-z'-]*,? ?){1,10})", text))
    flat = re.sub(r"[\s│╷╵]+", " ", text)  # Terraform breaks a long line.
    status = "CANCELLED|UNKNOWN|INVALID_ARGUMENT|DEADLINE_EXCEEDED|NOT_FOUND|ALREADY_EXISTS|PERMISSION_DENIED|UNAUTHENTICATED|RESOURCE_EXHAUSTED|FAILED_PRECONDITION|ABORTED|OUT_OF_RANGE|UNIMPLEMENTED|INTERNAL|UNAVAILABLE|DATA_LOSS"
    codes = dict.fromkeys(one or other for one, other in re.findall(rf'"reason": ?"([A-Z][A-Z_]{{5,40}})"|\b({status})\b', flat))
    codes |= dict.fromkeys(f"HTTP {status}" for status in re.findall(r"(?:Error |code[:=] ?|HTTP )([1-5][0-9]{2})\b", text))
    return [line[:160] for line in (*list(words)[:4], ", ".join(list(codes)[:8])) if line]


def call(run, command, env, **options):
    return run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **options)


# What live-gcp.json says


def read_settings(path=None):
    """live-gcp.json, checked. The image is null until webhook-platform has one and the site's own name is known."""
    path = path or SETTINGS
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise Stop("live-gcp.json is not JSON.") from None
    names = {"image", "on", "origin", "stop_after_requests_in_5_minutes", "stop_after_requests_in_a_day", "tearing_down"}
    if not isinstance(settings, dict) or set(settings) != names:
        raise Stop("live-gcp.json does not have exactly its six names.")
    image, origin = settings["image"], settings["origin"]
    if image is not None:
        if not isinstance(image, dict) or set(image) != {"digest", "commit"}:
            raise Stop("The image in live-gcp.json has to be null, or a digest and a commit.")
        if not re.fullmatch("sha256:[0-9a-f]{64}", str(image["digest"])) or not re.fullmatch("[0-9a-f]{40}", str(image["commit"])):
            raise Stop("The image in live-gcp.json has to be named by its fingerprint and its whole commit.")
    if origin is not None and not (isinstance(origin, str) and ORIGIN.fullmatch(origin)):
        raise Stop("origin in live-gcp.json has to be null, or the site's https://<name>.web.app.")
    # The service refuses to start without the site's address, so an image needs one.
    if image is not None and origin is None:
        raise Stop("An image in live-gcp.json needs origin, the site's address.")
    # The service is made switched off, so that its secret is there before it answers.
    if type(settings["on"]) is not bool or (settings["on"] and image is None):
        raise Stop("on in live-gcp.json has to be true or false, and can be true only once there is an image.")
    if type(settings["tearing_down"]) is not bool or (settings["tearing_down"] and settings["on"]):
        raise Stop("tearing_down in live-gcp.json has to be true or false, and true only while on is false.")
    for name, most in (("stop_after_requests_in_5_minutes", 100_000), ("stop_after_requests_in_a_day", 1_000_000)):
        if type(settings[name]) is not int or not 1 <= settings[name] <= most:
            raise Stop(f"{name} has to be a whole number from 1 to {most}.")
    return settings


def check_image(image, env, run, work):
    """GitHub's signature of how the image was built: by image.yml of webhook-platform, from main, at that commit. Before
    anything is planned, so that an image nobody signed never is. A look before a deploy, and the deploy, ask before they sign in to Google."""
    if image is None:
        print("No image yet: the database and its index only.")
        return
    command = [
        "gh", "attestation", "verify", f"oci://{IMAGE}@{image['digest']}",
        "--repo", f"{OWNER}/webhook-platform", "--signer-workflow", SIGNER,
        "--source-ref", "refs/heads/main", "--source-digest", image["commit"],
    ]
    done = call(run, command, {"PATH": env["PATH"], "HOME": str(work), "GH_TOKEN": env["GITHUB_TOKEN"]}, timeout=300)
    if done.returncode:
        raise Stop("The image is not the one that webhook-platform built and signed from main at that commit.")
    print(f"The image {image['digest']} was built and signed by webhook-platform, from main at {image['commit'][:12]}.")


# Google


def code_of(status, body):
    """Google's own word for an error, or the HTTP status. Never the message, which can name the project."""
    try:
        error = json.loads(body or b"{}").get("error", {})
    except ValueError:
        error = {}
    if isinstance(error, dict):
        found = str(error.get("status", ""))
        if re.fullmatch(r"[A-Z_]{3,40}", found):
            return found
    elif isinstance(error, str) and re.fullmatch(r"[a-z_]{3,40}", error):
        return error
    return f"HTTP {status}"


def sign_in_to_google(step, token, env, send):
    """GitHub's token for Google's: first the pool's federated token, then the step's own service account of showcase-live, for
    one hour at most. Returns the account's token and a way to call Google's APIs with it."""
    provider = env["GCP_WORKLOAD_IDENTITY_PROVIDER"]
    form = {
        "audience": f"//iam.googleapis.com/{provider}",
        "grantType": "urn:ietf:params:oauth:grant-type:token-exchange",
        "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token",
        "scope": "https://www.googleapis.com/auth/cloud-platform",
        "subjectToken": token,
        "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt",
    }
    status, _, body = send("POST", "https://sts.googleapis.com/v1/token", {"Content-Type": "application/json"}, json.dumps(form).encode())
    if status != 200:
        raise Refused(f"Google refused GitHub's token: {code_of(status, body)}.")
    federated = json.loads(body)["access_token"]
    email = f"{ACCOUNT[step]}@{env['GCP_LIVE_PROJECT_ID']}.iam.gserviceaccount.com"
    url = f"https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{urllib.parse.quote(email)}:generateAccessToken"
    question = json.dumps({"scope": ["https://www.googleapis.com/auth/cloud-platform"], "lifetime": "3600s"}).encode()
    status, _, body = send("POST", url, {"Authorization": f"Bearer {federated}", "Content-Type": "application/json"}, question)
    if status != 200:
        raise Refused(f"Google refused to let this step act as {ACCOUNT[step]}: {code_of(status, body)}.")
    key = json.loads(body)["accessToken"]

    def google(method, url, body=None, missing=False):
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        status, _, answered = send(method, url, headers, None if body is None else json.dumps(body).encode())
        if status == 404 and missing:
            return None
        if not 200 <= status < 300:
            raise Refused(f"Google refused {method} {where(url)}: {code_of(status, answered)}.")
        return json.loads(answered or b"{}")

    print(f"Signed in to Google as {ACCOUNT[step]}.")
    return key, google


# Path segments that follow these name an id (a project, a bucket, an object, an account), never shown.
IDS_AFTER = {"projects", "b", "o", "serviceAccounts"}


def where(url):
    """Which call it was: the service and the path without the query and without any id, so that a red run names the call."""
    parts = urllib.parse.urlsplit(url)
    shown, hide = [], False
    for segment in parts.path.strip("/").split("/"):
        name, colon, verb = segment.partition(":")
        if hide or re.search(r"[0-9]{6}", name):
            name = "{id}"
        hide = segment in IDS_AFTER
        shown.append(name + colon + verb)
    return f"{parts.netloc.split('.')[0]} /{'/'.join(shown)}"


READY_TRIES, READY_PAUSE = 41, 15


def service_url(env):
    return f"https://run.googleapis.com/v2/projects/{env['GCP_LIVE_PROJECT_ID']}/locations/{REGION}/services/{SERVICE}"


def standing(google, env):
    """The service's ingress: None where there is no service."""
    found = google("GET", service_url(env), missing=True)
    return None if found is None else found.get("ingress", "")


def newest_answers(google, env, sleep):
    """Waits until the version that this deploy made is the one that answers. Until it is ready, or if it never is, Cloud Run lets the
    one before it go on, and that one would pass every question that is asked here."""
    for left in reversed(range(READY_TRIES)):
        service = google("GET", service_url(env))
        if not service.get("reconciling") and service.get("latestCreatedRevision") and service["latestCreatedRevision"] == service.get("latestReadyRevision"):
            return
        if left:
            sleep(READY_PAUSE)
    raise Stop("The newest version did not become ready in ten minutes, so the one before it may still answer. Look at its logs in Google Cloud.")


def describe(state):
    return {None: "not there", PUBLIC: "on", INTERNAL: "off: from the internet it answers 404"}.get(state, f"in an unknown state ({state})")


def calls(google, env, seconds, now):
    """How many requests Cloud Monitoring counts for the service in the last so many seconds."""
    window = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - seconds)), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))]
    query = urllib.parse.urlencode({
        "filter": f'metric.type="run.googleapis.com/request_count" AND resource.labels.service_name="{SERVICE}"',
        "interval.startTime": window[0], "interval.endTime": window[1],
        "aggregation.alignmentPeriod": f"{seconds}s", "aggregation.perSeriesAligner": "ALIGN_SUM",
        "aggregation.crossSeriesReducer": "REDUCE_SUM",
    })
    found = google("GET", f"https://monitoring.googleapis.com/v3/projects/{env['GCP_LIVE_PROJECT_ID']}/timeSeries?{query}")
    return int(sum(int(point.get("value", {}).get("int64Value", 0)) for series in found.get("timeSeries", []) for point in series.get("points", [])))


def quiet_enough(google, env, settings, now):
    """The alerts count the requests of the last five minutes and of the last day, those from before a stop too. While they are
    above the limits, a start would be stopped again within minutes."""
    for seconds, name, words in ((300, "stop_after_requests_in_5_minutes", "five minutes"), (86400, "stop_after_requests_in_a_day", "day")):
        counted = calls(google, env, seconds, now)
        if counted > settings[name]:
            raise Stop(f"The last {words} still hold {counted} requests, more than {settings[name]}: the stop would fire again. Start "
                       f"once they have left that window, or raise {name} by a pull request.")


def nothing_else_reaches_it(google, env):
    """Cloud Run's own check of callers is off, so the service's policy must hold nothing: a grant there would be something this
    stack does not say. And the stop's topic starts nothing but the stop's trigger."""
    if standing(google, env) is not None:
        # Cloud Run v2 reads a policy with GET (v1 and most other APIs use POST); a POST there answers 404.
        policy = google("GET", f"{service_url(env)}:getIamPolicy")
        if policy.get("bindings"):
            raise Stop("The service's policy grants something that this stack does not say.")
    triggers = google("GET", f"https://eventarc.googleapis.com/v1/projects/{env['GCP_LIVE_PROJECT_ID']}/locations/{REGION}/triggers")
    if {trigger.get("name", "").rsplit("/", 1)[-1] for trigger in triggers.get("triggers", [])} - {"live-stop"}:
        raise Stop("There is a trigger that this stack does not say.")


def switch(google, env, on, sleep, tries=24):
    """Sets the service's ingress, and waits until Google says it is so and the service is ready."""
    if standing(google, env) is None:
        print("The service does not exist, so there is nothing to switch.")
        return
    wanted = PUBLIC if on else INTERNAL
    google("PATCH", f"{service_url(env)}?updateMask=ingress", {"ingress": wanted})
    for _ in range(tries):
        found = google("GET", service_url(env))
        if found.get("ingress") == wanted and not found.get("reconciling"):
            break
        sleep(5)
    else:
        raise Stop("Google has not done it yet. Look again in a few minutes.")
    print(f"{SERVICE}: {describe(wanted)}")


def has_state(google, env):
    """Whether there is a state yet. Terraform takes an empty file for none."""
    name = urllib.parse.quote(STATE, safe="")
    found = google("GET", f"https://storage.googleapis.com/storage/v1/b/{env['GCP_STATE_BUCKET']}/o/{name}", missing=True)
    return found is not None and int(found.get("size", 0)) > 0


@contextlib.contextmanager
def workplace(env):
    """The job's folder for the plan and Terraform."""
    if not env.get("RUNNER_TEMP"):
        raise Stop("RUNNER_TEMP is not set.")
    folder = pathlib.Path(env["RUNNER_TEMP"]) / "live-gcp"
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise Stop("The job's folder is there already.") from None
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# Terraform


class Terraform:
    """Runs in an environment that holds only what Terraform needs: the account's token, never GitHub's."""

    def __init__(self, env, key, run, work, secret):
        self.folder, self.work, self.run, self.secret = LIVE / "infra", work, run, secret
        tools = work / "tools"
        if call(run, ["bash", str(SCRIPTS / "install-terraform.sh"), str(tools)], {"PATH": env["PATH"], "HOME": str(work)}, timeout=300).returncode:
            raise Stop("Terraform could not be installed.")
        self.env = {
            "PATH": f"{tools}:{env['PATH']}", "HOME": str(work), "TF_DATA_DIR": str(work / "data"), "TF_IN_AUTOMATION": "1",
            "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1", "GOOGLE_OAUTH_ACCESS_TOKEN": key,
            "TF_VAR_project_id": env["GCP_LIVE_PROJECT_ID"],
        }

    def __call__(self, *arguments):
        done = call(self.run, ["terraform", f"-chdir={self.folder}", *arguments], self.env, timeout=3000)
        if done.returncode:
            raise Stop("\n".join([f"Terraform {arguments[0]} failed.", *harmless(done.stderr + done.stdout)]))
        return done.stdout

    def init(self, **backend):
        self("init", "-no-color", "-lockfile=readonly", *(f"-backend-config={name}={value}" for name, value in backend.items()))

    def init_without_state(self):
        """For a look before there is a state. The backend would write an empty one, so this copy of the stack uses none."""
        copy = self.work / "live-gcp"
        shutil.copytree(LIVE, copy, ignore=shutil.ignore_patterns(".terraform", "__pycache__"))
        self.folder = copy / "infra"
        (self.folder / "local_override.tf").write_text('terraform {\n  backend "local" {}\n}\n', encoding="utf-8")
        self.init()

    def plan(self, lock):
        file = str(self.work / "tfplan")
        self("plan", "-no-color", f"-out={file}", "-lock-timeout=60s" if lock else "-lock=false")
        plan = json.loads(self("show", "-json", file))
        print("The stack:")
        for line in changes(plan):
            print(f"     {line}", flush=True)
        return plan

    def mark(self, plan, settings, env):
        """Stands for exactly this step: from what is there now to this plan, in this attempt of this run."""
        run = [env[name] for name in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")]
        wanted = [[address, change["actions"], change.get("before"), change.get("after"), change.get("after_unknown")] for address, change in moves(plan)]
        text = json.dumps([run, wanted, settings], sort_keys=True)
        # It is public, so it depends on values that are not.
        return hmac.new(self.secret.encode(), text.encode(), "sha256").hexdigest()

    def apply(self):
        self("apply", "-no-color", str(self.work / "tfplan"))
        # GitHub's webhook and the site need it. It is public: whoever has it can only send what GitHub signs, or read /live.json.
        address = json.loads(self("output", "-no-color", "-json")).get("address", {}).get("value")
        print(f"The service's address: {address or 'none yet'}")
        return address


# The receiver, asked as a stranger. After an apply that leaves it on, two deliveries go to its own GitHub feed: one with a
# well-formed but wrong signature, one without any. Neither can be right, so no secret is read or needed: the wrong signature is
# made with a key that exists only for this run. The lines are read by the site (site/scripts/import-receivers.mjs) and must keep
# exactly this form; see the spec "the lines a receiver's deploy prints after asking its receiver as a stranger".

HOOK = "/hooks/github-cloud-labs"
TRIES, BETWEEN = 6, 10
WAKING = {502, 503, 504}
STRANGER = [
    ("a delivery with a wrong signature", True, 401, "refused"),
    ("a delivery without a signature", False, 400, "malformed"),
]


def made_up_run():
    """A workflow_run event of no real run: ids that no run of cloud-labs has."""
    return json.dumps({
        "action": "completed",
        "repository": {"id": 1, "full_name": f"{OWNER}/{REPO}"},
        "workflow_run": {
            "id": 1, "run_attempt": 1, "name": "stranger", "path": ".github/workflows/stranger.yml", "event": "push",
            "head_branch": "main", "head_sha": "0" * 40, "status": "completed", "conclusion": "success",
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
        },
    }, separators=(",", ":")).encode()


def delivery(signed, body):
    headers = {"Content-Type": "application/json", "X-GitHub-Event": "workflow_run", "X-GitHub-Delivery": str(uuid.uuid4())}
    if signed:
        # Well formed, so that the receiver reaches its check of the signature: with a key made here and thrown away.
        headers["X-Hub-Signature-256"] = "sha256=" + hmac.new(os.urandom(32), body, "sha256").hexdigest()
    return headers


def asked(send, url, headers, body, sleep):
    """The final answer, (status, body), or None. No answer and 502, 503 or 504 are tried again while the receiver wakes."""
    last = None
    for attempt in range(TRIES):
        if attempt:
            sleep(BETWEEN)
        try:
            status, _, answered = send("POST", url, headers, body)
        except (OSError, http.client.HTTPException):
            last = None
            continue
        last = (status, answered)
        if status not in WAKING:
            break
    return last


def judged(final, status, word):
    """None when the answer is right, otherwise what came, in the spec's few words: never the body, an address or an id."""
    if final is None:
        return "no answer"
    got, body = final
    if got != status:
        return f"HTTP {int(got):03d}"
    try:
        said = json.loads(body or b"")
    except ValueError:
        said = None
    return None if said == {"result": word} else f"HTTP {got}, another answer"


def as_a_stranger(address, state, send, sleep):
    """Prints the stranger lines and says whether both were right. Nothing is asked while the receiver is off."""
    if state != PUBLIC:
        print("The receiver is off, so it was not asked as a stranger.", flush=True)
        return True
    if not address:
        raise Stop("The service is on but has no address.")
    url, body, right = address.rstrip("/") + HOOK, made_up_run(), True
    print("The receiver, asked as a stranger:")
    for what, signed, status, word in STRANGER:
        got = judged(asked(send, url, delivery(signed, body), body, sleep), status, word)
        print(f"ok   {what}: {word}" if got is None else f"FAIL {what}: {got}, should be {word}", flush=True)
        right = right and got is None
    return right


# The parts of a plan that are read here, or that cannot change anything. A plan with any other part is not carried out.
PARTS = {
    "applyable", "checks", "complete", "configuration", "errored", "format_version", "output_changes", "planned_values", "prior_state",
    "relevant_attributes", "resource_changes", "resource_drift", "terraform_version", "timestamp", "variables",
}


def moves(plan):
    for change in sorted(plan.get("resource_changes", []), key=lambda change: change["address"]):
        if change["change"]["actions"] != ["no-op"] and change.get("mode", "managed") == "managed":
            yield change["address"], change["change"]


def leaves(value, path=""):
    """Every value at the end of a path, by its path, so that a change deep in a value can be named."""
    if isinstance(value, dict):
        for key in sorted(value):
            yield from leaves(value[key], f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for number, item in enumerate(value):
            yield from leaves(item, f"{path}[{number}]")
    else:
        yield path, value


def touched(change):
    """The paths of what changes, and of which a part is not known yet. Never the values."""
    before, after, unknown = (dict(leaves(change.get(part) or {})) for part in ("before", "after", "after_unknown"))
    later = sorted(path for path, value in unknown.items() if value is True)
    changed = sorted(path for path in {*before, *after} if before.get(path) != after.get(path) and path not in later)
    return changed[:30] + ([f"and {len(changed) - 30} more"] if len(changed) > 30 else []), later


def one_cloud(value, where):
    """Stops if anything in it names another cloud."""
    for path, leaf in leaves(value):
        if OTHER_CLOUD.search(path) or (isinstance(leaf, str) and OTHER_CLOUD.search(leaf)):
            raise Stop(f"Something in {where} names another cloud, at {path.split('.')[0]}. No process goes from one cloud to another.")


def changes(plan):
    """What the plan would do, in words. Stops if that is more than adding to this stack or adjusting it."""
    if plan.get("errored") or plan.get("complete") is False:
        raise Stop("The plan is not complete.")
    if set(plan) - PARTS:
        raise Stop("The plan has a part that nobody would be shown.")
    for part in ("planned_values", "prior_state", "configuration", "variables", "resource_drift", "output_changes"):
        one_cloud(plan.get(part) or {}, f"the plan's {part}")
    lines = []
    for address, change in moves(plan):
        if address not in STACK:
            raise Stop("The plan has something in it that is not part of the live feed's receiver.")
        one_cloud({"before": change.get("before") or {}, "after": change.get("after") or {}}, "a change")
        replace = change["actions"] in (["delete", "create"], ["create", "delete"]) and re.sub(r"\[.*\]$", "", address) in REMADE
        if change["actions"] not in (["create"], ["update"]) and not replace:
            raise Stop(f"{address} would be deleted or replaced. A deploy never does that; a person does it by hand, if at all.")
        names, later = touched(change)
        detail = ": " + ", ".join(names) + (f" (not known yet: {', '.join(later)})" if later else "") if change["actions"] == ["update"] else ""
        lines.append(f"{'replace' if replace else change['actions'][0]} {address}{detail}")
    return lines or ["nothing to change"]


def prepare(key, google, env, run, work, settings, lock):
    terraform = Terraform(env, key, run, work, env["GCP_LIVE_PROJECT_ID"] + env["GCP_STATE_BUCKET"])
    if lock or has_state(google, env):
        terraform.init(bucket=env["GCP_STATE_BUCKET"])
    else:
        terraform.init_without_state()
    plan = terraform.plan(lock)
    print(f"{SERVICE} now: {describe(standing(google, env))}")
    nothing_else_reaches_it(google, env)
    print(f"live-gcp.json: {hashlib.sha256(SETTINGS.read_bytes()).hexdigest()}", flush=True)
    return terraform, plan, terraform.mark(plan, settings, env)


def sign_in_with_github(step, env, send):
    if env.get("GITHUB_REPOSITORY") != f"{OWNER}/{REPO}":
        raise Stop("This is not the repo that the live feed is deployed from.")
    missing = [name for name in NEEDED if not env.get(name)]
    if missing:
        raise Stop(f"Not set: {', '.join(missing)}.")
    token = github_token(f"https://iam.googleapis.com/{env['GCP_WORKLOAD_IDENTITY_PROVIDER']}", env, send)
    if subject_of(token) != SUBJECT[step]:
        raise Stop("GitHub's subject is not the one that this step needs.")
    return token


def prove(env, send, fetch, sleep, now):
    """The job proof: after the request for a resend, whether what the morning's look passed on has arrived (proof.py)."""
    if proof.nothing(env):
        print("proof: the morning's look left no loss to this job.")
        return []
    _, google = sign_in_to_google("look", sign_in_with_github("look", env, send), env, send)
    moment = datetime.datetime.fromtimestamp(now(), datetime.timezone.utc)
    return lost.every((lambda: proof.judge("live-gcp", env, lambda: (once.runs(google, env["GCP_LIVE_PROJECT_ID"], f"{OWNER}/{REPO}") or {}, None),
                                           fetch, moment, sleep, safe=(Refused,)),), (Stop, Unusable))


def morning(env, run, send, fetch, work, settings):
    """The look by the clock: every check, also after one that stopped, and a line for each reason. Nobody deploys what the clock
    started. Lost events first, before what can stop by itself: the image's signature and the plan."""
    key, google = sign_in_to_google("look", sign_in_with_github("look", env, send), env, send)
    project = env["GCP_LIVE_PROJECT_ID"]

    def events():
        # Every finished run that GitHub has is in the database: `once` cannot see a delivery that never got there.
        if settings["image"] is None or settings["tearing_down"]:
            print("lost: there is no receiver, so nothing to check.")
            proof.say(env, 0)
            return
        if lost.check("gcp", lambda: (once.runs(google, project, f"{OWNER}/{REPO}") or {}, None), REPO, fetch, safe=(Refused,),
                      tell=proof.teller(env, resend.teller(env)) if settings["on"] else None) is not True:
            proof.say(env, 0)

    def as_main_says():
        check_image(settings["image"], env, run, work)
        _, plan, _ = prepare(key, google, env, run, work, settings, lock=False)
        # Also red when it was switched off.
        if any(moves(plan)):
            raise Stop("What is live is not what main says: it is switched off, somebody has changed it, or a deploy waits.")
        print("What is live is what main says.")

    def counts():
        # A receiver that is on has runs in its database: none counted is red. Nobody deploys what the clock started, so no red here blocks.
        once.check(google, project, expected=settings["on"])

    return lost.every((events, counts, as_main_says), (Stop, Unusable, once.Broken))


def main(argv=None, env=os.environ, run=subprocess.run, send=answer, fetch=get, sleep=time.sleep, now=time.time):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=[*SUBJECT, "proof"])
    args = parser.parse_args(argv)
    try:
        settings = read_settings()
        if args.step == "proof":
            stopped = prove(env, send, fetch, sleep, now)
            print("\n".join(stopped), end="\n" if stopped else "", flush=True)
            return 1 if stopped else 0
        if args.step != "look":
            # Whether a person has approved this, no cloud can see. A rule that is gone is noticed here, before there is a token.
            problems = check_environments(REPO, fetch)
            if problems:
                raise Stop(f"Nothing is done, because of the rules on GitHub: {'; '.join(problems)}.")
        if args.step == "apply":
            if not re.fullmatch("[0-9a-f]{64}", env.get("FINGERPRINT", "")):
                raise Stop("Nobody has looked at this yet.")
            # What the deploy runs is live-gcp/ and the bootstrap's scripts and live-gcp.json, which it reads.
            for path in ("live-gcp", "bootstrap/scripts", "bootstrap/live-gcp.json"):
                newest, this = (fetch(f"/repos/{OWNER}/{REPO}/commits?path={path}&sha={at}&per_page=1") or [{}] for at in ("main", env["GITHUB_SHA"]))
                if not newest[0].get("sha") or newest[0]["sha"] != this[0].get("sha"):
                    raise Stop("There is a newer version of the live feed on main. Start this workflow again from there.")
        if args.step == "start" and not settings["on"]:
            raise Stop("live-gcp.json says on false. A pull request that sets it to true, then deploy.")

        if args.step == "look" and env.get("GITHUB_EVENT_NAME") == "schedule":
            with workplace(env) as work:
                stopped = morning(env, run, send, fetch, work, settings)
            print("\n".join(stopped), end="\n" if stopped else "", flush=True)
            return 1 if stopped else 0

        with workplace(env) as work:
            if args.step in ("look", "apply"):
                # The signature first: an image that webhook-platform did not sign from main is never planned.
                check_image(settings["image"], env, run, work)
            token = sign_in_with_github(args.step, env, send)
            key, google = sign_in_to_google(args.step, token, env, send)
            if args.step in ("stop", "start"):
                on = args.step == "start" and standing(google, env) is not None
                if on:
                    quiet_enough(google, env, settings, now())
                switch(google, env, args.step == "start", sleep)
                return 0
            terraform, plan, mark = prepare(key, google, env, run, work, settings, lock=args.step == "apply")
            if args.step == "look":
                # The claim once, from the store itself: red if any run's count is not the number of its stored deliveries.
                once.check(google, env["GCP_LIVE_PROJECT_ID"])
            if args.step == "look":
                with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                    output.write(f"fingerprint={mark}\n")
                return 0
            if not hmac.compare_digest(mark, env["FINGERPRINT"]):
                raise Stop("This is not what was looked at. Run all jobs again, so that someone can look at it.")
            if settings["on"] and standing(google, env) == INTERNAL:
                # Switched on by a deploy: the same wait as for a start, before anything changes.
                quiet_enough(google, env, settings, now())
            address = terraform.apply()
            state = standing(google, env)
            print(f"{SERVICE}: {describe(state)}", flush=True)
            if state == PUBLIC:
                newest_answers(google, env, sleep)
            if not as_a_stranger(address, state, send, sleep):
                # Red only after both lines are printed. Nothing more is printed: the lines say what was wrong.
                return 1
            # On, and right to strangers: bootstrap/scripts/arrived.py now looks whether what GitHub sends gets in.
            if state == PUBLIC:
                with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                    output.write("receiver=on\n")
    except (Stop, Unusable, once.Broken) as problem:
        print(f"Stopped. {problem}")
        return 1
    except Exception as problem:
        # Not the problem itself: it could quote a command, an address or an answer.
        print(f"Stopped by {type(problem).__name__}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
