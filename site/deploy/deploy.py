#!/usr/bin/env python3
"""Deploys the site to one cloud, in two steps.

  deploy.py look aws | azure | gcp     says what would change, and changes nothing
  deploy.py apply aws | azure | gcp    does that if it is still the same, and checks what visitors get
  deploy.py apply gcp live             puts what that step put on Google's preview channel on the live one, and checks it

On Google a deploy goes to a preview channel first, which ends after a day. A second step of its own asks that channel for
every page, and only if it answers with exactly this run's files does the live channel get exactly that version.

Runs in GitHub Actions on main. A look runs in the plan environment, as an identity that can do nothing
else. One that the clock starts ends red if there is anything to change. An apply runs in the environment
site, as an identity that may deploy the site and little else, with no approval. Job logs are public, so it prints
its own words, the names of public files, and errors without anything that could be an id or an address.
"""

import argparse
import datetime
import gzip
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
import urllib.parse

SITE = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = SITE.parent / "bootstrap" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from check_sign_in import CLOUDS, OWNER, SUBJECTS, Unusable, answer, github_token, subject_of
from github_checks import check_environments, check_schedules, get
import patient

REPO = "cloud-labs"

# Whose rights each step has: the environment of its job, and the one subject of GitHub that it takes.
ENVIRONMENT = {"look": "plan", "apply": "site"}
SUBJECT = {"look": SUBJECTS[REPO]["plan"], "apply": json.loads((SCRIPTS.parent / "site.json").read_text())[REPO]["site"]}

# Everything that each stack may consist of. Anything else in a plan stops the deploy.
STACK = {
    "aws": {
        "aws_acm_certificate.front",
        "aws_acm_certificate.site",
        "aws_cloudfront_distribution.site",
        "aws_cloudfront_function.edge",
        "aws_cloudfront_function.headers",
        "aws_cloudfront_origin_access_control.site",
        "aws_s3_bucket.site",
        "aws_s3_bucket_lifecycle_configuration.site",
        "aws_s3_bucket_ownership_controls.site",
        "aws_s3_bucket_policy.site",
        "aws_s3_bucket_public_access_block.site",
        "aws_s3_bucket_versioning.site",
    },
    "azure": {"azapi_resource.site"},
}

TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
}
NAME = "[A-Za-z0-9_][A-Za-z0-9._-]*(?:/[A-Za-z0-9_][A-Za-z0-9._-]*)*"

# CloudFront keeps its copies until the next deploy, so that nobody can make it ask the storage again and again.
ALWAYS_ASK = "public, max-age=0, s-maxage=31536000, must-revalidate"
KEEP = "public, max-age=31536000, immutable"
# The page of what does not exist. The front door keeps what is under _astro/ for as long as it is told: with a year on this page, a
# script that somebody asks for before this copy has it stayed missing. CloudFront itself keeps the page by error_caching_min_ttl.
NEVER_KEPT = "public, max-age=0, must-revalidate"

# The list of the files, which is served with them.
LIST = "files.txt"

# Azure offers these to everyone unless it is told not to, and they set cookies.
SIGN_IN = ["/.auth/login/aad", "/.auth/login/github"]

# What Azure is told about headers, redirects and sign-in. It is part of what a deploy changes.
SETTINGS = SITE / "deploy" / "staticwebapp.config.json"

AZURE_SITE = "resourceGroups/rg-cloud-labs/providers/Microsoft.Web/staticSites/cloud-labs-site"
AZURE_STATE = "cloud-labs/site/terraform.tfstate"

# Microsoft's own client for uploads, one fixed build of it.
CLIENT = "https://swalocaldeployv2-bndtgugjgqc3dhdx.b01.azurefd.net/downloads/a58ffd5ddfced557500b295844f2490acc313951/linux/StaticSitesClient"
CLIENT_SHA256 = "0a3c8166b05fa427ed57386d9ba3d82d4f3f3e4f66fabc26c1f934fa705458fa"


class Stop(Exception):
    """Nothing more is done. The message contains no value."""


