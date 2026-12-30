#!/usr/bin/env python3
"""Takes a bad release of the receiver on Azure back, without a person: the job undo of live.yml, after each deploy, while the variable
UNDO is on.

It can do one thing. Its identity may read the app and its versions and switch an earlier version on, and nothing else: no image, no
setting, no secret, no rights, and it cannot switch one off either. Azure runs one version at a time, so it switches the bad one off
itself. Azure cannot say which version it may be, so this script does: only the one that answered before this same run's deploy, as the
deploy read it (the job's outputs), and only while the version of that deploy is still the newest and still answers.

The deploy allows it only if both images make the same tables in the database (deploy.py, no_way_back). Without that word nothing is
undone, and if the release is bad this is red.

It takes nobody's word that the release is bad, but for a rehearsal that main orders (live.json). It asks again: as a stranger, and for
the run that the job probe started (bootstrap/scripts/arrived.py). In doubt it does nothing. Then the deploy or the arrival test is red already, and the owner looks.

A missing delivery is no reason where SLOWED is exactly yes: the arrival test
saw the receiver turn calls away (arrived.py). Wrong answers to strangers still are.

Green: there was nothing to undo, or it was undone and strangers get the right answers again. Whether GitHub's news arrives again,
the jobs after it look. Red: it should have been undone and was not, or going back did not help.
"""

import json
import os
import pathlib
import re
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import deploy  # noqa: E402
from check_sign_in import CLOUDS, OWNER, Unusable, answer, github_token, subject_of  # noqa: E402  deploy.py found its folder

import arrived  # noqa: E402

ADDRESS = re.compile(r"https://ca-live(\.[a-z0-9-]+)+\.azurecontainerapps\.io")
# Azure answers 403 itself for an app that somebody has stopped, and 429 is somebody asking too much, not a fault of a version. (404, for one that is off the internet, a bad version could give too:
# whether it is off, Azure says.)
NOT_ITS_FAULT = (403, 429)
# One wrong answer may be a hiccup of the network or of Azure: a version is at fault only if it gives one this often, one after the other.
TIMES, BETWEEN = 3, 20
# After the change the version that was undone may answer a little longer, so the question is asked again this often.
AFTER, STEP = 4, 30
# Azure takes some minutes to switch the version before off, and as long as it is on it cannot be switched on: ten minutes for each.
TRIES, PAUSE = 41, 15


class Failed(deploy.Stop):
    """It should have been undone, and was not."""


def strangers(address, send, sleep):
    """Why the version should not stay, as far as a stranger can tell, or None. Nothing at all is said where nobody answers."""
    key = os.urandom(32)
    for what, signed, status, result in deploy.ASKED:
        answered = deploy.final_answer(address + deploy.HOOK, deploy.delivery(signed, key), send, sleep)
        if answered is None or answered[0] in NOT_ITS_FAULT:
            raise deploy.Stop("The receiver was stopped, is asked too much, or nobody answers. An earlier version would not change that.")
        if deploy.judged(answered, status, result) != result:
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
    """After the change: whether strangers get the right answers, waited for."""
    for attempt in range(AFTER):
        if attempt:
            sleep(STEP)
        try:
            if strangers(address, send, sleep) is None:
                print("Strangers get the right answers.")
                return True
        except deploy.Stop:
            pass  # Stopped, or silent: not right yet.
    return False


def not_arrived(run, this_run, ask):
    """The arrival test's own question, asked once more: what came late is no reason. Nor is a webhook or a secret that was broken
    before: only if the news of this run itself, sent before the new version answered, stands in the list did something break since."""
    if not re.fullmatch("[1-9][0-9]{0,18}", run or ""):
        return None
    receivers = json.loads(arrived.RECEIVERS.read_text(encoding="utf-8"))
    if arrived.look(receivers["azure"], int(this_run), ask) not in (arrived.SEEN, arrived.DONE):
        return None
    here, made_up = arrived.look_after_deploy("azure", receivers["azure"], int(run), ask)
    answer, why = arrived.decide(here, [arrived.look(address, int(run), ask) for cloud, address in receivers.items() if cloud != "azure"])
    if answer != arrived.UNDO:
        return None
    if made_up:
        arrived.say_rehearsal("azure")
    return why


def red_is_enough(result):
    """The one thing that is made up in a rehearsal of a red deploy: that this is reason enough, though strangers get the right answers.
    Whether it is red on purpose or for a real reason is not known here, so that is not said: the deploy's own log tells."""
    number = arrived.rehearsal("azure", fails="deploy")
    if number is None or result != "failure":
        return None
    return f"This is rehearsal {number} of the undo: the deploy is red, and that alone is taken for reason enough to go back."


def sign_in(env, send):
    if env.get("GITHUB_REPOSITORY") != f"{OWNER}/{deploy.REPO}":
        raise Failed("This is not the repo that the live feed is deployed from.")
    missing = [name for name in ("AZURE_CLIENT_ID", "AZURE_SUBSCRIPTION_ID", "AZURE_TENANT_ID") if not env.get(name)]
    if missing:
        raise Failed(f"Not set: {', '.join(missing)}.")
    token = github_token(CLOUDS["azure"][1], env, send)
    if subject_of(token) != deploy.UNDO_SUBJECT:
        raise Failed("GitHub's subject is not the one that this step needs.")
    return deploy.Azure(token, env, send)


