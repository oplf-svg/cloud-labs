#!/usr/bin/env python3
"""Deploys the live feed to Azure, and switches it off and on.

  deploy.py proof    after the morning's request for a resend: whether what was lost has arrived
  deploy.py look     says what would change, and changes nothing
  deploy.py apply    does that if it is still the same
  deploy.py stop     takes the API off the internet and lets both programs scale to 0, as the automatic stop does
  deploy.py start    puts both back as live/infra declares them, only while live.json says on, and only once the automatic stop's
                     windows are quiet

Runs in GitHub Actions on main, in the workflow live (.github/workflows/live.yml, a copy of live/deploy/workflow.yml). A look
runs in the environment plan, as cloud-labs' identity that can only look. The others run in the environment live, as the
identity of the live feed, which reaches its own resource group and nothing else. Since 30 December 2026 nobody approves them:
apply starts by itself after a merge to main. Job logs are public, so it prints its own words, the names of resources, and short
error codes.
"""

import argparse
import base64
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
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

LIVE = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = LIVE.parent / "bootstrap" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from check_sign_in import CLOUDS, OWNER, SUBJECTS, Unusable, answer, github_token, subject_of
from github_checks import check_environments, get

import lost
import once
import proof
import resend
import shown
import unlike

REPO = "cloud-labs"
SETTINGS = LIVE / "live.json"
LIVE_SUBJECTS = json.loads((LIVE.parent / "bootstrap" / "live.json").read_text())
# undo.py's: it may read the app and its versions and switch an earlier one on, and nothing else. Nobody approves it.
UNDO_SUBJECT = json.loads((LIVE.parent / "bootstrap" / "undo.json").read_text())[REPO]["undo"]
GROUP = "resourceGroups/rg-cloud-labs-live"
APP = f"{GROUP}/providers/Microsoft.App/containerApps/ca-live"
STATE = "cloud-labs-live/live/terraform.tfstate"
APPS = "2024-03-01"
METRICS = "2023-10-01"
ALERT_STATUS = "2018-03-01"
# The automatic stop's two alerts (infra/stop.tf): the end of the name, how long it looks back, and live.json's limit.
WINDOWS = (
    ("five-minutes", datetime.timedelta(minutes=5), "stop_after_requests_in_5_minutes"),
    ("day", datetime.timedelta(days=1), "stop_after_requests_in_a_day"),
)

# Whose rights each step has.
SUBJECT = {
    "look": SUBJECTS[REPO]["plan"],
    "apply": LIVE_SUBJECTS[REPO]["live"],
    "stop": LIVE_SUBJECTS[REPO]["live"],
    "start": LIVE_SUBJECTS[REPO]["live"],
}

# Everything the stack may consist of. Anything else in a plan stops the deploy.
STACK = {
    "azapi_resource.action_group[0]",
    "azapi_resource.administrator",
    'azapi_resource.alert["day"]',
    'azapi_resource.alert["five-minutes"]',
    "azapi_resource.app[0]",
    "azapi_resource.environment",
    "azapi_resource.environment_logs",
    "azapi_resource.feeds",
    "azapi_resource.errors[0]",
    "azapi_resource.logs",
    "azapi_resource.lost[0]",
    "azapi_resource.mail[0]",
    "azapi_resource.migrate[0]",
    "azapi_resource.once[0]",
    "azapi_resource.roles[0]",
    "azapi_resource.server",
    "azapi_resource.stop[0]",
    "azapi_resource.stop_failed[0]",
    "azapi_resource.stop_gone[0]",
    "azapi_resource.vault",
    "azapi_resource_action.callback[0]",
    *(f'azapi_resource.identity["{name}"]' for name in ("admin", "app", "look", "migrate")),
    'azapi_resource.reads["app/feeds-json"]',
}

# What holds no data and no address that someone else knows, and so may be made again.
REMADE = {
    "azapi_resource.action_group", "azapi_resource.alert", "azapi_resource.app", "azapi_resource.environment_logs", "azapi_resource.errors",
    "azapi_resource.lost", "azapi_resource.mail", "azapi_resource.migrate", "azapi_resource.once", "azapi_resource.roles", "azapi_resource.stop", "azapi_resource.stop_failed",
    "azapi_resource.stop_gone", "azapi_resource_action.callback",
}

# What Azure has to have turned on for it. Registering is free, and only these may be.
PROVIDERS = ["Microsoft.App", "Microsoft.DBforPostgreSQL", "Microsoft.Insights", "Microsoft.KeyVault", "Microsoft.Logic", "Microsoft.ManagedIdentity", "Microsoft.OperationalInsights"]

# How the app (the API, which runs the worker) stands when it is on, and when it is off. `stop` and the Logic App in stop.tf make the
# same change.
ON = {"ca-live": (True, 1)}
OFF = {"ca-live": (False, 0)}

# The database's firewall holds one rule, Azure's own for "any Azure service" (0.0.0.0), and nothing else. Without a network of
# its own the app goes out from addresses that Azure shares among its customers (161 of them, in 156 ranges, on 2 December 2026),
# so no rule could name the app's alone. The owner chose this rule that day: it lets every Azure customer reach the port, and
# behind it the server takes only an Entra token of one of the live feed's identities, over TLS that checks the server (README).
SERVER = "providers/Microsoft.DBforPostgreSQL/flexibleServers"
DATABASES = "2024-08-01"
FIREWALL = {"azure-services": ("0.0.0.0", "0.0.0.0")}
# Azure changes a server's firewall one rule at a time, and says "busy" (409) to the next one meanwhile.
TRIES, PAUSE = 40, 15

# webhook-platform's image, and who may have signed how it was built.
IMAGE = "ghcr.io/oplf-svg/webhook-platform"
SIGNER = "oplf-svg/webhook-platform/.github/workflows/image.yml"


class Stop(Exception):
    """Nothing more is done. The message contains no value."""


class Refused(Stop):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def harmless(text):
    """What a tool said about an error: the words before any detail, codes and statuses. Nothing that could be an id or a name."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    words = dict.fromkeys(found.strip(" ,") for found in re.findall(r"Error: ((?:[A-Za-z][A-Za-z'-]*,? ?){1,10})", text))
    flat = re.sub(r"[\s│╷╵]+", " ", text)  # Terraform breaks a long line.
    codes = dict.fromkeys(re.findall(r'(?:(?<![A-Za-z])(?:Code[=:] ?|"code": ?)"|ERROR CODE: |with error: |unexpected status [0-9]{3} )((?:[A-Z][a-z]+){2,7})\b', flat))
    codes |= dict.fromkeys(f"HTTP {status}" for status in re.findall(r"(?:StatusCode[:=] ?|RESPONSE |HTTP )([1-5][0-9]{2})\b", text))
    return [line[:160] for line in (*list(words)[:4], ", ".join(list(codes)[:8])) if line]


def call(run, command, env, **options):
    return run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **options)


# What live.json says


def read_settings(path=SETTINGS):
    """live.json, checked. The image is null until webhook-platform has one for the feed."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise Stop("live.json is not JSON.") from None
    names = {"image", "on", "stop_after_requests_in_5_minutes", "stop_after_requests_in_a_day"}
    if not isinstance(settings, dict) or set(settings) - {"rehearsal"} != names:
        raise Stop("live.json does not have exactly its four names, and rehearsal only for a rehearsal of the undo.")
    # The app is made switched off, so that its firewall, its tables and its roles can be made before it starts.
    if type(settings["on"]) is not bool or (settings["on"] and settings["image"] is None):
        raise Stop("on in live.json has to be true or false, and can be true only once there is an image.")
    image = settings["image"]
    if image is not None:
        if not isinstance(image, dict) or set(image) != {"digest", "commit"}:
            raise Stop("The image in live.json has to be null, or a digest and a commit.")
        if not re.fullmatch("sha256:[0-9a-f]{64}", str(image["digest"])) or not re.fullmatch("[0-9a-f]{40}", str(image["commit"])):
            raise Stop("The image in live.json has to be named by its fingerprint and its whole commit.")
    # 1 is the rehearsal: the first request switches it off. Above these, a month of requests could cost more than the budget.
    for name, most in (("stop_after_requests_in_5_minutes", 100_000), ("stop_after_requests_in_a_day", 1_000_000)):
        if type(settings[name]) is not int or not 1 <= settings[name] <= most:
            raise Stop(f"{name} has to be a whole number from 1 to {most}.")
    if "rehearsal" in settings:
        ordered = settings["rehearsal"]
        if not isinstance(ordered, dict) or set(ordered) - {"fails"} != {"number", "digest"} or ordered.get("fails", "deploy") != "deploy" \
                or type(ordered["number"]) is not int or not 1 <= ordered["number"] <= 999 or not isinstance(ordered["digest"], str):
            raise Stop("rehearsal in live.json has to be a number from 1 to 999 and the image's digest, and fails only as deploy.")
    return settings


