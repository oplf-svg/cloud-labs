#!/usr/bin/env python3
"""Takes a bad release of the AWS receiver back, without a person: the job undo of live-aws.yml, after each deploy, while the
variable UNDO is on.

It can do one thing. Its identity may read the function's pointer and move it, and nothing else: no files, no settings, no rights.
AWS cannot say to which version it may go, so this script does: only back to the one that answered before this same run's deploy,
as the deploy wrote it into the pointer's description, only once, and only while nobody else has moved the pointer since.

It takes nobody's word that the release is bad, but for a rehearsal that main orders (live-aws.json). It asks again: as a stranger,
and for the run that the job probe started (bootstrap/scripts/arrived.py). In doubt it does nothing. Then the deploy or the arrival
test is red already, and the owner looks.

A missing delivery is no reason where SLOWED is exactly yes: the arrival test
saw the receiver turn calls away (arrived.py). Wrong answers to strangers still are.

Green: there was nothing to undo, or it was undone and strangers get the right answers again. Whether GitHub's news arrives again,
the jobs after it look. Red: it should have been undone and was not, or going back did not help.
"""

import json
import os
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import deploy  # noqa: E402
from check_sign_in import CLOUDS, OWNER, Unusable, answer, github_token, subject_of  # noqa: E402  deploy.py found its folder

import arrived  # noqa: E402

# Answers that no version gives: AWS itself refuses at the address, or the receiver is off or was stopped.
NOT_ITS_FAULT = {403, 429}
# One wrong answer may be a hiccup of the network or of AWS: a version is at fault only if it gives one this often, one after the other.
TIMES, BETWEEN = 3, 20
# After the move the version that was undone may answer a little longer, so the question is asked again this often.
AFTER, STEP = 4, 30


class Failed(deploy.Stop):
    """It should have been undone, and was not."""


def strangers(address, send, sleep):
    """Why the version should not stay, as far as a stranger can tell, or None. Nothing at all is said where nobody answers."""
    url = address.rstrip("/") + "/" + deploy.FEED
    for what, signed, status, result in deploy.ASKED:
        answered = deploy.stranger(url, signed, send, sleep)
        if answered is None or answered[0] in NOT_ITS_FAULT:
            raise deploy.Stop("The receiver is off, was stopped, or nobody answers. An earlier version would not change that.")
        if deploy.judged(answered, status, result) != "ok":
            return f"A stranger gets a wrong answer to {what}."
    return None


def at_fault(address, send, sleep):
    """What strangers get wrong every time, or None: after one round of right answers it is not sure enough to undo anything."""
    for attempt in range(TIMES):
        if attempt:
            sleep(BETWEEN)
        why = strangers(address, send, sleep)
        if why is None:
            return None
    return why


def right_again(address, send, sleep):
    """After the move: whether strangers get the right answers, waited for."""
    for attempt in range(AFTER):
        if attempt:
            sleep(STEP)
        try:
            if strangers(address, send, sleep) is None:
                print("Strangers get the right answers.")
                return True
        except deploy.Stop:
            pass  # Off, or silent: not right yet.
    return False


def not_arrived(run, this_run, ask):
    """The arrival test's own question, asked once more: what came late is no reason. Nor is a webhook or a secret that was broken
    before: only if the news of this run itself, sent before the new version answered, stands in the list did something break since."""
    if not re.fullmatch("[1-9][0-9]{0,18}", run or ""):
        return None
    receivers = json.loads(arrived.RECEIVERS.read_text(encoding="utf-8"))
    if arrived.look(receivers["aws"], int(this_run), ask) not in (arrived.SEEN, arrived.DONE):
        return None
    here, made_up = arrived.look_after_deploy("aws", receivers["aws"], int(run), ask)
    answer, why = arrived.decide(here, [arrived.look(address, int(run), ask) for cloud, address in receivers.items() if cloud != "aws"])
    if answer != arrived.UNDO:
        return None
    if made_up:
        arrived.say_rehearsal("aws")
    return why


def red_is_enough(result):
    """The one thing that is made up in a rehearsal of a red deploy: that this is reason enough, though strangers get the right answers.
    Whether it is red on purpose or for a real reason is not known here, so that is not said: the deploy's own log tells."""
    number = arrived.rehearsal("aws", fails="deploy")
    if number is None or result != "failure":
        return None
    return f"This is rehearsal {number} of the undo: the deploy is red, and that alone is taken for reason enough to go back."


