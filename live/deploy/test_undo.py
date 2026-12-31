"""undo.py, and what a deploy does for it and after it, against a pretended receiver, GitHub and Azure. Nothing real is called."""

import base64
import datetime
import io
import json
import pathlib
import re
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import undo

deploy, arrived = undo.deploy, undo.arrived
RIGHT = {True: (401, b'{"result":"refused"}'), False: (400, b'{"result":"malformed"}')}
OTHERS = [cloud for cloud in json.loads(arrived.RECEIVERS.read_text()) if cloud != "azure"]
OLD, BAD, NEXT = "ca-live--0000003", "ca-live--0000004", "ca-live--0000005"
IMAGES = {name: f"{deploy.IMAGE}@sha256:{digit * 64}" for name, digit in ((OLD, "3"), (BAD, "4"), (NEXT, "5"))}
COMMITS = {OLD: "a" * 40, BAD: "b" * 40, NEXT: "c" * 40}
MIDNIGHT = datetime.datetime(2026, 12, 29, tzinfo=datetime.timezone.utc)


def at(minutes):
    return (MIDNIGHT + datetime.timedelta(minutes=minutes)).isoformat()


def listed(*runs):
    """A receiver's /live.json: (number, status)."""
    then = "2026-12-24T07:00:00Z"
    return 200, {}, json.dumps({"version": 1, "repository": arrived.REPO, "updated_at": then, "deliveries": {"stored": 1, "duplicates": 0}, "runs": [
        {"run": number, "attempt": 1, "workflow": "probe", "event": "workflow_dispatch", "status": status, "conclusion": "success" if status == "completed" else None,
         "created_at": then, "started_at": then, "updated_at": then} for number, status in runs]}).encode()


def version(name, made, on, replicas=1, image=None, **settings):
    return {"name": name, "properties": {"active": on, "createdTime": at(made), "template": {
        "containers": [{"name": "api", "image": image or IMAGES[name], "env": [{"name": name, "value": value} for name, value in settings.items()]}],
        "scale": {"minReplicas": replicas, "maxReplicas": 1}}}}


class Azure:
    """The app as Azure keeps it in single mode: switching an earlier version on switches the newest one off."""

    def __init__(self, *versions, external=True, newest=None, subject=deploy.UNDO_SUBJECT):
        self.versions, self.external, self.subject = list(versions), external, subject
        self.newest = newest or self.versions[-1]["name"]
        self.changes, self.reads, self.turned_off_after, self.stuck, self.meanwhile, self.pages = [], 0, 0, False, None, False

    def on(self):
        return [one["name"] for one in self.versions if one["properties"]["active"]]

    def set(self, name, on):
        next(one for one in self.versions if one["name"] == name)["properties"]["active"] = on

    def send(self, method, url, headers=None, body=None):
        if "example.invalid/token" in url:
            part = base64.urlsafe_b64encode(json.dumps({"sub": self.subject}).encode()).decode().rstrip("=")
            return 200, {}, json.dumps({"value": f"e30.{part}.c2ln"}).encode()
        if "login.microsoftonline.com" in url:
            return 200, {}, b'{"access_token": "key"}'
        if "/more" in url:
            return 200, {}, json.dumps({"value": self.versions[1:]}).encode()
        path = url.partition("/containerApps/")[2].partition("?")[0]
        if (method, path) == ("GET", "ca-live"):
            return 200, {}, json.dumps({"properties": {"latestRevisionName": self.newest, "configuration": {"ingress": {"external": self.external}}}}).encode()
        if (method, path) == ("GET", "ca-live/revisions"):
            self.reads += 1
            if self.turned_off_after and self.reads > self.turned_off_after:
                self.set(OLD, False)
                self.turned_off_after = 0
            if self.pages:
                return 200, {}, json.dumps({"value": self.versions[:1], "nextLink": "https://management.azure.com/more"}).encode()
            return 200, {}, json.dumps({"value": self.versions}).encode()
        found = re.fullmatch(r"ca-live/revisions/(ca-live--\d+)/activate", path)
        if method == "POST" and found:
            self.changes.append(found.group(1))
            if self.stuck != "all":
                self.set(self.newest, bool(self.stuck))
                self.set(found.group(1), True)
            if self.meanwhile:
                self.newest = self.meanwhile
            return 200, {}, b""
        raise AssertionError(f"the undo has no right to {method} {path}")


def released(on=False):
    """After a deploy: the one before is off, or not yet."""
    return Azure(version(OLD, 0, on), version(BAD, 100, True))


