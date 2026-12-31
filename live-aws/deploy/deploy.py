#!/usr/bin/env python3
"""Deploys the live feed's receiver to AWS, and switches it off and on.

  deploy.py look     says what would change, and changes nothing
  deploy.py apply    does that if it is still the same, then asks the receiver as a stranger, if it is on
  deploy.py stop     sets the function's concurrency to 0, as the automatic stop does
  deploy.py start    puts it back as live-aws/infra declares it, only while live-aws.json says on, and arms the automatic stop again

Runs in GitHub Actions on main, in the workflow live-aws (.github/workflows/live-aws.yml, a copy of
live-aws/deploy/workflow.yml). A look runs in the environment plan, as cloud-labs' role that can only look. The others run in the
environment live-aws, as the receiver's own role, which reaches the receiver's resources and nothing else. Since 30 December 2026
nobody approves them: apply starts by itself after a merge to main. Nothing here names or reaches another cloud. Job logs are
public, so it prints its own words, the names of resources, and short error codes.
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
import urllib.error
import urllib.request
import uuid
import zipfile

LIVE = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = LIVE.parent / "bootstrap" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from check_sign_in import CLOUDS, OWNER, SUBJECTS, Unusable, answer, github_token, subject_of
from github_checks import check_environments, get

import lost
import once
import proof
import resend

REPO = "cloud-labs"
SETTINGS = LIVE / "live-aws.json"
LIVE_SUBJECTS = json.loads((LIVE.parent / "bootstrap" / "live-aws.json").read_text())
STATE = "cloud-labs-live/live-aws/terraform.tfstate"
REGION = "eu-west-2"
FUNCTION = "live-receiver"
CONCURRENCY = 5
ALARMS = ("live-requests-five-minutes", "live-requests-day")

# Whose rights each step has.
SUBJECT = {
    "look": SUBJECTS[REPO]["plan"],
    "apply": LIVE_SUBJECTS[REPO]["live-aws"],
    "stop": LIVE_SUBJECTS[REPO]["live-aws"],
    "start": LIVE_SUBJECTS[REPO]["live-aws"],
}
# undo.py's: it may read the pointer and move it, and nothing else. Nobody approves it.
UNDO_SUBJECT = json.loads((LIVE.parent / "bootstrap" / "undo.json").read_text())[REPO]["undo"]

# Everything the stack may consist of. Anything else in a plan stops the deploy: no role and no right, which are the bootstrap's.
STACK = {
    "aws_cloudwatch_event_rule.stop[\"one\"]",
    "aws_cloudwatch_event_rule.stop_failed[\"one\"]",
    "aws_cloudwatch_event_target.stop[\"one\"]",
    "aws_cloudwatch_event_target.stop_failed[\"one\"]",
    "aws_cloudwatch_log_group.live",
    "aws_cloudwatch_metric_alarm.errors[\"one\"]",
    "aws_cloudwatch_metric_alarm.refused_all[\"one\"]",
    "aws_cloudwatch_metric_alarm.refused_many[\"one\"]",
    "aws_cloudwatch_metric_alarm.requests[\"day\"]",
    "aws_cloudwatch_metric_alarm.requests[\"five-minutes\"]",
    "aws_cloudwatch_metric_alarm.stop_failed[\"one\"]",
    "aws_dynamodb_table.live",
    "aws_lambda_alias.live[\"one\"]",
    "aws_lambda_function.live[\"one\"]",
    "aws_lambda_function_url.alias[\"one\"]",
    "aws_lambda_permission.alias_through_url[\"one\"]",
    "aws_lambda_permission.alias_url[\"one\"]",
    "aws_ssm_document.stop[\"one\"]",
}

# What holds no data and no address that someone else knows, and so may be made again. Never the table (the feed's data), an
# address of the function (GitHub's webhook and the site know it) or the pointer that the address belongs to.
REMADE = {
    "aws_cloudwatch_event_rule.stop", "aws_cloudwatch_event_rule.stop_failed", "aws_cloudwatch_event_target.stop", "aws_cloudwatch_event_target.stop_failed",
    "aws_cloudwatch_metric_alarm.errors", "aws_cloudwatch_metric_alarm.refused_all",
    "aws_cloudwatch_metric_alarm.refused_many", "aws_cloudwatch_metric_alarm.requests", "aws_cloudwatch_metric_alarm.stop_failed",
    "aws_lambda_permission.alias_through_url", "aws_lambda_permission.alias_url", "aws_ssm_document.stop",
}

# The address that the function itself had until December 2026, and its two rights. A deploy may delete these three and nothing else,
# and only while it leaves the pointer's address, which took its place, as it is.
OLD_ADDRESS = {"aws_lambda_function_url.live[\"one\"]", "aws_lambda_permission.through_url[\"one\"]", "aws_lambda_permission.url[\"one\"]"}
NEW_ADDRESS = {"aws_lambda_function_url.alias[\"one\"]", "aws_lambda_permission.alias_through_url[\"one\"]", "aws_lambda_permission.alias_url[\"one\"]"}

# The owner's rule: no process goes from one cloud to another. A plan that names another cloud is not carried out.
OTHER_CLOUD = re.compile(
    r"(?i)azure|microsoft|windows\.net|cloudapp\.net|google|gcp\b|\.run\.app|cloudfunctions\.net|appspot\.com|firebase|\.web\.app|pkg\.dev|gcr\.io"
)

# webhook-platform's image, and who may have signed how it was built. The function's files are in it, under /app/lambda.
IMAGE = "ghcr.io/oplf-svg/webhook-platform"
SIGNER = "oplf-svg/webhook-platform/.github/workflows/image.yml"
FILES = "/app/lambda"


class Stop(Exception):
    """Nothing more is done. The message contains no value."""


class Refused(Stop):
    pass


def harmless(text):
    """What a tool said about an error: the words before any detail, codes and statuses. Nothing that could be an id or a name."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    words = dict.fromkeys(found.strip(" ,") for found in re.findall(r"Error: ((?:[A-Za-z][A-Za-z'-]*,? ?){1,10})", text))
    flat = re.sub(r"[\s│╷╵]+", " ", text)  # Terraform breaks a long line.
    codes = dict.fromkeys(re.findall(r'(?:api error |error occurred \(|operation error [A-Za-z0-9 ]{1,40}: |(?:RequestID|HostID): [^\s,]+, )((?:[A-Z][a-z]+){2,7})\b', flat))
    codes |= dict.fromkeys(f"HTTP {status}" for status in re.findall(r"(?:StatusCode[:=] ?|RESPONSE |HTTP )([1-5][0-9]{2})\b", text))
    return [line[:160] for line in (*list(words)[:4], ", ".join(list(codes)[:8])) if line]


def call(run, command, env, **options):
    return run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **options)


# What live-aws.json says


def read_settings(path=SETTINGS):
    """live-aws.json, checked. The image is null until webhook-platform has one with the function's files."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise Stop("live-aws.json is not JSON.") from None
    names = {"image", "on", "stop_after_requests_in_5_minutes", "stop_after_requests_in_a_day"}
    if not isinstance(settings, dict) or set(settings) - {"rehearsal"} != names:
        raise Stop("live-aws.json does not have exactly its four names, and rehearsal only for a rehearsal of the undo.")
    image = settings["image"]
    if image is not None:
        if not isinstance(image, dict) or set(image) != {"digest", "commit"}:
            raise Stop("The image in live-aws.json has to be null, or a digest and a commit.")
        if not re.fullmatch("sha256:[0-9a-f]{64}", str(image["digest"])) or not re.fullmatch("[0-9a-f]{40}", str(image["commit"])):
            raise Stop("The image in live-aws.json has to be named by its fingerprint and its whole commit.")
    # The function is made switched off, so that its secret is there before it answers.
    if type(settings["on"]) is not bool or (settings["on"] and image is None):
        raise Stop("on in live-aws.json has to be true or false, and can be true only once there is an image.")
    for name, most in (("stop_after_requests_in_5_minutes", 100_000), ("stop_after_requests_in_a_day", 1_000_000)):
        if type(settings[name]) is not int or not 1 <= settings[name] <= most:
            raise Stop(f"{name} has to be a whole number from 1 to {most}.")
    if "rehearsal" in settings:
        ordered = settings["rehearsal"]
        if not isinstance(ordered, dict) or set(ordered) - {"fails"} != {"number", "digest"} or ordered.get("fails", "deploy") != "deploy" \
                or type(ordered["number"]) is not int or not 1 <= ordered["number"] <= 999 or not isinstance(ordered["digest"], str):
            raise Stop("rehearsal in live-aws.json has to be a number from 1 to 999 and the image's digest, and fails only as deploy.")
    return settings


def check_image(image, env, run, work):
    """GitHub's signature of how the image was built: by image.yml of webhook-platform, from main, at that commit."""
    if image is None:
        print("No image yet: the table and the logs only.")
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


def package(image, env, run, work):
    """The function's files, taken out of the signed image by its fingerprint, as a zip that is the same byte for byte each time,
    so that the look and the deploy see the same change. None before there is an image."""
    if image is None:
        return None
    reference, files = f"{IMAGE}@{image['digest']}", work / "lambda"
    bare = {"PATH": env["PATH"], "HOME": str(work)}
    # The image is built for the platform of the API and the worker, which need not be the function's (arm64). Its files are
    # taken as they are, and used only if no processor matters to them: see any_processor.
    for command in (["docker", "pull", "--quiet", reference], ["docker", "create", "--name", "live-receiver-files", reference]):
        if call(run, command, bare, timeout=600).returncode:
            raise Stop("The image could not be fetched.")
    try:
        if call(run, ["docker", "cp", f"live-receiver-files:{FILES}", str(files)], bare, timeout=300).returncode:
            raise Stop("The image has no function's files.")
    finally:
        call(run, ["docker", "rm", "live-receiver-files"], bare, timeout=120)
    any_processor(files)
    return pack(files, work / "live-receiver.zip")


def any_processor(folder):
    """The function runs on arm64, on Lambda's own .NET. So its files may hold no machine code of any processor: no native
    library, no runtimes/ folder of them, and a .NET that is not brought along but taken from Lambda."""
    for path in folder.rglob("*"):
        relative = path.relative_to(folder)
        if "runtimes" in relative.parts or path.suffix in {".so", ".dylib", ".a"}:
            raise Stop(f"The function's files hold code for one processor: {relative.as_posix()}.")
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as file:
                if file.read(4) == b"\x7fELF":
                    raise Stop(f"The function's files hold code for one processor: {relative.as_posix()}.")
    configs = list(folder.glob("*.runtimeconfig.json"))
    try:
        options = [json.loads(config.read_text(encoding="utf-8"))["runtimeOptions"] for config in configs]
    except (ValueError, KeyError, TypeError):
        raise Stop("The function's runtimeconfig is not what it should be.") from None
    if len(options) != 1 or not isinstance(options[0], dict) or "includedFrameworks" in options[0] or "framework" not in options[0] and "frameworks" not in options[0]:
        raise Stop("The function's files have to take .NET from Lambda, by one runtimeconfig that names it.")


def pack(folder, target):
    """A zip of what is in the folder: sorted, with one fixed time and the same rights for every file, and no links."""
    names = sorted(path for path in folder.rglob("*") if path.is_file() or path.is_symlink())
    if not names or len(names) > 2000:
        raise Stop("The function's files are not what they should be.")
    with zipfile.ZipFile(target, "w") as archive:
        for path in names:
            if path.is_symlink():
                raise Stop("The function's files hold a link.")
            info = zipfile.ZipInfo(path.relative_to(folder).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type, info.create_system, info.external_attr = zipfile.ZIP_DEFLATED, 3, 0o100644 << 16
            archive.writestr(info, path.read_bytes(), compresslevel=9)
    if target.stat().st_size > 50_000_000:
        raise Stop("The function's zip is larger than Lambda takes directly.")
    print(f"The function's zip: {len(names)} files, {hashlib.sha256(target.read_bytes()).hexdigest()}")
    return target


# AWS

# Reading the whole table is slowed down by AWS above its ten units a second (infra/main.tf), more often the larger it grows. The
# CLI gives up after a few tries within seconds; with this many, it waits up to 20 seconds between two tries. It only reads, so it may.
PATIENT = {"AWS_MAX_ATTEMPTS": "12"}


def sign_in_to_aws(token, env, run, work):
    bare = {"PATH": env["PATH"], "HOME": str(work), "AWS_CLI_ERROR_FORMAT": "enhanced", "AWS_EC2_METADATA_DISABLED": "true", "AWS_PAGER": ""}
    file = work / "token"
    file.write_text(token, encoding="utf-8")

    def aws(*arguments, keys=bare, missing=None):
        patient = PATIENT if arguments[:2] == ("dynamodb", "scan") else {}
        done = call(run, ["aws", *arguments, "--region", REGION, "--output", "json"], keys | patient, timeout=600)
        if done.returncode:
            # S3 answers a missing object with its HTTP status only: "An error occurred (404)".
            found = re.search(r"An error occurred \(([A-Za-z0-9][A-Za-z0-9._]{1,63})\)", done.stderr)
            code = found.group(1) if found else "no error code"
            if missing and code in missing:
                return None
            raise Refused(f"AWS refused {' '.join(arguments[:2])}: {code}.")
        return json.loads(done.stdout or "{}")

    role = ["--role-arn", env["AWS_ROLE_ARN"], "--role-session-name", "live-receiver"]
    try:
        answered = aws("sts", "assume-role-with-web-identity", *role, "--web-identity-token", f"file://{file}")["Credentials"]
    finally:
        file.unlink()
    keys = bare | {"AWS_ACCESS_KEY_ID": answered["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": answered["SecretAccessKey"], "AWS_SESSION_TOKEN": answered["SessionToken"]}
    return keys, lambda *arguments, **options: aws(*arguments, keys=keys, **options)


# A function without reserved concurrency: it would draw on the account's whole pool, with no limit of 5.
UNLIMITED = "unlimited"


def standing(aws):
    """How many may run at once: None where there is no function, 0 when it is off, UNLIMITED when nothing is reserved."""
    found = aws("lambda", "get-function", "--function-name", FUNCTION, missing={"ResourceNotFoundException"})
    if found is None:
        return None
    return found.get("Concurrency", {}).get("ReservedConcurrentExecutions", UNLIMITED)


def describe(state):
    if state == UNLIMITED:
        return "on, without a limit of its own"
    return "not there" if state is None else "off: the address answers 429" if state == 0 else f"on, at most {state} at once"


def calls(aws, seconds, now):
    """How many calls of the function CloudWatch counts in the last so many seconds."""
    window = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - seconds)), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))]
    found = aws("cloudwatch", "get-metric-statistics", "--namespace", "AWS/Lambda", "--metric-name", "Invocations",
                "--dimensions", f"Name=FunctionName,Value={FUNCTION}", "--start-time", window[0], "--end-time", window[1],
                "--period", str(seconds), "--statistics", "Sum")
    return int(sum(point.get("Sum", 0) for point in found.get("Datapoints", [])))


