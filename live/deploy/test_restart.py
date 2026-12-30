"""restart.py against a pretended GitHub and Azure. Nothing real is called."""

import datetime
import io
import json
import re
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stdout
from unittest import mock

import deploy
import restart
import after_stop
from test_deploy import DIGEST, ENV, SUBSCRIPTION, World

NOW = 1_800_000_000 // 3600 * 3600 + 1800
FIVE, DAY = 50_000, 300_000
SETTINGS = {"image": {"digest": DIGEST, "commit": "2" * 40}, "on": True, "stop_after_requests_in_5_minutes": FIVE, "stop_after_requests_in_a_day": DAY}
STOPPER = {"principalId": "aaaaaaaa-0000-0000-0000-00000000000a", "clientId": "cccccccc-0000-0000-0000-00000000000c"}
# When the Logic App ran.
STOPPED = NOW - 7200
APP_ID = f"/subscriptions/{SUBSCRIPTION}/{deploy.APP}"


def stamp(seconds):
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def flood(end=STOPPED - 120, each=20_000, minutes=4):
    """Too many requests in the minutes that ended then."""
    return {end // 60 * 60 - 60 * n: each for n in range(1, minutes + 1)}


def version(number, made, replicas, active=False):
    scale = {"maxReplicas": 1} | ({"minReplicas": replicas} if replicas else {})
    return {"name": f"ca-live--{number:07d}", "properties": {"active": active, "createdTime": stamp(made), "template": {"scale": scale}}}


def run(name="r1", start=STOPPED, status="Succeeded", off="Succeeded"):
    return {"name": name, "properties": {"startTime": stamp(start), "endTime": stamp(start + 60), "status": status}, "off": off}


WRITE = "Microsoft.App/containerApps/write"
STOP_BUTTON = "Microsoft.App/containerApps/stop/action"
PERSON = "dddddddd-0000-0000-0000-00000000000d"


def entry(at=STOPPED + 20, operation=WRITE, who=None, resource=APP_ID, status="Succeeded", caller=None, category="Administrative"):
    """A line of the Activity Log. who: the client id of the identity, the stop's own where nothing is said."""
    who = STOPPER["clientId"] if who is None else who
    return {"eventTimestamp": stamp(at), "operationName": {"value": operation}, "resourceId": resource, "status": {"value": status},
            "category": {"value": category}, "caller": caller if caller is not None else who, "claims": {"appid": who} if who else {}}


def our_run(start=NOW - 3000, end=NOW - 2900, number=7):
    return {"id": number, "status": "completed", "conclusion": "success", "event": "push", "display_title": "x",
            "created_at": stamp(start), "run_started_at": stamp(start), "updated_at": stamp(end)}


def alert(key, limit, window, **changes):
    name = f"alert-live-requests-{key}"
    return name, {"properties": {"enabled": True, "scopes": [APP_ID], "windowSize": window,
                                 "criteria": {"allOf": [{"metricName": "Requests", "operator": "GreaterThan", "threshold": limit}]},
                                 "actions": [{"actionGroupId": f"/subscriptions/{SUBSCRIPTION}/{deploy.GROUP}/providers/Microsoft.Insights/actionGroups/ag-live-stop"}]} | changes}


class Cloud(World):
    """World, after the automatic stop: counts by the minute, the Logic App and its runs, the alerts and who changed the app last."""

    def __init__(self, counted=None, runs=None, versions=None, app=None, by=STOPPER["principalId"], running="Running", **more):
        super().__init__(deploy.SUBJECT["start"], {"ca-live": dict(app or {"external": False, "min": 0})}, rules={"azure-services": ("0.0.0.0", "0.0.0.0")}, **more)
        self.minutes = flood() if counted is None else counted
        self.runs = [run()] if runs is None else runs
        self.versions = [version(1, NOW - 90_000, 1), version(2, STOPPED + 20, 0, True)] if versions is None else versions
        self.by, self.running, self.modified = by, running, STOPPED + 20
        self.log, self.endless, self.after_armed = [entry()], False, None
        self.alert_bodies = dict([alert("five-minutes", FIVE, "PT5M"), alert("day", DAY, "P1D")])
        self.group = {"properties": {"enabled": True, "logicAppReceivers": [{"resourceId": f"/subscriptions/x/{deploy.GROUP}/providers/Microsoft.Logic/workflows/logic-live-stop"}]}}
        self.logic = {"properties": {"state": "Enabled"}, "identity": {"userAssignedIdentities": {f"/subscriptions/x/{deploy.GROUP}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-stop": {}}}}
        self.delivered, self.wrong, self.after_on = 0, False, None
        self.gone = None

    def send(self, method, url, headers=None, body=None):
        def said(value):
            return 200, {}, json.dumps(value).encode()

        if "/hooks/" in url:
            self.delivered += 1
            status, result = (401, "refused") if "X-Hub-Signature-256" in headers else (400, "malformed")
            return (200, {}, b"{}") if self.wrong else (status, {}, json.dumps({"result": result}).encode())
        path = urllib.parse.urlsplit(url).path
        if self.gone and path.endswith(self.gone):
            return 404, {}, b"{}"
        if path.endswith("/providers/Microsoft.Insights/metrics"):
            self.sent.append((method, url, body))
            if "metrics" in self.unreadable:
                return 403, {}, b"{}"
            first, last = (deploy.when(one).timestamp() for one in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["timespan"][0].split("/"))
            points = [{"timeStamp": stamp(at), "total": total} for at, total in self.minutes.items() if first <= at < last]
            return said({"value": [self.metric | {"timeseries": [{"data": points}] if points else []}]})
        if path.endswith("/providers/Microsoft.Insights/eventtypes/management/values"):
            self.sent.append((method, url, body))
            if "log" in self.unreadable:
                return 403, {}, b"{}"
            page = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("page", ["0"])[0])
            # Two entries to a page, as Azure hands out a long list in parts.
            more = {"nextLink": f"https://management.azure.com{path}?page={page + 1}"} if self.endless or len(self.log) > 2 * page + 2 else {}
            return said({"value": self.log[2 * page:2 * page + 2]} | more)
        if path.endswith("/userAssignedIdentities/id-live-stop"):
            return said({"properties": STOPPER})
        if path.endswith("/workflows/logic-live-stop/runs"):
            return said({"value": [{key: value for key, value in one.items() if key != "off"} for one in self.runs]})
        found = re.search(r"/runs/([^/]+)/actions$", path)
        if found:
            off = next(one["off"] for one in self.runs if one["name"] == found.group(1))
            return said({"value": [{"name": "fired", "properties": {"status": "Succeeded"}}, {"name": "off", "properties": {"status": off}}]})
        if path.endswith("/workflows/logic-live-stop"):
            answered = said(self.logic)
            if self.after_armed:
                self.after_armed, change = None, self.after_armed
                change(self)
            return answered
        if path.endswith("/actionGroups/ag-live-stop"):
            return said(self.group)
        found = re.search(r"/metricAlerts/([a-z-]+)$", path)
        if found:
            return said(self.alert_bodies[found.group(1)]) if found.group(1) in self.alert_bodies else (404, {}, b"{}")
        if path.endswith("/containerApps/ca-live"):
            if method == "PATCH":
                answered = super().send(method, url, headers, body)
                on = self.apps["ca-live"]["min"]
                for one in self.versions:
                    one["properties"]["active"] = False
                self.versions.append(version(len(self.versions) + 1, NOW, on, True))
                self.by, self.modified = ENV["AZURE_CLIENT_ID"], NOW
                self.log.append(entry(NOW, who=ENV["AZURE_CLIENT_ID"]))
                if on and self.after_on:
                    self.after_on(self)
                return answered
            status, more, answered = super().send(method, url, headers, body)
            if status != 200:
                return status, more, answered
            app = json.loads(answered)
            host = "ca-live.example.uksouth.azurecontainerapps.io"
            if app["properties"]["configuration"]["ingress"]:
                app["properties"]["configuration"]["ingress"]["fqdn"] = host
            app["properties"] |= {"latestReadyRevisionName": app["properties"]["latestRevisionName"], "provisioningState": "Succeeded", "runningStatus": self.running}
            data = {"lastModifiedBy": self.by} | ({"lastModifiedAt": stamp(self.modified)} if self.modified else {})
            return said(app | {"systemData": data})
        return super().send(method, url, headers, body)

    def changed(self):
        return [(method, url.split("?")[0].rsplit("/", 1)[1]) for method, url, _ in self.sent if method in ("PUT", "PATCH", "DELETE")]


