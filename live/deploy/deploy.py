#!/usr/bin/env python3
"""Deploys the live feed to Azure, and switches it off and on.

  deploy.py look     says what would change, and changes nothing
  deploy.py apply    does that if it is still the same
  deploy.py stop     takes the API off the internet and lets both programs scale to 0, as the automatic stop does
  deploy.py start    puts both back as live/infra declares them

Runs in GitHub Actions on main, in the workflow live (live/deploy/workflow.yml, which the owner adds to .github/workflows). A look
runs in the environment plan, as cloud-labs' identity that can only look. The others run in the environment live, after a person
has approved them, as the identity of the live feed, which reaches its own resource group and nothing else. Job logs are public,
so it prints its own words, the names of resources, and short error codes.
"""

import argparse
import hashlib
import hmac
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

LIVE = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = LIVE.parent / "bootstrap" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from check_sign_in import CLOUDS, OWNER, SUBJECTS, Unusable, answer, github_token, subject_of
from github_checks import check_environments, get

REPO = "cloud-labs"
SETTINGS = LIVE / "live.json"
ROLES = LIVE / "roles.sql"
LIVE_SUBJECTS = json.loads((LIVE.parent / "bootstrap" / "live.json").read_text())
GROUP = "resourceGroups/rg-cloud-labs-live"
STATE = "cloud-labs-live/live/terraform.tfstate"
APPS = "2024-03-01"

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
    'azapi_resource.alert["day"]',
    'azapi_resource.alert["five-minutes"]',
    "azapi_resource.api[0]",
    "azapi_resource.database",
    "azapi_resource.environment",
    "azapi_resource.environment_logs",
    "azapi_resource.logs",
    "azapi_resource.migrate[0]",
    "azapi_resource.network",
    "azapi_resource.roles[0]",
    "azapi_resource.server",
    "azapi_resource.stop[0]",
    "azapi_resource.vault",
    "azapi_resource.worker[0]",
    "azapi_resource.zone",
    "azapi_resource.zone_link",
    "azapi_resource_action.callback[0]",
    *(f'azapi_resource.identity["{name}"]' for name in ("api", "migrate", "worker")),
    *(f'azapi_resource.secret["{name}"]' for name in ("api-database", "api-password", "feeds-json", "migrate-database", "owner-password", "worker-database", "worker-password")),
    *(
        f'azapi_resource.reads["{who}/{name}"]'
        for who, names in {
            "api": ["api-database", "feeds-json"],
            "worker": ["worker-database"],
            "migrate": ["migrate-database", "owner-password", "api-password", "worker-password"],
        }.items()
        for name in names
    ),
}

# What Azure has to have turned on for it. Registering is free, and only these may be.
PROVIDERS = ["Microsoft.App", "Microsoft.DBforPostgreSQL", "Microsoft.Insights", "Microsoft.KeyVault", "Microsoft.Logic", "Microsoft.ManagedIdentity", "Microsoft.Network", "Microsoft.OperationalInsights"]

# How each program stands when it is on, and when it is off. `stop` and the Logic App in stop.tf make the same change.
ON = {"ca-live-api": (True, 1), "ca-live-worker": (None, 1)}
OFF = {"ca-live-api": (False, 0), "ca-live-worker": (None, 0)}

# webhook-platform's image, and who may have signed how it was built.
IMAGE = "ghcr.io/oplf-svg/webhook-platform"
SIGNER = "oplf-svg/webhook-platform/.github/workflows/image.yml"


class Stop(Exception):
    """Nothing more is done. The message contains no value."""


class Refused(Stop):
    pass


def harmless(text):
    """What a tool said about an error: the words before any detail, codes and statuses. Nothing that could be an id or a name."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    words = dict.fromkeys(found.strip(" ,") for found in re.findall(r"(?:Error|Reason): ((?:[A-Za-z][A-Za-z'-]*,? ?){1,12})", text))
    codes = dict.fromkeys(re.findall(r"\b(?:[A-Z][a-z]+){2,7}\b", text))
    codes |= dict.fromkeys(f"HTTP {status}" for status in re.findall(r"(?:StatusCode[:=] ?|RESPONSE |HTTP )([1-5][0-9]{2})\b", text))
    return [line[:200] for line in (*list(words)[:4], ", ".join(list(codes)[:8])) if line]


def call(run, command, env, **options):
    return run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **options)


# What live.json says


def read_settings(path=SETTINGS):
    """live.json, checked. The image is null until webhook-platform has one for the feed."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise Stop("live.json is not JSON.") from None
    names = {"image", "stop_after_requests_in_5_minutes", "stop_after_requests_in_a_day", "passwords"}
    if not isinstance(settings, dict) or set(settings) != names:
        raise Stop("live.json does not have exactly its four names.")
    image, passwords = settings["image"], settings["passwords"]
    if image is not None:
        if not isinstance(image, dict) or set(image) != {"digest", "commit"}:
            raise Stop("The image in live.json has to be null, or a digest and a commit.")
        if not re.fullmatch("sha256:[0-9a-f]{64}", str(image["digest"])) or not re.fullmatch("[0-9a-f]{40}", str(image["commit"])):
            raise Stop("The image in live.json has to be named by its fingerprint and its whole commit.")
    # 1 is the rehearsal: the first request switches it off. Above these, a month of requests could cost more than the budget.
    for name, most in (("stop_after_requests_in_5_minutes", 100_000), ("stop_after_requests_in_a_day", 1_000_000)):
        if type(settings[name]) is not int or not 1 <= settings[name] <= most:
            raise Stop(f"{name} has to be a whole number from 1 to {most}.")
    if type(passwords) is not int or passwords < 1:
        raise Stop("passwords has to be a whole number from 1.")
    return settings