def quiet_enough(aws, settings, now):
    """The alarms count the calls of the last five minutes and of the last day, those from before a stop too. While they are
    above the limits, a start would be stopped again within minutes."""
    for seconds, name, words in ((300, "stop_after_requests_in_5_minutes", "five minutes"), (86400, "stop_after_requests_in_a_day", "day")):
        counted = calls(aws, seconds, now)
        if counted > settings[name]:
            raise Stop(f"The last {words} still hold {counted} calls, more than {settings[name]}: the stop would fire again. Start once "
                       f"they have left that window, or raise {name} by a pull request.")


# What may point at the function besides this stack: nothing. Terraform reads only what it made, so these would not show. Each
# statement of the function's policy that main.tf makes: what it grants, to whom, and the condition that holds it to the address.
POLICY = {
    "public-address": ("lambda:InvokeFunctionUrl", ("StringEquals", "lambda:FunctionUrlAuthType", "NONE")),
    "through-the-public-address": ("lambda:InvokeFunction", ("Bool", "lambda:InvokedViaFunctionUrl", "true")),
}
# What Terraform's AWS provider adds by itself when it makes a public address (aws_lambda_function_url with NONE): the same two
# rights, under the names the console gives them. Seen on 2 December, all four written by the deploy in the same second.
# Allowed only exactly like ours: the same right, to anyone, with the same condition and nothing more.
PROVIDER = {
    "FunctionURLAllowPublicAccess": POLICY["public-address"],
    "FunctionURLAllowInvokeAction": POLICY["through-the-public-address"],
}