def check_image(image, env, run, work):
    """GitHub's signature of how the image was built: by image.yml of webhook-platform, from main, at that commit."""
    if image is None:
        print("No image yet: the environment, the vault and the database only.")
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


# Azure


def sign_in_to_azure(token, env, send, resource="https://management.azure.com"):
    form = {
        "client_id": env["AZURE_CLIENT_ID"],
        "client_assertion": token,
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "grant_type": "client_credentials",
        "scope": f"{resource}/.default",
    }
    status, _, body = send("POST", f"https://login.microsoftonline.com/{env['AZURE_TENANT_ID']}/oauth2/v2.0/token", None, urllib.parse.urlencode(form).encode())
    if status != 200:
        found = re.search(rb"AADSTS[0-9]{4,9}", body)
        raise Refused(f"Azure refused the sign-in: {found.group().decode() if found else f'HTTP {status}'}.")
    return json.loads(body)["access_token"]


class Azure:
    """Signs in with GitHub's token. Its answers are never printed."""

    def __init__(self, token, env, send):
        self.key, self.env, self.send = sign_in_to_azure(token, env, send), env, send

    def __call__(self, method, path, version, body=None, what="", missing=False, url=None):
        url = url or f"https://management.azure.com/subscriptions/{self.env['AZURE_SUBSCRIPTION_ID']}/{path}?api-version={version}"
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        status, _, answered = self.send(method, url, headers, None if body is None else json.dumps(body).encode())
        if missing and status == 404:
            return None
        if not 200 <= status < 300:
            raise Refused(f"Azure refused to {what}: HTTP {status}.", status)
        return json.loads(answered or b"{}")

    def unregistered(self):
        return [name for name in PROVIDERS if self("GET", f"providers/{name}", "2021-04-01", what=f"say whether {name} is turned on")["registrationState"] != "Registered"]

    def server(self):
        servers = self("GET", f"{GROUP}/{SERVER}", DATABASES, what="list the database servers").get("value") or []
        names = [server.get("name") for server in servers if re.fullmatch("psql-live-[0-9a-f]{8}", str(server.get("name")))]
        if len(names) > 1:
            raise Stop("There is more than one database of the live feed.")
        return names[0] if names else None

    def rules(self, server):
        """The firewall's rules, by name: (first, last) address."""
        listed = self("GET", f"{GROUP}/{SERVER}/{server}/firewallRules", DATABASES, what="read the database's firewall").get("value") or []
        return {rule.get("name"): ((rule.get("properties") or {}).get("startIpAddress"), (rule.get("properties") or {}).get("endIpAddress")) for rule in listed}

    def versions(self):
        """The app, and what a deploy or a stop has made of it so far, oldest first. (None, []) where there is no app. Never printed."""
        app = self("GET", APP, APPS, what="read the programs", missing=True)
        if app is None:
            return None, []
        what, found, answered = "list the app's versions", [], self("GET", f"{APP}/revisions", APPS, what="list the app's versions")
        for _ in range(20):
            found += answered.get("value") or []
            url = answered.get("nextLink")
            if not url:
                return app.get("properties") or {}, sorted(({"name": one.get("name"), **(one.get("properties") or {})} for one in found), key=lambda one: when(one.get("createdTime")))
            if not url.startswith("https://management.azure.com/"):
                break
            answered = self("GET", None, None, what=what, url=url)
        raise Stop("Azure did not give the whole list of the app's versions.")

    def address(self, name="ca-live"):
        """Where the program answers from the internet, or None while it is off the internet. Never printed."""
        app = self("GET", f"{GROUP}/providers/Microsoft.App/containerApps/{name}", APPS, what="read the programs", missing=True)
        if app is None:
            raise Stop(f"{name} is not there, so it was not asked as a stranger.")
        ingress = (((app.get("properties") or {}).get("configuration") or {}).get("ingress")) or {}
        if ingress.get("external") is not True:
            return None
        host = str(ingress.get("fqdn"))
        if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)*\.azurecontainerapps\.io", host) or ".internal." in host:
            raise Stop(f"Azure gave {name} no address on the internet, so it was not asked as a stranger.")
        return f"https://{host}"

    def standing(self):
        """Whether each program is on the internet and how many replicas it may have, by name. None where it does not exist."""
        found = {}
        for name in ON:
            app = self("GET", f"{GROUP}/providers/Microsoft.App/containerApps/{name}", APPS, what="read the programs", missing=True)
            if app is None:
                found[name] = None
                continue
            properties = app.get("properties") or {}
            ingress = (properties.get("configuration") or {}).get("ingress")
            scale = (properties.get("template") or {}).get("scale") or {}
            found[name] = (None if ingress is None else ingress.get("external") is True, scale.get("minReplicas", 0))
        return found


def has_state(token, env, send):
    """Whether there is a state with something in it. Terraform takes an empty file for none."""
    key = sign_in_to_azure(token, env, send, "https://storage.azure.com")
    url = f"https://{env['AZURE_STATE_ACCOUNT']}.blob.core.windows.net/{STATE}"
    status, headers, _ = send("HEAD", url, {"Authorization": f"Bearer {key}", "x-ms-version": "2023-11-03"})
    if status == 404 and headers.get("x-ms-error-code") in ("BlobNotFound", "ContainerNotFound"):
        return False
    if status != 200:
        raise Refused(f"Azure refused to say whether there is a state: HTTP {status}.")
    return headers.get("Content-Length") != "0"


def firewall_state(azure):
    """"none" while there is no database; else "fits" when its firewall holds the one rule and nothing else, or "differs"."""
    server = azure.server()
    if server is None:
        return "none"
    return "fits" if azure.rules(server) == FIREWALL else "differs"


def settle(azure, sleep, method, path, body, what, done):
    """One change of the firewall: again while Azure is busy with the last one, and then until Azure shows it."""
    for _ in range(TRIES):
        try:
            azure(method, path, DATABASES, body, what=what)
            break
        except Refused as refused:
            if refused.status != 409:
                raise
            sleep(PAUSE)
    else:
        raise Stop(f"Azure stayed busy and did not {what}. Run this again later.")
    for _ in range(TRIES):
        if done():
            return
        sleep(PAUSE)
    raise Stop(f"Azure has not finished to {what} yet. Run this again later.")


