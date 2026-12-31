#!/usr/bin/env python3
"""Deploys the arena to AWS, and switches it off and on.

  deploy.py look     says what would change, and changes nothing
  deploy.py apply    does that if it is still the same
  deploy.py stop     no copy for any part that could run the arena or bring it back, as the automatic stop does
  deploy.py start    gives the copies back, and arms the automatic stop again (a stop always wins)
  deploy.py rounds --attack off --times 3    plays the owner's rounds, one after the other, and says what came of each

The same steps and refusals as live-aws/deploy/deploy.py, whose code it uses where that does not name the live receiver. It
runs in GitHub Actions on main: a look in the environment plan, the others in the environment arena, after a person has
approved them. Job logs are public, so it prints its own words, the names of resources, and short error codes. It never prints
an address or a secret.

Two things that the live receiver does not have:
- A round moves the pointer and takes copies away. So a deploy takes the arena for itself first (the table arena-rounds, the
  item "now"), and no round starts meanwhile. Afterwards AWS's clock starts arena-reset, which puts everything back with the
  new settings and tries it; the deploy waits for that. A look waits until no round is under way.
- The "broken" attack needs a published version of the receiver that is broken. When there is none for these files and
  settings, the deploy first publishes one (only the receiver, with release=broken), and then everything with release=good.
  So the newest files stand at the end as good.
"""

import argparse
import base64
import contextlib
import hashlib
import hmac
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

ARENA = pathlib.Path(__file__).resolve().parents[1]
ROOT = ARENA.parent
LIVE_AWS = ROOT / "live-aws" / "deploy"