def held(condition, operator, key, value):
    """The condition holds exactly this: that operator, that key, that value (a Bool also as JSON true), and nothing else."""
    found = (condition or {}).get(operator, {}).get(key)
    return set(condition or {}) == {operator} and set(condition[operator]) == {key} and (found is True and value == "true" or found == value)


# The pointer that says which published version answers, and who may be asked: AWS calls it an alias.
POINTER = "live"


def of_the_function(aws, what, *more):
    return aws("lambda", what, "--function-name", FUNCTION, *more, missing={"ResourceNotFoundException"})


def makes_the_pointer(plan):
    return any(address == 'aws_lambda_alias.live["one"]' and change["actions"] == ["create"] for address, change in moves(plan))


def drops_the_old_address(plan):
    return any(address == 'aws_lambda_function_url.live["one"]' and change["actions"] == ["delete"] for address, change in moves(plan))


def pointed_to(aws, makes_it=False):
    """The number of the version that answers. None where there is no function, or where this plan makes the pointer. Exactly one
    pointer, for every call: another one, or a second version with a share of the calls, a plan would not show. $LATEST, the
    newest files before they have a number, is what a deploy leaves when AWS refuses the publishing half way: see settle."""
    found = of_the_function(aws, "list-aliases")
    if found is None or makes_it and not found.get("Aliases"):
        return None
    pointers = found.get("Aliases", [])
    if [pointer.get("Name") for pointer in pointers] != [POINTER]:
        raise Stop(f"The function has to have one pointer, {POINTER}, and no other.")
    version = str(pointers[0].get("FunctionVersion"))
    if not re.fullmatch(r"\$LATEST|[1-9][0-9]*", version) or (pointers[0].get("RoutingConfig") or {}).get("AdditionalVersionWeights"):
        raise Stop("The pointer has to stand on one version, for every call.")
    return version