def check_image(image, env, run, work):
    """GitHub's signature of how the image was built: by image.yml of webhook-platform, from main, at that commit."""
    if image is None:
        print("No image yet: the network, the vault and the database only.")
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

    def __call__(self, method, path, version, body=None, what="", missing=False):
        url = f"https://management.azure.com/subscriptions/{self.env['AZURE_SUBSCRIPTION_ID']}/{path}?api-version={version}"
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        status, _, answered = self.send(method, url, headers, None if body is None else json.dumps(body).encode())
        if missing and status == 404:
            return None
        if not 200 <= status < 300:
            raise Refused(f"Azure refused to {what}: HTTP {status}.")
        return json.loads(answered or b"{}")

    def unregistered(self):
        return [name for name in PROVIDERS if self("GET", f"providers/{name}", "2021-04-01", what=f"say whether {name} is turned on")["registrationState"] != "Registered"]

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
        wanted = [[address, change["actions"], change.get("before"), change.get("after"), change.get("after_unknown")] for address, change in moves(plan)]
        text = json.dumps([run, wanted, settings, hashlib.sha256(ROLES.read_bytes()).hexdigest()], sort_keys=True)
        # It is public, so it depends on values that are not.
        return hmac.new(self.secret.encode(), text.encode(), "sha256").hexdigest()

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
    """The paths of what changes, and of which a part is not known yet. Never the values: some are secret. Whoever approves
    sees, for example, that the API's ingress goes from internal to external, and so that this turns the API on again."""
    before, after, unknown = (dict(leaves(change.get(part) or {})) for part in ("before", "after", "after_unknown"))
    later = sorted(path for path, value in unknown.items() if value is True)
    changed = sorted(path for path in {*before, *after} if before.get(path) != after.get(path) and path not in later)
    return changed[:30] + ([f"and {len(changed) - 30} more"] if len(changed) > 30 else []), later


def changes(plan):
    """What the plan would do, in words. Stops if that is more than adding to this stack or adjusting it."""
    if plan.get("errored") or plan.get("complete") is False:
        raise Stop("The plan is not complete.")
    if set(plan) - PARTS:
        raise Stop("The plan has a part that nobody would be shown.")
    lines = []
    for address, change in moves(plan):
        if address not in STACK:
            raise Stop("The plan has something in it that is not part of the live feed.")
        # The database is in here, and a deploy that deletes or replaces could take it with it.
        if change["actions"] not in (["create"], ["update"]):
            raise Stop(f"{address} would be deleted or replaced. A deploy never does that; a person does it by hand, if at all.")
        names, later = touched(change)
        detail = ": " + ", ".join(names) + (f" (not known yet: {', '.join(later)})" if later else "") if change["actions"] == ["update"] else ""
        lines.append(f"{change['actions'][0]} {address}{detail}")
    return lines or ["nothing to change"]


def prepare(token, env, run, send, work, settings, lock):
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
    for name, state in azure.standing().items():
        print(f"{name} now: {describe(state)}")
    print(f"live.json: {hashlib.sha256(SETTINGS.read_bytes()).hexdigest()}, roles.sql: {hashlib.sha256(ROLES.read_bytes()).hexdigest()}", flush=True)
    return azure, terraform, plan, terraform.mark(plan, settings, env)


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


def main(argv=None, env=os.environ, run=subprocess.run, send=answer, fetch=get, sleep=time.sleep):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=SUBJECT)
    args = parser.parse_args(argv)
    try:
        settings = read_settings()
        if args.step != "look":
            # Whether a person has approved this, no cloud can see. A rule that is gone is noticed here, before there is a token.
            problems = check_environments(REPO, fetch)
            if problems:
                raise Stop(f"Nothing is done, because of the rules on GitHub: {'; '.join(problems)}.")
        if args.step == "apply":
            if not re.fullmatch("[0-9a-f]{64}", env.get("FINGERPRINT", "")):
                raise Stop("Nobody has looked at this yet.")
            # What the deploy runs is live/ and the bootstrap's scripts and live.json, which it reads.
            for path in ("live", "bootstrap/scripts", "bootstrap/live.json"):
                newest, this = (fetch(f"/repos/{OWNER}/{REPO}/commits?path={path}&sha={at}&per_page=1") or [{}] for at in ("main", env["GITHUB_SHA"]))
                if not newest[0].get("sha") or newest[0]["sha"] != this[0].get("sha"):
                    raise Stop("There is a newer version of the live feed on main. Start this workflow again from there.")
        token = sign_in_with_github(args.step, env, send)

        with tempfile.TemporaryDirectory(dir=env.get("RUNNER_TEMP")) as work:
            work = pathlib.Path(work)
            if args.step in ("stop", "start"):
                switch(Azure(token, env, send), OFF if args.step == "stop" else ON, sleep)
                return 0
            check_image(settings["image"], env, run, work)
            azure, terraform, _, mark = prepare(token, env, run, send, work, settings, lock=args.step == "apply")
            if args.step == "look":
                with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                    output.write(f"fingerprint={mark}\n")
                return 0
            if not hmac.compare_digest(mark, env["FINGERPRINT"]):
                raise Stop("This is not what was looked at. Run all jobs again, so that someone can look at it.")
            register(azure, sleep)
            terraform.apply()
            for name, state in azure.standing().items():
                print(f"{name}: {describe(state)}")
    except (Stop, Unusable) as problem:
        print(f"Stopped. {problem}")
        return 1
    except Exception as problem:
        # Not the problem itself: it could quote a command, an address or an answer.
        print(f"Stopped by {type(problem).__name__}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