def quietly(seconds):
    pass


def receiver(cloud, fetch=lambda path: {"total_count": 0, "workflow_runs": []}):
    azure = deploy.Azure("token", ENV, cloud.send)
    return restart.Receiver(azure, SETTINGS, fetch, cloud.send, quietly)


class Standing(unittest.TestCase):
    def test_on_off_and_not_there(self):
        for app, word in (({"external": True, "min": 1}, "on"), ({"external": False, "min": 0}, "off")):
            self.assertEqual(receiver(Cloud(app=app)).standing(), word)
        cloud = Cloud()
        cloud.apps = {}
        self.assertEqual(receiver(cloud).standing(), "absent")


class CostStop(unittest.TestCase):
    def proof(self, **more):
        return receiver(Cloud(**more)).cost_stop(NOW)

    def test_five_minutes_over_the_limit(self):
        began = self.proof()
        self.assertTrue(STOPPED - 1500 <= began <= STOPPED - 300, began)
        # The stop writes either of the identity's two ids.
        self.assertIsNotNone(self.proof(by=STOPPER["clientId"].upper()))

    def test_a_day_over_the_limit(self):
        began = self.proof(counted={STOPPED - 3600 - 600 * n: 3000 for n in range(120)})
        self.assertTrue(STOPPED - 90_000 <= began <= STOPPED - 86_400, began)

    def test_a_logic_app_that_ran_without_the_calls(self):
        for counted in ({}, {STOPPED - 300: 10}, flood(each=12_000), flood(end=STOPPED - 90_000 * 2)):
            self.assertIsNone(self.proof(counted=counted))

    def test_only_a_run_that_switched_it_off(self):
        for runs in ([], [run(off="Skipped")], [run(off="Failed", status="Failed")], [run(status="Failed")], [run(start=STOPPED - 3600)]):
            with self.subTest(runs=runs):
                self.assertIsNone(self.proof(runs=runs))
        # The news that the alert is over is a run too, which does nothing.
        self.assertIsNotNone(self.proof(runs=[run("later", STOPPED + 900, off="Skipped"), run()]))

    def test_it_was_off_before_the_stop_came(self):
        self.assertIsNone(self.proof(versions=[version(1, NOW - 90_000, 1), version(2, STOPPED - 3000, 0, True)]))
        self.assertIsNone(self.proof(versions=[version(1, NOW - 90_000, 1, True)]))

    def test_somebody_changed_it_after_the_stop(self):
        for more in ({"by": "someone@example.invalid"}, {"by": None}, {"by": ENV["AZURE_CLIENT_ID"]}, {"running": "Stopped"},
                     {"running": None}, {"running": "Progressing"}, {"app": {"external": True, "min": 0}}, {"app": {"external": False, "min": 1}}):
            with self.subTest(more=more):
                self.assertIsNone(self.proof(**more))


    def test_somebody_stopped_it_by_hand_just_before_the_stop_came(self):
        # A scale change by hand left no replica and more than one allowed; the stop's version came after it.
        before = [version(1, NOW - 90_000, 1), version(2, STOPPED - 3000, 0), version(3, STOPPED + 20, 0, True)]
        self.assertIsNone(self.proof(versions=before))

    def test_a_change_between_two_runs_of_the_stop(self):
        for modified in (STOPPED - 3000, STOPPED + 900, None):
            cloud = Cloud()
            cloud.modified = modified
            with self.subTest(modified=modified):
                self.assertIsNone(receiver(cloud).cost_stop(NOW))

    def test_it_asks_with_a_version_that_says_whether_it_runs(self):
        cloud = Cloud()
        receiver(cloud).cost_stop(NOW)
        asked = [url for _, url, _ in cloud.sent if urllib.parse.urlsplit(url).path.endswith("/containerApps/ca-live")]
        self.assertIn("api-version=2025-01-01", asked[0])