# What a published version keeps as it was, and a deploy can change. Compared, never printed.
PUBLISHED = ("CodeSha256", "Role", "Runtime", "Handler", "MemorySize", "Timeout", "Architectures", "Environment", "LoggingConfig")
NOT_THE_NEWEST = "The pointer does not stand on the newest files and settings under a number of their own"


def behind(aws, makes_it=False):
    """Whether what answers is not the newest that a deploy brought. Terraform cannot tell: when AWS takes the files and then refuses to
    publish them, its state has the new files, and its next plan says that there is nothing to change."""
    newest, version = of_the_function(aws, "get-function-configuration"), pointed_to(aws, makes_it)
    if newest is None or version is None:
        return False
    answers = of_the_function(aws, "get-function-configuration", "--qualifier", POINTER) or {}
    return version == "$LATEST" or any(newest.get(name) != answers.get(name) for name in PUBLISHED)


# What stands in the pointer's description: which run moved it last, and from where. A deploy writes it, and the
# undo. While a deploy is at work it says that too, so that the undo of an earlier run cannot come in between.
FIRST_NOTE = "The version that answers GitHub and the AWS site"
NOTE = re.compile(r"Run ([1-9][0-9]{0,18}) moved it from ([1-9][0-9]{0,9}) to ([1-9][0-9]{0,9})(, and undid that)?\.")
AT_WORK = re.compile(r" Run [1-9][0-9]{0,18} is deploying\.$")


def note(run, before, after, undone=False):
    return f"Run {run} moved it from {before} to {after}{', and undid that' if undone else ''}."


def noted(text):
    """(run, before, after, undone), or None where no deploy has moved the pointer yet."""
    text = AT_WORK.sub("", text or "")
    if text in ("", FIRST_NOTE):
        return None
    found = NOTE.fullmatch(text)
    if not found:
        raise Stop(f"The pointer's description is not one that a deploy or the undo writes. Somebody has to look at who changed it, and then set it to: {FIRST_NOTE}")
    return *found.groups()[:3], found.group(4) is not None


def last_move(aws):
    pointers = (of_the_function(aws, "list-aliases") or {}).get("Aliases", [])
    return noted(pointers[0].get("Description")) if pointers else None


def write_down(aws, pointer, words):
    """Changes the description, and nothing else. AWS refuses if anybody has changed the pointer since it was read."""
    aws("lambda", "update-alias", "--function-name", FUNCTION, "--name", POINTER, "--function-version", pointer["FunctionVersion"],
        "--description", words, "--revision-id", pointer["RevisionId"])


@contextlib.contextmanager
def written_down(aws, plan, run):
    """Around everything that a deploy changes: first the pointer says that this run is at work, and at the end, also after a failure,
    which run moved it from where. undo.py goes by that."""
    pointer = None if pointed_to(aws, makes_it=makes_the_pointer(plan)) is None else of_the_function(aws, "get-alias", "--name", POINTER)
    if pointer is None:
        yield
        return
    # Once more, now that the pointer's revision is known: an undo may have come since the plan was made.
    refuse_what_was_undone(aws, plan)
    before, words = pointer["FunctionVersion"], AT_WORK.sub("", pointer.get("Description") or "") or FIRST_NOTE
    write_down(aws, pointer, f"{words} Run {run} is deploying.")

    def end():
        now = of_the_function(aws, "get-alias", "--name", POINTER)
        if now is None:
            return
        after = now["FunctionVersion"]
        said = note(run, before, after) if after != before and before.isdigit() and after.isdigit() else words
        if now.get("Description") != said:
            write_down(aws, now, said)
    try:
        yield
    except BaseException:
        try:
            end()
        except Exception:
            print("What this deploy did to the pointer could not be written down, so the undo will not touch it.")
        raise
    end()


def refuse_what_was_undone(aws, plan):
    """After an undo the newest files and settings are still the ones that were undone, and a deploy would bring them back. So nothing
    goes on until main says something else: then the version that the plan gives the pointer is not known yet."""
    move = last_move(aws)
    if move is None or not move[3]:
        return
    if any(address == 'aws_lambda_alias.live["one"]' and (change.get("after_unknown") or {}).get("function_version") is True for address, change in moves(plan)):
        return
    newest, undone = (of_the_function(aws, "get-function-configuration", *of) for of in ([], ["--qualifier", move[2]]))
    # A version that cannot be read cannot be told apart, so it counts as the undone one.
    if newest is None or undone is None or all(newest.get(name) == undone.get(name) for name in PUBLISHED):
        raise Stop(f"What main says was undone: run {move[0]} brought version {move[2]}, and went back to {move[1]}. Merge a pull request "
                   "that changes the image or the function's own settings: its deploy starts by itself.")


def settle(aws):
    """After every apply: publishes what is not published yet and puts the pointer on it, so that a second deploy repairs one that AWS
    refused half way. AWS gives the number there is when nothing is new, so mostly this changes nothing."""
    if of_the_function(aws, "get-function-configuration") is None:
        return
    published = aws("lambda", "publish-version", "--function-name", FUNCTION)["Version"]
    if pointed_to(aws) != published:
        move = last_move(aws)
        if move and move[3] and move[2] == published:
            raise Stop(f"Version {published} was undone, so the pointer does not go there.")
        aws("lambda", "update-alias", "--function-name", FUNCTION, "--name", POINTER, "--function-version", published)
    if behind(aws):
        raise Stop(f"{NOT_THE_NEWEST}. Run this workflow again, step deploy.")
    print(f"{POINTER} points to version {pointed_to(aws)}.")