def fit_firewall(azure, sleep):
    """Makes the database's firewall hold the one rule for Azure's services and no other, whatever its name, also one that a
    person gave it by hand. While there is no database, nothing is changed."""
    server = azure.server()
    if server is None:
        print("The database's firewall: no database yet, nothing changed.")
        return
    there = azure.rules(server)
    base = f"{GROUP}/{SERVER}/{server}/firewallRules"
    for name, (first, last) in FIREWALL.items():
        if there.get(name) != (first, last):
            settle(azure, sleep, "PUT", f"{base}/{name}", {"properties": {"startIpAddress": first, "endIpAddress": last}}, "let Azure's services in",
                   lambda name=name: azure.rules(server).get(name) == FIREWALL[name])
    for name in sorted(set(there) - set(FIREWALL), key=str):
        settle(azure, sleep, "DELETE", f"{base}/{urllib.parse.quote(str(name), safe='')}", None, "take another rule out",
               lambda name=name: name not in azure.rules(server))
    print(f"The database's firewall: Azure's services only, {len(set(there) - set(FIREWALL))} other rules taken out.")


def requests_in(azure, window, now):
    """How many requests Azure counts for the app in the last so long."""
    last = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    query = urllib.parse.urlencode({
        "api-version": METRICS, "metricnamespace": "Microsoft.App/containerApps", "metricnames": "Requests", "aggregation": "Total",
        "interval": "PT1M", "timespan": f"{last - window:%Y-%m-%dT%H:%M:%SZ}/{last:%Y-%m-%dT%H:%M:%SZ}",
    })
    url = f"https://management.azure.com/subscriptions/{azure.env['AZURE_SUBSCRIPTION_ID']}/{APP}/providers/Microsoft.Insights/metrics?{query}"
    found = azure("GET", None, None, what="read the requests", url=url).get("value") or []
    if [(one.get("name") or {}).get("value") for one in found] != ["Requests"] or found[0].get("errorCode") != "Success":
        raise Stop("Azure did not count the requests.")
    # Without requests there is no total, and for an app that was off there may be no series at all: that is none.
    return int(sum(point.get("total") or 0 for series in found[0].get("timeseries") or [] for point in series.get("data") or []))


def statuses(azure, alert):
    """What Azure says of this alert: a status for each thing that it watches."""
    said = azure("GET", f"{GROUP}/providers/Microsoft.Insights/metricAlerts/{alert}/status", ALERT_STATUS, what="say how an alert stands")
    return [(one.get("properties") or {}).get("status") for one in said.get("value") or []]


def resolved(azure, alert):
    """Whether Azure says that this alert is not fired. Anything but its word "Healthy", also nothing at all, is no."""
    found = statuses(azure, alert)
    return bool(found) and all(status == "Healthy" for status in found)


def quiet(azure, settings, now):
    """The alerts count the requests of the last five minutes and of the last day, those from before a stop too. While they are
    above the limits, a start would be stopped again. And an alert that is still fired does not call the stop again until it has
    resolved. So: whether both counts are within the limits and both alerts resolved, and the status codes of the calls that
    failed. What cannot be read is taken for not quiet."""
    calm, codes = True, {}
    for key, window, name in WINDOWS:
        for read in (lambda: requests_in(azure, window, now) <= settings[name], lambda: resolved(azure, f"alert-live-requests-{key}")):
            try:
                calm = read() and calm
            except Exception as problem:
                calm = False
                if getattr(problem, "status", None):
                    codes[f"HTTP {problem.status}"] = None
    return calm, list(codes)


def say_quiet(azure, settings, now):
    """Every look says how quiet() finds it, so that the reading is seen to work before a start depends on it. It only says: a
    look is never red because of this. Job logs are public, so it says nothing of the traffic or of an alert."""
    if settings["image"] is None:
        return
    calm, codes = quiet(azure, settings, now)
    failed = f" ({', '.join(codes)})" if codes else ""
    print("The start check: " + ("both request counts and both alerts read, all quiet." if calm else f"not quiet, or not readable{failed}."))


def quiet_enough(azure, settings, now):
    """Nothing is switched on unless it is quiet. Which part is not, the public log does not say."""
    if not quiet(azure, settings, now)[0]:
        raise Stop("It is not quiet yet, or that could not be told, so nothing is switched on: look in Azure Monitor, and start later.")


def switch(azure, wanted, sleep, tries=40):
    """Changes only the ingress and the replicas of each program, and waits until Azure says it is so."""
    for name, (external, replicas) in wanted.items():
        change = {"template": {"scale": {"minReplicas": replicas, "maxReplicas": 1}}}
        if external is not None:
            change["configuration"] = {"ingress": {"external": external}}
        if azure.standing()[name] is None:
            print(f"{name} does not exist, so there is nothing to switch.")
            continue
        azure("PATCH", f"{GROUP}/providers/Microsoft.App/containerApps/{name}", APPS, {"properties": change}, what=f"switch {name}")
    for _ in range(tries):
        now = azure.standing()
        if all(now[name] in (None, state) for name, state in wanted.items()):
            break
        sleep(15)
    else:
        raise Stop("Azure has not done it yet. Look again in a few minutes.")
    for name, state in now.items():
        print(f"{name}: {describe(state)}")


def describe(state):
    if state is None:
        return "not there"
    external, replicas = state
    reach = "" if external is None else ("on the internet, " if external else "off the internet, ")
    return f"{reach}at least {replicas} replica{'s' if replicas != 1 else ''}"


def newest_answers(azure, sleep):
    """Waits until the version that this deploy made is the one that answers. Until it is ready, or if it never is, Azure lets the one
    before it go on, and that one would pass every question that is asked here."""
    for left in reversed(range(READY_TRIES)):
        app = azure("GET", f"{GROUP}/providers/Microsoft.App/containerApps/ca-live", APPS, what="read the programs").get("properties") or {}
        if app.get("latestRevisionName") and app["latestRevisionName"] == app.get("latestReadyRevisionName") and app.get("provisioningState") == "Succeeded":
            return
        if left:
            sleep(READY_PAUSE)
    raise Stop("The newest version did not become ready in ten minutes, so the one before it may still answer. Look at its logs in Azure.")


# Versions. The app runs one at a time ("Single"): a deploy that changes what is in it makes a new one, and once that is ready Azure
# switches the one before off. undo.py switches that one on again, and Azure then switches the new one off (tried on 28 December 2026).
# Azure's own record of the app still names the new one, and nobody can write into it with the undo's right. So every later change of
# the app, also of its scale alone, would make a version from that record and bring back what was undone.

VERSION = re.compile(r"ca-live--[a-z0-9]{1,40}")
# The setting that makes a new version of the same program, for a rehearsal of the undo (infra/apps.tf). The program does not read it.
REHEARSAL = "REHEARSAL"
MIGRATION = re.compile(r"[0-9]{3}_.*\.sql")
# The name of the last step of the job undo (workflow.yml), which runs only once undo.py has begun to switch.
SWITCHED = "A version was switched"
WORKFLOW = f"/repos/{OWNER}/{REPO}/actions/workflows/live.yml/runs"
# GitHub lets a run wait 30 days for an approval, as the deploys did until 30 December 2026, and lets it be started again for 30.
LONGEST_WAIT = datetime.timedelta(days=31)


def when(text):
    """A moment as Azure or GitHub writes it. Python takes no more than six digits of a second."""
    try:
        moment = datetime.datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", str(text)).replace("Z", "+00:00"))
    except ValueError:
        raise Stop("A time could not be read.") from None
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


def switched_on(versions):
    return [one["name"] for one in versions if one.get("active") is True]


def program(template):
    """What a version runs: its images, their settings and its files, without its scale and its name. Compared, never printed."""
    return {name: value for name, value in (template or {}).items() if value and name not in ("scale", "revisionSuffix")}


def told(fetch, path):
    """GitHub's answer to a question that has one."""
    try:
        answer = fetch(path)
    except Exception:
        answer = None
    if answer is None:
        raise Stop("GitHub did not say what earlier runs of this workflow did. Run this again later.")
    return answer