def is_off(app):
    return app is None or ((app.get("configuration") or {}).get("ingress") or {}).get("external") is not True


def back(azure, before, after, sleep, begins):
    """Switches the version before on again: "undone". Or says why there is nothing to undo: "off", or "not ours" if it is not this run's
    version that answers. begins is called right before the change."""
    for left in reversed(range(TRIES)):
        # Everything is read again each time, so that nothing old is acted on: Azure would not refuse because of another change.
        app, versions = azure.versions()
        on = deploy.switched_on(versions)
        if is_off(app):
            return "off"
        if app.get("latestRevisionName") != after or after not in on:
            return "not ours"
        if before not in [one["name"] for one in versions]:
            raise Failed("Azure does not have the version before any more.")
        if before not in on:
            break
        if left:
            sleep(PAUSE)
    else:
        raise Failed("Azure has not switched the version before off, so the new one may never have become ready.")
    begins()
    azure("POST", f"{deploy.APP}/revisions/{before}/activate", deploy.APPS, what="switch the version before on")
    for left in reversed(range(TRIES)):
        app, versions = azure.versions()
        if app is not None and app.get("latestRevisionName") != after:
            raise Failed("Somebody changed the app in the same moment.")
        if deploy.switched_on(versions) == [before]:
            print(f"Undone. Version {before} answers again. Version {after} is not deployed again until main says something else.")
            return "undone"
        if left:
            sleep(PAUSE)
    raise Failed("Azure took the change, and it is not the version before alone that is on.")


def main(argv=(), env=os.environ, send=answer, deliver=None, ask=arrived.send, sleep=time.sleep):
    if list(argv) == ["switched"]:
        # A step of its own, only so that GitHub's record of the run keeps it: later deploys look for it (deploy.py, SWITCHED).
        print("A version was switched, or that was begun. Every deploy keeps away from it until main says something else.")
        return 0
    try:
        # Never by hand alone and never by the clock: always after a deploy of this same run, and only while the owner has it on.
        if env.get("UNDO") != "on" or env.get("GITHUB_EVENT_NAME") not in ("push", "workflow_dispatch") or not re.fullmatch("[1-9][0-9]{0,18}", env.get("GITHUB_RUN_ID", "")):
            raise Failed("Undo is off, or this is not the run of a deploy.")
        if env.get("DEPLOY") == "success" and env.get("ARRIVED") == "success":
            print("Nothing to undo: the deploy and the arrival test are green.")
            return 0
        address = json.loads(arrived.RECEIVERS.read_text(encoding="utf-8"))["azure"].rstrip("/")
        if not ADDRESS.fullmatch(address):
            raise Failed("The receiver's address in the repo is not a container app's.")
        # Only from the arrival test of this run, and only where that was red.
        slowed = env.get("SLOWED") == "yes" and env.get("ARRIVED") == "failure"
        try:
            found = at_fault(address, deliver or deploy.direct, sleep)
            why = found or (None if slowed else not_arrived(env.get("PROBE_RUN"), env["GITHUB_RUN_ID"], ask)) or red_is_enough(env.get("DEPLOY"))
        except deploy.Stop as reason:
            print(f"Nothing was undone. {reason}")
            return 0
        if why is None:
            print("Nothing was undone: the receiver turned calls away while it was tested, so a missing delivery does not show that this version is at fault." if slowed
                  else "Nothing was undone: strangers get the right answers, and nothing shows that this version loses what GitHub sends.")
            return 0
        print(why)
        def say(word):
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write(f"{word}=yes\n")

        before, after = env.get("BEFORE") or "", env.get("AFTER") or ""
        azure = sign_in(env, send)
        # First: main may have switched it off with this very deploy, or the automatic stop during it. That is no fault of a version.
        if is_off(azure.versions()[0]):
            ended = "off"
        elif before and before == after:
            ended = "not ours"
        elif env.get("BACK") != "yes" or not deploy.VERSION.fullmatch(before) or not deploy.VERSION.fullmatch(after):
            raise Failed("This release cannot be taken back by itself: the deploy's log says why, or the deploy broke off before it could say from where to where it went.")
        else:
            ended = back(azure, before, after, sleep, lambda: say("switched"))
        if ended == "off":
            print("Nothing was undone. The receiver is off, and an earlier version would not change that.")
            return 0
        if ended == "not ours":
            print("Nothing to undo: it is not a new version of this deploy that answers now.")
            if found and env.get("DEPLOY") != "success":
                raise Failed("The deploy is red and the receiver answers wrongly, but it is not a new version of this deploy that does.")
            return 0
        say("undone")
        if not right_again(address, deliver or deploy.direct, sleep):
            raise Failed("The version before does not answer a stranger as it should either.")
        return 0
    except (deploy.Stop, Unusable) as problem:
        print(f"Stopped. The undo did not do its work: {problem} Nothing more is done by itself.")
    except Exception as problem:
        # Not the problem itself: it could quote a command, an address or an answer.
        print(f"Stopped. The undo did not do its work: {type(problem).__name__}. Nothing more is done by itself.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