def nothing_else_reaches_it(aws, makes_it=False, drops_it=False):
    """The policies of the function and of its pointer hold only this stack's two statements (and the provider's copies of them), no
    published version has a policy or an address of its own, nor has the function itself (but the one that this plan drops),
    nothing makes Lambda call it, and the stop's rule has one target."""
    pointed_to(aws, makes_it)
    for of in ([], ["--qualifier", POINTER]):
        found = of_the_function(aws, "get-policy", *of) or {}
        for statement in json.loads(found.get("Policy", "{}")).get("Statement", []):
            action, held_by = {**POLICY, **PROVIDER}.get(statement.get("Sid"), (None, ("", "", "")))
            # The same name with another right, another principal, or without its condition and its value, is something more too.
            if (action is None or statement.get("Effect") != "Allow" or statement.get("Principal") not in ("*", {"AWS": "*"})
                    or statement.get("Action") != action or not held(statement.get("Condition"), *held_by)):
                raise Stop("The function's policy lets something more call it or reach it than this stack says.")
    # Every deploy that changes the function leaves a version, and AWS keeps them all. $LATEST can have no policy of its own.
    versions = [version for version in (of_the_function(aws, "list-versions-by-function") or {}).get("Versions", []) if version["Version"] != "$LATEST"]
    for version in versions:
        if of_the_function(aws, "get-policy", "--qualifier", version["Version"]) is not None:
            raise Stop("A published version of the function has a policy of its own, so something may call it past the pointer.")
    for address in (of_the_function(aws, "list-function-url-configs") or {}).get("FunctionUrlConfigs", []):
        if address.get("FunctionArn", "").partition(":function:")[2] not in {f"{FUNCTION}:{POINTER}", *([FUNCTION] if drops_it else [])}:
            raise Stop("The function has an address that this stack does not say.")
    # AWS does not say whether the function's own list has those of its pointer and its versions too, and takes those by ARN only.
    pointers = (of_the_function(aws, "list-aliases") or {}).get("Aliases", [])
    for name in (FUNCTION, *(pointer["AliasArn"] for pointer in pointers), *(version["FunctionArn"] for version in versions)):
        mappings = aws("lambda", "list-event-source-mappings", "--function-name", name, missing={"ResourceNotFoundException"}) or {}
        if mappings.get("EventSourceMappings"):
            raise Stop("Something makes Lambda call the function that this stack does not say.")
    for rule in ("live-stop", "live-stop-failed"):
        targets = aws("events", "list-targets-by-rule", "--rule", rule, missing={"ResourceNotFoundException"})
        if targets is not None and len(targets.get("Targets", [])) > 1:
            raise Stop("A rule of the stop has more targets than this stack says.")


def switch(aws, on, sleep, tries=20):
    """Sets the function's concurrency, and waits until AWS says it is so."""
    if standing(aws) is None:
        print("The function does not exist, so there is nothing to switch.")
        return
    # Also when nothing is reserved: then the function would be on without a limit.
    wanted = CONCURRENCY if on else 0
    aws("lambda", "put-function-concurrency", "--function-name", FUNCTION, "--reserved-concurrent-executions", str(wanted))
    for _ in range(tries):
        if standing(aws) == wanted:
            break
        sleep(5)
    else:
        raise Stop("AWS has not done it yet. Look again in a few minutes.")
    print(f"{FUNCTION}: {describe(wanted)}")


# The topic that the bootstrap made. The stop's mails reach a person only through a subscription that the owner made and confirmed
# by hand: from 2 to 6 December 2026 there was none, and AWS kept every mail of the stop to itself.
MAIL = "live-aws-mail"


def someone_hears_the_mails(aws, account):
    """Red unless the topic of the stop's mails has a confirmed subscription. It counts them only: where a mail goes is never
    printed. AWS names a confirmed one by the topic's ARN and an id, one still waiting "PendingConfirmation"."""
    topic = f"arn:aws:sns:{REGION}:{account}:{MAIL}"
    found = aws("sns", "list-subscriptions-by-topic", "--topic-arn", topic, missing={"NotFound"})
    if found is None:
        raise Stop(f"The topic {MAIL} is not there, so nobody would get a mail of the stop.")
    confirmed = sum(1 for subscription in found.get("Subscriptions", []) if str(subscription.get("SubscriptionArn", "")).startswith(f"{topic}:"))
    print(f"{MAIL}: {confirmed} confirmed subscription{'' if confirmed == 1 else 's'}.")
    if not confirmed:
        raise Stop(f"Nobody would get a mail of the stop: the topic {MAIL} has no confirmed subscription. Subscribe an address to it "
                   "and confirm it from the mail (live-aws/README.md, the owner's step 4).")


def rearm(aws):
    """Puts the alarms of the automatic stop back to OK. EventBridge starts the stop only when an alarm turns to ALARM, so one that
    stayed in ALARM after a stop would not stop the function again. If the calls are still too many, the alarm turns again within
    its period and the stop runs again."""
    for alarm in ALARMS:
        aws("cloudwatch", "set-alarm-state", "--alarm-name", alarm, "--state-value", "OK", "--state-reason", "Switched on by the workflow live-aws",
            missing={"ResourceNotFound", "ResourceNotFoundException"})
    print("The automatic stop is armed again.")


def has_state(aws, env):
    """Whether there is a state yet. Terraform takes an empty file for none."""
    found = aws("s3api", "head-object", "--bucket", env["AWS_STATE_BUCKET"], "--key", STATE, missing={"404", "NotFound", "NoSuchKey"})
    return found is not None and found.get("ContentLength", 0) > 0


@contextlib.contextmanager
def workplace(env):
    """The job's folder for the zip, the plan and Terraform. Always the same path, because the zip's path is part of the plan that
    the look shows and the apply has to match, and part of the state that the morning look compares with."""
    if not env.get("RUNNER_TEMP"):
        raise Stop("RUNNER_TEMP is not set.")
    folder = pathlib.Path(env["RUNNER_TEMP"]) / "live-aws"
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
        """For a look before there is a state. The backend would write an empty one, so this copy of the stack uses none."""
        copy = self.work / "live-aws"
        shutil.copytree(LIVE, copy, ignore=shutil.ignore_patterns(".terraform", "__pycache__"))
        self.folder = copy / "infra"
        (self.folder / "local_override.tf").write_text('terraform {\n  backend "local" {}\n}\n', encoding="utf-8")
        self.init()

    def plan(self, lock, **variables):
        self.env |= {f"TF_VAR_{name}": str(value) for name, value in variables.items() if value is not None}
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
        print(f"The function's address: {address or 'none yet'}")
        return address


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
    moving = {address for address, _ in moves(plan)}
    for address, change in moves(plan):
        if address in OLD_ADDRESS and change["actions"] == ["delete"]:
            if NEW_ADDRESS & moving:
                raise Stop("The old address goes only while the pointer's address stays as it is.")
            one_cloud({"before": change.get("before") or {}}, "a change")
            lines.append(f"delete {address}")
            continue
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