def undoings(fetch, first, last):
    """When the deploys ran, between these two moments, whose version was undone: (start, end) of each. It counts from the moment that
    undo.py began to switch, also if it broke off after that or did not help: then the job undo runs its last step, SWITCHED. An undo
    that is red for any other reason has changed nothing, and nothing follows from it here."""
    found = []
    created = f"{first - LONGEST_WAIT:%Y-%m-%d}..{last + datetime.timedelta(days=1):%Y-%m-%d}"
    for event in ("push", "workflow_dispatch"):
        for page in range(1, 11):
            runs = told(fetch, f"{WORKFLOW}?branch=main&event={event}&created={created}&per_page=100&page={page}").get("workflow_runs") or []
            for run in runs:
                if when(run["created_at"]) > last or when(run["updated_at"]) < first:
                    continue
                attempts = {}
                for job in told(fetch, f"/repos/{OWNER}/{REPO}/actions/runs/{run['id']}/jobs?filter=all&per_page=100").get("jobs") or []:
                    attempts.setdefault(job.get("run_attempt"), {})[job.get("name")] = job
                for jobs in attempts.values():
                    undo, deploy = (jobs.get(name) or {} for name in ("undo", "deploy"))
                    if any(step.get("name") == SWITCHED and step.get("conclusion") not in (None, "skipped") for step in undo.get("steps") or []):
                        if deploy.get("started_at") and deploy.get("completed_at"):
                            found.append((when(deploy["started_at"]), when(deploy["completed_at"])))
            if len(runs) < 100:
                break
        else:
            raise Stop("There are too many runs of this workflow to say what they did.")
    return found


def what_was_undone(azure, fetch):
    """The version that an undo took back and that a change of the app would bring back, or None."""
    app, versions = azure.versions()
    if not versions:
        return None
    newest, on = app.get("latestRevisionName"), switched_on(versions)
    # A new version that is not ready yet is on as well, so this is not taken for an undo.
    if on and newest not in on:
        return newest
    # After an undo the automatic stop, or the step stop, makes a version of the same program, and the sign above is gone. It would be
    # too if Azure itself ever switched the newest one on again. So what the runs did counts as well, for as long as no other program came.
    same = []
    for one in reversed(versions):
        if program(one.get("template")) != program(versions[-1].get("template")):
            break
        same.append(when(one["createdTime"]))
    if any(start <= made <= end for start, end in undoings(fetch, same[-1], same[0]) for made in same):
        return newest
    return None


def not_known_yet(value):
    if isinstance(value, dict):
        value = list(value.values())
    return any(map(not_known_yet, value)) if isinstance(value, list) else value is True


def brings_another_program(plan):
    """Whether Terraform's plan changes what the app runs. What it cannot know before the apply is no change: only the images count then."""
    def template(part):
        for name in ("body", "properties", "template"):
            part = (part or {}).get(name) if part is not True else True
        return part
    for address, change in moves(plan or {}):
        if address == "azapi_resource.app[0]":
            if change["actions"] != ["update"]:
                return True
            before, after = (program(template(change.get(part))) for part in ("before", "after"))
            if not_known_yet(template(change.get("after_unknown"))):
                before, after = ([one.get("image") for one in some.get("containers") or []] for some in (before, after))
                return bool(after) and None not in after and before != after
            return before != after
    return False


def refuse_what_was_undone(azure, fetch, plan=None):
    """Nothing goes on after an undo until main says something else. The watcher looks for these first words (.github/scripts/watch.py)."""
    bad = what_was_undone(azure, fetch)
    if bad is not None and not brings_another_program(plan):
        raise Stop(f"What main says was undone: version {bad} was taken back, or that was begun, and this would bring it back or keep it. "
                   "Merge a pull request that changes the image or the app's own settings: its deploy starts by itself.")


def tables_of(commit, fetch):
    """The files that make the tables, as webhook-platform had them at that commit: name and fingerprint of each."""
    listed = fetch(f"/repos/{OWNER}/webhook-platform/contents/db?ref={commit}")
    return {one["name"]: one["sha"] for one in listed or [] if one.get("type") == "file" and MIGRATION.fullmatch(one["name"])}


def commit_of(digest, fetch, at):
    """From which commit an image was built, by what live.json said when it was deployed."""
    for commit in fetch(f"/repos/{OWNER}/{REPO}/commits?path=live/live.json&sha={at}&per_page=50") or []:
        file = fetch(f"/repos/{OWNER}/{REPO}/contents/live/live.json?ref={commit['sha']}") or {}
        try:
            image = json.loads(base64.b64decode(file.get("content") or ""))["image"]
        except (ValueError, KeyError, TypeError):
            continue
        if image and image.get("digest") == digest and re.fullmatch("[0-9a-f]{40}", str(image.get("commit"))):
            return image["commit"]
    return None


def no_way_back(versions, settings, fetch, at):
    """Why undo.py may not go back from the image of live.json to the version that answers now, or None."""
    on = [one for one in versions if one.get("active") is True]
    if len(on) != 1:
        return "there is not exactly one version that answers now."
    if ((on[0].get("template") or {}).get("scale") or {}).get("minReplicas", 0) != 1 or not settings["on"] or not settings["image"]:
        return "the receiver is switched off now, or this switches it off."
    images = [one.get("image") for one in (on[0].get("template") or {}).get("containers") or []]
    if len(images) != 1 or not re.fullmatch(re.escape(IMAGE) + "@sha256:[0-9a-f]{64}", str(images[0])):
        return "the version that answers now is not of one image of webhook-platform."
    digest = images[0].partition("@")[2]
    if digest != settings["image"]["digest"]:
        try:
            commit = commit_of(digest, fetch, at)
            old, new = (tables_of(one, fetch) if one else {} for one in (commit, settings["image"]["commit"]))
        except Exception:
            old = new = {}
        if not old or not new:
            return "whether the two images make the same tables could not be told."
        if old != new:
            return "the two images do not make the same tables."
    return None


def say_way_back(azure, plan, settings, fetch, at):
    """Says in the log, and returns, whether this release could be taken back without a person. True only if it could."""
    if not brings_another_program(plan):
        return False
    why = no_way_back(azure.versions()[1], settings, fetch, at)
    print("If this release turns out to be bad, the undo can go back to the version before it." if why is None else
          f"If this release turns out to be bad, the undo cannot take it back by itself: {why}", flush=True)
    return why is None


@contextlib.contextmanager
def handed_over(azure, can_go_back, env):
    """Around the apply, for undo.py: which version answered before, whether it may go back to it, and which one is the newest after.
    Also after an apply that broke off."""
    def hand(name, value):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"{name}={value}\n")
    on = switched_on(azure.versions()[1])
    if len(on) == 1 and VERSION.fullmatch(on[0]):
        hand("before", on[0])
        if can_go_back:
            hand("back", "yes")
    try:
        yield
    finally:
        try:
            after = str((azure.versions()[0] or {}).get("latestRevisionName"))
            if VERSION.fullmatch(after):
                hand("after", after)
        except Exception:
            print("Which version this deploy made could not be read, so the undo will not touch it.")


# How long a deploy waits for another run, and how often it looks: 20 minutes. Nobody approves a deploy, so two merges soon after
# each other meet here. The older run's arrival test alone may take ten minutes, and its undo comes after that. The job has 60
# minutes for the wait and the deploy together.
OTHER_TRIES, OTHER_PAUSE = 41, 30


