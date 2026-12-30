#!/usr/bin/env python3
"""Brings the AWS receiver back after the automatic stop for its cost, without a person: the workflow live-aws-restart, by the
clock, while the variable RESTART is exactly on.

  restart.py decide   says whether it may be switched on, and writes go=yes if so
  restart.py switch   looks again, switches it on, arms the automatic stop and asks as a stranger

When it may, and what GitHub's runs say about it: bootstrap/scripts/after_stop.py. Here is what AWS says. Its identity is the one
that the deploy and the switch have (environment live-aws), and it does nothing that the step start does not do. Job logs are
public, so it prints its own words and short error codes.

That the calls stopped it, CloudWatch has to show: more calls than a limit of live-aws.json, in the five minutes or the day that
ended at most STOP_TAKES before the last call, and that the rule of the automatic stop then started its runbook. Switched off, a function is not called at all, so what still comes is counted by its
address (UrlRequestCount) and as throttled (Throttles).
"""

import argparse
import contextlib
import datetime
import io
import json
import os
import subprocess
import sys
import time

import deploy
from check_sign_in import Unusable, answer
from github_checks import check_environments, get

import after_stop
import arrived

# From the alarm to the function being off: the alarm, EventBridge's tries (10 minutes at most, stop.tf) and the runbook.
STOP_TAKES = 900
# CloudWatch keeps counts by the minute for 15 days.
LOOK_BACK = 14 * 86400
# One answer of CloudWatch holds 1,440 counts at most.
AT_ONCE = 1200 * 60
RULE = "live-stop"


def series(aws, metric, start, end, period=60, of=("AWS/Lambda", f"Name=FunctionName,Value={deploy.FUNCTION}")):
    """{the second it starts: the sum} of one of the function's counts, or of another's, as CloudWatch has them."""
    found, at = {}, int(start)
    while at < end:
        until = min(int(end), at + AT_ONCE // 60 * period)
        window = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(one)) for one in (at, until)]
        answered = aws("cloudwatch", "get-metric-statistics", "--namespace", of[0], "--metric-name", metric,
                       "--dimensions", of[1], "--start-time", window[0], "--end-time", window[1],
                       "--period", str(period), "--statistics", "Sum")
        for point in answered.get("Datapoints", []):
            stamp = int(datetime.datetime.fromisoformat(point["Timestamp"].replace("Z", "+00:00")).timestamp())
            found[stamp] = found.get(stamp, 0) + point["Sum"]
        at = until
    return found


def between(counts, start, end):
    return sum(value for stamp, value in counts.items() if start <= stamp < end)


def limits(settings):
    return ((300, settings["stop_after_requests_in_5_minutes"]), (86400, settings["stop_after_requests_in_a_day"]))