def only_a_rehearsal(plan, settings):
    """A rehearsal is deployed once and alone. Whatever real thing came with it, or after it while it was forgotten in the file, would
    be taken back for nothing."""
    if "rehearsal" not in settings:
        return
    if not settings["on"] or settings["rehearsal"]["digest"] != settings["image"]["digest"]:
        raise Stop("The rehearsal in live-aws.json is for another image, or the receiver is off. Take it out.")
    found = {address: touched(change)[0] for address, change in moves(plan)}
    pointer = found.pop('aws_lambda_alias.live["one"]', None)
    if pointer not in ([], ["function_version"]) or found != {'aws_lambda_function.live["one"]': ["environment[0].variables.REHEARSAL"]}:
        raise Stop("A rehearsal changes its own number on the function and nothing else. This one was deployed already, or comes with a real change. Take it out.")


def prepare(token, env, run, work, settings, lock):
    if "rehearsal" in settings:
        # The watcher looks for the first words, and says that what follows is a rehearsal (.github/scripts/watch.py).
        then = "The deploy stops on purpose once the pointer has moved, before it asks as anybody" if "fails" in settings["rehearsal"] else \
               "After the deploy the arrival test takes what GitHub sends for missing"
        print(f"This is rehearsal {settings['rehearsal']['number']} of the undo: the same program becomes a new version. {then}, and while the "
              "variable UNDO is on, the undo goes back to the version before.")
    keys, aws = sign_in_to_aws(token, env, run, work)
    zipped = package(settings["image"], env, run, work)
    # Terraform asks AWS with the same role, for its own state and the resources.
    terraform = Terraform(keys, run, work, env["AWS_ACCOUNT_ID"] + env["AWS_STATE_BUCKET"])
    if lock or has_state(aws, env):
        terraform.init(bucket=env["AWS_STATE_BUCKET"])
    else:
        terraform.init_without_state()
    plan = terraform.plan(lock, account_id=env["AWS_ACCOUNT_ID"], package=zipped)
    state = standing(aws)
    print(f"{FUNCTION} now: {describe(state)}")
    switched_off_stays_off(env, settings, state)
    nothing_else_reaches_it(aws, makes_it=makes_the_pointer(plan), drops_it=drops_the_old_address(plan))
    refuse_what_was_undone(aws, plan)
    only_a_rehearsal(plan, settings)
    if behind(aws, makes_it=makes_the_pointer(plan)):
        print(f"{NOT_THE_NEWEST}. A deploy publishes them and moves it.")
    print(f"live-aws.json: {hashlib.sha256(SETTINGS.read_bytes()).hexdigest()}", flush=True)
    return aws, terraform, plan, terraform.mark(plan, settings, env)


# The receiver, asked as a stranger (the site's spec, spec-live-stranger-lines v1). The site's importer reads these lines word
# for word, so they change only together with it.

FEED = "hooks/github-cloud-labs"
# Only the function's own public address in London: the deploy sends nothing anywhere else.
ADDRESS = re.compile(r"https://[a-z0-9]{20,64}\.lambda-url\.eu-west-2\.on\.aws/?")
# A made-up run that no real run is: GitHub's ids start far above 1.
MADE_UP = json.dumps({
    "action": "completed",
    "workflow_run": {"id": 1, "run_attempt": 1, "name": "made up", "status": "completed", "conclusion": "success", "head_branch": "main",
                     "event": "push", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
    "repository": {"full_name": f"{OWNER}/{REPO}"},
}, separators=(",", ":")).encode()
ASKED = (
    ("a delivery with a wrong signature", True, 401, "refused"),
    ("a delivery without a signature", False, 400, "malformed"),
)
TRIES, APART = 6, 10
# What a function that is waking up may answer. Any other answer is final.
WAKING = {502, 503, 504}


def post(url, body, headers, timeout=30):
    """Status and at most 4 KB of body, or None when nothing answered. Never follows a redirect."""

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_):
            return None

    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        try:
            got = urllib.request.build_opener(Stay).open(request, timeout=timeout)
        except urllib.error.HTTPError as refusal:
            got = refusal
        with got:
            # An answer cut off on the way is no answer, like none at all.
            return got.status, got.read(4096)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return None


def stranger(url, signed, send, sleep):
    """One delivery as somebody without the secret would send it: well formed, signed with a key made here and thrown away, or
    not signed at all. Tried while the function wakes. The final answer, or None."""
    headers = {"Content-Type": "application/json", "X-GitHub-Event": "workflow_run", "X-GitHub-Delivery": str(uuid.uuid4()),
               "User-Agent": "cloud-labs-live-aws-deploy"}
    if signed:
        headers["X-Hub-Signature-256"] = "sha256=" + hmac.new(os.urandom(32), MADE_UP, "sha256").hexdigest()
    last = None
    for attempt in range(TRIES):
        if attempt:
            sleep(APART)
        answered = send(url, MADE_UP, headers)
        if answered is not None and answered[0] not in WAKING:
            return answered
        # "no answer" only when no try got one at all.
        last = answered or last
    return last


def judged(answered, status, result):
    """'ok', or what came instead, in the words of the spec: never the body, an address or an id."""
    if answered is None:
        return "no answer"
    got, body = answered
    if got != status:
        return f"HTTP {got}"
    try:
        same = json.loads(body) == {"result": result}
    except ValueError:
        same = False
    return "ok" if same else f"HTTP {status}, another answer"