def sign_in(env, run, send, work):
    if env.get("GITHUB_REPOSITORY") != f"{OWNER}/{deploy.REPO}":
        raise Failed("This is not the repo that the live feed is deployed from.")
    if not env.get("AWS_ROLE_ARN"):
        raise Failed("Not set: AWS_ROLE_ARN.")
    token = github_token(CLOUDS["aws"][1], env, send)
    if subject_of(token) != deploy.UNDO_SUBJECT:
        raise Failed("GitHub's subject is not the one that this step needs.")
    return deploy.sign_in_to_aws(token, env, run, work)[1]


def back(aws, run):
    """Moves the pointer back, if this run's deploy moved it and nobody has since. The number of the version, or None."""
    name = ["--function-name", deploy.FUNCTION, "--name", deploy.POINTER]
    pointer = aws("lambda", "get-alias", *name)
    if deploy.AT_WORK.search(pointer.get("Description") or ""):
        raise Failed("A deploy is at work, or stopped half way.")
    move = deploy.noted(pointer.get("Description"))
    if move is None or move[0] != run or pointer.get("FunctionVersion") != move[2] or (pointer.get("RoutingConfig") or {}).get("AdditionalVersionWeights"):
        print("Nothing to undo: it is not this deploy that the pointer stands where it does.")
        return None
    _, before, after, undone = move
    if undone or before == after or not pointer.get("RevisionId"):
        raise Failed("The pointer's description does not say where to go back to.")
    # With the revision that was just read: AWS refuses if anybody has moved the pointer in between.
    aws("lambda", "update-alias", *name, "--function-version", before, "--description", deploy.note(run, before, after, undone=True), "--revision-id", pointer["RevisionId"])
    if aws("lambda", "get-alias", *name).get("FunctionVersion") != before:
        raise Failed("AWS took the change, and the pointer does not stand on the version before.")
    print(f"Undone. {deploy.POINTER} points to version {before} again. Version {after} is not deployed again until main says something else.")
    return before


def main(env=os.environ, run=subprocess.run, send=answer, deliver=None, ask=arrived.send, sleep=time.sleep):
    try:
        # Never by hand alone and never by the clock: always after a deploy of this same run, and only while the owner has it on.
        if env.get("UNDO") != "on" or env.get("GITHUB_EVENT_NAME") not in ("push", "workflow_dispatch") or not re.fullmatch("[1-9][0-9]{0,18}", env.get("GITHUB_RUN_ID", "")):
            raise Failed("Undo is off, or this is not the run of a deploy.")
        if env.get("DEPLOY") == "success" and env.get("ARRIVED") == "success":
            print("Nothing to undo: the deploy and the arrival test are green.")
            return 0
        address = json.loads(arrived.RECEIVERS.read_text(encoding="utf-8"))["aws"]
        if not deploy.ADDRESS.fullmatch(address):
            raise Failed("The receiver's address in the repo is not a function's address in London.")
        # Only from the arrival test of this run, and only where that was red.
        slowed = env.get("SLOWED") == "yes" and env.get("ARRIVED") == "failure"
        try:
            found = at_fault(address, deliver or deploy.post, sleep) or (None if slowed else not_arrived(env.get("PROBE_RUN"), env["GITHUB_RUN_ID"], ask))
            why = found or red_is_enough(env.get("DEPLOY"))
        except deploy.Stop as reason:
            print(f"Nothing was undone. {reason}")
            return 0
        if why is None:
            print("Nothing was undone: the receiver turned calls away while it was tested, so a missing delivery does not show that this version is at fault." if slowed
                  else "Nothing was undone: strangers get the right answers, and nothing shows that this version loses what GitHub sends.")
            return 0
        print(why)
        with deploy.workplace(env) as work:
            if back(sign_in(env, run, send, work), env["GITHUB_RUN_ID"]) is None:
                if found and env.get("DEPLOY") != "success":
                    raise Failed("The deploy is red and the receiver answers wrongly, but this deploy did not move the pointer, or could not say so.")
                return 0
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write("undone=yes\n")
        if not right_again(address, deliver or deploy.post, sleep):
            raise Failed("The version before does not answer a stranger as it should either.")
        return 0
    except (deploy.Stop, Unusable) as problem:
        print(f"Stopped. The undo did not do its work: {problem} Nothing more is done by itself.")
    except Exception as problem:
        # Not the problem itself: it could quote a command, an address or an answer.
        print(f"Stopped. The undo did not do its work: {type(problem).__name__}. Nothing more is done by itself.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
