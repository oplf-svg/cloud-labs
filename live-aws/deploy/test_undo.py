"""undo.py against a pretended receiver, GitHub and AWS. Nothing real is called."""

import base64
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import undo

deploy, arrived = undo.deploy, undo.arrived
RIGHT = {True: (401, b'{"result":"refused"}'), False: (400, b'{"result":"malformed"}')}
MOVED = "Run 7 moved it from 3 to 4."


def listed(*runs):
    """A receiver's /live.json: (number, status)."""
    then = "2026-12-24T07:00:00Z"
    return 200, {}, json.dumps({"version": 1, "repository": arrived.REPO, "updated_at": then, "deliveries": {"stored": 1, "duplicates": 0}, "runs": [
        {"run": number, "attempt": 1, "workflow": "probe", "event": "workflow_dispatch", "status": status, "conclusion": "success" if status == "completed" else None,
         "created_at": then, "started_at": then, "updated_at": then} for number, status in runs]}).encode()


class Undo(unittest.TestCase):
    def go(self, note=MOVED, version="4", answers=None, lists=None, moved_meanwhile=False, stuck=False, rehearsal=None, fails=None, hiccups=None, lingers=0, after=None, subject=deploy.UNDO_SUBJECT, weights=None, **env):
        """answers: what a stranger gets, by signed or not, until the pointer moves; after: from then on. lists: what each cloud's list says."""
        self.pointer = {"FunctionVersion": version, "RevisionId": "r1", "Description": note} | ({"RoutingConfig": {"AdditionalVersionWeights": weights}} if weights else {})
        self.commands, self.asked, self.since = [], 0, 0
        start = self.pointer["FunctionVersion"]
        receivers = json.loads(arrived.RECEIVERS.read_text())
        clouds = {address: cloud for cloud, address in receivers.items()}
        lists = {cloud: listed((7, "in_progress")) if cloud == "aws" else listed((9, "completed")) for cloud in receivers} | (lists or {})

        def run(command, env=None, **_):
            self.commands.append(command[1:3])
            answer = {}
            if command[1:3] == ["sts", "assume-role-with-web-identity"]:
                answer = {"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}}
            elif command[1:3] == ["lambda", "get-alias"]:
                answer = dict(self.pointer)
                if moved_meanwhile:
                    self.pointer["RevisionId"] = "r2"
            elif command[1:3] == ["lambda", "update-alias"]:
                given = dict(zip(command[3::2], command[4::2]))
                self.assertEqual(set(given), {"--function-name", "--name", "--function-version", "--description", "--revision-id", "--region", "--output"})
                self.assertEqual((given["--function-name"], given["--name"]), ("live-receiver", "live"))
                if given["--revision-id"] != self.pointer["RevisionId"]:
                    return subprocess.CompletedProcess(command, 254, "", "An error occurred (PreconditionFailedException) when calling")
                if not stuck:
                    self.pointer |= {"FunctionVersion": given["--function-version"], "Description": given["--description"]}
            else:
                raise AssertionError(f"the role has no right to {command[1:3]}")
            return subprocess.CompletedProcess(command, 0, json.dumps(answer), "")

        def deliver(url, body, headers):
            self.assertTrue(url.startswith(receivers["aws"] + "/hooks/"), url)
            self.asked += 1
            if hiccups and self.asked > hiccups:
                return RIGHT["X-Hub-Signature-256" in headers]
            if self.pointer["FunctionVersion"] != start:
                self.since += 1
            now = answers if self.pointer["FunctionVersion"] == start or self.since <= lingers else after
            return (RIGHT | (now or {}))["X-Hub-Signature-256" in headers]

        def ask(method, url, *_):
            return lists[clouds[url.split("/live.json")[0]]]

        def send(method, url, headers=None, body=None):
            part = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode()).decode().rstrip("=")
            return 200, {}, json.dumps({"value": f"e30.{part}.c2ln"}).encode()

        out = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(out):
            output = pathlib.Path(folder) / "output"
            output.touch()
            # Never the repo's own file, which may name a rehearsal on the day of one.
            settings = pathlib.Path(folder) / "live-aws.json"
            settings.write_text(json.dumps({"image": {"digest": "d"}} | ({"rehearsal": {"number": 1, "digest": rehearsal} | ({"fails": fails} if fails else {})} if rehearsal else {})))
            known = {"UNDO": "on", "DEPLOY": "success", "ARRIVED": "failure", "PROBE_RUN": "9", "GITHUB_RUN_ID": "7", "GITHUB_EVENT_NAME": "push", "PATH": "/usr/bin",
                     "RUNNER_TEMP": folder, "GITHUB_REPOSITORY": "oplf-svg/cloud-labs", "AWS_ROLE_ARN": "arn", "GITHUB_OUTPUT": str(output),
                     "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.invalid/token?x=1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "t"}
            with unittest.mock.patch.object(arrived, "SETTINGS", {"aws": settings}):
                code = undo.main(env=known | env, run=run, send=send, deliver=deliver, ask=ask, sleep=lambda _: None)
            self.said = output.read_text()
        return code, out.getvalue()

    def left(self, code, out, words, red=False):
        """Nothing was moved."""
        self.assertEqual((code, self.said), (1 if red else 0, ""), out)
        self.assertNotIn(["lambda", "update-alias"], self.commands)
        self.assertIn(words, out)

    def test_what_loses_githubs_news_is_taken_back(self):
        code, out = self.go()
        self.assertEqual((code, self.said), (0, "undone=yes\n"), out)
        self.assertEqual((self.pointer["FunctionVersion"], self.pointer["Description"]), ("3", "Run 7 moved it from 3 to 4, and undid that."))
        self.assertIn("What GitHub sent arrived at another receiver, and not here.\nUndone. live points to version 3 again.", out)
        self.assertEqual(self.commands, [["sts", "assume-role-with-web-identity"], ["lambda", "get-alias"], ["lambda", "update-alias"], ["lambda", "get-alias"]])

    def test_the_undo_reads_nothing_of_who_approves(self):
        # It works the same now that nobody approves the deploy: it never asks for the rules of the environments.
        with unittest.mock.patch.object(deploy, "check_environments", side_effect=AssertionError("asked")) as rules:
            code, out = self.go()
        self.assertEqual((code, self.said, self.pointer["FunctionVersion"]), (0, "undone=yes\n", "3"), out)
        rules.assert_not_called()

    def test_the_workflow_hands_the_arrival_tests_word_to_the_undo(self):
        text = (pathlib.Path(__file__).resolve().parent / "workflow.yml").read_text()
        for line in ("      slowed: ${{ steps.wait.outputs.slowed }}", "      - id: wait\n        run: python3 bootstrap/scripts/arrived.py wait aws", "      SLOWED: ${{ needs.arrived.outputs.slowed }}"):
            self.assertIn(line + "\n", text)

    def test_a_missing_delivery_is_no_reason_after_calls_were_turned_away(self):
        self.left(*self.go(SLOWED="yes"), "Nothing was undone: the receiver turned calls away while it was tested, so a missing delivery does not show that this version is at fault.")
        # Wrong answers to strangers are still taken back.
        code, out = self.go(SLOWED="yes", answers={True: (500, b"")})
        self.assertEqual((code, self.said, self.pointer["FunctionVersion"]), (0, "undone=yes\n", "3"), out)
        # Only exactly yes, and only from an arrival test that was red. Nothing is kept for the next run.
        for env in ({"SLOWED": ""}, {"SLOWED": "YES"}, {"SLOWED": "true"}, {"SLOWED": "yes", "ARRIVED": "cancelled"}, {}):
            with self.subTest(env):
                code, out = self.go(**env)
                self.assertEqual((code, self.said, self.pointer["FunctionVersion"]), (0, "undone=yes\n", "3"), out)

    def test_what_answers_strangers_wrongly_is_taken_back(self):
        # Also when the deploy is red for it, and so no probe ever started.
        for wrong in ({True: (202, b'{"result":"stored"}')}, {False: (500, b"")}, {True: (502, b"")}, {True: (404, b"")}):
            code, out = self.go(answers=wrong, DEPLOY="failure", ARRIVED="skipped", PROBE_RUN="")
            self.assertEqual((code, self.said, self.pointer["FunctionVersion"]), (0, "undone=yes\n", "3"), out)

    def test_a_rehearsal_takes_a_good_version_back(self):
        good = {"aws": listed((9, "completed"), (7, "in_progress"))}
        code, out = self.go(rehearsal="d", lists=good)
        self.assertEqual((code, self.said, self.pointer["FunctionVersion"]), (0, "undone=yes\n", "3"), out)
        self.assertRegex(out, r"(?m)^This is rehearsal 1 of the undo: ")
        # The same without one, and with one for another image: a good version stays.
        for other in (None, "e"):
            code, out = self.go(rehearsal=other, lists=good)
            self.assertNotIn("rehearsal", out)
            self.left(code, out, "nothing shows")

    def test_a_rehearsal_makes_up_nothing_else(self):
        good = {"aws": listed((9, "completed"), (7, "in_progress"))}
        for words, options in {
            "Nothing to undo: it is not this deploy": {"lists": good, "note": "Run 6 moved it from 3 to 4."},  # A later deploy, while the file still names it.
            "The receiver is off": {"lists": good, "answers": {True: (429, b"")}},
            "nothing shows": {"lists": {"aws": listed((9, "completed"))}},  # This run's own news is really missing.
            "nothing shows ": {"lists": good | {cloud: listed() for cloud in json.loads(arrived.RECEIVERS.read_text()) if cloud != "aws"}},
            "Nothing to undo: the deploy and the arrival test are green.": {"lists": good, "ARRIVED": "success"},
        }.items():
            with self.subTest(options):
                self.left(*self.go(rehearsal="d", **options), words.strip())
        # Taken back for a real reason: that is no rehearsal, and does not say so.
        for options in ({}, {"lists": good, "answers": {True: (500, b"")}}):
            code, out = self.go(rehearsal="d", **options)
            self.assertEqual((self.said, "This is rehearsal" in out), ("undone=yes\n", False), out)
        self.left(*self.go(rehearsal="d", lists=good, UNDO=""), "Undo is off", red=True)

    RED = {"DEPLOY": "failure", "ARRIVED": "skipped", "PROBE_RUN": ""}

    def test_a_rehearsal_takes_back_what_a_red_deploy_left(self):
        code, out = self.go(rehearsal="d", fails="deploy", **self.RED)
        self.assertEqual((code, self.said, self.pointer["FunctionVersion"]), (0, "undone=yes\n", "3"), out)
        self.assertRegex(out, r"(?m)^This is rehearsal 1 of the undo: the deploy is red, and that alone is taken for reason enough")
        self.assertIn("Strangers get the right answers.", out)
        # A red deploy whose version answers rightly stays, unless exactly this was ordered for exactly this image.
        for other in ({}, {"rehearsal": "d"}, {"rehearsal": "e", "fails": "deploy"}):
            with self.subTest(other):
                code, out = self.go(**self.RED, **other)
                self.assertNotIn("rehearsal", out)
                self.left(code, out, "nothing shows")

    def test_a_rehearsal_of_a_red_deploy_makes_up_nothing_else(self):
        good = {"aws": listed((9, "completed"), (7, "in_progress"))}
        for words, options in {
            "nothing shows": {"DEPLOY": "success", "ARRIVED": "failure", "PROBE_RUN": "9", "lists": good},  # The deploy did not fail, and what GitHub sent is there.
            "The receiver is off": {"answers": {True: (429, b"")}},
            "nobody answers": {"answers": {True: None}},
        }.items():
            with self.subTest(options):
                code, out = self.go(rehearsal="d", fails="deploy", **self.RED | options)
                self.assertNotIn("This is rehearsal", out)
                self.left(code, out, words)
        # The deploy failed for a real reason before it moved anything, and its own log says which. Or the failed jobs were started again
        # after a good rehearsal. There is nothing to undo then, and that is no failure of the undo.
        for note, version in (("Run 6 moved it from 3 to 4.", "4"), ("Run 7 moved it from 3 to 4, and undid that.", "3")):
            with self.subTest(note):
                self.left(*self.go(rehearsal="d", fails="deploy", note=note, version=version, **self.RED), "Nothing to undo: it is not this deploy")
        # Really wrong answers after such a deploy stay a failure of the undo.
        self.left(*self.go(rehearsal="d", fails="deploy", note="Run 6 moved it from 3 to 4.", answers={True: (500, b"")}, **self.RED), "Stopped. The undo did not do its work: ", red=True)
        self.left(*self.go(rehearsal="d", fails="deploy", **self.RED | {"UNDO": ""}), "Undo is off", red=True)
        # Really wrong answers are no rehearsal, and it does not say so.
        code, out = self.go(rehearsal="d", fails="deploy", answers={True: (500, b"")}, **self.RED)
        self.assertEqual((self.said, "This is rehearsal" in out), ("undone=yes\n", False), out)
        # After the undo nothing is made up: a version before that is broken too is told as it is.
        code, out = self.go(rehearsal="d", fails="deploy", after={True: (500, b"")}, **self.RED)
        self.assertEqual(code, 1, out)
        self.assertIn("The version before does not answer", out)

    def test_one_wrong_answer_is_no_reason(self):
        # Wrong in the first and the second round, right in the third: a good version stays.
        for wrong in (1, 2):
            self.left(*self.go(answers={True: (500, b"")}, hiccups=wrong, lists={"aws": listed((9, "completed"))}), "nothing shows")

    def test_after_the_move_the_old_answers_may_linger(self):
        wrong = {True: (500, b"")}
        code, out = self.go(answers=wrong, lingers=3)
        self.assertEqual((code, self.said, self.pointer["FunctionVersion"]), (0, "undone=yes\n", "3"), out)
        self.assertEqual(self.go(answers=wrong, lingers=4)[0], 1)

    def test_after_a_good_deploy_nothing_is_even_asked(self):
        self.left(*self.go(ARRIVED="success"), "Nothing to undo: the deploy and the arrival test are green.")
        self.assertEqual((self.commands, self.asked), ([], 0))

    def test_in_doubt_nothing_is_touched(self):
        for words, options in {
            "nothing shows": {"lists": {"aws": listed((9, "completed"))}},  # It came late.
            "nothing shows ": {"lists": {cloud: listed() for cloud in json.loads(arrived.RECEIVERS.read_text()) if cloud != "aws"}},  # Nobody has it: GitHub's trouble.
            "nothing shows  ": {"lists": {"aws": (503, {}, b"")}},  # The list cannot be read: perhaps the store.
            "nothing shows   ": {"PROBE_RUN": "", "ARRIVED": "skipped"},
            "The receiver is off": {"answers": {True: (429, b"")}},
            "The receiver is off, ": {"answers": {True: (403, b"")}},
            # This run's own news is not there either: the webhook or the secret was broken before.
            "nothing shows    ": {"lists": {"aws": listed()}},
            "or nobody answers": {"answers": {True: None}},
        }.items():
            with self.subTest(options):
                self.left(*self.go(**options), words.strip() if words.startswith("nothing") else words)
                self.assertEqual(self.commands, [], "no identity was asked for")

    def test_only_this_runs_own_move_is_taken_back(self):
        for options in ({"note": "Run 6 moved it from 3 to 4."}, {"note": deploy.FIRST_NOTE}, {"note": ""}, {"version": "5"}, {"weights": {"3": 0.5}},
                        # Once: the pointer stands on the earlier version already.
                        {"note": "Run 7 moved it from 3 to 4, and undid that.", "version": "3"}):
            with self.subTest(options):
                self.left(*self.go(**options), "Nothing to undo: it is not this deploy")

    def test_what_should_have_been_undone_and_was_not_is_red(self):
        self.left(*self.go(note=MOVED + " Run 8 is deploying."), "A deploy is at work, or stopped half way.", red=True)
        # The deploy died before it could write down what it moved.
        self.left(*self.go(note=deploy.FIRST_NOTE, DEPLOY="failure", answers={True: (500, b"")}), "did not move the pointer, or could not say so", red=True)
        self.left(*self.go(note="somebody was here"), "The undo did not do its work: The pointer's description", red=True)
        self.left(*self.go(note="Run 7 moved it from 3 to 4, and undid that."), "does not say where to go back to", red=True)
        self.left(*self.go(subject=deploy.SUBJECT["apply"]), "GitHub's subject is not the one", red=True)
        self.left(*self.go(AWS_ROLE_ARN=""), "Not set: AWS_ROLE_ARN.", red=True)
        # Somebody moved the pointer between the look at it and the change: AWS refuses.
        code, out = self.go(moved_meanwhile=True)
        self.assertEqual((code, self.said, self.pointer["FunctionVersion"]), (1, "", "4"))
        self.assertIn("AWS refused lambda update-alias: PreconditionFailedException.", out)
        code, out = self.go(stuck=True)
        self.assertEqual((code, self.said), (1, ""))
        self.assertIn("does not stand on the version before", out)

    def test_an_undo_that_does_not_help_is_red(self):
        code, out = self.go(after={True: (500, b"")})
        self.assertEqual((code, self.pointer["FunctionVersion"]), (1, "3"))
        self.assertIn("Stopped. The undo did not do its work: The version before does not answer a stranger as it should either.", out)

    def test_never_by_the_clock_and_never_while_it_is_off(self):
        for env in ({"UNDO": ""}, {"UNDO": "off"}, {"UNDO": "ON"}, {"GITHUB_EVENT_NAME": "schedule"}, {"GITHUB_EVENT_NAME": "pull_request"}, {"GITHUB_RUN_ID": ""}):
            with self.subTest(env):
                self.left(*self.go(**env), "Undo is off, or this is not the run of a deploy.", red=True)
                self.assertEqual((self.commands, self.asked), ([], 0))

    def test_the_log_says_nothing_of_an_address(self):
        for options in ({}, {"answers": {True: (202, b"secret-looking")}}, {"after": {True: (500, b"secret-looking")}}):
            out = self.go(**options)[1]
            for word in ("lambda-url", "secret-looking", "https://", "arn"):
                self.assertNotIn(word, out)


if __name__ == "__main__":
    unittest.main()