class Log(unittest.TestCase):
    """What the Activity Log has to show: nobody but the stop and our own runs touched the app."""

    def proof(self, *more, log=None, runs=(), **options):
        cloud = Cloud(**options)
        cloud.log = [entry(), *more] if log is None else log
        def github(path):
            found = list(runs) if "/live.yml/" in path and path.endswith("&page=1") else []
            return {"total_count": len(found), "workflow_runs": found}
        return receiver(cloud, github).cost_stop(NOW)

    def test_only_the_stop(self):
        self.assertIsNotNone(self.proof())

    def test_a_hand_stop_before_or_after_leaves_it_off(self):
        for operation, at in ((STOP_BUTTON, STOPPED - 900), (STOP_BUTTON, STOPPED + 900), (WRITE, STOPPED - 900), (WRITE, STOPPED - 3000),
                              ("Microsoft.App/containerApps/start/action", STOPPED - 900), ("Microsoft.App/containerApps/delete", STOPPED - 900),
                              ("Microsoft.App/containerApps/revisions/deactivate/action", STOPPED - 900)):
            for status in ("Started", "Succeeded", "Failed"):
                resource = f"{APP_ID.upper()}/revisions/x" if "revisions" in operation else APP_ID.lower()
                with self.subTest(operation=operation, at=at, status=status):
                    self.assertIsNone(self.proof(entry(at, operation, PERSON, resource, status, "someone@example.invalid")))

    def test_the_stop_button_and_then_the_stop_reads_as_running(self):
        # The Logic App's change after the button: the app says Running again, and every other sign is the stop's.
        self.assertIsNone(self.proof(entry(STOPPED - 1000, STOP_BUTTON, PERSON), running="Running"))

    def test_a_person_who_starts_the_stop_itself(self):
        # It switches off with its own identity then too, so only its start tells.
        logic = f"/subscriptions/{SUBSCRIPTION}/{restart.LOGIC}"
        asked = "Microsoft.Logic/workflows/triggers/listCallbackUrl/action"
        for operation in ("Microsoft.Logic/workflows/run/action", "Microsoft.Logic/workflows/triggers/run/action",
                          "Microsoft.Logic/workflows/triggers/histories/resubmit/action", "Microsoft.Logic/workflows/listCallbackUrl/action", asked):
            for resource in (logic, f"{logic}/triggers/manual".upper()):
                with self.subTest(operation=operation, resource=resource):
                    self.assertIsNone(self.proof(entry(STOPPED - 5, operation, PERSON, resource)))
        # A deploy asks for the address too, and that starts nothing.
        self.assertIsNotNone(self.proof(entry(STOPPED - 5, asked, ENV["AZURE_CLIENT_ID"], logic)))

    def test_a_caller_that_cannot_be_told(self):
        for who, caller in (("", ""), ("", "someone@example.invalid"), (PERSON, STOPPER["principalId"])):
            with self.subTest(who=who, caller=caller):
                self.assertIsNone(self.proof(entry(STOPPED - 900, who=who, caller=caller)))
        # Without claims the caller says who it was.
        self.assertIsNotNone(self.proof(log=[entry(who="", caller=STOPPER["principalId"])]))

    def test_our_own_identity_only_within_a_run_that_github_knows(self):
        ours = entry(NOW - 2950, who=ENV["AZURE_CLIENT_ID"])
        self.assertIsNone(self.proof(ours))
        self.assertIsNone(self.proof(ours, runs=[our_run(NOW - 5000, NOW - 4000)]))
        self.assertIsNotNone(self.proof(ours, runs=[our_run()]))

    def test_what_changes_nothing_or_is_about_something_else(self):
        for more in (entry(STOPPED - 900, "Microsoft.App/containerApps/listSecrets/action", PERSON),
                     entry(STOPPED - 900, "Microsoft.App/containerApps/getAuthToken/action", PERSON),
                     entry(STOPPED - 900, who=PERSON, resource=f"{APP_ID}-other"),
                     entry(STOPPED - 900, "Microsoft.Authorization/policies/audit/action", PERSON, category="Policy")):
            self.assertIsNotNone(self.proof(more))

    def test_every_page_is_read(self):
        self.assertIsNone(self.proof(entry(), entry(), entry(), entry(STOPPED - 900, STOP_BUTTON, PERSON)))

    def test_a_log_that_is_not_all_there_cannot_tell(self):
        for log in ([], [entry(STOPPED - 3000)], [entry(who=PERSON, resource=f"{APP_ID}-other")]):
            with self.subTest(log=log), self.assertRaises(after_stop.Cannot):
                self.proof(log=log)
        for change in (lambda cloud: cloud.unreadable.add("log"), lambda cloud: setattr(cloud, "endless", True)):
            cloud = Cloud()
            change(cloud)
            with self.assertRaises(after_stop.Cannot):
                receiver(cloud).cost_stop(NOW)

    def test_it_waits_for_what_comes_late_into_the_log(self):
        cloud = Cloud(counted=flood(end=NOW - 720), runs=[run(start=NOW - 600)], versions=[version(1, NOW - 90_000, 1), version(2, NOW - 580, 0, True)])
        cloud.modified, cloud.log = NOW - 580, [entry(NOW - 580)]
        self.assertIsNone(receiver(cloud).cost_stop(NOW))
        self.assertIsNotNone(receiver(cloud).cost_stop(NOW + 3600))

    def test_it_reads_the_group_from_well_before(self):
        cloud = Cloud()
        began = receiver(cloud).cost_stop(NOW)
        asked = [url for _, url, _ in cloud.sent if "eventtypes" in url][0]
        self.assertNotIn(" ", asked)
        said = urllib.parse.parse_qs(urllib.parse.urlsplit(asked).query)["$filter"][0]
        self.assertIn(f"resourceGroupName eq '{deploy.GROUP.split('/')[1]}'", said)
        self.assertLessEqual(deploy.when(re.search(r"ge '([^']+)'", said).group(1)).timestamp(), began - 86400)