def after_the_other_runs(env, fetch, sleep):
    """Another run may still be testing what it deployed, and undo it. Azure has nothing by which a change could be refused because
    another one came first, so this deploy waits, and before anything is locked."""
    for left in reversed(range(OTHER_TRIES)):
        # Waiting for its approval, a run has not begun to deploy. Between two jobs it is at work too, though none of them is.
        runs = [run for status in ("in_progress", "queued") for run in told(fetch, f"{WORKFLOW}?branch=main&status={status}&per_page=100").get("workflow_runs") or []
                if run.get("event") != "schedule" and run["id"] != int(env["GITHUB_RUN_ID"])]
        if not any(job.get("name") in ("deploy", "switch") and (job.get("status") == "in_progress" or job.get("conclusion") not in (None, "skipped")) for run in runs for job in told(fetch, f"/repos/{OWNER}/{REPO}/actions/runs/{run['id']}/jobs?per_page=100").get("jobs") or []):
            return
        if left:
            sleep(OTHER_PAUSE)
    raise Stop("Another run of this workflow is still at work, and may take back what it deployed. When it is over, run all jobs of this one again.")


# The receiver, asked as a stranger. The lines are read by site/scripts/import-receivers.mjs: change their words only with it.

HOOK = "/hooks/github-cloud-labs"
# A made-up event: no real run has these ids. Only its shape matters, since both deliveries are turned away before it is read.
READY_TRIES, READY_PAUSE = 41, 15
STRANGER_EVENT = json.dumps({
    "action": "completed",
    "workflow_run": {
        "id": 1, "run_number": 1, "run_attempt": 1, "name": "stranger", "event": "push", "status": "completed", "conclusion": "success",
        "head_branch": "main", "head_sha": "0" * 40, "created_at": "2026-12-05T00:00:00Z", "updated_at": "2026-12-05T00:00:00Z",
    },
    "repository": {"id": 1, "full_name": f"{OWNER}/{REPO}"},
}, separators=(",", ":")).encode()
# Each delivery is tried again while the receiver wakes from 0: no answer, or 502, 503 or 504. Any other answer is final.
STRANGER_TRIES, STRANGER_PAUSE, WAKING = 6, 10, (502, 503, 504)


