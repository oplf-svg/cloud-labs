#!/usr/bin/env python3
"""The night run of one cloud, as the identity that can only delete, and of the rules on GitHub.

  night.py aws | azure | gcp | github

Every stack stands in stacks.json, with the clouds it is on and what the night does to it. A state that is
not listed there means that something was deployed which nobody declared, and the run fails. What no state
knows is not seen here. It also checks where the identity's rights end. A stack that a night should destroy
has its Terraform in <name>/infra/<cloud>, or <name>/infra for one cloud: the night destroys the state it found with Terraform, as its own identity,
and then reads that state again, which must be empty. A stack to destroy without that folder fails the run. A
stack with an end date ("until") makes the run of its clouds fail from the day after it, until it is gone from
stacks.json: its projects are to be deleted by then.

github is another part of the night, see night_github.py.

Runs in GitHub Actions on main, for a cloud in the nightly-destroy environment. Job logs are public, so it
prints its own words, names that look like ours, and short error codes.
"""

import argparse
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from check_sign_in import (
    ALLOWED,
    AZURE_TEMPLATE,
    CLOUDS,
    DENIED,
    NAME,
    OWNER,
    SUBJECTS,
    Unusable,
    answer,
    aws,
    azure,
    gcp,
    github_token,
    subject_of,
)
from github_checks import get
from night_github import night_github

ROOT = pathlib.Path(__file__).resolve().parents[2]
STACKS = ROOT / "stacks.json"
INSTALL = pathlib.Path(__file__).resolve().parent / "install-terraform.sh"
STAYS, DESTROYED = "stays", "destroyed"

# Only the destroy identity of this repo may look further than its own things, so that its night has a second opinion.
SEARCHER, SEARCH = "cloud-labs", "cloudasset.assets.searchAllResources"


def listed(path=STACKS):
    """Every stack, checked for its form."""
    stacks = json.loads(path.read_text(encoding="utf-8"))["stacks"]
    for stack in stacks:
        fine = set(stack) - {"until"} == {"name", "clouds", "night", "why"} and stack["night"] in (STAYS, DESTROYED)
        if not (fine and re.fullmatch("[a-z][a-z0-9-]{1,30}", stack["name"]) and stack["clouds"] and set(stack["clouds"]) <= set(CLOUDS)):
            raise Unusable("stacks.json is not in the expected form.")
        if "until" in stack:
            try:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", stack["until"]):
                    raise ValueError
                datetime.date.fromisoformat(stack["until"])
            except (TypeError, ValueError):
                raise Unusable("stacks.json is not in the expected form.") from None
    return stacks


def declared(cloud, path=STACKS):
    """What every stack on this cloud is called, and what a night does to it."""
    return {stack["name"]: stack["night"] for stack in listed(path) if cloud in stack["clouds"]}


def ends(cloud, today, path=STACKS):
    """Yields, for each stack on this cloud with an end date, whether it is still before it."""
    for stack in listed(path):
        if cloud in stack["clouds"] and "until" in stack:
            before = today <= datetime.date.fromisoformat(stack["until"])
            yield f"keep {stack['name']} no longer than {stack['until']}", "before its end", "before its end" if before else "past its end: delete it"


def judge(files, nights, destroy=None):
    """Yields what is there, what should come of it, and what did. `files` are the names below this repo's own."""
    strange = 0
    for file in sorted(files):
        found = re.fullmatch(r"([a-z][a-z0-9-]{1,30})/(?:terraform|default)\.tfstate(\.tflock)?", file)
        name = found and found.group(1)
        if name not in nights:
            strange += 1
        elif found.group(2):
            # A deploy is under way, or one was cut off. Terraform refuses to go on from there by itself.
            yield f"see a lock on {name}", "seen", "seen"
        elif nights[name] == STAYS:
            yield f"keep {name}", STAYS, STAYS
        else:
            yield f"destroy {name}", DESTROYED, destroy(name) if destroy else "no way to yet"
    yield "find states that nobody declared", "none", "none" if strange == 0 else str(strange)