def _live():
    """live-aws/deploy/deploy.py under another name, since this file has the same one."""
    if "live_deploy" not in sys.modules:
        sys.path.append(str(LIVE_AWS))  # What it imports from beside itself.
        spec = importlib.util.spec_from_file_location("live_deploy", LIVE_AWS / "deploy.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["live_deploy"] = module
        spec.loader.exec_module(module)
    return sys.modules["live_deploy"]


live = _live()
from check_sign_in import CLOUDS, OWNER, SUBJECTS, Unusable, answer, github_token, subject_of
from github_checks import check_environments, environment_problems, get

sys.path.append(str(ARENA / "parts"))
import common

Stop = live.Stop

REPO = "cloud-labs"
SETTINGS = ARENA / "arena.json"
# The bootstrap writes it, with the role: {"cloud-labs": {"arena": "repo:...:environment:arena:ref:refs/heads/main"}}.
ARENA_SUBJECTS = ROOT / "bootstrap" / "arena.json"
ENVIRONMENT = "arena"
STATE = "cloud-labs-live/arena/terraform.tfstate"
MAIL = "arena-mail"

FILES = {"target": "/app/lambda", "healer": "/app/healer"}
# What the four Python parts need of arena/parts. Tests and stand-ins stay at home.
PARTS = ("common.py", "door.py", "judge.py", "messages.py", "play.py", "reset.py", "rounds.py")

# As arena/infra declares them (a test compares).
COPIES = {"arena-target": 5, "arena-door": 5, "arena-round": 1, "arena-judge": 1, "arena-reset": 1, "arena-healer": 1}
TARGET, POINTER = "arena-target", "live"
# Those that may set the receiver's copies first (the reset and the healer give them back, the round holds the same right), the
# receiver last; after the wait the receiver once more (arena/infra/stop.tf).
STOPPED = ("arena-reset", "arena-healer", "arena-round", "arena-door", "arena-target")
# Longer than the round (200 s), the healer (140 s) and the reset (170 s) may run.
WAIT_FOR_THE_RUNNING = 210
# The receiver first, so that what starts has something to reach; the door, which lets visitors in, last.
STARTED = ("arena-target", "arena-judge", "arena-healer", "arena-reset", "arena-round", "arena-door")
PUBLIC = {"arena-door": "door", "arena-target": "target"}
ALARMS = tuple(f"arena-requests-{who}-{span}" for who in ("door", "target") for span in ("five-minutes", "a-day"))

NOWHERE = "arena-records-none"
ROUNDS_TABLE = "arena-rounds"
NOW = {"pk": {"S": "now"}, "sk": {"S": "now"}}
HELD = 3600  # Seconds. Longer than a deploy; if one dies, the arena comes back by itself after this.
# As the runbook does (arena/infra/stop.tf): a switch-off that fails is tried three times, a few seconds apart.
TRIES, BETWEEN = 3, 5
# AWS keeps this many of the account's copies unreserved, and refuses what would leave fewer.
MUST_STAY_UNRESERVED = 100
RESERVED = "reserved_concurrent_executions"

DOOR = "arena-door"
MOST_IN_A_RUN = 5
# live's sign_in_to_aws asks for no duration, so AWS gives its hour. A run of five rounds takes about half of it.
SIGNED_IN = 3600
# The longest wait for one thing: a part that died has a lease of at most 210 seconds, and then the clock's reset needs a little.
LONGEST_WAIT = 600
AHEAD = 5  # Seconds. The runner's clock may be a little ahead of the door's, which would then still say "busy".
RESULTS = {"survived": "survived", "won": "THE ATTACK WON: this round was lost", "unjudged": "could not be judged"}

ONE = '["one"]'
TARGET_ADDRESS = f"aws_lambda_function.target{ONE}"
ALIAS_ADDRESS = f"aws_lambda_alias.target{ONE}"
FUNCTION_ADDRESSES = {TARGET_ADDRESS: TARGET, f"aws_lambda_function.healer{ONE}": "arena-healer",
                      **{f'aws_lambda_function.part["{name}"]': f"arena-{name}" for name in ("door", "round", "judge", "reset")}}
# Terraform's -target takes what the receiver depends on as whole resources, so on the first deploy all the log groups come with
# it. They are empty.
BROKEN_ALONE = {TARGET_ADDRESS, *(f'aws_cloudwatch_log_group.function["{name}"]' for name in ("door", "round", "judge", "reset", "target", "healer"))}
# What may differ between what was looked at and what is applied after the broken version got its number: the numbers of the
# versions, and the time of change that AWS gives a function whose settings change.
FOLLOWS = ("environment[0].variables.ARENA_GOOD", "environment[0].variables.ARENA_BROKEN", "last_modified")


def _each(kind, *keys):
    return {f'{kind}["{key}"]' for key in keys}


def _one(*kinds):
    return {f"{kind}{ONE}" for kind in kinds}


# Everything the stack may consist of. Anything else in a plan stops the deploy: no role and no right, which are the bootstrap's.
STACK = (
    _each("aws_cloudwatch_log_group.function", "door", "round", "judge", "reset", "target", "healer")
    | _each("aws_lambda_function.part", "door", "round", "judge", "reset")
    | _each("aws_lambda_function_event_invoke_config.once", "round", "judge", "reset")
    | _each("aws_cloudwatch_metric_alarm.requests", "door-five-minutes", "door-a-day", "target-five-minutes", "target-a-day")
    | _one(
        "aws_lambda_function.target", "aws_lambda_function.healer", "aws_lambda_alias.target", "aws_lambda_function_url.target",
        "aws_lambda_function_url.door", "aws_lambda_permission.target_url", "aws_lambda_permission.target_through_url",
        "aws_lambda_permission.door_url", "aws_lambda_permission.door_through_url", "aws_lambda_permission.clock",
        "aws_dynamodb_table.rounds", "aws_dynamodb_table.records", "aws_dynamodb_table.copy", "aws_dynamodb_table.moments",
        "aws_cloudwatch_event_rule.clock", "aws_cloudwatch_event_target.clock",
        "aws_cloudwatch_event_rule.stop", "aws_cloudwatch_event_target.stop", "aws_cloudwatch_event_rule.stop_failed",
        "aws_cloudwatch_event_target.stop_failed", "aws_cloudwatch_metric_alarm.stop_failed", "aws_cloudwatch_metric_alarm.stuck",
        "aws_ssm_document.stop",
    )
)

# What holds no data and no address that someone else knows, and so may be made again. Never a table, an address or
# the pointer.
REMADE = {
    "aws_cloudwatch_event_rule.clock", "aws_cloudwatch_event_rule.stop", "aws_cloudwatch_event_rule.stop_failed", "aws_cloudwatch_event_target.clock",
    "aws_cloudwatch_event_target.stop", "aws_cloudwatch_event_target.stop_failed", "aws_cloudwatch_metric_alarm.requests", "aws_cloudwatch_metric_alarm.stop_failed", "aws_cloudwatch_metric_alarm.stuck",
    "aws_lambda_function_event_invoke_config.once", "aws_lambda_permission.clock", "aws_lambda_permission.door_through_url", "aws_lambda_permission.door_url",
    "aws_lambda_permission.target_through_url", "aws_lambda_permission.target_url", "aws_ssm_document.stop",
}


# What arena.json says


LIMITS = {
    "stop_door_in_5_minutes": 100_000, "stop_door_in_a_day": 1_000_000,
    "stop_target_in_5_minutes": 100_000, "stop_target_in_a_day": 1_000_000,
}


def read_settings(path=SETTINGS):
    """arena.json, checked. The image is null until there is one that the arena may run."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise Stop("arena.json is not JSON.") from None
    if not isinstance(settings, dict) or set(settings) != {"image", "on", *LIMITS}:
        raise Stop("arena.json does not have exactly its six names.")
    image = settings["image"]
    if image is not None:
        if not isinstance(image, dict) or set(image) != {"digest", "commit"}:
            raise Stop("The image in arena.json has to be null, or a digest and a commit.")
        if not re.fullmatch("sha256:[0-9a-f]{64}", str(image["digest"])) or not re.fullmatch("[0-9a-f]{40}", str(image["commit"])):
            raise Stop("The image in arena.json has to be named by its fingerprint and its whole commit.")
    if type(settings["on"]) is not bool or (settings["on"] and image is None):
        raise Stop("on in arena.json has to be true or false, and can be true only once there is an image.")
    for name, most in LIMITS.items():
        if type(settings[name]) is not int or not 1 <= settings[name] <= most:
            raise Stop(f"{name} has to be a whole number from 1 to {most}.")
    return settings


def arena_subject(path=None):
    try:
        subject = json.loads((path or ARENA_SUBJECTS).read_text(encoding="utf-8"))[REPO][ENVIRONMENT]
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop("bootstrap/arena.json does not say who the arena's workflow is. The bootstrap makes that, with the arena's roles.") from None
    if not re.fullmatch(rf"repo:{OWNER}@[0-9]+/{REPO}@[0-9]+:environment:{ENVIRONMENT}:ref:refs/heads/main", str(subject)):
        raise Stop("The subject in bootstrap/arena.json does not have the exact form that the arena's identity is given to.")
    return subject


def sign_in_with_github(step, env, send):
    needed, audience, _ = CLOUDS["aws"]
    if env.get("GITHUB_REPOSITORY") != f"{OWNER}/{REPO}":
        raise Stop("This is not the repo that the arena is deployed from.")
    missing = [name for name in needed if not env.get(name)]
    if missing:
        raise Stop(f"Not set: {', '.join(missing)}.")
    wanted = SUBJECTS[REPO]["plan"] if step == "look" else arena_subject()
    token = github_token(audience, env, send)
    if subject_of(token) != wanted:
        raise Stop("GitHub's subject is not the one that this step needs.")
    return token


# The files


def packages(image, env, run, work):
    """The receiver's and the healer's files, taken out of the signed image by its fingerprint, and the Python parts, each as a zip
    that is the same byte for byte each time. None of them before there is an image."""
    if image is None:
        return {}
    reference, bare = f"{live.IMAGE}@{image['digest']}", {"PATH": env["PATH"], "HOME": str(work)}
    for command in (["docker", "pull", "--quiet", reference], ["docker", "create", "--name", "arena-files", reference]):
        if live.call(run, command, bare, timeout=600).returncode:
            raise Stop("The image could not be fetched.")
    zipped = {}
    try:
        for name, inside in FILES.items():
            if live.call(run, ["docker", "cp", f"arena-files:{inside}", str(work / name)], bare, timeout=300).returncode:
                raise Stop(f"The image has no files of the {name}.")
    finally:
        live.call(run, ["docker", "rm", "arena-files"], bare, timeout=120)
    for name in FILES:
        live.any_processor(work / name)
        zipped[name] = live.pack(work / name, work / f"{name}.zip")
    (work / "parts").mkdir()
    for name in PARTS:
        shutil.copyfile(ARENA / "parts" / name, work / "parts" / name)
    zipped["parts"] = live.pack(work / "parts", work / "parts.zip")
    return zipped


@contextlib.contextmanager
def workplace(env):
    """The job's folder. Always the same path, because the zips' paths are part of the plan."""
    if not env.get("RUNNER_TEMP"):
        raise Stop("RUNNER_TEMP is not set.")
    folder = pathlib.Path(env["RUNNER_TEMP"]) / "arena"
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise Stop("The job's folder is there already.") from None
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# Terraform


class Terraform(live.Terraform):
    def __init__(self, env, run, work, secret):
        super().__init__(env, run, work, secret)
        self.folder = ARENA / "infra"

    def init_without_state(self):
        """For a look before there is a state. The backend would write an empty one, so this copy of the stack uses none."""
        copy = self.work / "stack"
        shutil.copytree(ARENA, copy, ignore=shutil.ignore_patterns(".terraform", "__pycache__"))
        self.folder = copy / "infra"
        (self.folder / "local_override.tf").write_text('terraform {\n  backend "local" {}\n}\n', encoding="utf-8")
        self.init()

    def plan(self, lock, name, target=None, **variables):
        self.env |= {f"TF_VAR_{key}": str(value) for key, value in variables.items() if value is not None}
        file = str(self.work / name)
        only = [f"-target={target}"] if target else []
        self("plan", "-no-color", f"-out={file}", "-lock-timeout=60s" if lock else "-lock=false", *only)
        return json.loads(self("show", "-json", file))

    def apply(self, name):
        # No output is read or printed: the stack has none, and the addresses are nobody's business in a log.
        self("apply", "-no-color", str(self.work / name))


def changes(plan, part=False):
    """What the plan would do, in words. Stops if that is more than adding to this stack or adjusting it. part: the plan of the
    receiver alone, which Terraform itself calls incomplete."""
    if plan.get("errored") or (plan.get("complete") is False and not part):
        raise Stop("The plan is not complete.")
    if set(plan) - live.PARTS:
        raise Stop("The plan has a part that nobody would be shown.")
    for name in ("planned_values", "prior_state", "configuration", "variables", "resource_drift", "output_changes"):
        live.one_cloud(plan.get(name) or {}, f"the plan's {name}")
    lines = []
    for address, change in live.moves(plan):
        if address not in STACK or (part and address not in BROKEN_ALONE):
            raise Stop("The plan has something in it that does not belong there.")
        live.one_cloud({"before": change.get("before") or {}, "after": change.get("after") or {}}, "a change")
        replace = change["actions"] in (["delete", "create"], ["create", "delete"]) and re.sub(r"\[.*\]$", "", address) in REMADE
        if change["actions"] not in (["create"], ["update"]) and not replace:
            raise Stop(f"{address} would be deleted or replaced. A deploy never does that; a person does it by hand, if at all.")
        names, later = live.touched(change)
        detail = ": " + ", ".join(names) + (f" (not known yet: {', '.join(later)})" if later else "") if change["actions"] == ["update"] else ""
        lines.append(f"{'replace' if replace else change['actions'][0]} {address}{detail}")
    return lines or ["nothing to change"]


def show(heading, lines):
    print(heading)
    for line in lines:
        print(f"     {line}", flush=True)


def planned(plan, address=TARGET_ADDRESS):
    """What a resource is to be, as far as the plan knows it."""
    for resource in plan.get("planned_values", {}).get("root_module", {}).get("resources", []):
        if resource["address"] == address:
            return resource["values"]
    return None


KEPT_BY_THE_VERSION = ("source_code_hash", "role", "runtime", "handler", "memory_size", "timeout", "architectures", "environment", "reserved_concurrent_executions")


def without_numbers(value):
    return {path: leaf for path, leaf in live.leaves(value or {}) if path not in FOLLOWS}


def as_looked_at(looked, now):
    """The second plan, after the broken version got its number, may differ from the one that was looked at only in the numbers of
    the versions and in what the first step did to the receiver."""
    seen = dict(live.moves(looked))
    for address, change in live.moves(now):
        # A plan that starts from other copies than the one that was looked at would set them against whoever changed them. Only
        # the receiver's may differ: the first step left them as declared.
        if address in FUNCTION_ADDRESSES and change["actions"] != ["create"]:
            stands, first = (change.get("before") or {}).get(RESERVED), seen.get(address)
            wanted = COPIES[FUNCTION_ADDRESSES[address]]
            if address != TARGET_ADDRESS and first is not None:
                wanted = (first.get("before") or {}).get(RESERVED)
            if stands != wanted:
                raise Stop(f"{address} has other copies now than when it was looked at. Run all jobs again.")
        if address in (TARGET_ADDRESS, ALIAS_ADDRESS) and change["actions"] in (["create"], ["update"]):
            continue
        first = seen.get(address)
        if first is None:
            if change["actions"] == ["update"] and set(sum(live.touched(change), [])) <= set(FOLLOWS):
                continue
            raise Stop(f"{address} changes now, and did not when it was looked at. Run all jobs again.")
        if first["actions"] != change["actions"] or any(without_numbers(first.get(part)) != without_numbers(change.get(part)) for part in ("after", "after_unknown")):
            raise Stop(f"{address} changes otherwise than it was looked at. Run all jobs again.")
    ours, theirs = planned(now) or {}, planned(looked) or {}
    if any(ours.get(name) != theirs.get(name) for name in KEPT_BY_THE_VERSION):
        raise Stop("The receiver would be another one than was looked at. Run all jobs again.")


# AWS


MISSING = {"ResourceNotFoundException"}


def of(aws, what, function, *more):
    return aws("lambda", what, "--function-name", function, *more, missing=MISSING)


def versions(aws):
    """The receiver's published versions, the oldest first."""
    found = (of(aws, "list-versions-by-function", TARGET) or {}).get("Versions", [])
    return sorted((version for version in found if version["Version"] != "$LATEST"), key=lambda version: int(version["Version"]))


def table_of(version):
    return version.get("Environment", {}).get("Variables", {}).get("PLATFORM_LIVE_TABLE")


def broken_version(found, package, values=None):
    """The newest published version that is the broken form of these files, and, once the plan has said them, of these settings."""
    sha = base64.b64encode(hashlib.sha256(package.read_bytes()).digest()).decode()
    for version in reversed(found):
        if table_of(version) != NOWHERE or version.get("CodeSha256") != sha:
            continue
        if values is not None:
            wanted = dict((values.get("environment") or [{}])[0].get("variables") or {}) | {"PLATFORM_LIVE_TABLE": NOWHERE}
            made = (version.get("Environment", {}).get("Variables"), version.get("Role"), version.get("Runtime"), version.get("Handler"), version.get("MemorySize"), version.get("Timeout"), version.get("Architectures"))
            if made != (wanted, *(values.get(name) for name in ("role", "runtime", "handler", "memory_size", "timeout", "architectures"))):
                continue
        return version["Version"]
    return None


def behind(aws):
    """Whether what answers is not the newest that a deploy brought (live-aws/deploy/deploy.py says why Terraform cannot tell)."""
    newest = of(aws, "get-function-configuration", TARGET)
    if newest is None:
        return False
    answers = of(aws, "get-function-configuration", TARGET, "--qualifier", POINTER) or {}
    return any(newest.get(name) != answers.get(name) for name in live.PUBLISHED)


# The rounds


def read_item(aws, pk, sk):
    found = aws("dynamodb", "get-item", "--table-name", ROUNDS_TABLE, "--key", json.dumps(common.packed({"pk": pk, "sk": sk})), "--consistent-read", missing=MISSING)
    item = (found or {}).get("Item")
    return common.unpacked(item) if item else None


def the_round(aws):
    """(state, lease) of the one item that says whether a round is under way, or None where there is none yet."""
    item = read_item(aws, "now", "now")
    return (item["state"], item["lease"]) if item else None


def quiet(found, moment):
    # A lease that is over means that nothing of it is alive: AWS ends every part before that.
    return found is None or found[0] in ("free", "stuck") or found[1] <= moment


def wait_for_no_round(aws, sleep, clock, tries=60):
    for _ in range(tries):
        if quiet(the_round(aws), clock()):
            return
        sleep(10)
    raise Stop("Rounds keep being under way. Start this again in a few minutes.")


def change_round(aws, update, condition, values, names):
    """True if it was written, False if its condition did not hold."""
    found = aws("dynamodb", "update-item", "--table-name", ROUNDS_TABLE, "--key", json.dumps(NOW), "--update-expression", update,
                "--condition-expression", condition, "--expression-attribute-names", json.dumps(names),
                "--expression-attribute-values", json.dumps(values), missing={"ConditionalCheckFailedException"})
    return found is not None


def hold(aws, sleep, clock, tries=90):
    """Takes the arena for this deploy: nobody can start a round, and the reset leaves it alone until the time is over. Gives the
    end of that time, or None where there is no arena yet."""
    for _ in range(tries):
        found = the_round(aws)
        if found is None:
            return None
        moment = int(clock())
        # A judge that died leaves all that it would have counted. The clock's reset counts it, so it is given the time for that;
        # a deploy that took the round now would have it written down as not judged. Where the reset has no copy (after a stop),
        # nothing comes, and after its time the deploy takes the round all the same.
        if found[0] == "judging" and moment < found[1] + common.RESET_LEASE:
            sleep(10)
            continue
        values = {":stuck": {"S": "stuck"}, ":free": {"S": "free"}, ":until": {"N": str(moment + HELD)}, ":now": {"N": str(moment)}}
        if change_round(aws, "SET #state = :stuck, #lease = :until", "#state = :free OR #state = :stuck OR #lease <= :now", values, {"#state": "state", "#lease": "lease"}):
            print("The arena is held for this deploy: no round starts.")
            return moment + HELD
        sleep(10)
    raise Stop("Rounds keep being under way. Start this again in a few minutes.")


def release(aws, until):
    """Gives the arena back to the reset, which tries it at the clock's next minute."""
    if until is None:
        return
    values = {":stuck": {"S": "stuck"}, ":until": {"N": str(until)}, ":zero": {"N": "0"}}
    change_round(aws, "SET #lease = :zero", "#state = :stuck AND #lease = :until", values, {"#state": "state", "#lease": "lease"})


def wait_until_tried(aws, sleep, tries=60):
    """The reset has put everything back and tried one message. Red if it could not."""
    for _ in range(tries):
        found = the_round(aws)
        if found and found[0] not in ("stuck", "resetting"):
            print("The arena was put back and tried: it takes a message and keeps it.")
            return
        sleep(10)
    raise Stop("The arena was not tried with success, so nobody can start a round. See the logs of arena-reset; the usual cause is that "
               "the parameter /arena/signing is not there.")


# The owner's rounds


def wait_until(aws, sleep, clock, ready):
    """Looks until ready(the item "now") says yes. Red if the arena is stuck, or if it takes too long."""
    end = clock() + LONGEST_WAIT
    while clock() < end:
        now = read_item(aws, "now", "now")
        if now is None:
            raise Stop("The arena has not been deployed yet.")
        if ready(now):
            return
        if now["state"] == "stuck":
            raise Stop("The arena is stuck: nobody can start a round. A deploy holds it, or the reset's try failed (see its logs).")
        sleep(10)
    raise Stop("The arena did not get there in time. See the logs of its parts.")


def ask_door(aws, work, attack):
    """The door takes a direct call as the owner's. Gives the round's name."""
    out = work / "answer.json"
    told = aws("lambda", "invoke", "--function-name", DOOR, "--cli-binary-format", "raw-in-base64-out", "--payload", json.dumps({"attack": attack}), str(out))
    if told.get("FunctionError"):
        raise Stop("The door failed. See its log.")
    answered = json.loads(out.read_text(encoding="utf-8"))
    if answered.get("status") != 202 or not common.ROUND.fullmatch(str(answered.get("round"))):
        why = {"day": "the day's rounds are used up", "busy": "another round is under way or has just been", "off": "it is off"}.get(answered.get("error"), "no reason that is known")
        raise Stop(f"The door refused: {why}.")
    return answered["round"]


def play_rounds(aws, work, attacks, sleep, clock):
    """One round after the other. A lost round is a result. A round that could not be judged makes the run red at its end."""
    began, lost, unjudged = clock(), 0, 0
    for number, attack in enumerate(attacks, 1):
        # Room for a round's three waits before the sign-in ends: for the place, for the verdict, and until it is free again.
        if clock() - began > SIGNED_IN - 3 * LONGEST_WAIT:
            raise Stop("There is not enough left of the sign-in for another round. Start the step again for the rest.")
        wait_until(aws, sleep, clock, lambda now: now["state"] == "free" and now["next"] + AHEAD <= clock())
        name = ask_door(aws, work, attack)
        print(f"Round {number} of {len(attacks)}: {attack}, {name}", flush=True)
        wait_until(aws, sleep, clock, lambda _: read_item(aws, name, "verdict") is not None)
        told = read_item(aws, name, "verdict")
        print(f"     {attack}, {name}: {RESULTS[told['result']]}; why: {', '.join(told['why']) or '-'}; "
              f"down {told['down']} s; sent {told['sent']}; stored {told['stored']}", flush=True)
        lost += told["result"] == "won"
        unjudged += told["result"] == "unjudged"
        wait_until(aws, sleep, clock, lambda now: now["state"] == "free")
    print(f"Rounds: {len(attacks)}. Lost to the attack: {lost}. Could not be judged: {unjudged}.")
    if unjudged:
        raise Stop("A round could not be judged.")


# The public addresses and who may call


THROUGH_CLOUDFRONT = {"arena-door-address": "lambda:InvokeFunctionUrl", "arena-door-through-address": "lambda:InvokeFunction"}
DISTRIBUTION = re.compile(r"arn:aws:cloudfront::[0-9]{12}:distribution/[A-Z0-9]+")


def statement_right(function, statement):
    if function == "arena-reset" and statement.get("Sid") == "clock":
        source = (statement.get("Condition") or {}).get("ArnLike", {}).get("AWS:SourceArn", "")
        return (statement.get("Effect") == "Allow" and statement.get("Principal") == {"Service": "events.amazonaws.com"}
                and statement.get("Action") == "lambda:InvokeFunction" and set(statement["Condition"]) == {"ArnLike"} and source.endswith(":rule/arena-clock"))
    if function == DOOR and statement.get("Sid") in THROUGH_CLOUDFRONT:
        # The bootstrap's, for its distribution in front of the door: one distribution of this account, and no wildcard.
        source = (statement.get("Condition") or {}).get("ArnLike", {}).get("AWS:SourceArn", "")
        return (statement.get("Effect") == "Allow" and statement.get("Principal") == {"Service": "cloudfront.amazonaws.com"}
                and statement.get("Action") == THROUGH_CLOUDFRONT[statement["Sid"]] and bool(DISTRIBUTION.fullmatch(source))
                and set(statement["Condition"]) <= {"ArnLike", "StringEquals"}
                and statement["Condition"].get("StringEquals", {"lambda:FunctionUrlAuthType": "AWS_IAM"}) == {"lambda:FunctionUrlAuthType": "AWS_IAM"})
    if function not in PUBLIC:
        return False
    action, held_by = {**live.POLICY, **live.PROVIDER}.get(statement.get("Sid"), (None, ("", "", "")))
    return (action is not None and statement.get("Effect") == "Allow" and statement.get("Principal") in ("*", {"AWS": "*"})
            and statement.get("Action") == action and live.held(statement.get("Condition"), *held_by))


def nothing_else_reaches_it(aws):
    """Terraform reads only what it made. So: each function's policy holds only this stack's statements, only the door and the
    receiver's pointer have an address, the receiver has its one pointer and no other function any, and nothing makes Lambda call
    one of them. A door that anybody may call directly would take them for the owner."""
    for function in COPIES:
        if of(aws, "get-function-configuration", function) is None:
            continue
        pointers = (of(aws, "list-aliases", function) or {}).get("Aliases", [])
        names = [pointer.get("Name") for pointer in pointers]
        if names not in ([[], [POINTER]] if function == TARGET else [[]]):
            raise Stop(f"{function} has a pointer that this stack does not say.")
        if any((pointer.get("RoutingConfig") or {}).get("AdditionalVersionWeights") for pointer in pointers):
            raise Stop("The pointer has to stand on one version, for every call.")
        qualifiers = [[]] + [["--qualifier", name] for name in names]
        if function == TARGET:
            qualifiers += [["--qualifier", version["Version"]] for version in versions(aws)]
        for qualifier in qualifiers:
            found = of(aws, "get-policy", function, *qualifier) or {}
            for statement in json.loads(found.get("Policy", "{}")).get("Statement", []):
                # A published version has no policy of its own.
                if qualifier[1:] not in ([], [POINTER]) or not statement_right(function, statement):
                    raise Stop(f"The policy of {function} lets something more call it than this stack says.")
        allowed = {f"{TARGET}:{POINTER}"} if function == TARGET else {function} if function in PUBLIC else set()
        for address in (of(aws, "list-function-url-configs", function) or {}).get("FunctionUrlConfigs", []):
            if address.get("FunctionArn", "").partition(":function:")[2] not in allowed or address.get("AuthType") != "NONE":
                raise Stop(f"{function} has an address that this stack does not say.")
        if (aws("lambda", "list-event-source-mappings", "--function-name", function, missing=MISSING) or {}).get("EventSourceMappings"):
            raise Stop(f"Something makes Lambda call {function} that this stack does not say.")
    for rule in ("arena-clock", "arena-stop", "arena-stop-failed"):
        targets = aws("events", "list-targets-by-rule", "--rule", rule, missing=MISSING)
        if targets is not None and len(targets.get("Targets", [])) > 1:
            raise Stop(f"The rule {rule} has more targets than this stack says.")


def only_as_said(aws):
    try:
        nothing_else_reaches_it(aws)
    except Stop as problem:
        print(problem, flush=True)
        return False
    return True


# Off and on


def standing(aws, function):
    """How many may run at once: None where there is no function, live.UNLIMITED when nothing is reserved."""
    found = of(aws, "get-function", function)
    return None if found is None else found.get("Concurrency", {}).get("ReservedConcurrentExecutions", live.UNLIMITED)


def put(aws, function, copies, sleep, tries=20):
    if standing(aws, function) is None:
        print(f"{function}: not there")
        return
    aws("lambda", "put-function-concurrency", "--function-name", function, "--reserved-concurrent-executions", str(copies))
    for _ in range(tries):
        if standing(aws, function) == copies:
            print(f"{function}: {copies} at once")
            return
        sleep(5)
    raise Stop(f"AWS has not done it for {function} yet. Run this step again.")


def stopped_meanwhile(aws, off):
    """Those that are at 0 now and were not when this deploy looked: a stop came. off: the names that were."""
    return [function for function in STOPPED if function not in off and standing(aws, function) == 0]


def all_copies(aws, sleep):
    """The copies of those that a stop takes, by their names, without those that do not exist yet. None if AWS does not say, asked
    three times."""
    for attempt in range(TRIES):
        if attempt:
            sleep(BETWEEN)
        try:
            found = {function: standing(aws, function) for function in STOPPED}
            return {function: copies for function, copies in found.items() if copies is not None}
        except Exception as problem:
            print(f"The copies could not be looked up ({type(problem).__name__}).", flush=True)
    return None


def half_off(copies):
    """Whether one is at 0 while another is on, or nobody can say."""
    return copies is None or 0 in copies.values() and any(copies.values())


def refuse_if_stopped(aws, off):
    stopped = stopped_meanwhile(aws, off)
    if stopped:
        raise Stop(f"The arena was stopped while this deploy ran ({', '.join(stopped)} at 0). Nothing more is applied, and the "
                   "automatic stop is not armed again. A stop always wins. Once the arena may be on, run the step start, or deploy again.")


def taken_off(aws, function, sleep, tries=20):
    try:
        put(aws, function, 0, sleep, tries)
    except Exception as problem:
        # Whatever it is, the others and the last switch-off still have to happen. Not the problem itself, which could quote a command.
        print(problem if isinstance(problem, Stop) else f"{function}: {type(problem).__name__}", flush=True)
        return False
    return True


def switch_off(aws, sleep):
    # All of them once, before any is tried again: one that fails does not keep the others on.
    failed = [function for function in STOPPED if not taken_off(aws, function, sleep)]
    for _ in range(TRIES - 1):
        if failed:
            sleep(BETWEEN)
            # AWS was told often enough to look: a short look after each try.
            failed = [function for function in failed if not taken_off(aws, function, sleep, tries=2)]
    print(f"Waiting {WAIT_FOR_THE_RUNNING} seconds: a round, a healer or a reset that runs already could set the receiver's copies.", flush=True)
    sleep(WAIT_FOR_THE_RUNNING)
    for attempt in range(TRIES):
        if attempt:
            sleep(BETWEEN)
        if taken_off(aws, TARGET, sleep, tries=2 if attempt else 20):
            failed = [function for function in failed if function != TARGET]
            break
    else:
        failed += [TARGET] if TARGET not in failed else []
    if failed:
        raise Stop(f"NOT off: {', '.join(failed)}. Run this step again.")


def a_stop_wins(aws, sleep, step):
    """Some of what start or a deploy gave back may be what a stop had just taken: so everything goes off again."""
    print(f"A stop came while {step} ran. A stop always wins: everything goes off again.", flush=True)
    switch_off(aws, sleep)
    raise Stop(f"The arena was stopped while {step} ran, and it is off. A stop always wins.")


def watch_for_a_stop(aws, sleep, step):
    """A stop's last switch-off comes WAIT_FOR_THE_RUNNING after its first, so this looks a little longer than that."""
    for _ in range(WAIT_FOR_THE_RUNNING // 10 + 3):
        sleep(10)
        found = [standing(aws, function) for function in STARTED]
        if 0 in found:
            a_stop_wins(aws, sleep, step)
        if found != [COPIES[function] for function in STARTED]:
            raise Stop("It is not on as it should be. Look at what changed it, and run this step again.")


def calls(aws, function, seconds, moment):
    window = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment - seconds)), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))]
    found = aws("cloudwatch", "get-metric-statistics", "--namespace", "AWS/Lambda", "--metric-name", "Invocations",
                "--dimensions", f"Name=FunctionName,Value={function}", "--start-time", window[0], "--end-time", window[1],
                "--period", str(seconds), "--statistics", "Sum")
    return int(sum(point.get("Sum", 0) for point in found.get("Datapoints", [])))


