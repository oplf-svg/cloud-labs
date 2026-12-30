#!/usr/bin/env python3
"""Brings the Azure receiver back after the automatic stop for its cost, without a person: the workflow live-restart, by the
clock, while the variable RESTART is exactly on.

  restart.py decide   says whether it may be switched on, and writes go=yes if so
  restart.py switch   looks again, switches it on as the step start does, and asks as a stranger

When it may, and what GitHub's runs say about it: bootstrap/scripts/after_stop.py. Here is what Azure says. Its identity is the
one that the deploy and the switch have (environment live), and it does nothing that the step start does not do. Job logs are
public, so it prints its own words and short error codes.

That the calls stopped it, all of this has to show: the newest version without a replica was made while a run of the stop's Logic
App switched the app off; shortly before that run, the requests were above a limit of live.json; and nobody but the stop's own
identity has changed the app since. A change by anyone else, in the portal too, leaves it off.
"""

import argparse
import os
import sys
import time

import deploy
from check_sign_in import Unusable, answer
from github_checks import check_environments, get

import after_stop

LOGIC = f"{deploy.GROUP}/providers/Microsoft.Logic/workflows/logic-live-stop"
LOGIC_API = "2019-05-01"
STOPPER = f"{deploy.GROUP}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-stop"
ALERT = f"{deploy.GROUP}/providers/Microsoft.Insights/metricAlerts"
ACTION_GROUP = f"{deploy.GROUP}/providers/Microsoft.Insights/actionGroups/ag-live-stop"
# Each alert's window as infra/stop.tf writes it, and how far apart the ends lie that are counted.
ALERTED = {"five-minutes": ("PT5M", 60), "day": ("P1D", 300)}
# From the end of the window that the alert counted to the run of the Logic App, at the most: Azure's counts come late.
LATE = 900
# The clocks of two parts of Azure.
SLACK = 60
# The deploy's version of the interface (deploy.APPS) does not say whether the app is running or stopped. This stable one does.
RUNNING_APPS = "2025-01-01"