def ask_as_stranger(address, state, send, sleep):
    """After the final state: the receiver, asked twice as a stranger, if it is on. True when both answers were right."""
    if state in (None, 0):
        print("The receiver is off, so it was not asked as a stranger.")
        return True
    if not address or not ADDRESS.fullmatch(address):
        raise Stop("The function is on, but its address is not a function's address in London, so it was not asked.")
    url = address.rstrip("/") + "/" + FEED
    print("The receiver, asked as a stranger:")
    right = True
    for what, signed, status, result in ASKED:
        got = judged(stranger(url, signed, send, sleep), status, result)
        if got == "ok":
            print(f"ok   {what}: {result}", flush=True)
        else:
            right = False
            print(f"FAIL {what}: {got}, should be {result}", flush=True)
    return right


WORKFLOW = f"/repos/{OWNER}/{REPO}/actions/workflows/live-aws.yml/runs"
# How long a deploy waits for another run, and how often it looks: 20 minutes (the reason stands beside it in the other
# receiver's deploy.py).
OTHER_TRIES, OTHER_PAUSE = 41, 30


def told(fetch, path):
    """GitHub's answer to a question that has one."""
    try:
        answer = fetch(path)
    except Exception:
        answer = None
    if answer is None:
        raise Stop("GitHub did not say what earlier runs of this workflow did. Run this again later.")
    return answer


def after_the_other_runs(env, fetch, sleep):
    """Another run may still be testing what it deployed, and undo it. A deploy on top of that would move the pointer, and that
    undo would leave a bad version where it is. So this deploy waits, and before anything is changed."""
    for left in reversed(range(OTHER_TRIES)):
        # Between two jobs a run is at work too, though none of its jobs is.
        runs = [run for status in ("in_progress", "queued") for run in told(fetch, f"{WORKFLOW}?branch=main&status={status}&per_page=100").get("workflow_runs") or []
                if run.get("event") != "schedule" and run["id"] != int(env["GITHUB_RUN_ID"])]
        if not any(job.get("name") in ("deploy", "switch") and (job.get("status") == "in_progress" or job.get("conclusion") not in (None, "skipped")) for run in runs for job in told(fetch, f"/repos/{OWNER}/{REPO}/actions/runs/{run['id']}/jobs?per_page=100").get("jobs") or []):
            return
        if left:
            sleep(OTHER_PAUSE)
    raise Stop("Another run of this workflow is still at work, and may take back what it deployed. When it is over, run all jobs of this one again.")


def refuse_an_old_version(env, fetch):
    """Stops if main has moved on in what this deploy runs."""
    # What the deploy runs is live-aws/ and the bootstrap's scripts and live-aws.json, which it reads.
    for path in ("live-aws", "bootstrap/scripts", "bootstrap/live-aws.json"):
        newest, this = (fetch(f"/repos/{OWNER}/{REPO}/commits?path={path}&sha={at}&per_page=1") or [{}] for at in ("main", env["GITHUB_SHA"]))
        if not newest[0].get("sha") or newest[0]["sha"] != this[0].get("sha"):
            raise Stop("There is a newer version of the live feed on main. Start this workflow again from there.")


def switched_off_stays_off(env, settings, state):
    """A push deploys with nobody looking, so it never switches on what is off: the automatic stop, or somebody's stop, would be
    undone by the next merge. `state` is what standing() says: None before there is a function. A run started by hand may."""
    if env.get("GITHUB_EVENT_NAME") == "push" and settings["on"] and state == 0:
        raise Stop("What is live is not what main says: the receiver is switched off, though live-aws.json says on. A merge does not "
                   "switch it on. Look why it is off, then start the workflow live-aws by hand, step start or step deploy.")


def not_stopped_since(env, settings, aws, was):
    """Right before the apply, once more: the stop, by hand or automatic, waits for no deploy. `was` is what standing() said after
    the look around this deploy. A run that a person started may switch on what was off."""
    if settings["on"] and standing(aws) == 0 and (env.get("GITHUB_EVENT_NAME") == "push" or was != 0):
        raise Stop("What is live is not what main says: the receiver was switched off before this deploy changed anything, so it "
                   "changes nothing. Look why it is off, then start the workflow live-aws by hand, step start or step deploy.")


def sign_in_with_github(step, env, send):
    needed, audience, _ = CLOUDS["aws"]
    if env.get("GITHUB_REPOSITORY") != f"{OWNER}/{REPO}":
        raise Stop("This is not the repo that the live feed is deployed from.")
    missing = [name for name in needed if not env.get(name)]
    if missing:
        raise Stop(f"Not set: {', '.join(missing)}.")
    token = github_token(audience, env, send)
    if subject_of(token) != SUBJECT[step]:
        raise Stop("GitHub's subject is not the one that this step needs.")
    return token


def prove(env, run, send, fetch, work, sleep, now):
    """The job proof: after the request for a resend, whether what the morning's look passed on has arrived (proof.py)."""
    _, aws = sign_in_to_aws(sign_in_with_github("look", env, send), env, run, work)
    moment = datetime.datetime.fromtimestamp(now(), datetime.timezone.utc)
    return lost.every((lambda: proof.judge("live-aws", env, lambda: (once.runs(aws, f"{OWNER}/{REPO}") or {}, None), fetch, moment, sleep,
                                           safe=(Refused,)),), (Stop, Unusable))


def morning(env, run, send, fetch, work, settings):
    """The look by the clock: every check, also after one that stopped, and a line for each reason. Nobody deploys what the clock
    started. Lost events first, before what can stop by itself: the image's signature and the plan."""
    _, aws = sign_in_to_aws(sign_in_with_github("look", env, send), env, run, work)

    def events():
        # Every finished run that GitHub has is in the table: `once` cannot see a delivery that never got there.
        if settings["image"] is None:
            print("lost: there is no receiver yet, so nothing to check.")
            proof.say(env, 0)
            return
        if lost.check("aws", lambda: (once.runs(aws, f"{OWNER}/{REPO}") or {}, None), REPO, fetch, safe=(Refused,),
                      tell=proof.teller(env, resend.teller(env)) if settings["on"] else None) is not True:
            proof.say(env, 0)

    def as_main_says():
        check_image(settings["image"], env, run, work)
        aws, _, plan, _ = prepare(sign_in_with_github("look", env, send), env, run, work, settings, lock=False)
        # Also red when it was switched off.
        if any(moves(plan)):
            raise Stop("What is live is not what main says: it is switched off, somebody has changed it, or a deploy has not happened.")
        if behind(aws):
            raise Stop(f"{NOT_THE_NEWEST}. Run this workflow, step deploy.")
        print("What is live is what main says.")

    def counts():
        # A receiver that is on has runs in its table: none counted is red. Nobody deploys what the clock started, so no red here blocks.
        once.check(aws, expected=settings["on"])

    return lost.every((events, lambda: someone_hears_the_mails(aws, env["AWS_ACCOUNT_ID"]), counts, as_main_says),
                      (Stop, Unusable, once.Broken))