def quiet_enough(aws, settings, moment):
    """While the calls of the last five minutes or day are above the limits, the stop would fire again at once."""
    for function, who in PUBLIC.items():
        for seconds, span, words in ((300, "in_5_minutes", "five minutes"), (86400, "in_a_day", "day")):
            name = f"stop_{who}_{span}"
            counted = calls(aws, function, seconds, moment)
            if counted > settings[name]:
                raise Stop(f"The last {words} still hold {counted} calls of {function}, more than {settings[name]}: the stop would fire "
                           f"again. Start once they have left that window, or raise {name} by a pull request.")


def rearm(aws):
    """EventBridge starts the stop only when an alarm turns to ALARM, so each goes back to OK."""
    for alarm in ALARMS:
        aws("cloudwatch", "set-alarm-state", "--alarm-name", alarm, "--state-value", "OK", "--state-reason", "Switched on by the arena's workflow",
            missing={"ResourceNotFound", "ResourceNotFoundException"})
    print("The automatic stop is armed again.")


def start(aws, settings, sleep, clock):
    """Gives the copies back and arms the automatic stop. A stop always wins: after its own switches, start watches for longer
    than a stop takes, and if one of the copies is 0 again it takes everything off and ends red."""
    there = standing(aws, TARGET) is not None
    if there:
        # A deploy may have switched it off for this.
        nothing_else_reaches_it(aws)
        quiet_enough(aws, settings, clock())
    for function in STARTED:
        try:
            put(aws, function, COPIES[function], sleep)
        except Stop:
            if there and standing(aws, function) == 0:
                a_stop_wins(aws, sleep, "start")
            raise
    if not there:
        return
    # After the switch: an alarm that turns now finds the arena on, and stops it.
    rearm(aws)
    watch_for_a_stop(aws, sleep, "start")