class Unfollowed(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def direct(method, url, headers=None, body=None):
    """Sends one delivery to exactly this address: no proxy, and a redirect is an answer of its own, not followed elsewhere."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Unfollowed())
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with opener.open(request, timeout=30) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.headers, error.read()


def one_key(pairs):
    """A JSON object, refused if a key comes twice: the receiver's word has to be its only one."""
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("a key twice")
    return dict(pairs)


def delivery(signed, key):
    """The headers of one delivery. Signed means with a well-formed signature by a key that the receiver cannot have."""
    headers = {"Content-Type": "application/json", "X-GitHub-Event": "workflow_run", "X-GitHub-Delivery": str(uuid.uuid4())}
    if signed:
        headers["X-Hub-Signature-256"] = "sha256=" + hmac.new(key, STRANGER_EVENT, "sha256").hexdigest()
    return headers


def final_answer(url, headers, send, sleep):
    """(status, body) of the last try, or None when no try got an answer."""
    for left in reversed(range(STRANGER_TRIES)):
        try:
            status, _, body = send("POST", url, headers, STRANGER_EVENT)
        except (OSError, http.client.HTTPException):
            status, body = None, b""
        if status is not None and status not in WAKING:
            return status, body
        if left:
            sleep(STRANGER_PAUSE)
    return None if status is None else (status, body)


def judged(found, status, result):
    """What the receiver answered, in the words of the spec: the result's word when it is right, or what came instead."""
    if found is None:
        return "no answer"
    got, body = found
    if got != status:
        return f"HTTP {got}"
    try:
        said = json.loads(body, object_pairs_hook=one_key)
    except (ValueError, RecursionError):
        said = None
    return result if said == {"result": result} else f"HTTP {status}, another answer"


# What is asked: in words, signed or not, and the answer that is right.
ASKED = [
    ("a delivery with a wrong signature", True, 401, "refused"),
    ("a delivery without a signature", False, 400, "malformed"),
]


def ask_as_stranger(base, send, sleep, key=None):
    """Sends a wrongly signed and an unsigned delivery, prints a line for each, and stops after both if either was let in.
    The key is made here and thrown away, so the deploy holds no secret and never sends a delivery that the receiver could take."""
    if base is None:
        print("The receiver is off, so it was not asked as a stranger.", flush=True)
        return
    key = key if key is not None else os.urandom(32)
    found = [(what, wanted, judged(final_answer(base + HOOK, delivery(signed, key), send, sleep), status, wanted)) for what, signed, status, wanted in ASKED]
    print("The receiver, asked as a stranger:")
    for what, wanted, got in found:
        print(f"ok   {what}: {got}" if got == wanted else f"FAIL {what}: {got}, should be {wanted}", flush=True)
    if any(wanted != got for _, wanted, got in found):
        raise Stop("The receiver did not turn a stranger away as it should.")


# Terraform


class Terraform:
    """Runs in an environment that holds only what Terraform needs."""

    def __init__(self, env, run, work, secret):
        self.folder, self.work, self.run, self.secret = LIVE / "infra", work, run, secret
        tools = work / "tools"
        if call(run, ["bash", str(SCRIPTS / "install-terraform.sh"), str(tools)], {"PATH": env["PATH"], "HOME": str(work)}, timeout=300).returncode:
            raise Stop("Terraform could not be installed.")
        self.env = env | {"PATH": f"{tools}:{env['PATH']}", "TF_DATA_DIR": str(work / "data"), "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1"}

    def __call__(self, *arguments):
        done = call(self.run, ["terraform", f"-chdir={self.folder}", *arguments], self.env, timeout=3000)
        if done.returncode:
            raise Stop("\n".join([f"Terraform {arguments[0]} failed.", *harmless(done.stderr + done.stdout)]))
        return done.stdout

    def init(self, **backend):
        self("init", "-no-color", "-lockfile=readonly", *(f"-backend-config={name}={value}" for name, value in backend.items()))

    def init_without_state(self):
        """For a look before there is a state. Azure's backend would write an empty one, so this copy of the stack uses none."""
        copy = self.work / "live"
        shutil.copytree(LIVE, copy, ignore=shutil.ignore_patterns(".terraform", "__pycache__"))
        self.folder = copy / "infra"
        (self.folder / "local_override.tf").write_text('terraform {\n  backend "local" {}\n}\n', encoding="utf-8")
        self.init()

    def plan(self, lock, **variables):
        self.env |= {f"TF_VAR_{name}": value for name, value in variables.items()}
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
        wanted = [[address, change["actions"], change.get("before"), change.get("after"), change.get("after_unknown")] for address, change in compared(plan)]
        text = json.dumps([run, wanted, settings], sort_keys=True)
        # It is public, so it depends on values that are not.
        return hmac.new(self.secret.encode(), text.encode(), "sha256").hexdigest()

    def handed(self, plan, settings, env):
        """What the look hands the deploy beside the mark, so that the deploy can say where its plan differs (unlike.py)."""
        return unlike.handed(compared(plan), settings, env, self.secret)

    def differences(self, looked, plan, settings, env):
        return unlike.differences(looked, compared(plan), settings, env, self.secret)

    def apply(self):
        self("apply", "-no-color", str(self.work / "tfplan"))


# The parts of a plan that are read here, or that cannot change anything. A plan with any other part is not carried out.
PARTS = {
    "applyable", "checks", "complete", "configuration", "errored", "format_version", "output_changes", "planned_values", "prior_state",
    "relevant_attributes", "resource_changes", "resource_drift", "terraform_version", "timestamp", "variables",
}


def moves(plan):
    for change in sorted(plan.get("resource_changes", []), key=lambda change: change["address"]):
        if change["change"]["actions"] != ["no-op"]:
            yield change["address"], change["change"]


def compared(plan):
    """The changes as the mark and the log compare them. azapi (2.14.0, FlattenIdentity) reads a resource's identities out of an
    unordered map, so their order can be new at every plan, before and after alike: a job with two could stop a deploy that nothing
    had changed. Azure takes them as a map, so their order is no part of what is applied. Only that order is put right."""
    def side(value):
        if not isinstance(value, dict) or not isinstance(value.get("identity"), list):
            return value
        return value | {"identity": [
            one | {"identity_ids": sorted(one["identity_ids"])}
            if isinstance(one, dict) and isinstance(one.get("identity_ids"), list) and all(isinstance(name, str) for name in one["identity_ids"])
            else one for one in value["identity"]]}

    for address, change in moves(plan):
        yield address, change | {part: side(change.get(part)) for part in ("before", "after")}


def unknown_in(value):
    parts = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return value is True or any(map(unknown_in, parts))


def leaves(value, path=""):
    """Every value at the end of a path, by its path, so that a change deep in a body can be named."""
    if isinstance(value, dict):
        for key in sorted(value):
            yield from leaves(value[key], f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for number, item in enumerate(value):
            yield from leaves(item, f"{path}[{number}]")
    else:
        yield path, value


def touched(change):
    """The paths of what changes, and of which a part is not known yet. Never the values: some are secret. Whoever reads the look
    sees, for example, that the API's ingress goes from internal to external, and so that this turns the API on again."""
    before, after, unknown = (dict(leaves(change.get(part) or {})) for part in ("before", "after", "after_unknown"))
    later = sorted(path for path, value in unknown.items() if value is True)
    changed = sorted(path for path in {*before, *after} if before.get(path) != after.get(path) and path not in later)
    return changed[:30] + ([f"and {len(changed) - 30} more"] if len(changed) > 30 else []), later


# Where a password could be written: a setting of Azure's whose name says so (but "passwordAuth", whose value has to be
# Disabled), an administrator login, a setting or secret named like a password, or a connection string with one. Npgsql takes
# Password, Pwd and Psw. The server takes none.
PASSWORD_NAME = re.compile(r"(?i)password(?!auth)|passwd|pgpass|(?<![a-z])(?:pwd|psw|pass)(?![a-z])|administratorlogin")
PASSWORD_VALUE = re.compile(r"(?i)(?<![a-z])(?:password|pwd|psw)\s*[=:]|administratorloginpassword|[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@")


def no_password(value, where):
    """Stops if a password, an administrator login or a connection string with one is anywhere in it."""
    for path, leaf in leaves(value):
        if PASSWORD_NAME.search(path) or (isinstance(leaf, str) and PASSWORD_VALUE.search(leaf)):
            raise Stop(f"There is a password in {where}, at {path.split('.')[0]}. The database takes none.")
        # A setting {"name": "PGPASSWORD", "value": "..."} or a secret named like a password.
        if path.endswith(".name") and isinstance(leaf, str) and PASSWORD_NAME.search(leaf):
            raise Stop(f"There is a password in {where}, at {path.split('.')[0]}. The database takes none.")
        if path.endswith("authConfig.passwordAuth") and leaf != "Disabled":
            raise Stop(f"The database would take passwords ({where}).")


def changes(plan):
    """What the plan would do, in words. Stops if that is more than adding to this stack or adjusting it."""
    if plan.get("errored") or plan.get("complete") is False:
        raise Stop("The plan is not complete.")
    if set(plan) - PARTS:
        raise Stop("The plan has a part that nobody would be shown.")
    for part in ("planned_values", "prior_state", "configuration", "variables", "resource_drift", "output_changes"):
        no_password(plan.get(part) or {}, f"the plan's {part}")
    for _, change in moves(plan):
        no_password({"before": change.get("before") or {}, "after": change.get("after") or {}}, "a change")
    # And the server has to say so itself: Azure takes passwords where nothing is said.
    servers = [resource for resource in (plan.get("planned_values") or {}).get("root_module", {}).get("resources", []) if resource.get("address") == "azapi_resource.server"]
    for server in servers:
        auth = (((server.get("values") or {}).get("body") or {}).get("properties") or {}).get("authConfig") or {}
        if auth.get("passwordAuth") != "Disabled" or auth.get("activeDirectoryAuth") != "Enabled":
            raise Stop("The database would not be Microsoft Entra ID only.")
    lines = []
    for address, change in moves(plan):
        if address not in STACK:
            raise Stop("The plan has something in it that is not part of the live feed.")
        # The database, the vault, the identities and the environment hold data or an address that others know; they are never
        # deleted or replaced. What holds nothing may be made again, for example an app that Azure did not finish making.
        replace = change["actions"] in (["delete", "create"], ["create", "delete"]) and re.sub(r"\[.*\]$", "", address) in REMADE
        if change["actions"] not in (["create"], ["update"]) and not replace:
            raise Stop(f"{address} would be deleted or replaced. A deploy never does that; a person does it by hand, if at all.")
        names, later = touched(change)
        detail = ": " + ", ".join(names) + (f" (not known yet: {', '.join(later)})" if later else "") if change["actions"] == ["update"] else ""
        lines.append(f"{'replace' if replace else change['actions'][0]} {address}{detail}")
    return lines or ["nothing to change"]


def only_a_rehearsal(plan, settings):
    """A rehearsal is deployed once and alone. Whatever real thing came with it, or after it while it was forgotten in the file, would
    be taken back for nothing."""
    if "rehearsal" not in settings:
        return
    ordered = settings["rehearsal"]
    if not settings["on"] or ordered["digest"] != settings["image"]["digest"]:
        raise Stop("The rehearsal in live.json is for another image, or the receiver is off. Take it out.")
    found = dict(moves(plan))
    app = found.pop("azapi_resource.app[0]", None)
    if found or app is None or app["actions"] != ["update"] or not adds_only_its_number(app, str(ordered["number"])):
        raise Stop("A rehearsal adds its own number to the app's settings and changes nothing else. This one was deployed already, or comes with a real change. Take it out.")


def adds_only_its_number(change, number):
    """The app as it is, and one setting more at the end. What Azure answers after a change (output) is not known before, and is no change."""
    before, after = (json.loads(json.dumps({name: value for name, value in (change.get(part) or {}).items() if name != "output"})) for part in ("before", "after"))
    try:
        (settings,), (wanted,) = ([one["env"] for one in some["body"]["properties"]["template"]["containers"]] for some in (before, after))
    except (KeyError, TypeError, ValueError):
        return False
    if any(one.get("name") == REHEARSAL for one in settings) or not wanted or wanted.pop() != {"name": REHEARSAL, "value": number}:
        return False
    # Compared as the look shows it (touched): nothing said and null are the same to Azure.
    before, after = ({path: value for path, value in leaves(some) if value is not None} for some in (before, after))
    return before == after and not not_known_yet({name: value for name, value in (change.get("after_unknown") or {}).items() if name != "output"})


def prepare(token, env, run, send, work, settings, lock, fetch=get):
    if "rehearsal" in settings:
        # The watcher looks for the first words, and says that what follows is a rehearsal (.github/scripts/watch.py).
        then = "The deploy stops on purpose once the new version answers, before it asks as anybody" if "fails" in settings["rehearsal"] else \
               "After the deploy the arrival test takes what GitHub sends for missing"
        print(f"This is rehearsal {settings['rehearsal']['number']} of the undo: the same program becomes a new version. {then}, and while the "
              "variable UNDO is on, the undo goes back to the version before.")
    azure = Azure(token, env, send)
    own = {
        "PATH": env["PATH"],
        "HOME": str(work),
        "ARM_CLIENT_ID": env["AZURE_CLIENT_ID"],
        "ARM_SUBSCRIPTION_ID": env["AZURE_SUBSCRIPTION_ID"],
        "ARM_TENANT_ID": env["AZURE_TENANT_ID"],
        "ARM_USE_OIDC": "true",
        # Terraform asks GitHub for tokens itself, because one lasts only minutes.
        "ACTIONS_ID_TOKEN_REQUEST_URL": env["ACTIONS_ID_TOKEN_REQUEST_URL"],
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"],
    }
    # A look and its apply have to come to the same mark, so nothing is part of it that differs between their identities.
    terraform = Terraform(own, run, work, env["AZURE_SUBSCRIPTION_ID"] + env["AZURE_STATE_ACCOUNT"])
    if lock or has_state(token, env, send):
        terraform.init(storage_account_name=env["AZURE_STATE_ACCOUNT"])
    else:
        terraform.init_without_state()
    plan = terraform.plan(lock, subscription_id=env["AZURE_SUBSCRIPTION_ID"], tenant_id=env["AZURE_TENANT_ID"])
    standing = azure.standing()
    for name, state in standing.items():
        print(f"{name} now: {describe(state)}")
    switched_off_stays_off(env, settings, standing.get("ca-live"))
    refuse_what_was_undone(azure, fetch, plan)
    only_a_rehearsal(plan, settings)
    state = firewall_state(azure)
    print("The database's firewall: " + {"none": "no database yet", "fits": "Azure's services only", "differs": "not Azure's services only; the deploy puts it right"}[state])
    print(f"live.json: {hashlib.sha256(SETTINGS.read_bytes()).hexdigest()}", flush=True)
    return azure, terraform, plan, f"{terraform.mark(plan, settings, env)}.{terraform.handed(plan, settings, env)}"


def refuse_an_old_version(env, fetch):
    """Stops if main has moved on in what this deploy runs."""
    # What the deploy runs is live/ and the bootstrap's scripts and live.json, which it reads.
    for path in ("live", "bootstrap/scripts", "bootstrap/live.json"):
        newest, this = (fetch(f"/repos/{OWNER}/{REPO}/commits?path={path}&sha={at}&per_page=1") or [{}] for at in ("main", env["GITHUB_SHA"]))
        if not newest[0].get("sha") or newest[0]["sha"] != this[0].get("sha"):
            raise Stop("There is a newer version of the live feed on main. Start this workflow again from there.")


def switched_off_stays_off(env, settings, state):
    """A push deploys with nobody looking, so it never switches on what is off: the automatic stop, or somebody's stop, would be
    undone by the next merge. `state` is the app's, None before there is one. A run started by hand may."""
    if env.get("GITHUB_EVENT_NAME") == "push" and settings["on"] and state is not None and (state[0] is False or state[1] == 0):
        raise Stop("What is live is not what main says: the receiver is switched off, though live.json says on. A merge does not "
                   "switch it on. Look why it is off, then start the workflow live by hand, step start or step deploy.")


# A stop by hand, and the automatic one, wait for no deploy: a stop has to win. So the apply is looked around.
def is_off(state):
    return state is not None and (state[0] is False or state[1] == 0)


def before_the_apply_is_read(azure):
    """What a later look is compared with: the names of the app's versions, and whether it is off."""
    return {version["name"] for version in azure.versions()[1]}, is_off(azure.standing().get("ca-live"))


def not_stopped_since(env, settings, azure, seen):
    """Right before the apply, which would switch the receiver on again. A run that a person started may switch on what was off."""
    was_off = seen[1]
    if settings["on"] and is_off(azure.standing().get("ca-live")) and (env.get("GITHUB_EVENT_NAME") == "push" or not was_off):
        raise Stop("What is live is not what main says: the receiver was switched off before this deploy changed anything, so it "
                   "changes nothing. Look why it is off, then start the workflow live by hand, step start or step deploy.")


def stays_stopped(settings, azure, seen, sleep):
    """Right after the apply. A stop is seen in two ways: the receiver is off now, or there is a version with no replica that was
    not there before. Every stop sets the replicas to 0 and so makes one (switch, and live/infra/stop.tf), and it stays in Azure's
    list when the apply has switched the receiver on again. Then this puts it off again, and is red either way."""
    if not settings["on"]:
        return
    known = seen[0]
    came = any(version["name"] not in known and not ((version.get("template") or {}).get("scale") or {}).get("minReplicas")
               for version in azure.versions()[1])
    if not came and not is_off(azure.standing().get("ca-live")):
        return
    said = "What is live is not what main says: the receiver was switched off while this deploy was at work"
    try:
        switch(azure, OFF, sleep)
    except Stop as problem:
        raise Stop(f"{said}, and it could NOT be switched off again: start the workflow live by hand, step stop. {problem}") from None
    raise Stop(f"{said}. It is off now, and this run leaves it off. Look why, then start the workflow live by hand, step start.")


def look_at_once(azure):
    """The claim once, as the job beside the database counted it (once.py)."""
    once.check(azure, GROUP, APPS)


def look_at_lost(azure):
    """Lost events, as the job beside the database compared them (once.py): all of its runs, where shown.py sees the 50 newest."""
    once.looked_for_lost(azure, GROUP, APPS)


def count_before_a_deploy(azure):
    """The claim once in the look before a deploy: red stops it (once.py), but for a job that is not there or has no run that
    ended. That is how it is before the first deploy, which nothing else could get past."""
    try:
        look_at_once(azure)
    except once.NotYet as problem:
        print(f"once: nothing can have been counted yet, so this does not stop the deploy. {problem}")


def register(azure, sleep):
    missing = azure.unregistered()
    for name in missing:
        print(f"Turning on {name}.")
        azure("POST", f"providers/{name}/register", "2021-04-01", what=f"turn on {name}")
    for _ in range(40):
        if not missing or not azure.unregistered():
            return
        sleep(15)
    raise Stop("Azure has not turned everything on yet. Run this again later.")


def sign_in_with_github(step, env, send):
    needed, audience, _ = CLOUDS["azure"]
    if env.get("GITHUB_REPOSITORY") != f"{OWNER}/{REPO}":
        raise Stop("This is not the repo that the live feed is deployed from.")
    missing = [name for name in needed if not env.get(name)]
    if missing:
        raise Stop(f"Not set: {', '.join(missing)}.")
    token = github_token(audience, env, send)
    if subject_of(token) != SUBJECT[step]:
        raise Stop("GitHub's subject is not the one that this step needs.")
    return token


def shown_runs(azure, send, sleep):
    """The runs that the receiver shows to everyone, for lost.py and proof.py."""
    address = azure.address()
    if address is None:
        raise lost.Lost("Whether events were lost could not be checked: the receiver is off the internet.")
    return shown.runs(address, direct if send is answer else send, f"{OWNER}/{REPO}", sleep)


def look_at_the_lost_job(azure, stored, fetch, sleep, waits=False):
    """What the job beside the database says. A Failed of it is over only where once.covered shows that. waits: what was lost has
    been passed on to the job proof, which comes after the request for a resend and judges this then."""
    try:
        look_at_lost(azure)
    except once.Failed as failed:
        if waits:
            print(f"lost: the job {once.LOST_JOB} says Failed, from before GitHub is asked again. The job proof judges that too.", flush=True)
            return
        try:
            over = once.covered(azure, GROUP, APPS, stored, REPO, fetch, sleep=sleep)
        except Exception:
            raise failed from None
        if not over:
            raise
        print("lost: that Failed is over: every run that ended since the job last succeeded is in the receiver's list.", flush=True)


def prove(env, send, fetch, sleep, now):
    """The job proof: after the request for a resend, whether what the morning's look passed on has arrived (proof.py)."""
    if proof.nothing(env):
        print("proof: the morning's look left no loss to this job.")
        return []
    azure = Azure(sign_in_with_github("look", env, send), env, send)
    stored = lambda: shown_runs(azure, send, sleep)
    moment = datetime.datetime.fromtimestamp(now(), datetime.timezone.utc)
    return lost.every((lambda: proof.judge("live", env, stored, fetch, moment, sleep, safe=(Stop, shown.Unread),
                                           also=lambda: look_at_the_lost_job(azure, stored, fetch, sleep)),),
                      (Stop, Unusable, once.Broken))


def morning(env, run, send, fetch, work, settings, sleep, now):
    """The look by the clock: every check, also after one that stopped, and a line for each reason. Nobody deploys what the clock
    started. Lost events first, before what can stop by itself: the image's signature and the plan."""
    azure = Azure(sign_in_with_github("look", env, send), env, send)
    say_quiet(azure, settings, now())

    stored = lambda: shown_runs(azure, send, sleep)
    passed_on = []

    def events():
        # Every finished run that GitHub has is in the receiver's list: `once` cannot see a delivery that never got there.
        if settings["image"] is None:
            print("lost: there is no receiver yet, so nothing to check.")
            proof.say(env, 0)
            return
        if lost.check("azure", stored, REPO, fetch, safe=(Stop, shown.Unread),
                      tell=proof.teller(env, resend.teller(env)) if settings["on"] else None):
            passed_on.append(True)
        else:
            proof.say(env, 0)

    def compared():
        if settings["image"] is not None:
            look_at_the_lost_job(azure, stored, fetch, sleep, waits=bool(passed_on))

    def as_main_says():
        check_image(settings["image"], env, run, work)
        _, _, plan, _ = prepare(sign_in_with_github("look", env, send), env, run, send, work, settings, lock=False, fetch=fetch)
        # Also red when it was switched off.
        if any(moves(plan)):
            raise Stop("What is live is not what main says: it is switched off, somebody has changed it, or a deploy has not happened.")

    def firewall():
        if firewall_state(azure) not in ("none", "fits"):
            raise Stop("The database's firewall is not Azure's services only: run the workflow live, step start. "
                       "If that refuses, live/README.md says what then.")

    # The claim once is as the job in Azure counted it: red if its newest run failed or is too old.
    stopped = lost.every((events, compared, lambda: look_at_once(azure), as_main_says, firewall), (Stop, Unusable, once.Broken))
    if not stopped:
        print("What is live is what main says, and the database's firewall is its one rule.")
    return stopped


NO_UNDO = ("What is live is not what main says: nothing was deployed, because the variable UNDO is not exactly on, and no deploy "
           "starts by itself without the undo behind it. A person can start it by hand: the workflow live, step deploy.")


def main(argv=None, env=os.environ, run=subprocess.run, send=answer, fetch=get, sleep=time.sleep, now=time.time):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=[*SUBJECT, "proof"])
    args = parser.parse_args(argv)
    try:
        # Before the word that this attempt began, so that no job undo follows. GitHub's == does not tell On from on; this does.
        if args.step == "apply" and env.get("GITHUB_EVENT_NAME") == "push" and env.get("UNDO") != "on":
            raise Stop(NO_UNDO)
        if args.step == "apply":
            # First of all: this attempt of the run has begun to deploy. Without this word there is no undo.
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write(f"began={env['GITHUB_RUN_ATTEMPT']}\n")
        settings = read_settings()
        if args.step == "proof":
            stopped = prove(env, send, fetch, sleep, now)
            print("\n".join(stopped), end="\n" if stopped else "", flush=True)
            return 1 if stopped else 0
        if args.step != "look":
            # The rules on GitHub are what keeps this identity to main, and no cloud can see them. A rule that is gone, or one too many,
            # is noticed here, before there is a token.
            problems = check_environments(REPO, fetch)
            if problems:
                raise Stop(f"Nothing is done, because of the rules on GitHub: {'; '.join(problems)}.")
        if args.step == "apply":
            if not re.fullmatch(r"[0-9a-f]{64}(\..*)?", env.get("FINGERPRINT", "")):
                raise Stop("Nobody has looked at this yet.")
            refuse_an_old_version(env, fetch)
        if args.step == "start" and not settings["on"]:
            raise Stop("live.json says on false. A pull request that sets it to true, then deploy.")
        if args.step == "look" and env.get("GITHUB_EVENT_NAME") == "schedule":
            with tempfile.TemporaryDirectory(dir=env.get("RUNNER_TEMP")) as work:
                stopped = morning(env, run, send, fetch, pathlib.Path(work), settings, sleep, now)
            print("\n".join(stopped), end="\n" if stopped else "", flush=True)
            return 1 if stopped else 0
        if args.step == "apply":
            after_the_other_runs(env, fetch, sleep)
            # Once more: the wait may be long, and nobody looks at this deploy.
            refuse_an_old_version(env, fetch)
        token = sign_in_with_github(args.step, env, send)

        with tempfile.TemporaryDirectory(dir=env.get("RUNNER_TEMP")) as work:
            work = pathlib.Path(work)
            if args.step in ("stop", "start"):
                azure = Azure(token, env, send)
                if args.step == "start":
                    # It changes the scale, and so makes a version of what Azure's record names. The step stop asks nobody: it only takes away.
                    refuse_what_was_undone(azure, fetch)
                    # A receiver that is already fully on is only put right again (the firewall), however busy it is.
                    if azure.standing().get("ca-live") not in (None, ON["ca-live"]):
                        quiet_enough(azure, settings, now())
                switch(azure, OFF if args.step == "stop" else ON, sleep)
                if args.step == "start":
                    # Also puts the firewall right, if someone changed it while the app was off.
                    fit_firewall(azure, sleep)
                return 0
            check_image(settings["image"], env, run, work)
            azure, terraform, plan, mark = prepare(token, env, run, send, work, settings, lock=args.step == "apply", fetch=fetch)
            can_go_back = say_way_back(azure, plan, settings, fetch, env["GITHUB_SHA"])
            if "rehearsal" in settings and not can_go_back:
                raise Stop("The undo could not go back, so there is nothing to rehearse.")
            if args.step == "look":
                # First, so that a red once never hides it.
                say_quiet(azure, settings, now())
                # The claim once, as the job in Azure counted it: red if its newest run failed or is too old.
                count_before_a_deploy(azure)
            if args.step == "look":
                with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                    output.write(f"fingerprint={mark}\n")
                return 0
            # A fingerprint is the mark, which alone decides, and behind a dot what names the paths that differ (unlike.py).
            looked, _, paths = env["FINGERPRINT"].partition(".")
            if not hmac.compare_digest(mark.partition(".")[0], looked):
                for line in terraform.differences(paths, plan, settings, env):
                    print(line)
                raise Stop("This is not what was looked at. Run all jobs again, so that it is looked at again.")
            seen = before_the_apply_is_read(azure)
            # A push that finds it off is refused below, in the words that the watcher knows.
            if settings["on"] and seen[1] and env.get("GITHUB_EVENT_NAME") != "push":
                # Switched on by a deploy that a person started: the same wait as for a start, before anything changes.
                quiet_enough(azure, settings, now())
            register(azure, sleep)
            not_stopped_since(env, settings, azure, seen)
            try:
                with handed_over(azure, can_go_back, env):
                    terraform.apply()
            except Stop as broke:
                # Also when the apply broke off: the jobs find the database's firewall right.
                try:
                    fit_firewall(azure, sleep)
                except Stop as problem:
                    print(f"The firewall was not fitted either: {problem}")
                try:
                    stays_stopped(settings, azure, seen, sleep)
                except Stop:
                    print(broke)
                    raise
                raise
            stays_stopped(settings, azure, seen, sleep)
            fit_firewall(azure, sleep)
            for name, state in azure.standing().items():
                print(f"{name}: {describe(state)}")
            address = azure.address()
            if address is not None:
                newest_answers(azure, sleep)
            if "fails" in settings.get("rehearsal", {}):
                # Before anybody is asked: the site keeps every answer that a stranger got, and right ones do not fit a red deploy.
                raise Stop(f"Rehearsal {settings['rehearsal']['number']} of the undo lets this deploy fail here, on purpose.")
            ask_as_stranger(address, direct if send is answer else send, sleep)
            # On, and right to strangers: bootstrap/scripts/arrived.py now looks whether what GitHub sends gets in.
            if address is not None:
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