class Quiet(unittest.TestCase):
    def why(self, change=None, **more):
        cloud = Cloud(**more)
        if change:
            change(cloud)
        return receiver(cloud).not_quiet(NOW)

    def test_quiet(self):
        self.assertIsNone(self.why())

    def test_it_waits_while_an_alert_stands_or_the_calls_are_still_there(self):
        self.assertIn("not quiet", self.why(lambda cloud: cloud.alerts.update({"alert-live-requests-day": ["Unhealthy"]})))
        self.assertIn("not quiet", self.why(counted={NOW - 120: FIVE + 1}))
        self.assertIn("not quiet", self.why(lambda cloud: cloud.alerts.update({"alert-live-requests-day": []})))

    def test_what_azure_refuses_to_say_is_red(self):
        for unreadable in ("metrics", "alert-live-requests-day"):
            with self.assertRaises(after_stop.Cannot):
                self.why(lambda cloud: cloud.unreadable.add(unreadable))


class Armed(unittest.TestCase):
    def why(self, change=None):
        cloud = Cloud()
        if change:
            change(cloud)
        try:
            return receiver(cloud).not_armed()
        except deploy.Refused as problem:
            return str(problem)

    def test_armed(self):
        self.assertIsNone(self.why())

    def test_not_armed(self):
        day = "alert-live-requests-day"
        for change in (
            lambda cloud: cloud.alert_bodies.pop(day),
            lambda cloud: cloud.alert_bodies.update([alert("day", DAY, "P1D", enabled=False)]),
            lambda cloud: cloud.alert_bodies.update([alert("day", DAY * 2, "P1D")]),
            lambda cloud: cloud.alert_bodies.update([alert("day", DAY, "PT5M")]),
            lambda cloud: cloud.alert_bodies.update([alert("day", DAY, "P1D", scopes=["/subscriptions/x/other"])]),
            lambda cloud: cloud.alert_bodies.update([alert("day", DAY, "P1D", actions=[])]),
            lambda cloud: cloud.alerts.update({day: ["Unhealthy"]}),
            lambda cloud: cloud.group["properties"].update(enabled=False),
            lambda cloud: cloud.group["properties"].update(logicAppReceivers=[]),
            lambda cloud: cloud.logic["properties"].update(state="Disabled"),
            lambda cloud: cloud.logic.update(identity={}),
        ):
            self.assertIsNotNone(self.why(change))