def room_for_the_copies(aws, plan):
    """AWS refuses reserved copies that would leave the account fewer than 100 unreserved. A first create that fails so leaves a
    function that every later plan wants to replace, which a deploy never does. So it is asked before anything is made."""
    more = 0
    for address, change in live.moves(plan):
        if address in FUNCTION_ADDRESSES:
            before, after = ((change.get(part) or {}).get(RESERVED) for part in ("before", "after"))
            more += max(0, max(0, after or 0) - max(0, before or 0))
    if not more:
        return
    free = aws("lambda", "get-account-settings")["AccountLimit"]["UnreservedConcurrentExecutions"]
    print(f"The account has {free} copies that nobody has reserved; this reserves {more} more.")
    if free - more < MUST_STAY_UNRESERVED:
        raise Stop(f"AWS would refuse that: at least {MUST_STAY_UNRESERVED} have to stay unreserved. Nothing is made. Raise the account's "
                   "limit of Lambda's concurrent executions first.")


def someone_hears_the_mails(aws, account):
    """Red unless the topic of the stop's mails has a confirmed subscription. It counts them only."""
    topic = f"arn:aws:sns:{live.REGION}:{account}:{MAIL}"
    found = aws("sns", "list-subscriptions-by-topic", "--topic-arn", topic, missing={"NotFound"})
    if found is None:
        raise Stop(f"The topic {MAIL} is not there, so nobody would get a mail of the stop.")
    confirmed = sum(1 for one in found.get("Subscriptions", []) if str(one.get("SubscriptionArn", "")).startswith(f"{topic}:"))
    print(f"{MAIL}: {confirmed} confirmed subscription{'' if confirmed == 1 else 's'}.")
    if not confirmed:
        raise Stop(f"Nobody would get a mail of the stop: the topic {MAIL} has no confirmed subscription.")