class Destroyer:
    """Destroys one stack of this repo with Terraform, as the identity of the night, and says what is left in its state.

    The backend is given the key of the state that was found, so the stack in the folder cannot point anywhere else. The
    identity may only read and delete, and write and lock its own repo's states. Terraform runs the folder's code on main
    with the identity's keys, so that code is read like any other before it is merged. Terraform's words are never printed: they name
    resources and accounts, and the log is public. Only which step failed, and how many resources are left.
    """

    def __init__(self, cloud, run, work, path, credentials, backend, variables):
        self.cloud, self.run, self.work, self.backend, self.variables = cloud, run, pathlib.Path(work), backend, variables
        self.path, self.credentials, self.installed = path, credentials, None

    def install(self):
        if self.installed is None:
            tools = self.work / "tools"
            done = self.run(["bash", str(INSTALL), str(tools)], env={"PATH": self.path, "HOME": str(self.work)}, capture_output=True, text=True, timeout=300)
            self.installed = done.returncode == 0 and f"{tools}:{self.path}"
        return self.installed

    def __call__(self, name):
        # As every stack's folder: <name>/infra/<cloud>, or <name>/infra for a stack of one cloud.
        folder = next((place for place in (ROOT / name / "infra" / self.cloud, ROOT / name / "infra") if (place / "versions.tf").is_file()), None)
        if folder is None:
            return "no way to yet"
        # The folder has to say that it is this stack, with the very place of its state: a folder of the same name that is
        # something else, such as bootstrap/aws, is never destroyed from.
        # On Azure the key has no repo in it, so the container has to be this repo's too.
        fields = {"aws": ["key"], "azure": ["container_name", "key"], "gcp": ["prefix"]}[self.cloud]
        text = (folder / "versions.tf").read_text(encoding="utf-8")
        if not all(re.search(rf'(?m)^\s*{field}\s*=\s*"{re.escape(self.backend(name)[field])}"\s*$', text) for field in fields):
            return f"not destroyed: {folder.relative_to(ROOT)} keeps its state elsewhere"
        path = self.install()
        if not path:
            return "Terraform could not be installed"
        env = self.credentials | {
            "PATH": path,
            "HOME": str(self.work),
            "TF_DATA_DIR": str(self.work / "data" / name),
            "TF_IN_AUTOMATION": "1",
            "TF_INPUT": "0",
            "CHECKPOINT_DISABLE": "1",
        }
        env |= {f"TF_VAR_{key}": value for key, value in self.variables.items()}

        def terraform(timeout, *arguments):
            return self.run(["terraform", f"-chdir={folder}", *arguments], env=env, capture_output=True, text=True, timeout=timeout)

        backend = [f"-backend-config={key}={value}" for key, value in self.backend(name).items()]
        # Seconds for each step: with the install, well inside the job's hour, so that no step is cut off by GitHub.
        steps = (
            ("init", 600, ["init", "-no-color", "-input=false", "-lockfile=readonly", "-reconfigure", *backend]),
            ("destroy", 1500, ["destroy", "-no-color", "-input=false", "-auto-approve", "-lock-timeout=60s"]),
            ("state list", 300, ["state", "list", "-no-color"]),
        )
        for step, timeout, arguments in steps:
            done = terraform(timeout, *arguments)
            if done.returncode:
                return f"terraform {step} failed"
        left = len([line for line in done.stdout.splitlines() if line.strip()])
        return DESTROYED if left == 0 else f"{left} left in its state"


def destroyer(cloud, repo, env, run, work, credentials):
    """How this cloud's night destroys a stack of this repo: where its state is, and what Terraform needs to reach it."""
    if cloud == "aws":
        backend = lambda name: {"bucket": env["AWS_STATE_BUCKET"], "key": f"{repo}/{name}/terraform.tfstate"}
        variables = {"account_id": env["AWS_ACCOUNT_ID"]}
    elif cloud == "azure":
        backend = lambda name: {"storage_account_name": env["AZURE_STATE_ACCOUNT"], "container_name": repo, "key": f"{name}/terraform.tfstate"}
        variables = {"subscription_id": env["AZURE_SUBSCRIPTION_ID"]}
    else:
        backend = lambda name: {"bucket": env["GCP_STATE_BUCKET"], "prefix": f"{repo}/{name}"}
        variables = {"project_id": env["GCP_PROJECT_ID"]}
    return Destroyer(cloud, run, work, env.get("PATH", "/usr/bin:/bin"), credentials, backend, variables)


def prepare(needed, audience, env, send):
    """Returns this repo and GitHub's token for its destroy identity."""
    owner, _, repo = env.get("GITHUB_REPOSITORY", "").partition("/")
    if owner != OWNER or repo not in SUBJECTS:
        raise Unusable("This is not one of the repos in subjects.json.")
    missing = [name for name in needed if not env.get(name)]
    if missing:
        raise Unusable(f"Not set: {', '.join(missing)}.")
    token = github_token(audience.format_map(env), env, send)
    if subject_of(token) != SUBJECTS[repo]["destroy"]:
        raise Unusable("GitHub's subject is not this repo's nightly-destroy.")
    return repo, token