class Main(unittest.TestCase):
    def go(self, step="switch", cloud=None, env=None, settings=None, fetch=None, dispatched=(), undone=None, history=()):
        cloud = cloud or Cloud()
        output = tempfile.NamedTemporaryFile("r")
        self.addCleanup(output.close)
        env = ENV | {"RESTART": "on", "GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ID": "50", "GITHUB_OUTPUT": output.name} | (env or {})

        def github(path):
            if "/commits?" in path:
                return [{"sha": "b" * 40}]
            runs = list(dispatched) if "event=workflow_dispatch" in path and "created=" in path else []
            if "live-restart.yml" in path:
                runs = list(history)
            return {"total_count": len(runs), "workflow_runs": runs}

        said = io.StringIO()
        with mock.patch.object(deploy, "read_settings", lambda: settings or SETTINGS), mock.patch.object(deploy, "what_was_undone", lambda azure, fetch: undone), \
                mock.patch.object(restart, "check_environments", lambda repo, fetch: []), redirect_stdout(said):
            code = restart.main([step], env=env, send=cloud.send, fetch=fetch or github, sleep=quietly, now=lambda: NOW)
        return code, said.getvalue(), output.read(), cloud

    def test_decide_says_go_and_changes_nothing(self):
        code, said, output, cloud = self.go("decide")
        self.assertEqual((code, output), (0, "go=yes\n"), said)
        self.assertEqual(cloud.changed(), [])

    def test_switch_does_what_start_does(self):
        code, said, _, cloud = self.go()
        self.assertEqual(code, 0, said)
        self.assertEqual(cloud.changed(), [("PATCH", "ca-live")])
        self.assertEqual(cloud.apps["ca-live"], {"external": True, "min": 1})
        self.assertEqual(cloud.delivered, 2)
        self.assertIn("database's firewall", said)
        self.assertIn("stranger gets the right answers", said)

    def test_the_firewall_is_put_right(self):
        cloud = Cloud()
        cloud.rules = {"by-hand": ("20.0.0.1", "20.0.0.1")}
        code, said, _, _ = self.go(cloud=cloud)
        self.assertEqual((code, cloud.rules), (0, {"azure-services": ("0.0.0.0", "0.0.0.0")}), said)

    def test_nothing_is_done_in_one_line_and_without_azure_unless_exactly_on(self):
        for env, settings in (({"RESTART": "On"}, None), ({"RESTART": ""}, None), ({"GITHUB_EVENT_NAME": "workflow_dispatch"}, None),
                              ({}, SETTINGS | {"on": False}), ({}, SETTINGS | {"on": False, "image": None})):
            code, said, output, cloud = self.go(env=env, settings=settings)
            self.assertEqual((code, output, cloud.sent, said.count("\n")), (0, "", [], 1), said)

    def test_a_run_that_is_started_again_stays_red(self):
        for step in ("decide", "switch"):
            code, said, output, cloud = self.go(step, env={"GITHUB_RUN_ATTEMPT": "2"})
            self.assertEqual((code, output, cloud.sent), (1, "", []), said)
            self.assertTrue(said.startswith("Stopped. Coming back after the stop did not work: "), said)

    def test_left_off_and_waiting_are_green(self):
        stop = {"id": 1, "display_title": "live step stop", "updated_at": stamp(NOW - 60)}
        for more, words in (({"cloud": Cloud(runs=[])}, "no sign"), ({"dispatched": (stop,)}, "by hand"),
                            ({"cloud": Cloud(counted=flood() | {NOW - 120: FIVE + 1})}, "waits"), ({"undone": "ca-live--0000002"}, "undone")):
            code, said, _, cloud = self.go(**more)
            self.assertEqual((code, cloud.changed()), (0, []), said)
            self.assertIn(words, said)

    def test_a_start_by_hand_is_not_a_stop(self):
        start = {"id": 1, "display_title": "live step start", "updated_at": stamp(NOW - 60)}
        code, said, output, _ = self.go("decide", dispatched=(start,))
        self.assertEqual((code, output), (0, "go=yes\n"), said)

    def test_waits_for_a_deploy_or_switch_at_work(self):
        def busy(path):
            runs = [{"id": 2, "event": "push", "updated_at": stamp(NOW)}] if "status=in_progress" in path else []
            return [{"sha": "b" * 40}] if "/commits?" in path else {"total_count": len(runs), "workflow_runs": runs}
        code, said, output, _ = self.go("decide", fetch=busy)
        self.assertEqual((code, output), (0, ""), said)
        self.assertIn("at work", said)

    def test_waits_without_a_try_when_main_has_moved(self):
        def moved(path):
            if "/commits?" in path:
                return [{"sha": ("a" if "sha=main" in path else "b") * 40}]
            return {"total_count": 0, "workflow_runs": []}
        code, said, output, cloud = self.go("decide", fetch=moved)
        self.assertEqual((code, output, cloud.changed()), (0, "", []), said)
        self.assertIn("newer version", said)

    def test_red_and_off_when_the_stop_is_not_armed(self):
        cloud = Cloud()
        cloud.logic["properties"]["state"] = "Disabled"
        code, said, _, cloud = self.go(cloud=cloud)
        self.assertEqual((code, cloud.changed()), (1, []), said)
        self.assertTrue(said.splitlines()[-1].startswith("Stopped. Coming back after the stop did not work: "), said)
        self.assertNotRegex(said, "(?i)alert|armed|logic|live-stop")

    def test_the_log_does_not_say_which_part_of_the_stop_is_not_there(self):
        for gone in ("/logic-live-stop/runs", "/runs/r1/actions", "/id-live-stop", "/alert-live-requests-day/status", "/providers/Microsoft.Insights/metrics", "/eventtypes/management/values"):
            with self.subTest(gone=gone):
                cloud = Cloud()
                cloud.gone = gone
                code, said, _, cloud = self.go(cloud=cloud)
                self.assertEqual((code, cloud.changed()), (1, []), said)
                self.assertEqual(said, f"Stopped. Coming back after the stop did not work: {after_stop.UNSURE}\n")

    def test_a_stop_that_comes_while_it_is_switched_on_wins(self):
        cloud = Cloud()
        # The automatic stop, or one by hand in the portal, right after the switch: a version without a replica that was not there.
        cloud.after_on = lambda world: world.versions.insert(-1, version(9, NOW, 0))
        code, said, _, cloud = self.go(cloud=cloud)
        self.assertEqual(code, 1, said)
        self.assertEqual(cloud.apps["ca-live"], {"external": False, "min": 0})
        self.assertEqual(cloud.delivered, 0)

    def test_a_change_between_the_look_and_the_switch_is_not_written_over(self):
        for change in ({"modified": NOW - 1, "by": "someone@example.invalid"}, {"modified": NOW - 1}, {"running": "Stopped"}):
            cloud = Cloud()
            cloud.after_armed = lambda world: vars(world).update(change)
            code, said, _, cloud = self.go(cloud=cloud)
            with self.subTest(change=change):
                # Not even off again: that would be a change too.
                self.assertEqual((code, cloud.changed()), (1, []), said)

    def test_on_after_a_run_that_failed_is_red_until_the_answers_are_right(self):
        failed = our_run(NOW - 100_000, NOW - 99_000, 40) | {"conclusion": "failure"}
        for wrong, expected in ((True, 1), (False, 0)):
            cloud = Cloud(app={"external": True, "min": 1})
            cloud.wrong = wrong
            code, said, output, cloud = self.go("decide", cloud=cloud, history=(failed,))
            self.assertEqual((code, output, cloud.changed()), (expected, "", []), said)

    def test_red_when_a_stranger_gets_a_wrong_answer(self):
        cloud = Cloud()
        cloud.wrong = True
        code, said, _, _ = self.go(cloud=cloud)
        self.assertEqual(code, 1, said)

    def test_red_when_it_has_no_address_after_the_switch(self):
        with mock.patch.object(deploy.Azure, "address", lambda self, name="ca-live": None):
            code, said, _, _ = self.go()
        self.assertEqual(code, 1, said)
        self.assertIn("off the internet", said)

    def test_red_and_nothing_changed_when_github_is_silent(self):
        code, said, output, cloud = self.go("decide", fetch=lambda path: None)
        self.assertEqual((code, output, cloud.changed()), (1, "", []), said)


if __name__ == "__main__":
    unittest.main()