# Look and apply


def has_state(aws, env):
    found = aws("s3api", "head-object", "--bucket", env["AWS_STATE_BUCKET"], "--key", STATE, missing={"404", "NotFound", "NoSuchKey"})
    return found is not None and found.get("ContentLength", 0) > 0


class Looked:
    """What would be done: the whole plan with the good release, and the receiver's alone if a broken version is to be published first."""

    def __init__(self, aws, terraform, zipped, settings, env, lock):
        self.aws, self.terraform, self.zipped, self.lock, self.account = aws, terraform, zipped, lock, env["AWS_ACCOUNT_ID"]
        published = versions(aws) if zipped else []
        candidate = broken_version(published, zipped["target"]) if zipped else None
        self.good = self.plan("good.tfplan", release="good", broken_version=candidate or "0")
        show("The stack:", changes(self.good))
        # Also when the newest published version is a broken one: then a deploy stopped half way, and the pointer must not go there.
        self.need = bool(zipped) and (candidate is None or broken_version(published, zipped["target"], planned(self.good)) != candidate
                                      or table_of(published[-1]) == NOWHERE)
        self.broken = None
        if self.need:
            self.broken = self.plan("broken.tfplan", target=TARGET_ADDRESS, release="broken", broken_version="0")
            show("Before that, a broken version of the receiver for the attack, published first:", changes(self.broken, part=True))
        marks = [terraform.mark(plan, settings, env) for plan in (self.good, self.broken) if plan is not None]
        # It is public, so it depends on values that are not.
        self.mark = hmac.new(terraform.secret.encode(), json.dumps(marks).encode(), "sha256").hexdigest()

    def plan(self, name, **more):
        packages = {f"{key}_package": path for key, path in self.zipped.items()}
        return self.terraform.plan(self.lock, name, account_id=self.account, **packages, **more)

    def apply(self, off):
        """off: who was at 0 when this deploy looked. Anybody else at 0 has been stopped since, and then nothing more is applied."""
        refuse_if_stopped(self.aws, off)
        if not self.need:
            self.terraform.apply("good.tfplan")
        else:
            self.terraform.apply("broken.tfplan")
            number = broken_version(versions(self.aws), self.zipped["target"], planned(self.good))
            if number is None:
                raise Stop("AWS has not published the broken version. Run this workflow again, step deploy.")
            print(f"The broken version is number {number}.")
            second = self.plan("second.tfplan", release="good", broken_version=number)
            show("Now everything:", changes(second))
            # The first step switched the receiver on, if it was off.
            refuse_if_stopped(self.aws, off - {TARGET})
            as_looked_at(self.good, second)
            self.terraform.apply("second.tfplan")
        if self.zipped and behind(self.aws):
            # Published, so that the next plan sees it; Terraform then moves the pointer and tells the parts its number.
            of(self.aws, "publish-version", TARGET)
            raise Stop("The pointer does not stand on the newest files and settings under a number of their own. Run this workflow again, step deploy.")