class Undo(unittest.TestCase):
    def go(self, azure=None, answers=None, lists=None, hiccups=None, after=None, lingers=0, rehearsal=None, fails=None, **env):
        """answers: what a stranger gets, by signed or not, until a version is switched on; after: from then on."""
        self.azure = azure = azure or released()
        self.asked, self.since, self.slept = 0, 0, []
        receivers = json.loads(arrived.RECEIVERS.read_text())
        clouds = {address: cloud for cloud, address in receivers.items()}
        lists = {cloud: listed((7, "in_progress")) if cloud == "azure" else listed((9, "completed")) for cloud in receivers} | (lists or {})

        def deliver(method, url, headers, body):
            self.assertEqual((method, url), ("POST", receivers["azure"] + "/hooks/github-cloud-labs"))
            signed = "X-Hub-Signature-256" in headers
            self.asked += 1
            if hiccups and self.asked > hiccups:
                return RIGHT[signed][0], {}, RIGHT[signed][1]
            if azure.changes:
                self.since += 1
            answer = (RIGHT | ((answers if not azure.changes or self.since <= lingers else after) or {}))[signed]
            if answer is None:
                raise OSError("no answer")
            return answer[0], {}, answer[1]

        out = io.StringIO()
        # Never the repo's own file, which may name a rehearsal on the day of one.
        settings = {"image": {"digest": "d"}} | ({"rehearsal": {"number": 1, "digest": rehearsal} | ({"fails": fails} if fails else {})} if rehearsal else {})
        with tempfile.NamedTemporaryFile("r") as output, tempfile.NamedTemporaryFile("w") as file, redirect_stdout(out), \
                unittest.mock.patch.object(arrived, "SETTINGS", {"azure": pathlib.Path(file.name)}):
            file.write(json.dumps(settings))
            file.flush()
            known = {"UNDO": "on", "DEPLOY": "success", "ARRIVED": "failure", "PROBE_RUN": "9", "GITHUB_RUN_ID": "7", "GITHUB_EVENT_NAME": "push", "BEFORE": OLD, "AFTER": BAD, "BACK": "yes",
                     "GITHUB_REPOSITORY": "oplf-svg/cloud-labs", "AZURE_CLIENT_ID": "1", "AZURE_TENANT_ID": "2", "AZURE_SUBSCRIPTION_ID": "3", "GITHUB_OUTPUT": output.name,
                     "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.invalid/token?x=1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "t"}
            code = undo.main(env=known | env, send=azure.send, deliver=deliver, ask=lambda method, url, *_: lists[clouds[url.split("/live.json")[0]]], sleep=self.slept.append)
            self.said = output.read()
        return code, out.getvalue()

    def left(self, code, out, words, red=False):
        """Nothing was switched on."""
        self.assertEqual((code, self.said, self.azure.changes), (1 if red else 0, "", []), out)
        self.assertIn(words, out)

    def undone(self, code, out):
        self.assertEqual((code, self.said, self.azure.changes, self.azure.on()), (0, "switched=yes\nundone=yes\n", [OLD], [OLD]), out)

    RED = {"DEPLOY": "failure", "ARRIVED": "skipped", "PROBE_RUN": ""}

    def test_the_workflow_hands_the_arrival_tests_word_to_the_undo(self):
        text = (pathlib.Path(__file__).resolve().parent / "workflow.yml").read_text()
        for line in ("      slowed: ${{ steps.wait.outputs.slowed }}", "      - id: wait\n        run: python3 bootstrap/scripts/arrived.py wait azure", "      SLOWED: ${{ needs.arrived.outputs.slowed }}"):
            self.assertIn(line + "\n", text)

    def test_a_missing_delivery_is_no_reason_after_calls_were_turned_away(self):
        self.left(*self.go(SLOWED="yes"), "Nothing was undone: the receiver turned calls away while it was tested, so a missing delivery does not show that this version is at fault.")
        # Wrong answers to strangers are still taken back.
        self.undone(*self.go(SLOWED="yes", answers={True: (500, b"")}))
        # Only exactly yes, and only from an arrival test that was red. Nothing is kept for the next run.
        for env in ({"SLOWED": ""}, {"SLOWED": "YES"}, {"SLOWED": "true"}, {"SLOWED": "yes", "ARRIVED": "cancelled"}, {}):
            with self.subTest(env):
                self.undone(*self.go(**env))

    def test_what_loses_githubs_news_is_taken_back(self):
        code, out = self.go()
        self.undone(code, out)
        self.assertIn(f"What GitHub sent arrived at another receiver, and not here.\nUndone. Version {OLD} answers again. Version {BAD} is not deployed again", out)

    def test_what_answers_strangers_wrongly_is_taken_back(self):
        # Also when the deploy is red for it, and so no probe ever started. A 404 while the app is on the internet is the version's own.
        for wrong in ({True: (202, b'{"result":"stored"}')}, {False: (500, b"")}, {True: (502, b"")}, {True: (404, b"")}):
            with self.subTest(wrong):
                self.undone(*self.go(answers=wrong, **self.RED))

    GOOD = {"azure": listed((9, "completed"), (7, "in_progress"))}

    def test_a_rehearsal_takes_a_good_version_back(self):
        code, out = self.go(rehearsal="d", lists=self.GOOD)
        self.undone(code, out)
        self.assertRegex(out, r"(?m)^This is rehearsal 1 of the undo: ")
        # The same without one, and with one for another image: a good version stays.
        for other in (None, "e"):
            code, out = self.go(rehearsal=other, lists=self.GOOD)
            self.assertNotIn("rehearsal", out)
            self.left(code, out, "nothing shows")

    def test_a_rehearsal_makes_up_nothing_else(self):
        for words, options in {
            "The receiver was stopped": {"answers": {True: (403, b"")}},
            "nothing shows": {"lists": {"azure": listed((9, "completed"))}},  # This run's own news is really missing.
            "nothing shows ": {"lists": self.GOOD | {cloud: listed() for cloud in OTHERS}},
            "Nothing to undo: the deploy and the arrival test are green.": {"ARRIVED": "success"},
            "Nothing to undo: it is not a new version": {"AFTER": OLD},
        }.items():
            with self.subTest(options):
                self.left(*self.go(**{"rehearsal": "d", "lists": self.GOOD} | options), words.strip())
        # Taken back for a real reason: that is no rehearsal, and does not say so.
        for options in ({}, {"lists": self.GOOD, "answers": {True: (500, b"")}}):
            code, out = self.go(rehearsal="d", **options)
            self.undone(code, out)
            self.assertNotIn("This is rehearsal", out)
        self.left(*self.go(rehearsal="d", lists=self.GOOD, UNDO=""), "Undo is off", red=True)
        self.left(*self.go(rehearsal="d", lists=self.GOOD, BACK=""), "cannot be taken back by itself", red=True)

    def test_a_rehearsal_takes_back_what_a_red_deploy_left(self):
        code, out = self.go(rehearsal="d", fails="deploy", **self.RED)
        self.undone(code, out)
        self.assertRegex(out, r"(?m)^This is rehearsal 1 of the undo: the deploy is red, and that alone is taken for reason enough")
        # A red deploy whose version answers rightly stays, unless exactly this was ordered for exactly this image.
        for other in ({}, {"rehearsal": "d"}, {"rehearsal": "e", "fails": "deploy"}):
            with self.subTest(other):
                code, out = self.go(**self.RED, **other)
                self.assertNotIn("rehearsal", out)
                self.left(code, out, "nothing shows")

    def test_a_rehearsal_of_a_red_deploy_makes_up_nothing_else(self):
        ordered = {"rehearsal": "d", "fails": "deploy"} | self.RED
        for words, options in {
            "nothing shows": {"DEPLOY": "success", "ARRIVED": "failure", "PROBE_RUN": "9", "lists": self.GOOD},
            "The receiver was stopped": {"answers": {True: (403, b"")}},
            "nobody answers": {"answers": {True: None}},
        }.items():
            with self.subTest(options):
                code, out = self.go(**ordered | options)
                self.assertNotIn("This is rehearsal", out)
                self.left(code, out, words)
        # The deploy failed for a real reason before it made a version: nothing to undo, and that is no failure of the undo. Unless the answers are really wrong.
        self.left(*self.go(**ordered | {"AFTER": OLD}), "Nothing to undo: it is not a new version")
        self.left(*self.go(**ordered | {"AFTER": OLD, "answers": {True: (500, b"")}}), "Stopped. The undo did not do its work: ", red=True)
        # After the undo nothing is made up: a version before that is broken too is told as it is.
        code, out = self.go(**ordered | {"after": {True: (500, b"")}})
        self.assertEqual(code, 1, out)
        self.assertIn("The version before does not answer", out)

    def test_a_receiver_that_is_off_is_left_alone(self):
        azure = released()
        azure.external = False
        gone = {True: (404, b""), False: (404, b"")}
        # Off by main with this very deploy, which changes the scale alone; or by the automatic stop during a deploy of a new image.
        for options in ({}, {"BACK": "", "ARRIVED": "skipped", "PROBE_RUN": ""}, self.RED, self.RED | {"BACK": ""}, self.RED | {"BEFORE": "", "AFTER": ""}, {"AFTER": OLD}):
            with self.subTest(options):
                self.left(*self.go(azure, answers=gone, **options), "Nothing was undone. The receiver is off")

    def test_one_wrong_answer_is_no_reason(self):
        for wrong in (1, 2):
            self.left(*self.go(answers={True: (500, b"")}, hiccups=wrong, lists={"azure": listed((9, "completed"))}), "nothing shows")

    def test_after_the_change_the_old_answers_may_linger(self):
        wrong = {True: (500, b"")}
        self.undone(*self.go(answers=wrong, lingers=3))
        self.assertEqual(self.go(answers=wrong, lingers=4)[0], 1)

    def test_after_a_good_deploy_nothing_is_even_asked(self):
        self.left(*self.go(ARRIVED="success"), "Nothing to undo: the deploy and the arrival test are green.")
        self.assertEqual((self.azure.reads, self.asked), (0, 0))

    def test_in_doubt_nothing_is_touched(self):
        for words, options in {
            "nothing shows": {"lists": {"azure": listed((9, "completed"))}},  # It came late.
            "nothing shows ": {"lists": {cloud: listed() for cloud in OTHERS}},  # Nobody has it: GitHub's trouble.
            "nothing shows  ": {"lists": {"azure": (503, {}, b"")}},  # The list cannot be read: perhaps the store.
            "nothing shows   ": {"PROBE_RUN": "", "ARRIVED": "skipped"},
            "The receiver was stopped": {"answers": {True: (403, b"")}},
            "is asked too much": {"answers": {True: (429, b"")}},
            # This run's own news is not there either: the webhook or the secret was broken before.
            "nothing shows    ": {"lists": {"azure": listed()}},
            "or nobody answers": {"answers": {True: None}},
        }.items():
            with self.subTest(options):
                self.left(*self.go(**options), words.strip())
                self.assertEqual(self.azure.reads, 0, "no identity was asked for")

    def test_it_waits_until_the_version_before_is_off(self):
        azure = released(on=True)
        azure.turned_off_after = 6  # The first time it only looks whether the app is on.
        self.undone(*self.go(azure))
        self.assertEqual(self.slept.count(undo.PAUSE), 5)
        # Azure keeps it on where the new one never became ready.
        self.left(*self.go(released(on=True)), "Azure has not switched the version before off", red=True)

    def test_only_this_runs_own_version_is_taken_back(self):
        later = Azure(version(OLD, 0, False), version(BAD, 100, False), version(NEXT, 200, True))
        once = Azure(version(OLD, 0, True), version(BAD, 100, False))
        for azure in (later, once):
            self.left(*self.go(azure), "Nothing to undo: it is not a new version of this deploy")
        # A later version that is not ready yet, while this one still answers.
        self.left(*self.go(Azure(version(OLD, 0, False), version(BAD, 100, True), version(NEXT, 200, True))), "Nothing to undo: it is not a new version of this deploy")
        # A deploy that changed nothing, or only the scale.
        self.left(*self.go(AFTER=OLD), "Nothing to undo: it is not a new version of this deploy")

    def test_what_should_have_been_undone_and_was_not_is_red(self):
        for options in ({"BACK": ""}, {"BEFORE": ""}, {"AFTER": ""}, {"BEFORE": "../../x"}, {"AFTER": "x"}):
            with self.subTest(options):
                self.left(*self.go(**options), "This release cannot be taken back by itself", red=True)
        self.left(*self.go(AFTER=OLD, answers={True: (500, b"")}, **self.RED), "it is not a new version of this deploy that does", red=True)
        self.left(*self.go(BEFORE="ca-live--0000001"), "does not have the version before any more", red=True)
        self.left(*self.go(AZURE_CLIENT_ID=""), "Not set: AZURE_CLIENT_ID.", red=True)
        azure = released()
        azure.subject = deploy.SUBJECT["apply"]
        self.left(*self.go(azure), "GitHub's subject is not the one", red=True)
        for how, value, words in (("stuck", "all", "it is not the version before alone that is on"), ("stuck", "both on", "it is not the version before alone that is on"), ("meanwhile", NEXT, "Somebody changed the app in the same moment")):
            azure = released()
            setattr(azure, how, value)
            code, out = self.go(azure)
            self.assertEqual((code, self.said), (1, "switched=yes\n"), out)
            self.assertIn(words, out)

    def test_an_undo_that_does_not_help_is_red(self):
        code, out = self.go(after={True: (500, b"")})
        self.assertEqual((code, self.azure.on()), (1, [OLD]))
        self.assertIn("Stopped. The undo did not do its work: The version before does not answer a stranger as it should either.", out)

    def test_never_by_the_clock_and_never_while_it_is_off(self):
        for env in ({"UNDO": ""}, {"UNDO": "off"}, {"UNDO": "ON"}, {"GITHUB_EVENT_NAME": "schedule"}, {"GITHUB_EVENT_NAME": "pull_request"}, {"GITHUB_RUN_ID": ""}):
            with self.subTest(env):
                self.left(*self.go(**env), "Undo is off, or this is not the run of a deploy.", red=True)
                self.assertEqual((self.azure.reads, self.asked), (0, 0))

    def test_the_log_says_nothing_of_an_address(self):
        for options in ({}, {"answers": {True: (202, b"secret-looking")}}, {"after": {True: (500, b"secret-looking")}}):
            out = self.go(**options)[1]
            for word in ("azurecontainerapps", "secret-looking", "https://", "subscriptions"):
                self.assertNotIn(word, out)


def job(name, start, end, conclusion, attempt=1, status="completed"):
    return {"name": name, "run_attempt": attempt, "status": status, "conclusion": conclusion, "started_at": at(start), "completed_at": at(end) if end is not None else None}


def undid(undo="success", switched="success"):
    """The jobs of the run that deployed BAD at minute 100."""
    return [job("deploy", 95, 105, "success"), job("undo", 120, 125, undo) | {"steps": [{"name": "Run python3 live/deploy/undo.py", "conclusion": undo}, {"name": deploy.SWITCHED, "conclusion": switched}]}]


class NoApproval(unittest.TestCase):
    def test_the_undo_reads_nothing_of_who_approves(self):
        """It works the same now that nobody approves the deploy: it never asks for the rules of the environments."""
        undone = Undo("test_what_loses_githubs_news_is_taken_back")
        with unittest.mock.patch.object(deploy, "check_environments", side_effect=AssertionError("asked")) as rules:
            code, out = undone.go(answers={True: (500, b"")}, **Undo.RED)
        undone.undone(code, out)
        rules.assert_not_called()


class GitHub:
    """What GitHub says of the runs of live.yml, of live.json's history and of webhook-platform's files."""

    def __init__(self, runs=None, tables=None, active=None, event="push"):
        self.runs, self.active, self.event = runs or {}, active or {}, event
        self.tables = {COMMITS[OLD]: {"001_inbox.sql": "1"}, COMMITS[BAD]: {"001_inbox.sql": "1"}} | (tables or {})

    def __call__(self, path):
        if "/actions/workflows/live.yml/runs?" in path:
            if "status=" in path:
                return {"workflow_runs": [{"id": number, "event": event} for number, (event, _) in self.active.items()] if "status=in_progress" in path else []}
            return {"workflow_runs": [{"id": number, "created_at": at(90), "updated_at": at(130)} for number in self.runs] if f"event={self.event}" in path and "created=2026-11-2" in path else []}
        found = re.search(r"/actions/runs/(\d+)/jobs", path)
        if found:
            number = int(found.group(1))
            return {"jobs": self.runs[number] if number in self.runs else self.active[number][1].pop(0)}
        if "/commits?path=live/live.json" in path:
            return [{"sha": BAD}, {"sha": OLD}]
        found = re.search(r"/contents/live/live\.json\?ref=(.+)", path)
        if found:
            name = found.group(1)
            image = {"digest": IMAGES[name].partition("@")[2], "commit": COMMITS[name]}
            return {"content": base64.encodebytes(json.dumps({"image": image}).encode()).decode()}
        found = re.search(r"/webhook-platform/contents/db\?ref=(.+)", path)
        if found:
            files = self.tables[found.group(1)]
            return None if files is None else [{"name": name, "sha": sha, "type": "file"} for name, sha in (files | {"lost.sql": found.group(1)}).items()]
        raise AssertionError(path)


def planned(before=None, after=None, actions=("update",), address="azapi_resource.app[0]"):
    def body(containers):
        return {"body": {"properties": {"template": {"containers": containers}}}}
    return {"resource_changes": [{"address": address, "change": {"actions": list(actions), "before": body(before), "after": body(after)}}]}


SAME, OTHER = planned("bad", "bad"), planned("bad", "good")


class AfterAnUndo(unittest.TestCase):
    """A deploy, a look and the step start keep away from what was undone."""

    def refused(self, azure, github, plan=None):
        client = deploy.Azure("token", {"AZURE_CLIENT_ID": "1", "AZURE_TENANT_ID": "2", "AZURE_SUBSCRIPTION_ID": "3"}, azure.send)
        try:
            deploy.refuse_what_was_undone(client, github, plan)
        except deploy.Stop as stop:
            if not str(stop).startswith("What main says was undone: "):
                raise
            return True
        return False

    def undone(self):
        return Azure(version(OLD, 0, True), version(BAD, 100, False))

    def test_nothing_goes_on_until_main_says_something_else(self):
        for plan in (None, {"resource_changes": []}, SAME, planned(address="azapi_resource.logs")):
            self.assertTrue(self.refused(self.undone(), self.fail, plan))
        for plan in (OTHER, planned("bad", "bad", ("delete", "create"))):
            self.assertFalse(self.refused(self.undone(), self.fail, plan))

    def test_what_counts_as_another_program(self):
        def plan(before, after, unknown=None):
            made = planned()
            change = made["resource_changes"][0]["change"]
            for part, template in (("before", before), ("after", after), ("after_unknown", unknown)):
                change[part] = {"body": {"properties": {"template": template}}}
            return made
        old, new = {"containers": [{"image": "a"}], "scale": {"minReplicas": 1}}, {"containers": [{"image": "b"}], "scale": {"minReplicas": 1}}
        unknown = {"containers": [{"image": False, "env": [{"value": True}]}]}
        for answer, one in ((False, plan(old, old | {"scale": {"minReplicas": 0}})), (True, plan(old, old | {"volumes": ["x"]})), (True, plan(old, new)),
                            (False, plan(old, {"containers": [{"image": "a", "env": [{}]}]}, unknown)), (True, plan(old, new, unknown)), (False, plan(old, None, True))):
            self.assertEqual(deploy.brings_another_program(one), answer)

    def test_the_end_of_a_rehearsal_is_another_program_and_the_rehearsal_again_is_not(self):
        """The pull request that takes a rehearsal out again has to get through, or no deploy ever would."""
        def plan(before, after):
            made = planned()
            for part, env in (("before", before), ("after", after)):
                made["resource_changes"][0]["change"][part] = {"body": {"properties": {"template": {"containers": [{"image": "a", "env": env}]}}}}
            return made
        one, more = [{"name": "A", "value": "1"}], [{"name": "A", "value": "1"}, {"name": "REHEARSAL", "value": "1"}]
        self.assertFalse(self.refused(self.undone(), self.fail, plan(more, one)))
        self.assertTrue(self.refused(self.undone(), self.fail, plan(more, more)))
        self.assertTrue(self.refused(self.undone(), self.fail, {"resource_changes": []}))

    def test_a_version_that_is_not_ready_yet_was_not_undone(self):
        self.assertFalse(self.refused(released(on=True), GitHub()))

    def test_a_good_release_is_not_refused(self):
        # An undo that is red and changed nothing blocks nothing: it could never be cleared again.
        for jobs in (undid("success", "skipped"), undid("failure", "skipped"), undid("cancelled", "skipped"), [job("deploy", 95, 105, "success"), job("undo", 120, 121, "failure")], [job("deploy", 95, 105, "success")],
                     [job("deploy", 95, 105, "success"), job("undo", 120, None, None, status="in_progress")]):
            self.assertFalse(self.refused(released(), GitHub({50: jobs})))
        self.assertFalse(self.refused(Azure(version(BAD, 100, True)), GitHub({50: [job("look", 95, 105, "success")]})))

    def test_after_a_stop_too(self):
        """The stop makes a version of what Azure's record names, and that is the undone one."""
        stopped = Azure(version(OLD, 0, False), version(BAD, 100, False), version(NEXT, 300, True, replicas=0, image=IMAGES[BAD]), external=False)
        for jobs in (undid(), undid("failure"), undid("cancelled"), undid("failure", "cancelled")):
            self.assertTrue(self.refused(stopped, GitHub({50: jobs})))
            self.assertTrue(self.refused(stopped, GitHub({50: jobs}), SAME))
            self.assertFalse(self.refused(stopped, GitHub({50: jobs}), OTHER))

    def test_the_step_that_is_looked_for_is_in_the_workflow(self):
        workflow = pathlib.Path(deploy.__file__).with_name("workflow.yml").read_text()
        self.assertIn(f"      - name: {deploy.SWITCHED}\n        if: ${{{{ always() && steps.undo.outputs.switched == 'yes' }}}}\n", workflow)

    def test_a_run_that_was_started_by_hand_counts_too(self):
        self.assertTrue(self.refused(released(), GitHub({50: undid()}, event="workflow_dispatch")))

    def test_every_look_and_deploy_asks(self):
        """prepare is what both of them, and the morning's look, go through."""
        env = {"PATH": "", "AZURE_CLIENT_ID": "1", "AZURE_TENANT_ID": "2", "AZURE_SUBSCRIPTION_ID": "3", "AZURE_STATE_ACCOUNT": "4", "ACTIONS_ID_TOKEN_REQUEST_URL": "u", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "t"}
        terraform = unittest.mock.Mock()
        terraform.return_value.plan.return_value = SAME
        with unittest.mock.patch.object(deploy, "Terraform", terraform), unittest.mock.patch.object(deploy.Azure, "standing", lambda _: {}), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(deploy.Stop, "^What main says was undone: "):
                deploy.prepare("token", env, None, self.undone().send, pathlib.Path("."), {}, True, self.fail)

    def test_a_push_never_switches_on_what_is_off(self):
        # Nobody approves a deploy, so the automatic stop must not be undone by the next merge.
        env = {"PATH": "", "AZURE_CLIENT_ID": "1", "AZURE_TENANT_ID": "2", "AZURE_SUBSCRIPTION_ID": "3", "AZURE_STATE_ACCOUNT": "4", "ACTIONS_ID_TOKEN_REQUEST_URL": "u", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "t", "GITHUB_EVENT_NAME": "push"}
        terraform = unittest.mock.Mock()
        terraform.return_value.plan.return_value = SAME
        for state in ((False, 0), (False, 1), (True, 0)):
            with self.subTest(state), unittest.mock.patch.object(deploy, "Terraform", terraform), unittest.mock.patch.object(deploy.Azure, "standing", lambda _: {"ca-live": state}), redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(deploy.Stop, "^What is live is not what main says: the receiver is switched off"):
                    deploy.prepare("token", env, None, released().send, pathlib.Path("."), {"on": True}, True, self.fail)
        # A receiver that is on or not there yet, one that main says is off, and a run that a person started, go on.
        off, on = lambda: None, {"on": True}
        for more, settings, state in (({}, on, (True, 1)), ({}, on, None), ({}, {"on": False}, (False, 0)), ({"GITHUB_EVENT_NAME": "workflow_dispatch"}, on, (False, 0))):
            deploy.switched_off_stays_off(env | more, settings, state)

    def test_if_azure_brings_it_back_by_itself_the_look_is_red(self):
        self.assertTrue(self.refused(released(), GitHub({50: undid()})))

    def test_it_is_over_once_another_program_came(self):
        # Also when that deploy was red for a hiccup, so that it can be started again.
        fixed = Azure(version(OLD, 0, False), version(BAD, 100, False), version(NEXT, 300, True))
        self.assertFalse(self.refused(fixed, GitHub({50: undid()})))

    def test_another_attempts_deploy_is_not_blamed(self):
        jobs = [job("deploy", 95, 105, "success"), job("undo", 106, 107, "skipped"), job("deploy", 110, 112, "success", 2), undid()[1] | {"run_attempt": 2}]
        self.assertFalse(self.refused(released(), GitHub({50: jobs})))

    def test_if_github_cannot_say_it_stops(self):
        for fetch in (lambda path: None, unittest.mock.Mock(side_effect=OSError)):
            with self.assertRaisesRegex(deploy.Stop, "GitHub did not say"):
                self.refused(released(), fetch)

    def test_a_long_list_is_read_to_its_end(self):
        azure = self.undone()
        azure.pages = True
        self.assertTrue(self.refused(azure, self.fail))

    def test_start_is_refused_and_stop_is_not(self):
        for step, code in (("start", 1), ("stop", 0)):
            azure, switched, out = self.undone(), [], io.StringIO()
            azure.subject = deploy.SUBJECT[step]
            env = {"GITHUB_REPOSITORY": "oplf-svg/cloud-labs", "AZURE_CLIENT_ID": "1", "AZURE_TENANT_ID": "2", "AZURE_SUBSCRIPTION_ID": "3", "AZURE_STATE_ACCOUNT": "4",
                   "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.invalid/token?x=1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "t"}
            with redirect_stdout(out), unittest.mock.patch.object(deploy, "check_environments", lambda *_: []), unittest.mock.patch.object(deploy, "switch", lambda *_: switched.append(step)):
                self.assertEqual(deploy.main([step], env=env, send=azure.send, fetch=self.fail, sleep=self.fail), code, out.getvalue())
            self.assertEqual(switched, ["stop"] if step == "stop" else [])


class BeforeAnUndo(unittest.TestCase):
    """What a deploy finds out and hands over."""

    def why(self, github=None, on=True, image=BAD, versions=None):
        settings = {"on": on, "image": {"digest": IMAGES[image].partition("@")[2], "commit": COMMITS[image]}}
        versions = versions or [version(OLD, 0, True)]
        return deploy.no_way_back([{"name": one["name"], **one["properties"]} for one in versions], settings, github or GitHub(), "s" * 40)

    def test_the_same_tables(self):
        self.assertIsNone(self.why())
        # The same image with other settings: nobody has to be asked.
        self.assertIsNone(self.why(self.fail, image=OLD))

    def test_other_tables(self):
        for files in ({"001_inbox.sql": "1", "002_orders.sql": "2"}, {"001_inbox.sql": "other"}):
            self.assertIn("do not make the same tables", self.why(GitHub(tables={COMMITS[BAD]: files})))

    def test_if_it_cannot_be_told(self):
        for github in (GitHub(tables={COMMITS[OLD]: None}), GitHub(tables={COMMITS[BAD]: {}}), lambda path: None, unittest.mock.Mock(side_effect=OSError)):
            self.assertIn("could not be told", self.why(github))
        # An image that live.json never named.
        self.assertIn("could not be told", self.why(versions=[version(OLD, 0, True, image=f"{deploy.IMAGE}@sha256:{'9' * 64}")]))

    def test_nowhere_to_go_back_to(self):
        self.assertIn("switched off", self.why(on=False))
        self.assertIn("switched off", self.why(versions=[version(OLD, 0, True, replicas=0)]))
        self.assertIn("not exactly one", self.why(versions=[version(OLD, 0, True), version(BAD, 1, True)]))
        self.assertIn("not of one image", self.why(versions=[version(OLD, 0, True, image="ghcr.io/somebody/else:latest")]))

    def test_what_is_handed_over(self):
        # Right after an undo the version that answers is not the newest one, and the repair needs a way back as well.
        for can, said in ((True, f"before={OLD}\nback=yes\nafter={NEXT}\n"), (False, f"before={OLD}\nafter={NEXT}\n")):
            for fails in (False, True):
                azure = Azure(version(OLD, 0, True), version(BAD, 100, False))
                client = deploy.Azure("token", {"AZURE_CLIENT_ID": "1", "AZURE_TENANT_ID": "2", "AZURE_SUBSCRIPTION_ID": "3"}, azure.send)
                with tempfile.NamedTemporaryFile("r") as output:
                    try:
                        with deploy.handed_over(client, can, {"GITHUB_OUTPUT": output.name}):
                            azure.versions.append(version(NEXT, 200, True))
                            azure.newest = NEXT
                            if fails:
                                raise deploy.Stop("Terraform apply failed.")
                    except deploy.Stop:
                        self.assertTrue(fails)
                    self.assertEqual(output.read(), said)

    def test_a_deploy_waits_for_the_other_runs(self):
        def go(active):
            slept = []
            deploy.after_the_other_runs({"GITHUB_RUN_ID": "60"}, GitHub(active=active), slept.append)
            return len(slept)
        done = job("deploy", 0, 1, "success")
        busy, over = [done, job("undo", 0, None, None, status="in_progress")], [job("look", 0, 1, "success"), job("deploy", 0, None, None, status="waiting")]
        self.assertEqual(go({}), 0)
        # Between two jobs, while none of them is at work, the run is.
        self.assertEqual(go({50: ("push", [busy, [done], over])}), 2)
        # Also one that was started later or again; and the steps start and stop.
        self.assertEqual(go({61: ("push", [busy, over])}), 1)
        self.assertEqual(go({50: ("workflow_dispatch", [[job("switch", 0, None, None, status="in_progress")], over])}), 1)
        # Itself, the clock's looks and what has not begun to deploy are not waited for.
        self.assertEqual(go({60: ("push", []), 50: ("schedule", []), 51: ("push", [[job("look", 0, None, None, status="in_progress")]]), 52: ("push", [[job("deploy", 0, None, None, status="queued")]])}), 0)
        with self.assertRaisesRegex(deploy.Stop, "Another run of this workflow is still at work"):
            go({50: ("push", [busy] * 60)})
        with self.assertRaisesRegex(deploy.Stop, "GitHub did not say"):
            deploy.after_the_other_runs({"GITHUB_RUN_ID": "60"}, lambda path: None, self.fail)


if __name__ == "__main__":
    unittest.main()