def night_aws(repo, token, env, run, send, nights):
    bare = {name: env[name] for name in ("PATH", "HOME") if name in env}
    bare |= {"AWS_CLI_ERROR_FORMAT": "enhanced", "AWS_EC2_METADATA_DISABLED": "true", "AWS_PAGER": ""}
    with tempfile.TemporaryDirectory(dir=env.get("RUNNER_TEMP")) as folder:
        file = pathlib.Path(folder, "token")
        file.write_text(token, encoding="utf-8")

        def become(role):
            arguments = ["--role-arn", role, "--role-session-name", NAME, "--web-identity-token", f"file://{file}"]
            return aws(["sts", "assume-role-with-web-identity", *arguments], bare, run)

        output, got = become(env["AWS_ROLE_ARN"])
        yield f"sign in as gha-{repo}-destroy", ALLOWED, got
        if got != ALLOWED:
            return
        yield f"become gha-{repo}-apply", DENIED, become(env["AWS_ROLE_ARN"].removesuffix("-destroy") + "-apply")[1]

    keys = json.loads(output)["Credentials"]
    signed = bare | {
        "AWS_ACCESS_KEY_ID": keys["AccessKeyId"],
        "AWS_SECRET_ACCESS_KEY": keys["SecretAccessKey"],
        "AWS_SESSION_TOKEN": keys["SessionToken"],
    }
    yield "create a network", DENIED, aws(["ec2", "create-vpc", "--cidr-block", "10.0.0.0/16", "--dry-run"], signed, run)[1]
    output, got = aws(["s3api", "list-objects-v2", "--bucket", env["AWS_STATE_BUCKET"], "--prefix", f"{repo}/"], signed, run)
    yield "list its own states", ALLOWED, got
    if got == ALLOWED:
        files = [item["Key"].removeprefix(f"{repo}/") for item in json.loads(output or "{}").get("Contents") or []]
        keys = {name: value for name, value in signed.items() if name.startswith("AWS_")}
        with tempfile.TemporaryDirectory(dir=env.get("RUNNER_TEMP")) as work:
            yield from judge(files, nights, destroyer("aws", repo, env, run, work, keys))


def night_azure(repo, token, env, run, send, nights):
    def sign_in(resource):
        form = {
            "client_id": env["AZURE_CLIENT_ID"],
            "client_assertion": token,
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "grant_type": "client_credentials",
            "scope": f"{resource}/.default",
        }
        url = f"https://login.microsoftonline.com/{env['AZURE_TENANT_ID']}/oauth2/v2.0/token"
        status, _, body = send("POST", url, None, urllib.parse.urlencode(form).encode())
        if status == 200:
            return json.loads(body)["access_token"], ALLOWED
        found = re.search(rb"AADSTS[0-9]{4,9}", body)
        return "", found.group().decode() if found else f"HTTP {status}"

    key, got = sign_in("https://management.azure.com")
    yield f"sign in as id-gha-{repo}-destroy", ALLOWED, got
    if got != ALLOWED:
        return
    groups = f"https://management.azure.com/subscriptions/{env['AZURE_SUBSCRIPTION_ID']}/resourceGroups"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    empty = json.dumps({"properties": {"mode": "Incremental", "template": AZURE_TEMPLATE}}).encode()
    check = f"{groups}/rg-{repo}/providers/Microsoft.Resources/deployments/{NAME}/validate?api-version=2021-04-01"
    yield "prepare a deployment", DENIED, azure(*send("POST", check, headers, empty))
    foreign = f"{groups}/rg-github-bootstrap?api-version=2021-04-01"
    yield "see the other resource groups", ALLOWED if repo == SEARCHER else DENIED, azure(*send("GET", foreign, headers))

    key, got = sign_in("https://storage.azure.com")
    yield "sign in to the state storage", ALLOWED, got
    if got != ALLOWED:
        return
    url = f"https://{env['AZURE_STATE_ACCOUNT']}.blob.core.windows.net/{repo}?restype=container&comp=list"
    status, headers, body = send("GET", url, {"Authorization": f"Bearer {key}", "x-ms-version": "2023-11-03"})
    got = azure(status, headers, body)
    yield "list its own states", ALLOWED, got
    if got == ALLOWED:
        # Terraform asks GitHub for tokens itself, because one lasts only minutes.
        oidc = {name: env.get(name, "") for name in ("ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN")}
        keys = oidc | {
            "ARM_CLIENT_ID": env["AZURE_CLIENT_ID"],
            "ARM_SUBSCRIPTION_ID": env["AZURE_SUBSCRIPTION_ID"],
            "ARM_TENANT_ID": env["AZURE_TENANT_ID"],
            "ARM_USE_OIDC": "true",
        }
        with tempfile.TemporaryDirectory(dir=env.get("RUNNER_TEMP")) as work:
            yield from judge(re.findall("<Name>([^<]*)</Name>", body.decode("utf-8", "replace")), nights, destroyer("azure", repo, env, run, work, keys))