def prepare(token, env, run, work, settings, lock):
    keys, aws = live.sign_in_to_aws(token, env, run, work)
    zipped = packages(settings["image"], env, run, work)
    terraform = Terraform(keys, run, work, env["AWS_ACCOUNT_ID"] + env["AWS_STATE_BUCKET"])
    # The bootstrap gives both of its buckets the same digits.
    terraform.env["TF_VAR_results_bucket"] = "arena-results-" + env["AWS_STATE_BUCKET"].removeprefix("tfstate-")
    if lock or has_state(aws, env):
        terraform.init(bucket=env["AWS_STATE_BUCKET"])
    else:
        terraform.init_without_state()
    return aws, terraform, zipped


def look_at(aws, terraform, zipped, settings, env, lock):
    looked = Looked(aws, terraform, zipped, settings, env, lock)
    room_for_the_copies(aws, looked.good)
    for function in COPIES:
        found = standing(aws, function)
        if found is not None and found != COPIES[function]:
            print(f"{function} now: {found} at once")
    nothing_else_reaches_it(aws)
    print(f"arena.json: {hashlib.sha256(SETTINGS.read_bytes()).hexdigest()}", flush=True)
    return looked


def deploy(token, env, run, work, settings, sleep, clock):
    aws, terraform, zipped = prepare(token, env, run, work, settings, lock=True)
    held = hold(aws, sleep, clock)
    off, applying, kept = set(), False, False
    try:
        # Before the plans: a stop that comes while they are made has to count as a new one.
        off = {function for function in STOPPED if standing(aws, function) == 0}
        looked = look_at(aws, terraform, zipped, settings, env, lock=True)
        if not hmac.compare_digest(looked.mark, env["FINGERPRINT"]):
            refuse_if_stopped(aws, off)
            raise Stop("This is not what was looked at. Run all jobs again, so that someone can look at it.")
        # A deploy switches on what a stop took off: the same wait as for a start.
        if any(standing(aws, function) == 0 for function in PUBLIC):
            quiet_enough(aws, settings, clock())
        applying = True
        looked.apply(off)
        if zipped:
            # The deploy's role can give more than main.tf asks for (bootstrap/aws/arena.tf), so what it gave is read again.
            nothing_else_reaches_it(aws)
            # Everything is on now, so any 0 is a stop's. AWS may take a moment to say what the apply did.
            for _ in range(6):
                if not stopped_meanwhile(aws, set()):
                    break
                sleep(5)
            # A stop that came during the apply has not reached what Terraform set after it. This ends the deploy, and what follows
            # below takes the rest off, before the reset gets the arena back.
            refuse_if_stopped(aws, set())
            rearm(aws)
            if off:
                # What this deploy switched on was off, so a stop in the middle of the apply left no trace that Terraform did not
                # write over. Its last switch-off still comes.
                watch_for_a_stop(aws, sleep, "the deploy")
    except BaseException as problem:  # Also one that was cancelled.
        # First why, because what follows can fail too. Of what is no Stop only the kind, as it could quote a command.
        print(f"This deploy did not end well: {problem if isinstance(problem, Stop) else type(problem).__name__}", flush=True)
        if zipped:
            copies = all_copies(aws, sleep)
            # If it was off before, off is where it goes back to: a stop that Terraform wrote over cannot be told from none.
            # And where something more can call it than this stack says, it does not run, whoever opened it.
            if half_off(copies) or any(copies.values()) and (applying and off or not only_as_said(aws)):
                print("The arena was off, or a part of it is, or something more can call it, or nobody can say: so all of it goes off.", flush=True)
                switch_off(aws, sleep)
        raise
    finally:
        # Also after a failure: the reset then puts back what stands, and tries it.
        copies = {} if held is None else all_copies(aws, sleep)
        # A reset that is off brings nothing back.
        kept = half_off(copies) and (copies is None or copies.get("arena-reset") != 0)
        if kept:
            print("The arena stays held, for an hour at most: a part of it is off, or AWS does not say, and the reset would bring the "
                  "receiver back. Look at the copies. If one is at 0: Run the step stop now.", flush=True)
        else:
            release(aws, held)
    if kept:
        raise Stop("Everything was applied, but the arena stays held, as said above. After that hour it is tried by itself.")
    if zipped:
        wait_until_tried(aws, sleep)


