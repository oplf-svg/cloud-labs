#!/usr/bin/env python3
"""Puts dns/infra on Cloudflare, and looks at the zone each morning.

  deploy.py look     says what would change, and changes nothing. Started by the clock, it is red if anything would change, and
                     then runs both looks of the zone: no-dangling-names (look/names.py) and the daily one (look/daily.py)
  deploy.py apply    does exactly what the look showed, if it is still the same

Runs in GitHub Actions on main, in the workflow dns (dns/deploy/workflow.yml, which the owner copies to .github/workflows/dns.yml
unchanged, once the bootstrap has the identity for it). A look runs in the environment plan, as cloud-labs' role that can only
look, which reads the stack's state, with a Cloudflare token that can only read the zone. The apply runs in the environment dns,
after a person has approved it, as the role gha-cloud-labs-dns, which reaches the stack's state and nothing else of AWS, with the
token that may change the zone. Job logs are public: it prints its own words, the addresses of the stack's resources and short
error codes, never a value.
"""

import argparse
import contextlib
import hashlib
import hmac
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

DNS = pathlib.Path(__file__).resolve().parents[1]
ROOT = DNS.parent
SCRIPTS = ROOT / "bootstrap" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(DNS / "look"))
from check_sign_in import OWNER, SUBJECTS, Unusable, answer, github_token, subject_of  # noqa: E402

REPO = "cloud-labs"
STATE = "cloud-labs-dns/dns/terraform.tfstate"
REGION = "eu-west-2"
# The apply's identity, which the bootstrap writes in dns.json when it makes it. Until then there is no apply.
IDENTITY = ROOT / "bootstrap" / "dns.json"

# What the stack may consist of, by type and name. Anything else in a plan stops it.
STACK = re.compile(
    r'^(?:data\.cloudflare_zone\.domain|cloudflare_zone_dnssec\.domain|cloudflare_universal_ssl_setting\.edge'
    r'|cloudflare_zone_setting\.(?:always_use_https|min_tls_version|ssl)|cloudflare_dns_record\.caa_no_wildcard'
    r'|cloudflare_dns_record\.(?:caa_issue|copy|proof)\["[^"\\]+"\]|cloudflare_dns_record\.(?:front|www)\[0\]'
    r'|cloudflare_ruleset\.(?:cache|rate)|cloudflare_ruleset\.www\[0\]|cloudflare_bot_management\.fight'
    r'|cloudflare_load_balancer_monitor\.files\[0\]|cloudflare_load_balancer_pool\.front\["(?:aws|azure|gcp)"\]|cloudflare_load_balancer\.front\[0\]'
    r'|cloudflare_workers_(?:script|script_subdomain)\.front\["(?:azure|gcp)"\]|cloudflare_workers_route\.front\[0\])$'
)
# What may go: a copy's name, a proof or the front door's record that is no longer declared, the Worker once the front is a copy
# that answers for the apex, the balancer's parts once names.json no longer takes it, and www's record and redirect once there is
# no front door. Never DNSSEC, a setting, another rule or a CAA record; a person does that.
GOES = re.compile(
    r'^(?:cloudflare_dns_record\.(?:copy|proof)\["[^"\\]+"\]|cloudflare_dns_record\.(?:front|www)\[0\]|cloudflare_ruleset\.www\[0\]'
    r'|cloudflare_load_balancer_monitor\.files\[0\]|cloudflare_load_balancer_pool\.front\["(?:aws|azure|gcp)"\]|cloudflare_load_balancer\.front\[0\]'
    r'|cloudflare_workers_(?:script|script_subdomain)\.front\["(?:azure|gcp)"\]|cloudflare_workers_route\.front\[0\])$'
)


class Stop(Exception):
    """Nothing more is done. The message holds no value."""


def call(run, command, env, **options):
    return run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **options)