NO_UNDO = ("What is live is not what main says: nothing was deployed, because the variable UNDO is not exactly on, and no deploy "
           "starts by itself without the undo behind it. A person can start it by hand: the workflow live-aws, step deploy.")


def main(argv=None, env=os.environ, run=subprocess.run, send=answer, fetch=get, sleep=time.sleep, now=time.time, deliver=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=[*SUBJECT, "proof"])
    args = parser.parse_args(argv)
    try:
        # Before the word that this attempt began, so that no job undo follows. GitHub's == does not tell On from on; this does.
        if args.step == "apply" and env.get("GITHUB_EVENT_NAME") == "push" and env.get("UNDO") != "on":
            raise Stop(NO_UNDO)
        if args.step == "apply" and env.get("GITHUB_RUN_ATTEMPT"):
            # First of all: this attempt of the run has begun to deploy. Without this word there is no undo.
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write(f"began={env['GITHUB_RUN_ATTEMPT']}\n")
        settings = read_settings()
        if args.step == "proof":
            stopped = []
            if proof.nothing(env):
                print("proof: the morning's look left no loss to this job.")
            else:
                with workplace(env) as work:
                    stopped = prove(env, run, send, fetch, work, sleep, now)
            print("\n".join(stopped), end="\n" if stopped else "", flush=True)
            return 1 if stopped else 0
        if args.step != "look":
            # The rules on GitHub are what keeps this identity to main, and no cloud can see them. A rule that is gone, or one too many,
            # is noticed here, before there is a token.
            problems = check_environments(REPO, fetch)
            if problems:
                raise Stop(f"Nothing is done, because of the rules on GitHub: {'; '.join(problems)}.")
        if args.step == "apply":
            if not re.fullmatch("[0-9a-f]{64}", env.get("FINGERPRINT", "")):
                raise Stop("Nobody has looked at this yet.")
            refuse_an_old_version(env, fetch)
        if args.step == "start" and not settings["on"]:
            raise Stop("live-aws.json says on false. A pull request that sets it to true, then deploy.")

        if args.step == "look" and env.get("GITHUB_EVENT_NAME") == "schedule":
            with workplace(env) as work:
                stopped = morning(env, run, send, fetch, work, settings)
            print("\n".join(stopped), end="\n" if stopped else "", flush=True)
            return 1 if stopped else 0
        if args.step == "apply":
            after_the_other_runs(env, fetch, sleep)
            # Once more: the wait may be long, and nobody looks at this deploy.
            refuse_an_old_version(env, fetch)
        token = sign_in_with_github(args.step, env, send)

        with workplace(env) as work:
            if args.step in ("stop", "start"):
                _, aws = sign_in_to_aws(token, env, run, work)
                on = args.step == "start" and standing(aws) is not None
                if on:
                    quiet_enough(aws, settings, now())
                switch(aws, args.step == "start", sleep)
                if on:
                    # After the switch: an alarm that turns now finds the function on, and stops it.
                    rearm(aws)
                    sleep(90)
                    after = standing(aws)
                    print(f"{FUNCTION} after a minute and a half: {describe(after)}")
                    if after != CONCURRENCY:
                        raise Stop("It is not on: the automatic stop took it off again, or AWS has not done it yet. Look at the mails.")
                return 0
            check_image(settings["image"], env, run, work)
            aws, terraform, plan, mark = prepare(token, env, run, work, settings, lock=args.step == "apply")
            if args.step == "look":
                # First, so that a red once never hides it: red if nobody would get the stop's mails.
                someone_hears_the_mails(aws, env["AWS_ACCOUNT_ID"])
                # The claim once, from the store itself: red if any run's count is not the number of its stored deliveries.
                once.check(aws)
            if args.step == "look":
                with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                    output.write(f"fingerprint={mark}\n")
                return 0
            if not hmac.compare_digest(mark, env["FINGERPRINT"]):
                raise Stop("This is not what was looked at. Run all jobs again, so that it is looked at again.")
            was = standing(aws)
            if settings["on"] and was == 0:
                # Switched on by a deploy: the same wait as for a start, before anything changes.
                quiet_enough(aws, settings, now())
            not_stopped_since(env, settings, aws, was)
            with written_down(aws, plan, env["GITHUB_RUN_ID"]):
                address = terraform.apply()
                if settings["on"]:
                    rearm(aws)
                state = standing(aws)
                print(f"{FUNCTION}: {describe(state)}")
                settle(aws)
            # A stop waits for no deploy, and this apply leaves the concurrency of a stopped function as it is: its plan had no change
            # of it. So a stop that came in between still shows.
            if settings["on"] and standing(aws) == 0:
                raise Stop("What is live is not what main says: the receiver was switched off while this deploy was at work, and it is off "
                           "now. Look why, then start the workflow live-aws by hand, step start.")
            if "fails" in settings.get("rehearsal", {}):
                # Before anybody is asked: the site keeps every answer that a stranger got, and right ones do not fit a red deploy.
                raise Stop(f"Rehearsal {settings['rehearsal']['number']} of the undo lets this deploy fail here, on purpose.")
            if not ask_as_stranger(address, state, deliver or post, sleep):
                raise Stop("The receiver did not answer a stranger as it should.")
            # On, and right to strangers: bootstrap/scripts/arrived.py now looks whether what GitHub sends gets in.
            if state not in (None, 0):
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