class Aws:
    """What after_stop.py asks of a cloud."""

    DEPLOYS, RESTARTS = "live-aws.yml", "live-aws-restart.yml"

    def __init__(self, aws, settings, address, send, sleep):
        self.aws, self.settings, self.address, self.send, self.sleep = aws, settings, address, send, sleep

    def standing(self):
        state = deploy.standing(self.aws)
        return "absent" if state is None else "off" if state == 0 else "on"

    def cost_stop(self, now):
        hour = int(now) // 3600 * 3600
        hours = [stamp for stamp, value in series(self.aws, "Invocations", hour - LOOK_BACK, hour + 3600, 3600).items() if value]
        if not hours:
            return None
        minutes = series(self.aws, "Invocations", max(hours) - STOP_TAKES - 86400, max(hours) + 3600)
        called = [stamp for stamp, value in minutes.items() if value]
        if not called:
            return None
        quiet = max(called) + 60
        for seconds, limit in limits(self.settings):
            for end in range(quiet - STOP_TAKES, quiet + 60, 60):
                if between(minutes, end - seconds, end) > limit:
                    # The calls came through the address. Where its count shows none then, it could not show a flood that goes on.
                    if not between(series(self.aws, "UrlRequestCount", end - seconds, end), end - seconds, end):
                        raise after_stop.Cannot("Whether the calls stopped it could not be told.")
                    return end - seconds if self.stop_fired(end - seconds, quiet + STOP_TAKES) else None
        return None

    def stop_fired(self, start, end):
        """Whether the automatic stop's rule started its runbook in this time, and never failed to. AWS sends these counts only
        where they are not zero."""
        rule = ("AWS/Events", f"Name=RuleName,Value={RULE}")
        fired, failed = (between(series(self.aws, metric, start, end, of=rule), start, end) for metric in ("Invocations", "FailedInvocations"))
        return bool(fired) and not failed

    def not_quiet(self, now):
        try:
            deploy.quiet_enough(self.aws, self.settings, now)
        except deploy.Refused:
            raise
        except deploy.Stop:
            return "the calls of the last five minutes or of the last day are still above a limit."
        # And the last hour, requests that were turned away too: every five minutes below that limit, and the hour, had every
        # hour of a day been like it, below the day's.
        end = int(now) // 60 * 60 + 60
        start = end - 3600
        each = {}
        for metric in ("Invocations", "Throttles", "UrlRequestCount"):
            for stamp, value in series(self.aws, metric, start - 60, end).items():
                each[stamp] = max(each.get(stamp, 0), value)
        (_, five), (_, day) = limits(self.settings)
        if any(between(each, at, at + 300) > five for at in range(start, end - 240, 60)) or between(each, start, end) * 24 > day:
            return "in the last hour there were still too many requests."
        return None

    def undone_version(self):
        """The step start switches on whatever the pointer stands on. After an undo main still names what was undone, so this leaves
        that to a person."""
        try:
            deploy.refuse_what_was_undone(self.aws, {})
        except deploy.Refused:
            raise
        except deploy.Stop:
            return "a release was undone, and main still names it."
        return None

    def switch(self, on):
        deploy.switch(self.aws, on, self.sleep)

    def arm(self):
        # Without its line: the public log would say that a stop is armed, also where the look after it says otherwise.
        with contextlib.redirect_stdout(io.StringIO()):
            deploy.rearm(self.aws)

    def not_armed(self):
        found = self.aws("cloudwatch", "describe-alarms", "--alarm-names", *deploy.ALARMS).get("MetricAlarms", [])
        alarms = {alarm.get("AlarmName"): alarm for alarm in found}
        for name, (seconds, limit) in zip(deploy.ALARMS, limits(self.settings)):
            alarm = alarms.get(name) or {}
            if (alarm.get("StateValue") != "OK" or alarm.get("ActionsEnabled") is not True
                    or alarm.get("Period") != seconds or alarm.get("Threshold") != limit):
                return f"The alarm {name} is not armed as live-aws.json says."
        rule = self.aws("events", "describe-rule", "--name", RULE, missing={"ResourceNotFoundException"}) or {}
        targets = self.aws("events", "list-targets-by-rule", "--rule", RULE, missing={"ResourceNotFoundException"}) or {}
        if rule.get("State") != "ENABLED" or len(targets.get("Targets", [])) != 1:
            return f"The rule {RULE}, which starts the stop, is not as it should be."
        return None

    def wrong_answers(self):
        if deploy.ask_as_stranger(self.address, deploy.CONCURRENCY, self.send, self.sleep):
            return None
        return "It is on, and did not answer a stranger as it should."


def main(argv=None, env=os.environ, run=subprocess.run, send=answer, fetch=get, sleep=time.sleep, now=time.time, deliver=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("decide", "switch"))
    step = parser.parse_args(argv).step
    try:
        if not after_stop.switched_on(env):
            print("restart: the variable RESTART is not exactly on, so nothing is done.")
            return 0
        # A run that is started again runs the code of back then, so it does nothing. Red: green would close the watcher's issue
        # about the run that failed.
        if env.get("GITHUB_RUN_ATTEMPT") != "1":
            raise deploy.Stop("A run that is started again does nothing. The clock starts the next one.")
        if env.get("GITHUB_EVENT_NAME") != "schedule":
            print("restart: the clock did not start this, so nothing is done.")
            return 0
        settings = deploy.read_settings()
        if not settings["on"]:
            print("restart: live-aws.json says on false, so there is nothing to do.")
            return 0
        problems = check_environments(deploy.REPO, fetch)
        if problems:
            raise deploy.Stop(f"Nothing is done, because of the rules on GitHub: {'; '.join(problems)}.")
        token = deploy.sign_in_with_github("start", env, send)
        address = json.loads(arrived.RECEIVERS.read_text(encoding="utf-8"))["aws"]
        with deploy.workplace(env) as work:
            _, aws = deploy.sign_in_to_aws(token, env, run, work)
            cloud = Aws(aws, settings, address, deliver or deploy.post, sleep)
            if step == "decide":
                go, words = after_stop.look(cloud, env, fetch, now())
                if go:
                    # Before the step that counts as a try: main may have moved since this run began, and then the next one does it.
                    try:
                        deploy.refuse_an_old_version(env, fetch)
                    except deploy.Stop:
                        go, words = False, "restart: waits: main has a newer version of the live feed, or GitHub did not say."
                print(words)
                if go:
                    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                        output.write("go=yes\n")
                return 0
            # The deploy's own question: main may have moved since this run began.
            deploy.refuse_an_old_version(env, fetch)
            print(after_stop.come_back(cloud, env, fetch, now, sleep))
            return 0
    except (deploy.Stop, Unusable, after_stop.Cannot) as problem:
        print(f"Stopped. Coming back after the stop did not work: {problem}")
    except Exception as problem:
        # Not the problem itself: it could quote a command, an address or an answer.
        print(f"Stopped. Coming back after the stop did not work: {type(problem).__name__}.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