def main(argv=None, env=os.environ, run=subprocess.run, send=answer, fetch=get, sleep=time.sleep, clock=time.time):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("look", "apply", "stop", "start", "rounds"))
    parser.add_argument("--attack", choices=(*common.ATTACKS, "all"), help="for rounds")
    parser.add_argument("--times", type=int, choices=range(1, MOST_IN_A_RUN + 1), default=1, help="for rounds")
    args = parser.parse_args(argv)
    try:
        settings = read_settings(SETTINGS)
        if args.step == "rounds":
            if args.attack is None or (args.attack == "all" and args.times != 1):
                raise Stop("rounds needs an attack, and all goes only once.")
            if settings["image"] is None:
                raise Stop("No image yet: nothing of the arena exists.")
        if args.step != "look":
            # Whether a person has approved this, no cloud can see. A rule that is gone is noticed here, before there is a token.
            problems = check_environments(REPO, fetch)
            listing = fetch(f"/repos/{OWNER}/{REPO}/environments") or {}
            problems += environment_problems(REPO, ENVIRONMENT, listing, fetch, True)
            if problems:
                raise Stop(f"Nothing is done, because of the rules on GitHub: {'; '.join(problems)}.")
        if args.step == "apply":
            if not re.fullmatch("[0-9a-f]{64}", env.get("FINGERPRINT", "")):
                raise Stop("Nobody has looked at this yet.")
            for path in ("arena", "bootstrap/scripts", "bootstrap/arena.json", "live-aws/deploy"):
                newest, this = (fetch(f"/repos/{OWNER}/{REPO}/commits?path={path}&sha={at}&per_page=1") or [{}] for at in ("main", env["GITHUB_SHA"]))
                if not newest[0].get("sha") or newest[0]["sha"] != this[0].get("sha"):
                    raise Stop("There is a newer version of the arena on main. Start this workflow again from there.")
        token = sign_in_with_github(args.step, env, send)

        with workplace(env) as work:
            if args.step in ("stop", "start"):
                _, aws = live.sign_in_to_aws(token, env, run, work)
                switch_off(aws, sleep) if args.step == "stop" else start(aws, settings, sleep, clock)
                return 0
            if args.step == "rounds":
                _, aws = live.sign_in_to_aws(token, env, run, work)
                play_rounds(aws, work, list(common.ATTACKS) if args.attack == "all" else [args.attack] * args.times, sleep, clock)
                return 0
            if settings["image"] is None:
                print("No image yet: nothing of the arena exists.")
            else:
                live.check_image(settings["image"], env, run, work)
            if args.step == "apply":
                deploy(token, env, run, work, settings, sleep, clock)
                return 0
            aws, terraform, zipped = prepare(token, env, run, work, settings, lock=False)
            if zipped:
                wait_for_no_round(aws, sleep, clock)
            looked = look_at(aws, terraform, zipped, settings, env, lock=False)
            if zipped:
                someone_hears_the_mails(aws, env["AWS_ACCOUNT_ID"])
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write(f"fingerprint={looked.mark}\n")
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