def night_gcp(repo, token, env, run, send, nights):
    form = {
        "audience": f"//iam.googleapis.com/{env['GCP_WORKLOAD_IDENTITY_PROVIDER']}",
        "grantType": "urn:ietf:params:oauth:grant-type:token-exchange",
        "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token",
        "scope": "https://www.googleapis.com/auth/cloud-platform",
        "subjectToken": token,
        "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt",
    }
    headers = {"Content-Type": "application/json"}
    status, _, body = send("POST", "https://sts.googleapis.com/v1/token", headers, json.dumps(form).encode())
    found = re.search(rb'"error": *"([a-z_]{3,40})"', body)
    got = ALLOWED if status == 200 else found.group(1).decode() if found else f"HTTP {status}"
    yield f"sign in as the destroy of {repo}", ALLOWED, got
    if got != ALLOWED:
        return
    key = json.loads(body)["access_token"]

    known, project = "resourcemanager.projects.get", env["GCP_PROJECT_ID"]

    def may(*permissions):
        # Google names those of the permissions that the identity has. Nothing is tried.
        question = json.dumps({"permissions": [known, *permissions]}).encode()
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Goog-User-Project": project}
        url = f"https://cloudresourcemanager.googleapis.com/v3/projects/{project}:testIamPermissions"
        status, _, body = send("POST", url, headers, question)
        has = json.loads(body).get("permissions", []) if status == 200 else []
        return "no answer" if known not in has else ALLOWED if set(has) & set(permissions) else DENIED

    yield "create something", DENIED, may("compute.instances.create", "compute.networks.create", "storage.buckets.create")
    yield "search the whole project", ALLOWED if repo == SEARCHER else DENIED, may(SEARCH)
    if repo == SEARCHER:
        # The showcase's receiver is in a project of its own, where no tier has any role. Its id comes from GitHub's secret.
        what = "be refused the Cloud Run services of the showcase's project"
        fenced = env.get("GCP_SHOWCASE_PROJECT_ID", "")
        if not re.fullmatch("[a-z][a-z0-9-]{4,28}[a-z0-9]", fenced):
            yield what, DENIED, "not asked: GCP_SHOWCASE_PROJECT_ID is not set"
        else:
            url = f"https://run.googleapis.com/v2/projects/{fenced}/locations/europe-west2/services"
            yield what, DENIED, gcp(*send("GET", url, {"Authorization": f"Bearer {key}", "X-Goog-User-Project": project}))

    url = f"https://storage.googleapis.com/storage/v1/b/{env['GCP_STATE_BUCKET']}/o?prefix={repo}/"
    status, headers, body = send("GET", url, {"Authorization": f"Bearer {key}"})
    got = gcp(status, headers, body)
    yield "list its own states", ALLOWED, got
    if got == ALLOWED:
        files = [item["name"].removeprefix(f"{repo}/") for item in json.loads(body).get("items") or []]
        # The key that the night already holds. Terraform's backend and provider both take it.
        with tempfile.TemporaryDirectory(dir=env.get("RUNNER_TEMP")) as work:
            yield from judge(files, nights, destroyer("gcp", repo, env, run, work, {"GOOGLE_OAUTH_ACCESS_TOKEN": key}))


NIGHTS = {"aws": night_aws, "azure": night_azure, "gcp": night_gcp}


def night_cloud(cloud, env, run, send, stacks, today):
    needed, audience, _ = CLOUDS[cloud]
    nights = declared(cloud, stacks)
    yield from ends(cloud, today, stacks)
    repo, token = prepare(needed, audience, env, send)
    yield from NIGHTS[cloud](repo, token, env, run, send, nights)


def main(argv=None, env=os.environ, run=subprocess.run, send=answer, stacks=STACKS, fetch=get, today=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=[*NIGHTS, "github"])
    night = parser.parse_args(argv).what
    today = today or datetime.datetime.now(datetime.timezone.utc).date()

    failed = False
    try:
        for what, wanted, got in night_github(env, fetch) if night == "github" else night_cloud(night, env, run, send, stacks, today):
            failed = failed or got != wanted
            print(f"ok   {what}: {got}" if got == wanted else f"FAIL {what}: {got}, should be {wanted}", flush=True)
    except Unusable as problem:
        print(f"Not checked. {problem}")
        return 1
    except Exception as problem:
        # Not the problem itself: it could quote a command, an address or an answer.
        print(f"Stopped by {type(problem).__name__}.")
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