def harmless(text):
    """What a tool said about an error: the words before any detail, codes and statuses. Nothing that could be an id or a name."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    found = re.findall(r"Error: ((?:(?:S3|[A-Za-z][A-Za-z'-]*),? ?){1,10})|Reason: ((?:[A-Za-z][A-Za-z'-]*,? ?){1,12})", text)
    words = dict.fromkeys((error or reason).strip(" ,") for error, reason in found)
    flat = re.sub(r"[\s│╷╵]+", " ", text)  # Terraform breaks a long line.
    codes = dict.fromkeys(re.findall(r'(?:(?:api error |error occurred \(|operation error [A-Za-z0-9 ]{1,40}: |(?:RequestID|HostID): [^\s,]+, )|(?:(?<![A-Za-z])(?:Code[=:] ?|"code": ?)"|ERROR CODE: |with error: |unexpected status [0-9]{3} ))((?:[A-Z][a-z]+){2,7})\b', flat))
    codes |= dict.fromkeys(f"HTTP {status}" for status in re.findall(r"(?:StatusCode: |RESPONSE |HTTP )([1-5][0-9]{2})\b", text))
    return [line[:160] for line in (*list(words)[:4], ", ".join(list(codes)[:8])) if line]


def call(run, command, env, **options):
    return run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **options)


def visit(url, method="GET"):
    """One request, as a visitor would send it. Follows nothing."""
    parts = urllib.parse.urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.netloc, timeout=30)
    try:
        connection.request(method, parts.path, headers={"Accept-Encoding": "identity", "User-Agent": "cloud-labs-site"})
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    except (OSError, http.client.HTTPException):
        return 0, {}, b""
    finally:
        connection.close()


# The site


def read_site(folder):
    """The files of the site. Stops if there is anything among them that the site does not consist of."""
    files = {}
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        if path.is_symlink() or not re.fullmatch(NAME, name):
            raise Stop("There is something strange among the files.")
        if path.is_file():
            if path.suffix not in TYPES:
                raise Stop("There is a kind of file that the site does not use.")
            files[name] = path.read_bytes()
    if not {"index.html", "404.html", LIST} <= set(files) or len(files) > 200 or sum(map(len, files.values())) > 8_000_000:
        raise Stop("This is not the whole site, or it is far too big.")
    if files[LIST] != listing(files):
        raise Stop("The list of the files is not the list of these files.")
    return files


def listing(files):
    """What list-files.mjs writes: every file but the list itself, in the form that sha256sum reads."""
    return "".join(f"{hashlib.sha256(files[name]).hexdigest()}  {name}\n" for name in sorted(files) if name != LIST).encode()


def addresses(files):
    """What visitors ask for, and the file that answers."""
    return {"/" + re.sub(r"(^|/)index\.html$", r"\1", name): name for name in sorted(files) if name != "404.html"}


def digest(files):
    """Stands for all of them. It is also the checksum of the list that is served with them."""
    return hashlib.sha256(files[LIST]).hexdigest()


def difference(files, there):
    """What a deploy does to the files, line by line. `there` has the MD5 of what is deployed now, by name."""
    md5 = {name: hashlib.md5(body, usedforsecurity=False).hexdigest() for name, body in files.items()}
    kinds = {
        "new": sorted(set(files) - set(there)),
        "changed": sorted(name for name in set(files) & set(there) if md5[name] != there[name]),
        "removed": sorted(set(there) - set(files)),
    }
    yield "The files: " + ", ".join(f"{len(names)} {kind}" for kind, names in kinds.items()) + "."
    for kind, names in kinds.items():
        # What is there now could have any name, and a log can be steered by what is printed into it.
        yield from (f"     {kind} {name if re.fullmatch(NAME, name) else '(a name that the site does not use)'}" for name in names)


def settled(plan, files, there):
    """Whether a deploy would do nothing, because exactly this stack and these files are live."""
    return not any(moves(plan)) and same(files, there)


def same(files, there):
    """Whether what is live is these files, and no others. `there` has the MD5 of each, by name."""
    return there == {name: hashlib.md5(body, usedforsecurity=False).hexdigest() for name, body in files.items()}


def look_like_visitors(host, files, ask, writes="refused"):
    """Yields what visitors should get, and what they do get."""
    base, wrong, kinds, cookies, weak = f"https://{host}", [], [], set(), set()
    pages = addresses(files)
    for address, name in pages.items():
        status, headers, body = ask(base + address)
        if status != 200 or body != files[name]:
            wrong.append(address)
        if (headers.get("content-type") or "").replace(" ", "").lower().split(";")[0] != TYPES[pathlib.Path(name).suffix].split(";")[0]:
            kinds.append(address)
        if headers.get("set-cookie"):
            cookies.add(address)
        for header, fine in HEADERS.items():
            if not fine((headers.get(header) or "").lower()):
                weak.add(header)
        # How long a browser may keep it: an old page could still name what is gone, or hold what was taken back.
        if not kept_as_it_may_be(name, (headers.get("cache-control") or "").lower()):
            weak.add("cache-control")
    # Nor may anybody keep the answer that a script is not there: it may only not be there yet.
    status, headers, _ = ask(f"{base}/_astro/nowhere-{os.urandom(6).hex()}.js")
    said = (headers.get("cache-control") or "").lower()
    if status != 404 or "max-age=0" not in said or "s-maxage" in said:
        weak.add("cache-control of a missing script")
    yield f"{len(pages)} addresses with the bytes that were built", "all", "all" if not wrong else f"not {', '.join(wrong[:5])}"
    yield "each with its own type", "all", "all" if not kinds else f"not {', '.join(kinds[:5])}"
    yield "headers that protect visitors", "all", "all" if not weak else f"not {', '.join(sorted(weak))}"
    yield "cookies", "none", "none" if not cookies else str(len(cookies))

    open_pages = [page for page in SIGN_IN if ask(base + page)[0] != 404]
    yield "sign-in pages", "none", "none" if not open_pages else ", ".join(open_pages)

    status, _, body = ask(f"{base}/nowhere-{os.urandom(6).hex()}/")
    yield "an address that does not exist", "404 and its page", "404 and its page" if (status, body) == (404, files["404.html"]) else f"HTTP {status}"
    folder = next((address for address in pages if address.endswith("/") and address != "/"), None)
    if folder:
        status, headers, _ = ask(base + folder[:-1])
        moved = status in (301, 302, 308) and urllib.parse.urljoin(base + folder[:-1], headers.get("location") or "") == base + folder
        yield "a page without its last slash", "moved there", "moved there" if moved else f"HTTP {status}"
    status, headers, _ = ask(f"http://{host}/")
    safe = status in (301, 302, 307, 308) and (headers.get("location") or "").startswith(base + "/")
    yield "a visit without TLS", "moved to TLS", "moved to TLS" if safe else f"HTTP {status}"
    if writes == "refused":
        status, _, _ = ask(base + "/", "POST")
        yield "something sent to it", "refused", "refused" if 400 <= status < 500 else f"HTTP {status}"
        return
    # Where a host cannot refuse, what is sent has to come to nothing: each method answered with exactly the bytes that were
    # built, and no cookie, as if it had been a GET. The pages are asked again on the next try, after these.
    wrong = []
    for address, name in (("/", "index.html"), (f"/{LIST}", LIST)):
        for method in IGNORED:
            status, headers, body = ask(base + address, method)
            if status != 200 or body != files[name] or headers.get("set-cookie"):
                wrong.append(f"{method} {address} HTTP {status}" + ("" if body == files[name] else ", other bytes") + (", a cookie" if headers.get("set-cookie") else ""))
    yield "something sent to it", "ignored", "ignored" if not wrong else "; ".join(wrong[:3])


def kept_as_it_may_be(name, value):
    """A file of _astro/ has its fingerprint in its name, so browsers keep it. Any other file they ask for again each time."""
    words = {word.strip() for word in value.split(",")}
    if name.startswith("_astro/"):
        return "immutable" in words and long_enough(value)
    return "max-age=0" in words and "immutable" not in words


def long_enough(value):
    found = re.search("max-age=([0-9]+)", value)
    return bool(found) and int(found.group(1)) >= 15_552_000


# What has to be in every answer, whichever cloud gives it.
HEADERS = {
    "referrer-policy": lambda value: value in ("no-referrer", "same-origin", "strict-origin", "strict-origin-when-cross-origin"),
    "strict-transport-security": long_enough,
    "x-content-type-options": lambda value: value == "nosniff",
    "x-frame-options": lambda value: value in ("deny", "sameorigin"),
}


# What each copy does with what is sent to it. Firebase Hosting has no setting that refuses a method: its configuration has
# headers, redirects, rewrites, trailing slashes and clean URLs, and names methods only for rewrites to a function or to Cloud
# Run, which would cost money (firebase.google.com/docs/hosting/full-config, read 4 Dec 2026). It answers them as a GET.
WRITES = {"aws": "refused", "azure": "refused", "gcp": "ignored"}
IGNORED = ("POST", "PUT", "PATCH", "DELETE")


def check_public(host, files, ask, sleep, tries=40, writes="refused"):
    """Asks until everything is as it should be, because a new version takes a while to be everywhere. Each try after the first
    waits 15 seconds, so a check that never passes keeps the step for about ten minutes before it fails."""
    for left in reversed(range(tries)):
        found = list(look_like_visitors(host, files, ask, writes))
        if left == 0 or all(wanted == got for _, wanted, got in found):
            break
        sleep(15)
    for what, wanted, got in found:
        print(f"ok   {what}: {got}" if got == wanted else f"FAIL {what}: {got}, should be {wanted}", flush=True)
    if any(wanted != got for _, wanted, got in found):
        raise Stop("What visitors get is not what was built.")


# Terraform


class Terraform:
    """Runs in an environment that holds only what Terraform needs."""

    def __init__(self, cloud, env, run, work, secret):
        self.folder, self.work, self.run, self.secret, self.cloud = SITE / "infra" / cloud, work, run, secret, cloud
        tools = work / "tools"
        if call(run, ["bash", str(SCRIPTS / "install-terraform.sh"), str(tools)], {"PATH": env["PATH"], "HOME": str(work)}, timeout=300).returncode:
            raise Stop("Terraform could not be installed.")
        self.env = env | {"PATH": f"{tools}:{env['PATH']}", "TF_DATA_DIR": str(work / "data"), "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1"}

    def __call__(self, *arguments):
        done = call(self.run, ["terraform", f"-chdir={self.folder}", *arguments], self.env, timeout=2400)
        if done.returncode:
            raise Stop("\n".join([f"Terraform {arguments[0]} failed.", *harmless(done.stderr + done.stdout)]))
        return done.stdout

    def init(self, **backend):
        self("init", "-no-color", "-lockfile=readonly", *(f"-backend-config={name}={value}" for name, value in backend.items()))

    def init_without_state(self):
        """For a look before there is a state. Azure's backend would write an empty one, so this copy of the stack uses none."""
        self.folder = shutil.copytree(self.folder, self.work / "stack", ignore=shutil.ignore_patterns(".terraform"))
        (self.folder / "local_override.tf").write_text('terraform {\n  backend "local" {}\n}\n', encoding="utf-8")
        self.init()

    def known(self):
        """What the state holds about each resource, by its address."""
        state = json.loads(self("show", "-json") or "{}")
        return {resource["address"]: resource["values"] for resource in state.get("values", {}).get("root_module", {}).get("resources", [])}

    def plan(self, lock, **variables):
        self.env |= {f"TF_VAR_{name}": value if isinstance(value, str) else json.dumps(value) for name, value in variables.items()}
        file = str(self.work / "tfplan")
        self("plan", "-no-color", f"-out={file}", "-lock-timeout=60s" if lock else "-lock=false")
        plan = json.loads(self("show", "-json", file))
        print("The stack:")
        for line in changes(plan, STACK[self.cloud]):
            print(f"     {line}", flush=True)
        return plan

    def mark(self, plan, files, there, env, *also):
        """Stands for exactly this step: from what is there now to this plan and these files, in this attempt of this run."""
        run = [env[name] for name in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")]
        wanted = [[address, change["actions"], change.get("before"), change.get("after"), change.get("after_unknown")] for address, change in moves(plan)]
        text = json.dumps([run, self.cloud, wanted, there, digest(files), hashlib.sha256(SETTINGS.read_bytes()).hexdigest(), *also], sort_keys=True)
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
    """Whether a part of it is not known before the change is made."""
    parts = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return value is True or any(map(unknown_in, parts))


def touched(change):
    """The names of what changes, with the new values, and the names of which a part is not known yet."""
    before, after, unknown = change.get("before") or {}, change.get("after") or {}, change.get("after_unknown") or {}
    later = sorted(name for name, value in unknown.items() if unknown_in(value))
    return {name: after.get(name) for name in {*before, *after} if before.get(name) != after.get(name) or name in later}, later


def changes(plan, stack):
    """What the plan would do, in words. Stops if that is more than adding to this stack or adjusting it."""
    if plan.get("errored") or plan.get("complete") is False:
        raise Stop("The plan is not complete.")
    if set(plan) - PARTS or any(change["actions"] != ["no-op"] for change in plan.get("output_changes", {}).values()):
        raise Stop("The plan has a part that nobody would be shown.")
    lines = []
    for address, change in moves(plan):
        if address not in stack:
            raise Stop("The plan has something in it that is not part of the site.")
        if change["actions"] not in (["create"], ["update"]):
            raise Stop(f"{address} would be deleted or replaced. A deploy never does that.")
        known, later = touched(change)
        names = [", ".join(sorted(set(known) - set(later))), "then also " + ", ".join(later) if later else ""]
        detail = ": " + ", ".join(filter(None, names)) if change["actions"] == ["update"] else ""
        lines.append(f"{change['actions'][0]} {address}{detail}")
    return lines or ["nothing to change"]


# AWS


class Refused(Stop):
    pass


# The site's own identity, of the environment site (bootstrap/site.json), may change what exists and nothing more: of a plan,
# only the code of these. Everything else is for cloud-labs' apply identity, in production, after a person's approval.
SITE_CHANGES = {"aws": ("aws_cloudfront_function.edge", "aws_cloudfront_function.headers"), "azure": ()}


def beyond_the_site(plan, cloud):
    """The addresses in the plan that the site's own identity may not carry out."""
    return [address for address, change in moves(plan)
            if change["actions"] != ["update"] or address not in SITE_CHANGES[cloud] or {"tags", "tags_all"} & set(touched(change)[0])]


def only_production(what, token, applying):
    """Says that a plan needs production, and stops a deploy as the site before the cloud refuses it halfway."""
    if not what:
        return
    if applying and subject_of(token) == SUBJECT["apply"]:
        raise Stop(f"The site's own identity may not do this: {', '.join(what)}. Start this workflow by hand with as-production ticked.")
    print(f"Only production may do this, after an approval, and not the site's own identity: {', '.join(what)}.", flush=True)


def sign_in_to_aws(token, env, run, work):
    bare = {"PATH": env["PATH"], "HOME": str(work), "AWS_CLI_ERROR_FORMAT": "enhanced", "AWS_EC2_METADATA_DISABLED": "true", "AWS_PAGER": ""}
    file = work / "token"
    file.write_text(token, encoding="utf-8")

    def aws(*arguments, region="eu-west-2", keys=bare):
        done = call(run, ["aws", *arguments, "--region", region, "--output", "json"], keys, timeout=1200)
        if done.returncode:
            found = re.search(r"An error occurred \(([A-Za-z][A-Za-z0-9._]{1,63})\)", done.stderr)
            raise Refused(f"AWS refused {' '.join(arguments[:2])}: {found.group(1) if found else 'no error code'}.")
        return json.loads(done.stdout or "{}")

    role = ["--role-arn", env["AWS_ROLE_ARN"], "--role-session-name", "deploy-site"]
    try:
        answered = aws("sts", "assume-role-with-web-identity", *role, "--web-identity-token", f"file://{file}")["Credentials"]
    finally:
        file.unlink()
    keys = bare | {"AWS_ACCESS_KEY_ID": answered["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": answered["SecretAccessKey"], "AWS_SESSION_TOKEN": answered["SessionToken"]}
    return keys, lambda *arguments, **options: aws(*arguments, keys=keys, **options)


def on_free_plan(aws, distribution):
    """Whether AWS bills this distribution by the plan that has no overage charges."""
    try:
        plans = aws("pricing-plan-manager", "list-subscriptions", region="us-east-1").get("subscriptionSummaries", [])
    except Refused as problem:
        # A wrong no would switch the site off, and a wrong yes could cost money.
        raise Stop(f"{problem} Without that answer nothing is done. See the first deploy to AWS in site/README.md.") from None
    for plan in plans:
        if distribution and any(name.endswith(f":distribution/{distribution}") for name in plan["resourceArns"]):
            if plan["planTier"] != "FREE":
                raise Stop("The distribution is on a plan that costs money. Nothing is done until a person has looked at that.")
            if plan["status"] != "ACTIVE":
                raise Stop("The free plan is not active yet. Run this again in a few minutes.")
            return True
    return False


def place_on_aws(known):
    """The bucket, the distribution and its host, if they exist. Stops if the state holds names that this stack cannot have given."""
    bucket, distribution = known.get("aws_s3_bucket.site", {}), known.get("aws_cloudfront_distribution.site", {})
    place = bucket.get("bucket"), distribution.get("id"), distribution.get("domain_name")
    forms = r"cloud-labs-site-[0-9a-f]{26}", "[A-Z0-9]{8,20}", r"[a-z0-9]{8,20}\.cloudfront\.net"
    if any(value and not re.fullmatch(form, value) for value, form in zip(place, forms)):
        raise Stop("The state names something that is not part of the site.")
    return place


# The copy's own name and the front door, as site/infra/aws/main.tf names them, and the certificate of each with its names (the
# first is its domain_name). The records that ACM asks for are public (anyone can ask the DNS for them), so they are printed, in
# the form of the dns stack's variable DNS_PROOFS: by their name under the domain.
NAME_ON_AWS = "aws.oplf.dev"
FRONT_DOOR = "oplf.dev"
CERTIFICATES = {
    "aws_acm_certificate.site": (NAME_ON_AWS,),
    "aws_acm_certificate.front": (FRONT_DOOR, NAME_ON_AWS),
}
ACM_VALUE = re.compile(r"(_[0-9a-f]{16,64}\.[a-z0-9]{4,40}\.acm-validations\.aws)\.?")


def certificate_on_aws(known, address):
    """What the state says of one certificate: served, or the records that ACM still waits for."""
    names = CERTIFICATES[address]
    said, them = " and ".join(names), "the name" if len(names) == 1 else "both names"
    certificate = known.get(address)
    if not certificate:
        return f"{said}: there is no certificate yet."
    status = certificate.get("status")
    if status == "ISSUED":
        aliases = known.get("aws_cloudfront_distribution.site", {}).get("aliases") or []
        if set(names) <= set(aliases):
            return f"{said}: ACM's certificate is issued, and the distribution answers for {them}."
        return f"{said}: ACM's certificate is issued. The next deploy gives {them} to the distribution."
    if status != "PENDING_VALIDATION":
        raise Stop(f"{said}: ACM's certificate is {status if re.fullmatch('[A-Z_]{1,40}', str(status)) else 'in an unknown state'}. A person looks at it.")
    proofs, asked = {}, []
    for option in certificate.get("domain_validation_options") or []:
        name = option.get("domain_name")
        if name not in names:
            raise Stop(f"{said}: the record that ACM asks for is not of the form expected.")
        record = re.fullmatch(rf"(_[0-9a-f]{{16,64}})\.{re.escape(name)}\.?", option.get("resource_record_name") or "")
        value = ACM_VALUE.fullmatch(option.get("resource_record_value") or "")
        if option.get("resource_record_type") != "CNAME" or not record or not value:
            raise Stop(f"{said}: the record that ACM asks for is not of the form expected.")
        under = name.removesuffix(FRONT_DOOR).removesuffix(".")
        proofs[f"{record.group(1)}.{under}" if under else record.group(1)] = {"type": "CNAME", "content": value.group(1)}
        asked.append(name)
    if sorted(asked) != sorted(names) or len(proofs) != len(names):
        raise Stop(f"{said}: ACM does not ask for exactly one record for each name.")
    records = "its record" if len(names) == 1 else "its records"
    return f"{said}: ACM waits for {records}. In the dns stack's DNS_PROOFS: {json.dumps(proofs, sort_keys=True)}"


def names_on_aws(known):
    """A line for each certificate. Once the front door's serves both names, the first one is no longer looked at: nothing uses
    it, so ACM stops renewing it, and its end must not make the deploy red."""
    aliases = known.get("aws_cloudfront_distribution.site", {}).get("aliases") or []
    front = known.get("aws_acm_certificate.front") or {}
    moved = front.get("status") == "ISSUED" and set(CERTIFICATES["aws_acm_certificate.front"]) <= set(aliases)
    lines = []
    for address in CERTIFICATES:
        if address == "aws_acm_certificate.site" and moved:
            lines.append(f"{NAME_ON_AWS}: served with the certificate of {FRONT_DOOR}. The first one is no longer used.")
        else:
            lines.append(certificate_on_aws(known, address))
    return "\n".join(lines)


def prepare_aws(token, env, run, work, files, lock):
    keys, aws = sign_in_to_aws(token, env, run, work)
    # A look and its apply have to come to the same mark, so nothing is part of it that differs between their identities.
    terraform = Terraform("aws", keys, run, work, env["AWS_ACCOUNT_ID"] + env["AWS_STATE_BUCKET"])
    terraform.init(bucket=env["AWS_STATE_BUCKET"])
    bucket, distribution, _ = place_on_aws(terraform.known())
    on_plan = on_free_plan(aws, distribution)
    print(f"The distribution {'is' if on_plan else 'is not'} on the free plan.")
    plan = terraform.plan(lock, account_id=env["AWS_ACCOUNT_ID"], addresses=sorted(addresses(files)), on_free_plan=on_plan)
    only_production(beyond_the_site(plan, "aws"), token, lock)
    there = stored(aws, bucket) if bucket else {}
    print(*difference(files, there), sep="\n", flush=True)
    return aws, terraform, on_plan, settled(plan, files, there), terraform.mark(plan, files, there, env)


def stored(aws, bucket):
    return {item["Key"]: item["ETag"].strip('"') for item in aws("s3api", "list-objects-v2", "--bucket", bucket).get("Contents") or []}


def look_aws(token, env, run, send, ask, work, files):
    return prepare_aws(token, env, run, work, files, lock=False)[-2:]


def apply_aws(token, env, run, send, ask, sleep, work, files, folder, agreed):
    aws, terraform, on_plan, _, mark = prepare_aws(token, env, run, work, files, lock=True)
    agreed(mark)
    terraform.apply()
    known = terraform.known()
    bucket, distribution, host = place_on_aws(known)
    for name in sorted(files):
        kept = NEVER_KEPT if name == "404.html" else KEEP if name.startswith("_astro/") else ALWAYS_ASK
        aws("s3api", "put-object", "--bucket", bucket, "--key", name, "--body", str(folder / name), "--content-type", TYPES[pathlib.Path(name).suffix], "--cache-control", kept)
    gone = sorted(set(stored(aws, bucket)) - set(files))
    for name in gone:
        aws("s3api", "delete-object", "--bucket", bucket, "--key", name)
    print(f"{len(files)} files are there, {len(gone)} were removed.", flush=True)
    if not on_plan:
        print("The distribution is off until it is on the free plan, so nothing is public yet. See site/README.md.")
        print(names_on_aws(known), flush=True)
        return
    made = aws("cloudfront", "create-invalidation", "--distribution-id", distribution, "--paths", "/*")["Invalidation"]["Id"]
    aws("cloudfront", "wait", "invalidation-completed", "--distribution-id", distribution, "--id", made)
    print(f"https://{host}/")
    check_public(host, files, ask, sleep, writes=WRITES["aws"])
    # Last, so that a certificate that needs a person never holds up the pages or their check: then it is red here.
    print(names_on_aws(known), flush=True)
    # The copy's own name, once the distribution answers for it: from this copy, and not out of anyone's cache of another. A name
    # that does not is red, but only after the front door has been asked too, which nothing on AWS asks again.
    held = None
    if NAME_ON_AWS in (known.get("aws_cloudfront_distribution.site", {}).get("aliases") or []):
        try:
            print(copy_by_name(NAME_ON_AWS, "aws", files, ask, sleep), flush=True)
        except Stop as stopped:
            held = stopped
    try:
        print(front_door(files, ask, sleep), flush=True)
    except Stop as door:
        if held:
            raise Stop(f"{held} {door}") from None
        raise
    if held:
        raise held


# The front door: the domain itself, which Cloudflare sends on to the copies. The site's domain.json says front only once a
# person has set it, after the domain answers (dns/names.json describing a front door is needed for that, and not enough: a test
# keeps to it); before, it is said that it was not asked, and the claim front-door-survives stays to come. Azure's copy is deployed before AWS's, so once AWS's is, both carry this build, and either
# may answer. Google's live step, the last of the run, asks it again: a run in which AWS's deploy could not run still asks it.
# Each answer has to say which copy it is (x-copy), and the line names them. Asked last, as a visitor: it never holds up the copies, and if it is not what was built, this step is red. No line
# here is of the form of the copies' checks ("ok", "FAIL", an address alone), which the importer reads as the copy's own.
DOMAIN = SITE / "packages" / "core" / "data" / "domain.json"


def front_door(files, ask, sleep, tries=40, domain_file=DOMAIN):
    names = json.loads(domain_file.read_text())
    domain = names["domain"]
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain):
        raise Stop("domain.json gives a domain that is not a host name.")
    if names.get("front") is not True:
        return f"{domain}: not the front door yet, so it is not asked."
    for left in reversed(range(tries)):
        wrong, copies = [], []
        for address, name in (("/files.txt", LIST), ("/", "index.html")):
            status, headers, body = ask(f"https://{domain}{address}")
            if status != 200 or body != files[name]:
                wrong.append(f"{address} HTTP {status}" + ("" if status != 200 or body == files[name] else ", other bytes"))
            if headers.get("set-cookie"):
                wrong.append(f"{address} sets a cookie")
            if not long_enough((headers.get("strict-transport-security") or "").lower()):
                wrong.append(f"{address} without HSTS for a year")
            copy = which_copy(headers) if status else None
            if status and not copy:
                wrong.append(f"{address} does not say which copy it is")
            copies.append(copy)
        if not wrong or left == 0:
            break
        sleep(15)
    if wrong:
        raise Stop(f"{domain} does not serve what was built: {'; '.join(dict.fromkeys(wrong))}.")
    return f"{domain}: the same files.txt and home page as were built, no cookie, HSTS for a year, from the copy on {' and '.join(dict.fromkeys(copies))}."


def which_copy(headers):
    """The copy that answered, as its own header x-copy says: one of the copies, or None. The clouds' own headers tell AWS apart
    alone, so the site sends one of its own on every copy (deploy/staticwebapp.config.json, deploy/hosting.json, infra/aws/headers.js)."""
    said = (headers.get("x-copy") or "").strip()
    return said if said in WRITES else None


def copy_by_name(name, cloud, files, ask, sleep, tries=40):
    """A copy's own name under the domain, asked as a visitor once its cloud says it serves it: the list of files that was
    built, from that copy and no other. Waits like the other checks, then is red."""
    for left in reversed(range(tries)):
        status, headers, body = ask(f"https://{name}/{LIST}")
        wrong = [] if status == 200 and body == files[LIST] else [f"HTTP {status}" + (", other bytes" if status == 200 else "")]
        copy = which_copy(headers) if status else None
        if status and copy != cloud:
            wrong.append(f"x-copy says {copy}" if copy else "no x-copy")
        if not wrong or left == 0:
            break
        sleep(15)
    if wrong:
        raise Stop(f"{name} does not answer as the copy on {cloud}: {'; '.join(wrong)}.")
    return f"{name}: the same files.txt as was built, from the copy on {cloud}."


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


def has_state(token, env, send):
    """Whether there is a state with something in it. Terraform takes an empty file for none."""
    key = sign_in_to_azure(token, env, send, "https://storage.azure.com")
    url = f"https://{env['AZURE_STATE_ACCOUNT']}.blob.core.windows.net/{AZURE_STATE}"
    status, headers, _ = send("HEAD", url, {"Authorization": f"Bearer {key}", "x-ms-version": "2023-11-03"})
    if status == 404 and headers.get("x-ms-error-code") == "BlobNotFound":
        return False
    if status != 200:
        raise Refused(f"Azure refused to say whether there is a state: HTTP {status}.")
    return headers.get("Content-Length") != "0"


class Azure:
    """Signs in with GitHub's token. Its answers are never printed."""

    def __init__(self, token, env, send):
        self.key, self.env, self.send = sign_in_to_azure(token, env, send), env, send

    def __call__(self, method, path, version, body=None, what=""):
        url = f"https://management.azure.com/subscriptions/{self.env['AZURE_SUBSCRIPTION_ID']}/{path}?api-version={version}"
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        status, _, answered = self.send(method, url, headers, None if body is None else json.dumps(body).encode())
        if not 200 <= status < 300:
            raise Refused(f"Azure refused to {what}: HTTP {status}.")
        return json.loads(answered or b"{}")

    def raw(self, method, path, version, body=None):
        """The same, for an answer that is not an error: what Azure said, and how."""
        url = f"https://management.azure.com/subscriptions/{self.env['AZURE_SUBSCRIPTION_ID']}/{path}?api-version={version}"
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        return self.send(method, url, headers, None if body is None else json.dumps(body).encode())[::2]

    def registered(self):
        return self("GET", "providers/Microsoft.Web", "2021-04-01", what="say whether static sites are turned on")["registrationState"] == "Registered"


def host_on_azure(known):
    host = (known.get("azapi_resource.site", {}).get("output") or {}).get("host")
    if host and not re.fullmatch(r"[a-z0-9-]{1,60}\.(?:[0-9]+\.)?azurestaticapps\.net", host):
        raise Stop("The state names something that is not part of the site.")
    return host


def patiently(ask, sleep):
    """ask(), for the visits that find out what is live: one bad answer is not a missing file. Asked again, about a minute for
    all of them (patient.py); visit() gives 0 for no answer. What still fails after that counts as different, as before, so that
    a deploy can repair a site that is down. Not for the checks that already ask until they are content."""
    patience = patient.Patience(sleep=sleep)
    def once(question):
        said = ask(*question)
        return patient.answer(said[1], *said)

    return lambda *question: patience(lambda: once(question), lambda answer: answer[0] or 503)


def served(host, files, ask):
    """The MD5 of what visitors get now, by name. Azure has no list of its own, so the one that is served with the site is used."""
    there, (status, _, body) = {}, ask(f"https://{host}/{LIST}")
    listed = re.findall(rf"(?m)^[0-9a-f]{{64}}  ({NAME})$", body.decode("utf-8", "replace")) if status == 200 else []
    wanted = {name: address for address, name in addresses(dict.fromkeys([*listed, *files])).items()}
    for name, address in wanted.items():
        status, _, body = ask(f"https://{host}{address}")
        if status == 200:
            there[name] = hashlib.md5(body, usedforsecurity=False).hexdigest()
    status, _, body = ask(f"https://{host}/nowhere/")
    return there | {"404.html": hashlib.md5(body, usedforsecurity=False).hexdigest()} if there else {}


# The copy's own name under the owner's domain, as the dns stack makes it (dns/names.json), beside its azurestaticapps.net
# address, which stays. The deploy adds the name to the static web app with TXT validation, and only prints what the zone then
# needs: the TXT at _dnsauth.<name> (DNS_PROOFS), and, once Azure says the name is Ready, the CNAME to the site's host
# (DNS_COPIES). The dns stack makes both (dns/README.md); its look allows a copy's name only once the copy answers for it.
# The deploy never waits on Azure's long operation for the name (it ends only when the TXT is there), never adds the name a
# second time, and never deletes it.
def azure_name():
    """azure.<domain>, and the proof's name under the domain, from names.json."""
    names = json.loads(DNS_NAMES.read_text())
    label = names["copies"]["azure"]["name"]
    name = f"{label}.{names['domain']}"
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", name):
        raise Stop("dns/names.json gives the copy on Azure a name that is not a host name.")
    return name, f"_dnsauth.{label}"


def name_on_azure(azure, host, sleep, tries=12):
    """Adds the name to the site, unless it is there, and says how far it is and what the zone needs."""
    name, proof = azure_name()
    path = f"{AZURE_SITE}/customDomains/{name}"
    status, body = azure.raw("GET", path, "2024-11-01")
    if status == 404:
        status, _ = azure.raw("PUT", path, "2024-11-01", {"properties": {"validationMethod": "dns-txt-token"}})
        if status not in (200, 201, 202):
            raise Refused(f"Azure refused to add {name} to the site: HTTP {status}.")
        print(f"{name} was added to the site.", flush=True)
        # Azure makes the token within seconds; the operation itself ends only once the TXT is there, and is not waited for.
        for left in reversed(range(tries)):
            status, body = azure.raw("GET", path, "2024-11-01")
            if 200 <= status < 300 and (read_name(body).get("properties") or {}).get("validationToken") or left == 0:
                break
            sleep(5)
    if not 200 <= status < 300:
        # The site itself is live by now; only the name is not known.
        raise Refused(f"Azure refused to say how {name} stands: HTTP {status}. The site is live; the next deploy asks again.")
    properties = read_name(body).get("properties") or {}
    state, token = str(properties.get("status") or "unknown"), str(properties.get("validationToken") or "")
    if not re.fullmatch(r"[A-Za-z]{1,40}", state) or token and not re.fullmatch(SHOWN_RECORDS["TXT"], token):
        raise Stop("Azure says something of the name that is not a state or a token.")
    print(f"{name}: {state}.", flush=True)
    if state == "Ready":
        print(f"For DNS_COPIES: {json.dumps({'azure': host})}")
    elif state == "Failed":
        print(f"Azure gave up on {name}. A person deletes it in the portal (cloud-labs-site, Custom domains); the next deploy adds it again, with a new TXT.")
    elif state == "Unhealthy":
        print(f"Azure had {name} and says it is unhealthy: the CNAME in DNS_COPIES must point at {host}, and the TXT stay in DNS_PROOFS.")
    elif state in ("RetrievingValidationToken", "Validating", "Adding"):
        if token:
            print(f"For DNS_PROOFS: {json.dumps({proof: {'type': 'TXT', 'content': token}}, sort_keys=True)}")
        else:
            print("Azure has not given the TXT yet; the next deploy prints it.")
    return state


def read_name(body):
    """What Azure says of the name, as an object, or a stop."""
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise Stop("Azure says something of the name that is not an object.")
    return data


def prepare_azure(token, env, run, send, ask, work, files, lock):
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
    terraform = Terraform("azure", own, run, work, env["AZURE_SUBSCRIPTION_ID"] + env["AZURE_STATE_ACCOUNT"])
    if lock or has_state(token, env, send):
        terraform.init(storage_account_name=env["AZURE_STATE_ACCOUNT"])
    else:
        terraform.init_without_state()
    host = host_on_azure(terraform.known())
    plan = terraform.plan(lock, subscription_id=env["AZURE_SUBSCRIPTION_ID"])
    # Whoever looks may not ask for this, because it is a setting of the subscription. Where the site exists, it is on.
    off = not azure.registered() if lock else any(change["actions"] == ["create"] for _, change in moves(plan))
    if off:
        print("     turn on static sites (Microsoft.Web) in the subscription" + ("" if lock else ", if they are off"))
    only_production(beyond_the_site(plan, "azure") + (["the registration of Microsoft.Web"] if off else []), token, lock)
    there = served(host, files, ask) if host else {}
    print(*difference(files, there), sep="\n")
    print(f"The settings: {SETTINGS.name}, {hashlib.sha256(SETTINGS.read_bytes()).hexdigest()}", flush=True)
    print(f"The deploy also has the site answer as {azure_name()[0]}, beside its azurestaticapps.net address, unless it does already.", flush=True)
    return azure, terraform, settled(plan, files, there), terraform.mark(plan, files, there, env, azure_name())


def look_azure(token, env, run, send, ask, work, files):
    return prepare_azure(token, env, run, send, ask, work, files, lock=False)[-2:]


def apply_azure(token, env, run, send, ask, sleep, work, files, folder, agreed):
    azure, terraform, _, mark = prepare_azure(token, env, run, send, patiently(ask, sleep), work, files, lock=True)
    agreed(mark)
    if not azure.registered():
        azure("POST", "providers/Microsoft.Web/register", "2021-04-01", what="turn on static sites")
        for _ in range(40):
            if azure.registered():
                break
            sleep(15)
        else:
            raise Stop("Azure has not turned on static sites yet. Run this again later.")
    terraform.apply()
    host = host_on_azure(terraform.known())

    client = work / "StaticSitesClient"
    status, _, body = send("GET", CLIENT)
    if status != 200 or hashlib.sha256(body).hexdigest() != CLIENT_SHA256:
        raise Stop("Microsoft's upload client is not the one that was checked.")
    client.write_bytes(body)
    client.chmod(0o700)

    key = azure("POST", f"{AZURE_SITE}/listSecrets", "2024-11-01", what="give the key for uploads")["properties"]["apiKey"]
    print(f"::add-mask::{key}", flush=True)
    try:
        own = {
            "PATH": env["PATH"],
            "HOME": str(work),
            "DEPLOYMENT_ACTION": "upload",
            "DEPLOYMENT_PROVIDER": "SwaCli",
            "DEPLOYMENT_TOKEN": key,
            "REPOSITORY_BASE": str(folder.parent),
            "APP_LOCATION": str(folder),
            "CONFIG_FILE_LOCATION": str(SETTINGS.parent),
            "SKIP_APP_BUILD": "true",
            "SKIP_API_BUILD": "true",
            "VERBOSE": "false",
        }
        done = call(run, [str(client)], own, cwd=work, timeout=900)
        if done.returncode:
            raise Stop("\n".join(["The upload failed.", *harmless(done.stderr + done.stdout)]))
        print(f"{len(files)} files were uploaded.", flush=True)
    finally:
        # The key was used once, and it is of no use to anyone from here on.
        azure("POST", f"{AZURE_SITE}/resetapikey", "2024-11-01", {"properties": {"shouldUpdateRepository": False}}, what="replace the key for uploads")
    print(f"https://{host}/")
    check_public(host, files, ask, sleep, writes=WRITES["azure"])
    name_on_azure(azure, host, sleep)


# Google


# What Firebase Hosting is told about headers. It is part of what a deploy changes.
HOSTING = SITE / "deploy" / "hosting.json"
# The site's own name on Firebase: the first of these that is free. Never the project's default site, whose name is the
# project's id, which is kept out of public logs and pages.
GCP_SITES = ("oplf-cloud-labs", "oplf-svg-cloud-labs")
# A new version on Google goes first to a channel of its own that ends after a day. The live channel takes exactly that
# version afterwards, in a step of its own, once the channel has answered with exactly this run's files.
CHANNEL, CHANNEL_TTL = "preview", "86400s"
LIVE = "live"
# The live channel's address: the site's own name on Firebase's domain, never a channel's (name--channel-hash).
GCP_HOST = r"[a-z0-9]+(?:-[a-z0-9]+)*\.web\.app"
FIREBASE = "https://firebasehosting.googleapis.com/v1beta1"
UPLOADS = "https://upload-firebasehosting.googleapis.com/upload/"
SCOPE = "https://www.googleapis.com/auth/cloud-platform"
# What the look and the deploy on Google need, and no more. The look signs in nowhere: only the deploy's identity may do
# anything in the site's project.
# The copy's own name under the owner's domain, as the dns stack makes it (dns/names.json). The live step adds it to the site,
# so that Firebase serves it with its own certificate; the web.app address stays. Firebase then asks for records in the zone: the
# CNAME at the site's web.app host, which is also its proof that the name is the owner's, and it may ask for a TXT of its
# certificate's challenge. The deploy only prints them; the dns stack makes them, as DNS_COPIES and DNS_PROOFS (dns/README.md).
DNS_NAMES = SITE.parent / "dns" / "names.json"


def gcp_name():
    """gcp.<domain>, from names.json."""
    names = json.loads(DNS_NAMES.read_text())
    name = f"{names['copies']['gcp']['name']}.{names['domain']}"
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", name):
        raise Stop("dns/names.json gives the copy on Google a name that is not a host name.")
    return name


# What may be printed of a record that Firebase asks for: public by design, since anyone can ask the DNS for it once it is there.
SHOWN_RECORDS = {"A": r"(?:\d{1,3}\.){3}\d{1,3}", "TXT": r"[A-Za-z0-9_=.:/+-]{1,200}", "CNAME": r"[a-z0-9_.-]{1,253}"}


def records(domain, name):
    """The records that Firebase wants for the name, as (host, type, value), once each and only those under the name."""
    sets = [*((domain.get("requiredDnsUpdates") or {}).get("desired") or []),
            *((((domain.get("cert") or {}).get("verification") or {}).get("dns") or {}).get("desired") or [])]
    found = []
    for one in sets:
        for record in (one.get("records") or []) if isinstance(one, dict) else []:
            host, kind = str(record.get("domainName", "")).rstrip("."), str(record.get("type", ""))
            value = str(record.get("rdata", "")).strip('"').rstrip(".") if kind != "A" else str(record.get("rdata", ""))
            if record.get("requiredAction") == "REMOVE":
                continue
            if not (host == name or host.endswith("." + name)) or kind not in SHOWN_RECORDS or not re.fullmatch(SHOWN_RECORDS[kind], value):
                raise Stop("Firebase asks for a record of another form than a proof or an address under the copy's name.")
            if (host, kind, value) not in found:
                found.append((host, kind, value))
    return found


def own_name(google, project, site, name, sleep, tries=12):
    """Adds the name to the site, unless it is there, and says what Firebase wants in the zone and how far it is."""
    path = f"projects/{project}/sites/{site}/customDomains/{name}"
    status, _, body = google.raw("GET", path)
    if status == 404:
        google("POST", f"projects/{project}/sites/{site}/customDomains?customDomainId={name}", {}, what=f"add {name} to the site")
        print(f"{name} was added to the site.", flush=True)
        for _ in range(tries):
            status, _, body = google.raw("GET", path)
            if status != 404:
                break
            sleep(5)
    if not 200 <= status < 300:
        raise Refused(f"Google refused to say how {name} stands: {google_code(status, body)}.")
    domain = json.loads(body or b"{}")
    states = [str(domain.get(key) or "unknown") for key in ("ownershipState", "hostState")] + [str((domain.get("cert") or {}).get("state") or "unknown")]
    if not all(re.fullmatch(r"[A-Z_]{1,40}|unknown", state) for state in states):
        raise Stop("Firebase says something of the name that is not a state.")
    print(f"{name}: ownership {states[0]}, host {states[1]}, certificate {states[2]}.")
    wanted = records(domain, name)
    for host, kind, value in wanted:
        print(f"Firebase wants: {host} {kind} {value}")
    # Under the name, a proof (the certificate's challenge). At the name itself only the copy's record may stand, which the dns
    # stack makes as a CNAME at the site's web.app host (dns/names.json); Firebase takes that CNAME as its proof too, so it goes
    # in now, and the dns look allows it for a while before the name answers (dns/README.md).
    proofs = {host.removesuffix("." + name.partition(".")[2]): {"type": kind, "content": value} for host, kind, value in wanted if host != name and kind != "A"}
    copies = [value for host, kind, value in wanted if host == name and kind == "CNAME"]
    if proofs:
        print(f"For DNS_PROOFS: {json.dumps(proofs, sort_keys=True)}")
    if len(copies) == 1:
        print(f"For DNS_COPIES now, as it is also Firebase's proof: {json.dumps({'gcp': copies[0]})}")
    if len(copies) > 1:
        print(f"Firebase asks for {len(copies)} CNAMEs at {name}; the dns stack makes one, so a person decides which.")
    if any(host == name and kind != "CNAME" for host, kind, _ in wanted):
        print(f"Firebase also asks for a record at {name} itself that the dns stack does not make beside its CNAME.")
    return states

GCP_LOOK = ["GCP_WORKLOAD_IDENTITY_PROVIDER"]
GCP_APPLY = ["GCP_SITE_PROJECT_ID", "GCP_WORKLOAD_IDENTITY_PROVIDER"]


def google_code(status, body):
    """Google's code for an error, and nothing of its message."""
    try:
        error = json.loads(body)["error"]
        if isinstance(error, str):
            code = error
        else:
            reasons = [item.get("reason") for item in error.get("details", []) if isinstance(item, dict)]
            code = error.get("status") or next(filter(None, reasons), None)
    except (AttributeError, KeyError, TypeError, ValueError):
        code = None
    return code if isinstance(code, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{1,63}", code) else f"HTTP {status}"


def sign_in_to_google(token, env, send):
    """GitHub's token for Google's, which may only become site-deploy, then a token of site-deploy itself."""
    form = {
        "audience": f"//iam.googleapis.com/{env['GCP_WORKLOAD_IDENTITY_PROVIDER']}",
        "grantType": "urn:ietf:params:oauth:grant-type:token-exchange",
        "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token",
        "scope": SCOPE,
        "subjectToken": token,
        "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt",
    }
    status, _, body = send("POST", "https://sts.googleapis.com/v1/token", {"Content-Type": "application/json"}, json.dumps(form).encode())
    if status != 200:
        raise Refused(f"Google refused the sign-in: {google_code(status, body)}.")
    federated = json.loads(body)["access_token"]
    account = f"site-deploy@{env['GCP_SITE_PROJECT_ID']}.iam.gserviceaccount.com"
    url = f"https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{account}:generateAccessToken"
    # Long enough for a deploy, and no longer.
    asked = json.dumps({"scope": [SCOPE], "lifetime": "1800s"}).encode()
    status, _, body = send("POST", url, {"Authorization": f"Bearer {federated}", "Content-Type": "application/json"}, asked)
    if status != 200:
        raise Refused(f"Google refused to let the deploy act as site-deploy: {google_code(status, body)}.")
    return json.loads(body)["accessToken"]


class Google:
    """Firebase Hosting, as site-deploy. Its answers are never printed."""

    def __init__(self, key, send):
        self.key, self.send = key, send

    def raw(self, method, path, body=None):
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        return self.send(method, f"{FIREBASE}/{path}", headers, None if body is None else json.dumps(body).encode())

    def __call__(self, method, path, body=None, what=""):
        status, _, answered = self.raw(method, path, body)
        if not 200 <= status < 300:
            raise Refused(f"Google refused to {what}: {google_code(status, answered)}.")
        return json.loads(answered or b"{}")

    def upload(self, url, body):
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/octet-stream"}
        status, _, answered = self.send("POST", url, headers, body)
        if not 200 <= status < 300:
            raise Refused(f"Google refused a file: {google_code(status, answered)}.")


def found_site(google, project):
    """The site's name, if this project has one of GCP_SITES; else None."""
    listed = google("GET", f"projects/{project}/sites?pageSize=100", what="list the sites").get("sites") or []
    names = {str(site.get("name", "")).rpartition("/")[2] for site in listed if isinstance(site, dict)}
    for name in GCP_SITES:
        if name in names:
            print(f"The site: {name}.")
            return name
    return None


def own_site(google, project):
    """The site's name: one of GCP_SITES that this project has, or the first that can be made."""
    name = found_site(google, project)
    if name:
        return name
    for name in GCP_SITES:
        status, _, body = google.raw("POST", f"projects/{project}/sites?siteId={name}", {})
        if 200 <= status < 300:
            print(f"The site {name} was made.")
            return name
        code = google_code(status, body)
        if code != "ALREADY_EXISTS":
            raise Refused(f"Google refused to make the site: {code}.")
        print(f"The name {name} is someone else's.")
    raise Stop("Both names for the site are someone else's. A person chooses another in deploy.py.")


def upload_to_google(google, site, files, mark):
    """A new version with these files and these settings, finished, but not released anywhere yet."""
    packed = {name: gzip.compress(body, mtime=0) for name, body in files.items()}
    hashes = {"/" + name: hashlib.sha256(packed[name]).hexdigest() for name in sorted(files)}
    # The version carries the mark of this step, so that the live channel can only ever take a version of this run.
    asked = {"config": json.loads(HOSTING.read_text()), "labels": {"mark": mark[:32]}}
    version = google("POST", f"sites/{site}/versions", asked, what="make a version").get("name", "")
    if not re.fullmatch(rf"sites/{re.escape(site)}/versions/[A-Za-z0-9_-]{{1,64}}", version):
        raise Stop("Google named a version that is not one of this site.")
    answered = google("POST", f"{version}:populateFiles", {"files": hashes}, what="take the list of the files")
    url, needed = answered.get("uploadUrl") or "", set(answered.get("uploadRequiredHashes") or [])
    if needed - set(hashes.values()):
        raise Stop("Google asked for a file that is not part of the site.")
    if needed and not url.startswith(f"{UPLOADS}{version}/"):
        raise Stop("Google gave an address for uploads that is not of this version.")
    by_hash = {hashlib.sha256(body).hexdigest(): body for body in packed.values()}
    for wanted in sorted(needed):
        google.upload(f"{url}/{wanted}", by_hash[wanted])
    google("PATCH", f"{version}?updateMask=status", {"status": "FINALIZED"}, what="finish the version")
    print(f"{len(files)} files are in the version, {len(needed)} of them were uploaded.", flush=True)
    return version


def release_to_preview(google, site, version):
    """Puts the version on the preview channel, for one more day. Returns the channel's host."""
    status, _, body = google.raw("POST", f"sites/{site}/channels?channelId={CHANNEL}", {"ttl": CHANNEL_TTL})
    if not 200 <= status < 300:
        code = google_code(status, body)
        if code != "ALREADY_EXISTS":
            raise Refused(f"Google refused to open the channel: {code}.")
        google("PATCH", f"sites/{site}/channels/{CHANNEL}?updateMask=ttl", {"ttl": CHANNEL_TTL}, what="keep the channel for another day")
    google("POST", f"sites/{site}/channels/{CHANNEL}/releases?versionName={version}", {}, what="release the version on the channel")
    return preview_host(site, google("GET", f"sites/{site}/channels/{CHANNEL}", what="say where the channel is").get("url"))


def preview_host(site, url):
    """The preview channel's host, from the address that Google gives it. Stops if that is not of this site."""
    host = urllib.parse.urlsplit(url if isinstance(url, str) else "").netloc
    if not re.fullmatch(rf"{re.escape(site)}--{CHANNEL}-[a-z0-9]{{4,16}}\.web\.app", host):
        raise Stop("Google gave the channel an address that is not of this site.")
    return host


def to_live(google, site, files, mark, ask, sleep):
    """Puts the version that is on the preview channel on the live one, if it is this run's, holds exactly these files, and
    the channel answers a visitor with them on every page."""
    status, _, body = google.raw("GET", f"sites/{site}/channels/{CHANNEL}")
    if status == 404:
        raise Stop("The preview channel has ended, a day after its deploy. Run all jobs again.")
    if not 200 <= status < 300:
        raise Refused(f"Google refused to say what is on the preview channel: {google_code(status, body)}.")
    channel = json.loads(body or b"{}")
    version = (channel.get("release") or {}).get("version") or {}
    name = version.get("name") if isinstance(version.get("name"), str) else ""
    if not re.fullmatch(rf"sites/{re.escape(site)}/versions/[A-Za-z0-9_-]{{1,64}}", name):
        raise Stop("The preview channel shows no version of this site. Run all jobs again.")
    if version.get("status") != "FINALIZED" or (version.get("labels") or {}).get("mark") != mark[:32]:
        raise Stop("The preview channel shows a version of another deploy. Run all jobs again.")
    held, token = {}, ""
    while True:
        page = google("GET", f"{name}/files?pageSize=1000" + (f"&pageToken={urllib.parse.quote(token)}" if token else ""), what="list the version's files")
        for one in page.get("files") or []:
            held[str(one.get("path"))] = str(one.get("hash") or "").lower()
        token = page.get("nextPageToken") or ""
        if not token:
            break
    missing, extra, other, forms = differences(files, held)
    added = [path for path in extra if path in FIREBASE_ADDS]
    extra = [path for path in extra if path not in FIREBASE_ADDS]
    if missing or extra or other:
        raise Stop(f"The version on the preview channel holds other files than were looked at: {said(missing, 'missing')}, {said(extra, 'more')}, {said(other, 'with other bytes')}. Run all jobs again.")
    print(f"Firebase lists each file by the SHA-256 of {' or '.join(forms)}.", flush=True)
    if added:
        print(f"Set aside: {len(added)} of Firebase's own files, which it adds to every version ({', '.join(added)}).", flush=True)
    host = f"{site}.web.app"
    if not re.fullmatch(GCP_HOST, host):
        raise Stop("The site's name makes no address of the form that the pages know.")
    # What Google says that the version holds is not what a visitor gets: the channel itself is asked, with no person to look.
    preview = preview_host(site, channel.get("url"))
    print(f"Asked first: https://{preview}/", flush=True)
    check_public(preview, files, ask, sleep, writes=WRITES["gcp"])
    google("POST", f"sites/{site}/channels/{LIVE}/releases?versionName={name}", {}, what="release the version on the live channel")
    print(f"The version that was on the channel {CHANNEL} is live.", flush=True)
    return host


# Firebase Hosting adds these two files to every version by itself, at reserved addresses: the script and the settings that
# would set up its JavaScript SDK ("Load Firebase SDKs from reserved URLs", firebase.google.com/docs/hosting/reserved-urls).
# They are not part of the site, no page of it loads them, and a deploy cannot leave them out; the live step sets aside
# exactly these two, and nothing else under /__/ or anywhere. What the settings say is public by design: the project's web
# settings (its id among them), which every Hosting site serves there.
FIREBASE_ADDS = ("/__/firebase/init.js", "/__/firebase/init.json")
# Firebase keeps every address under /__/ for itself, so a file of the site there would never be served.
RESERVED = "__/"

# How Firebase may list a file's hash. populateFiles takes the SHA-256 of the packed (gzipped) bytes; the list's own description
# says only "the SHA256 content hash of the file". Either one stands for exactly the bytes that were built.
HASH_FORMS = {"the packed bytes": lambda body: gzip.compress(body, mtime=0), "the bytes as built": lambda body: body}


def differences(files, held):
    """What the listed files have that these do not: paths missing, paths more, paths with other bytes, and the hash forms seen."""
    built = {"/" + path: body for path, body in files.items()}
    missing = sorted(set(built) - set(held))
    extra = sorted(set(held) - set(built))
    other, forms = [], set()
    for path in sorted(set(built) & set(held)):
        found = [form for form, packed in HASH_FORMS.items() if hmac.compare_digest(hashlib.sha256(packed(built[path])).hexdigest(), held[path])]
        if found:
            forms.update(found)
        else:
            other.append(path)
    return missing, extra, other, [form for form in HASH_FORMS if form in forms]


def said(paths, what):
    """How many paths, and the first few by name. A path that Google names in another form than a file of the site is not printed."""
    shown = [path if re.fullmatch(f"/{NAME}", path) else "(a path of another form)" for path in paths[:5]]
    return f"{len(paths)} {what}" + (f" ({', '.join(shown)}{', …' if len(paths) > 5 else ''})" if paths else "")


def mark_on_google(files, env):
    """Stands for exactly this step: these files and these settings, in this attempt of this run. Nothing else is compared."""
    run = [env[name] for name in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")]
    text = json.dumps([run, "gcp", CHANNEL, digest(files), hashlib.sha256(HOSTING.read_bytes()).hexdigest(), gcp_name()], sort_keys=True)
    # It is public, so it depends on a value that is not.
    return hmac.new(env["GCP_WORKLOAD_IDENTITY_PROVIDER"].encode(), text.encode(), "sha256").hexdigest()


def look_gcp(token, env, run, send, ask, work, files):
    print(f"The files: {len(files)}, all to the channel {CHANNEL}, which ends after a day. The live channel takes them only in a step of its own, once that channel answers with exactly them.")
    print(f"The settings: {HOSTING.name}, {hashlib.sha256(HOSTING.read_bytes()).hexdigest()}", flush=True)
    print(f"The live step also has the site answer as {gcp_name()}, beside its web.app address.", flush=True)
    # The look signs in nowhere, so it asks what a visitor would: what the live channel serves, at the copy's own name. Only the
    # clock's look is decided by it; the mark does not hold it, because the deploy does not ask for it.
    there, other = live_on_google(gcp_name(), files, ask)
    print(*difference(files, there), sep="\n")
    print(f"The settings on the live channel: {'as ' + HOSTING.name + ' says' if not other else 'not as ' + HOSTING.name + ' says: ' + ', '.join(other)}.", flush=True)
    return same(files, there) and not other, mark_on_google(files, env)


def live_on_google(host, files, ask):
    """The MD5 of what visitors get now, by name, and which headers of hosting.json an answer did not come with."""
    answers = {}

    def kept(url):
        answers[url] = ask(url)
        return answers[url]

    there = served(host, files, kept)
    # Two rules, and each path is matched by one of them: everything but /_astro/, and /_astro/ (test_google.py holds that).
    pages, astro = (rule["headers"] for rule in json.loads(HOSTING.read_text())["headers"])
    other = set()
    for url, (status, headers, _) in answers.items():
        # Only where a file was given: Firebase sends a missing file of /_astro/ with the cache-control of the pages, not of
        # /_astro/, which would read as a setting that differs.
        if status == 200:
            rule = astro if urllib.parse.urlsplit(url).path.startswith("/_astro/") else pages
            other.update(name for name, value in rule.items() if headers.get(name) != value)
    return there, sorted(other)


def apply_gcp(token, env, run, send, ask, sleep, work, files, folder, agreed, live=False):
    mark = mark_on_google(files, env)
    agreed(mark)
    kept = sorted(path for path in files if path.startswith(RESERVED))
    if kept:
        raise Stop(f"Firebase keeps /__/ for its own files, and the site has {said(['/' + path for path in kept], 'there')}.")
    google = Google(sign_in_to_google(token, env, send), send)
    if live:
        site = found_site(google, env["GCP_SITE_PROJECT_ID"])
        if not site:
            raise Stop("There is no site on Google yet. Its deploy to the preview channel makes it.")
        host = to_live(google, site, files, mark, ask, sleep)
    else:
        site = own_site(google, env["GCP_SITE_PROJECT_ID"])
        version = upload_to_google(google, site, files, mark)
        host = release_to_preview(google, site, version)
    print(f"https://{host}/")
    check_public(host, files, ask, sleep, writes=WRITES["gcp"])
    if live:
        states = own_name(google, env["GCP_SITE_PROJECT_ID"], site, gcp_name(), sleep)
        if states == ["OWNERSHIP_ACTIVE", "HOST_ACTIVE", "CERT_ACTIVE"]:
            print(copy_by_name(gcp_name(), "gcp", files, ask, sleep), flush=True)
        # Asked here too, the last step of the run: so a run in which AWS's deploy could not run still asks the front door.
        print(front_door(files, ask, sleep), flush=True)


LOOK = {"aws": look_aws, "azure": look_azure, "gcp": look_gcp}
APPLY = {"aws": apply_aws, "azure": apply_azure, "gcp": apply_gcp}
# The secrets each step needs.
NEEDED = {
    ("look", "aws"): CLOUDS["aws"][0],
    ("apply", "aws"): CLOUDS["aws"][0],
    ("look", "azure"): CLOUDS["azure"][0],
    ("apply", "azure"): CLOUDS["azure"][0],
    ("look", "gcp"): GCP_LOOK,
    ("apply", "gcp"): GCP_APPLY,
}


def sign_in_with_github(step, cloud, env, send):
    _, audience, _ = CLOUDS[cloud]
    if env.get("GITHUB_REPOSITORY") != f"{OWNER}/{REPO}":
        raise Stop("This is not the repo that the site is deployed from.")
    missing = [name for name in NEEDED[step, cloud] if not env.get(name)]
    if missing:
        raise Stop(f"Not set: {', '.join(missing)}.")
    if (step, cloud) == ("look", "gcp"):
        return None
    token = github_token(audience.format_map(env), env, send)
    # A deploy may also be the one that a person approves in production: the only one that may create, or change more than the
    # site's own identity (the look says when).
    if subject_of(token) not in (SUBJECT[step], *([SUBJECTS[REPO]["apply"]] if step == "apply" else [])):
        raise Stop(f"GitHub's subject is not this repo's {ENVIRONMENT[step]}.")
    return token


def main(argv=None, env=os.environ, run=subprocess.run, send=answer, ask=visit, fetch=get, sleep=time.sleep, folder=SITE / "out"):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=ENVIRONMENT)
    parser.add_argument("cloud", choices=LOOK)
    # Only Google has a channel that people see before the live one.
    parser.add_argument("channel", nargs="?", choices=[LIVE])
    args = parser.parse_args(argv)
    if args.channel and (args.step, args.cloud) != ("apply", "gcp"):
        parser.error("only apply gcp has a live channel of its own")
    try:
        files = read_site(folder)
        print(f"{len(files)} files, {digest(files)}", flush=True)
        if args.step == "apply":
            if not re.fullmatch("[0-9a-f]{64}", env.get("FINGERPRINT", "")):
                raise Stop("Nobody has looked at this yet.")
            # Only this cloud's own night: one cloud that cannot be reached holds back only its own deploys.
            problems = check_schedules(REPO, fetch, datetime.datetime.now(datetime.timezone.utc), args.cloud)
            if problems:
                raise Stop(f"Not deployed, because of the night run: {'; '.join(problems)}.")
            # No cloud can see GitHub's rules. One that is gone is noticed here, before there is a token.
            problems = check_environments(REPO, fetch)
            if problems:
                raise Stop(f"Not deployed, because of the rules on GitHub: {'; '.join(problems)}.")
            newest, this = (fetch(f"/repos/{OWNER}/{REPO}/commits?path=site&sha={at}&per_page=1") or [{}] for at in ("main", env["GITHUB_SHA"]))
            if not newest[0].get("sha") or newest[0]["sha"] != this[0].get("sha"):
                raise Stop("There is a newer version of the site on main. Start this workflow again from there.")
        token = sign_in_with_github(args.step, args.cloud, env, send)

        def agreed(mark):
            if not hmac.compare_digest(mark, env["FINGERPRINT"]):
                raise Stop("This is not what was looked at. Run all jobs again.")

        with tempfile.TemporaryDirectory(dir=env.get("RUNNER_TEMP")) as work:
            work = pathlib.Path(work)
            if args.step == "apply":
                APPLY[args.cloud](token, env, run, send, ask, sleep, work, files, folder, agreed, **({"live": True} if args.channel else {}))
            else:
                nothing_to_do, mark = LOOK[args.cloud](token, env, run, send, patiently(ask, sleep), work, files)
                if env.get("GITHUB_EVENT_NAME") == "schedule":
                    # Nobody deploys what the clock has started, so it gives no fingerprint. It only says whether all is well.
                    if not nothing_to_do:
                        raise Stop("What is live is not what main says: somebody has changed it, or a deploy has still to run.")
                    print("What is live is what main says.")
                else:
                    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                        # Not everything that a deploy sets can be seen here, so quiet.py decides what follows from `same`.
                        output.write(f"fingerprint={mark}\nsame={1 if nothing_to_do is True else 0}\n")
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