def harmless(text):
    """What a tool said about an error, as codes and the first words only."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    words = dict.fromkeys(found.strip(" ,") for found in re.findall(r"Error: ((?:[A-Za-z][A-Za-z'-]*,? ?){1,10})", text))
    return [line[:160] for line in list(words)[:4]]


def subject(step):
    if step == "look":
        return SUBJECTS[REPO]["plan"]
    if not IDENTITY.exists():
        raise Stop("The bootstrap has no identity for dns yet (bootstrap/dns.json).")
    return json.loads(IDENTITY.read_text(encoding="utf-8"))[REPO]["dns"]


def sign_in_to_aws(token, env, run, work):
    """Short-lived keys for the state, by GitHub's token. Only the bucket is used with them."""
    bare = {"PATH": env["PATH"], "HOME": str(work), "AWS_EC2_METADATA_DISABLED": "true", "AWS_PAGER": ""}
    file = work / "token"
    file.write_text(token, encoding="utf-8")
    try:
        done = call(run, ["aws", "sts", "assume-role-with-web-identity", "--role-arn", env["AWS_ROLE_ARN"], "--role-session-name", "dns",
                          "--web-identity-token", f"file://{file}", "--region", REGION, "--output", "json"], bare, timeout=120)
    finally:
        file.unlink()
    if done.returncode:
        found = re.search(r"An error occurred \(([A-Za-z0-9._]{1,63})\)", done.stderr)
        raise Stop(f"AWS refused the sign-in: {found.group(1) if found else 'no error code'}.")
    keys = json.loads(done.stdout)["Credentials"]
    return {"AWS_ACCESS_KEY_ID": keys["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": keys["SecretAccessKey"], "AWS_SESSION_TOKEN": keys["SessionToken"]}


@contextlib.contextmanager
def workplace(env):
    if not env.get("RUNNER_TEMP"):
        raise Stop("RUNNER_TEMP is not set.")
    folder = pathlib.Path(env["RUNNER_TEMP"]) / "dns"
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise Stop("The job's folder is there already.") from None
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class Terraform:
    """Runs with only what Terraform needs: the state's keys, Cloudflare's token and the stack's variables."""

    def __init__(self, env, run, work, keys):
        self.run, self.work = run, work
        tools = work / "tools"
        if call(run, ["bash", str(SCRIPTS / "install-terraform.sh"), str(tools)], {"PATH": env["PATH"], "HOME": str(work)}, timeout=300).returncode:
            raise Stop("Terraform could not be installed.")
        self.env = {"PATH": f"{tools}:{env['PATH']}", "HOME": str(work), "TF_DATA_DIR": str(work / "data"), "TF_IN_AUTOMATION": "1",
                    "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1", "CLOUDFLARE_API_TOKEN": env["CLOUDFLARE_API_TOKEN"],
                    "TF_VAR_copies": env.get("DNS_COPIES") or "{}", "TF_VAR_proofs": env.get("DNS_PROOFS") or "{}",
                    "TF_VAR_front": env.get("DNS_FRONT") or "", **keys}

    def __call__(self, *arguments):
        done = call(self.run, ["terraform", f"-chdir={DNS / 'infra'}", *arguments], self.env, timeout=1800)
        if done.returncode:
            raise Stop("\n".join([f"Terraform {arguments[0]} failed.", *harmless(done.stderr + done.stdout)]))
        return done.stdout

    def plan(self, bucket, lock):
        self("init", "-no-color", "-lockfile=readonly", f"-backend-config=bucket={bucket}")
        file = str(self.work / "tfplan")
        self("plan", "-no-color", f"-out={file}", "-lock-timeout=60s" if lock else "-lock=false")
        return json.loads(self("show", "-json", file))

    def apply(self):
        self("apply", "-no-color", str(self.work / "tfplan"))


def moves(plan):
    for change in sorted(plan.get("resource_changes", []), key=lambda change: change["address"]):
        if change["change"]["actions"] not in (["no-op"], ["read"]):
            yield change["address"], change["change"]


def changes(plan):
    """What the plan would do, by address and action. Stops at anything that is not the stack's, or that it never does."""
    if plan.get("errored") or plan.get("complete") is False:
        raise Stop("The plan is not complete.")
    # An import shows as no change, so it would pass unseen: none is ever carried out.
    if any(change.get("change", {}).get("importing") for change in plan.get("resource_changes", [])):
        raise Stop("The plan imports something. A deploy never does that; a person does it by hand, if at all.")
    lines = []
    for address, change in moves(plan):
        if not STACK.match(address):
            raise Stop("The plan has something in it that is not part of the dns stack.")
        actions = change["actions"]
        if actions == ["delete"] and not GOES.match(address):
            raise Stop(f"{address} would be deleted. A deploy never does that; a person does it by hand, if at all.")
        if actions not in (["create"], ["update"], ["delete"], ["delete", "create"], ["create", "delete"]):
            raise Stop(f"{address}: a change of a kind that no deploy makes.")
        if len(actions) == 2 and not GOES.match(address):
            raise Stop(f"{address} would be replaced. A deploy never does that; a person does it by hand, if at all.")
        lines.append(f"{'replace' if len(actions) == 2 else actions[0]} {address}")
    return lines


def mark(plan, env):
    """Stands for exactly this step: these changes, in this attempt of this run, of this commit."""
    run = [env.get(name, "") for name in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")]
    wanted = [[address, change["actions"], change.get("before"), change.get("after")] for address, change in moves(plan)]
    return hashlib.sha256(json.dumps([run, wanted], sort_keys=True).encode()).hexdigest()


def looks(env, run):
    """Both looks of the zone, as their own programs, so that each says its own lines. Red if either is."""
    red = False
    for name in ("names.py", "daily.py"):
        done = run([sys.executable, str(DNS / "look" / name)], env={k: v for k, v in env.items() if k in ("PATH", "CLOUDFLARE_API_TOKEN", "DNS_DOMAIN", "DNS_COPIES", "DNS_HOMES", "DNS_PROOFS", "DNS_FRONT")},
                   stdin=subprocess.DEVNULL, cwd=str(DNS / "look"), timeout=600)
        red = red or done.returncode != 0
    return red


def main(argv=None, env=os.environ, run=subprocess.run, send=answer):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("look", "apply"))
    step = parser.parse_args(argv).step
    # The morning's looks of the zone need neither AWS nor the state: they run even when the plan could not, once the run is
    # known to be this repo's main with all it needs, and only if they have not run yet.
    morning = {"pending": False}
    try:
        if env.get("GITHUB_REPOSITORY") != f"{OWNER}/{REPO}" or env.get("GITHUB_REF") != "refs/heads/main":
            raise Stop("This runs only on main of cloud-labs.")
        missing = [name for name in ("AWS_ROLE_ARN", "AWS_STATE_BUCKET", "CLOUDFLARE_API_TOKEN", "RUNNER_TEMP") if not env.get(name)]
        if missing:
            raise Stop(f"Not set: {', '.join(missing)}.")
        morning["pending"] = step == "look" and env.get("GITHUB_EVENT_NAME") == "schedule"
        if step == "apply" and not re.fullmatch("[0-9a-f]{64}", env.get("FINGERPRINT", "")):
            raise Stop("Nobody has looked at this yet.")
        token = github_token("sts.amazonaws.com", env, send)
        if subject_of(token) != subject(step):
            raise Stop("GitHub's subject is not the one that this step needs.")
        with workplace(env) as work:
            terraform = Terraform(env, run, work, sign_in_to_aws(token, env, run, work))
            plan = terraform.plan(env["AWS_STATE_BUCKET"], lock=step == "apply")
            lines = changes(plan)
            print("The zone:")
            for line in lines or ["nothing to change"]:
                print(f"     {line}", flush=True)
            fingerprint = mark(plan, env)
            if step == "look" and env.get("GITHUB_EVENT_NAME") == "schedule":
                drift = bool(lines)
                print("What is in the zone is " + ("not what main says: somebody changed it, or an apply waits." if drift else "what main says."))
                morning["pending"] = False
                return 1 if looks(env, run) or drift else 0
            if step == "look":
                with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                    output.write(f"fingerprint={fingerprint}\n")
                return 0
            if not hmac.compare_digest(fingerprint, env["FINGERPRINT"]):
                raise Stop("This is not what was looked at. Run all jobs again, so that someone can look at it.")
            terraform.apply()
            print("Applied.")
    except (Stop, Unusable) as problem:
        print(f"Stopped. {problem}")
        return still_look(morning["pending"], env, run)
    except subprocess.TimeoutExpired:
        print("Stopped. Something did not end in time.")
        return still_look(morning["pending"], env, run)
    except Exception as problem:
        # Not the problem itself: it could quote a command or an answer.
        print(f"Stopped by {type(problem).__name__}.")
        return still_look(morning["pending"], env, run)
    return 0


def still_look(morning, env, run):
    """Red, after the morning's looks of the zone if this was the morning: what the zone is should be said even while AWS, which
    holds the state, cannot be reached."""
    if morning:
        print("Whether the zone is what main says is not known. The looks of the zone, which need neither AWS nor the state, "
              "run all the same:", flush=True)
        try:
            looks(env, run)
        except Exception as problem:
            print(f"The looks could not run: {type(problem).__name__}.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