class Receiver:
    """What after_stop.py asks of a cloud."""

    DEPLOYS, RESTARTS = "live.yml", "live-restart.yml"

    def __init__(self, azure, settings, fetch, send, sleep):
        self.azure, self.settings, self.fetch, self.send, self.sleep = azure, settings, fetch, send, sleep

    def standing(self):
        state = self.azure.standing().get("ca-live")
        if state is None:
            return "absent"
        # Half off is not on either. Whether the automatic stop left it so, cost_stop says.
        return "on" if state == deploy.ON["ca-live"] else "off"

    def listed(self, path, what):
        """Every entry of a list of the Logic App's, or Stop."""
        found, answered = [], self.azure("GET", path, LOGIC_API, what=what)
        for _ in range(20):
            found += answered.get("value") or []
            url = answered.get("nextLink")
            if not url:
                return found
            if not url.startswith("https://management.azure.com/"):
                break
            answered = self.azure("GET", None, None, what=what, url=url)
        raise deploy.Stop(f"Azure did not give the whole list to {what}.")

    def cost_stop(self, now):
        try:
            return self.proven(now)
        except deploy.Stop as problem:
            # Not what Azure refused: the public log would say which part of the automatic stop is not there.
            raise after_stop.Cannot(after_stop.UNSURE) from problem

    def proven(self, now):
        app = self.azure("GET", deploy.APP, RUNNING_APPS, what="read the programs", missing=True)
        # Stopped is the portal's button, so anything but Running, also nothing said, is not switched on. Exactly off is what the
        # automatic stop leaves.
        if app is None or (app.get("properties") or {}).get("runningStatus") != "Running" or self.azure.standing().get("ca-live") != deploy.OFF["ca-live"]:
            return None
        ids = self.azure("GET", STOPPER, "2023-01-31", what="read the stop's identity").get("properties") or {}
        by = str((app.get("systemData") or {}).get("lastModifiedBy")).lower()
        if by not in {str(ids.get(name)).lower() for name in ("principalId", "clientId") if ids.get(name)}:
            return None
        empty = [deploy.when(one["createdTime"]).timestamp() for one in self.azure.versions()[1]
                 if not ((one.get("template") or {}).get("scale") or {}).get("minReplicas")]
        if not empty:
            return None
        ran = self.ran_when(max(empty))
        return None if ran is None else self.over(ran)

    def ran_when(self, made):
        """When the run of the Logic App began that switched the app off and made the version of this moment, or None. The news that
        an alert is over starts a run too, which does nothing."""
        for run in self.listed(f"{LOGIC}/runs", "list the stop's runs"):
            properties = run.get("properties") or {}
            if properties.get("status") != "Succeeded" or not properties.get("endTime"):
                continue
            start, end = (deploy.when(properties[name]).timestamp() for name in ("startTime", "endTime"))
            if not start - SLACK <= made <= end + SLACK:
                continue
            actions = self.listed(f"{LOGIC}/runs/{run['name']}/actions", "read what the stop's run did")
            if any(one.get("name") == "off" and (one.get("properties") or {}).get("status") == "Succeeded" for one in actions):
                return start
        return None

    def over(self, ran):
        """From when the requests were above a limit, in a window that ended shortly before the run, or None."""
        for key, window, name in deploy.WINDOWS:
            for back in range(0, LATE + 1, ALERTED[key][1]):
                if deploy.requests_in(self.azure, window, ran - back) > self.settings[name]:
                    return ran - back - window.total_seconds()
        return None

    def not_quiet(self, now):
        calm, codes = deploy.quiet(self.azure, self.settings, now)
        # A refusal would not go away by waiting, so it is red. What was refused, the public log does not say.
        if codes:
            raise after_stop.Cannot(after_stop.UNSURE)
        return None if calm else "it is not quiet yet, or that could not be told."

    def undone_version(self):
        """As the step start: after an undo main still names what was undone, so this leaves that to a person."""
        if deploy.what_was_undone(self.azure, self.fetch) is not None:
            return "a release was undone, and main still names it."
        return None

    def switch(self, on):
        if not on:
            deploy.switch(self.azure, deploy.OFF, self.sleep)
            return
        known = {version["name"] for version in self.azure.versions()[1]}
        deploy.switch(self.azure, deploy.ON, self.sleep)
        deploy.fit_firewall(self.azure, self.sleep)
        # Every stop makes a version without a replica (deploy.py, stays_stopped), so one that came meanwhile shows.
        if any(version["name"] not in known and not ((version.get("template") or {}).get("scale") or {}).get("minReplicas")
               for version in self.azure.versions()[1]):
            raise deploy.Stop("It was stopped while this run switched it on.")

    def arm(self):
        """Nothing to do: Azure's alerts are armed again by themselves once they have resolved, which not_armed() asks."""

    def not_armed(self):
        app = f"/subscriptions/{self.azure.env['AZURE_SUBSCRIPTION_ID']}/{deploy.APP}".lower()
        for key, _, name in deploy.WINDOWS:
            alert = f"alert-live-requests-{key}"
            found = self.azure("GET", f"{ALERT}/{alert}", deploy.ALERT_STATUS, what="read an alert").get("properties") or {}
            wanted = (found.get("criteria") or {}).get("allOf") or [{}]
            if (found.get("enabled") is not True or [str(scope).lower() for scope in found.get("scopes") or []] != [app]
                    or found.get("windowSize") != ALERTED[key][0] or len(wanted) != 1 or wanted[0].get("metricName") != "Requests"
                    or wanted[0].get("operator") != "GreaterThan" or wanted[0].get("threshold") != self.settings[name]
                    or not any(str(one.get("actionGroupId")).lower().endswith("/actiongroups/ag-live-stop") for one in found.get("actions") or [])
                    or not deploy.resolved(self.azure, alert)):
                return f"The alert {alert} is not armed as live.json says."
        group = self.azure("GET", ACTION_GROUP, "2023-01-01", what="read the action group").get("properties") or {}
        if group.get("enabled") is not True or not any(str(one.get("resourceId")).lower().endswith("/workflows/logic-live-stop")
                                                       for one in group.get("logicAppReceivers") or []):
            return "The action group does not call the stop."
        logic = self.azure("GET", LOGIC, LOGIC_API, what="read the stop")
        identities = (logic.get("identity") or {}).get("userAssignedIdentities") or {}
        if (logic.get("properties") or {}).get("state") != "Enabled" or not any(one.lower().endswith("/id-live-stop") for one in identities):
            return "The stop is not switched on, or has no identity."
        return None

    def wrong_answers(self):
        try:
            address = self.azure.address()
            if address is None:
                return "It is off the internet, though it was switched on."
            deploy.newest_answers(self.azure, self.sleep)
            deploy.ask_as_stranger(address, self.send, self.sleep)
        except deploy.Stop as problem:
            return str(problem)
        return None


def main(argv=None, env=os.environ, send=answer, fetch=get, sleep=time.sleep, now=time.time):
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
            print("restart: live.json says on false, so there is nothing to do.")
            return 0
        problems = check_environments(deploy.REPO, fetch)
        if problems:
            raise deploy.Stop(f"Nothing is done, because of the rules on GitHub: {'; '.join(problems)}.")
        azure = deploy.Azure(deploy.sign_in_with_github("start", env, send), env, send)
        cloud = Receiver(azure, settings, fetch, deploy.direct if send is answer else send, sleep)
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
