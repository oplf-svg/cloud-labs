"""proof.py against pretended stores and a pretended GitHub. Nothing real is called."""

import datetime
import io
import json
import pathlib
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stdout

import lost
import proof

NOW = datetime.datetime(2027, 1, 20, 15, 30, tzinfo=datetime.timezone.utc)
HOME = "/repos/oplf-svg/cloud-labs"
DONE = (1, "completed")
LOST = "Events were lost. Finished runs of GitHub's that are not in the store: "


def ago(**how):
    return (NOW - datetime.timedelta(**how)).strftime("%Y-%m-%dT%H:%M:%SZ")


def history(*mornings, total=None):
    """Earlier morning runs of the workflow: each (number, days ago, the conclusion of its job resend)."""
    def fetch(path):
        parts = urllib.parse.urlsplit(path)
        if parts.path == f"{HOME}/actions/workflows/live-aws.yml/runs":
            query = urllib.parse.parse_qs(parts.query)
            assert query["event"] == ["schedule"] and query["branch"] == ["main"], path
            runs = [{"id": number, "created_at": ago(days=days)} for number, days, _ in mornings]
            return {"total_count": len(runs) if total is None else total, "workflow_runs": runs}
        number = int(parts.path.split("/")[-2])
        (end,) = [end for one, _, end in mornings if one == number]
        jobs = [{"name": "look", "conclusion": "success"}, {"name": "resend", "conclusion": end}]
        return {"total_count": len(jobs), "jobs": jobs}
    return fetch


def judged(*readings, missing="41:1 42:1", resent="success", fetch=None, **more):
    """readings: what the store shows, one after the other; the last one stays. An exception is one that could not be read."""
    left, waited, read = list(readings), [], []

    def stored():
        read.append(1)
        now = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(now, Exception):
            raise now
        return now, None

    env = {"MISSING": missing, "PASSED": str(len(missing.split())), "RESENT": resent, "GITHUB_RUN_ID": "7"} | more
    out, red = io.StringIO(), None
    with redirect_stdout(out):
        try:
            proof.judge("live-aws", env, stored, fetch or history(), NOW, waited.append, safe=(KeyError,))
        except lost.Lost as problem:
            red = str(problem)
    return red, out.getvalue(), len(read), waited


class Arrived(unittest.TestCase):
    def test_all_stored_is_green_counted_and_named(self):
        red, out, read, waited = judged({41: DONE, 42: DONE})
        self.assertEqual((red, read, waited), (None, 1, []), out)
        self.assertIn("healed: 2 lost events are in the store now: 41, 42.\n", out)
        self.assertIn("healed: mornings with a loss in the last 7 days, this one included: 1.\n", out)

    def test_it_waits_for_those_that_are_still_on_the_way(self):
        red, out, read, waited = judged({}, {41: DONE}, {41: DONE, 42: DONE})
        self.assertEqual((red, read, waited), (None, 3, [proof.APART, proof.APART]), out)

    def test_the_wait_has_an_end_and_what_never_came_is_red(self):
        red, out, read, waited = judged({41: DONE})
        self.assertEqual((red, read, len(waited)), (LOST + "42.", proof.READS, proof.READS - 1))
        self.assertNotIn("healed:", out)
        self.assertLessEqual(proof.APART * (proof.READS - 1), 10 * 60)

    def test_only_the_end_of_that_attempt_or_a_newer_one_counts(self):
        for there, fine in (((1, "completed"), False), ((2, "in_progress"), False), ((2, "completed"), True), ((3, "requested"), True)):
            with self.subTest(there=there):
                red = judged({41: there}, missing="41:2")[0]
                self.assertEqual(red, None if fine else LOST + "41.")

    def test_one_that_was_there_and_slid_out_of_the_list_stays_proven(self):
        red, out, read, _ = judged({41: DONE}, {42: DONE})
        self.assertEqual((red, read), (None, 2), out)

    def test_without_a_request_that_github_took_it_looks_once_and_does_not_wait(self):
        for end in ("failure", "skipped", "cancelled", "", None):
            with self.subTest(end=end):
                red, _, read, waited = judged({}, resent=end)
                self.assertEqual((red, read, waited), (LOST + "41, 42.", 1, []))
                self.assertIsNone(judged({41: DONE, 42: DONE}, resent=end)[0])

    def test_a_store_that_cannot_be_read_is_red(self):
        red = judged(OSError("secret address"))[0]
        self.assertEqual(red, "Whether events were lost could not be checked: the store could not be read (OSError).")
        self.assertEqual(judged(KeyError("our own words"))[0], "Whether events were lost could not be checked: 'our own words'")
        # Also when it failed only at the end: what was not seen by then is not proven.
        self.assertIn("could not be read", judged({41: DONE}, OSError("x"))[0])

    def test_one_bad_reading_is_read_again(self):
        self.assertIsNone(judged(OSError("x"), {41: DONE, 42: DONE})[0])

    def test_a_list_that_is_not_one_is_red(self):
        for text in ("", "41", "41:0", "41:1,42:1", "41:1\n", "41:1 41:2"):
            with self.subTest(text=text):
                red, _, read, _ = judged({41: DONE}, missing=text, PASSED="1")
                self.assertEqual((red, read), ("Whether events were lost could not be checked: the list of missing runs is not as it should be.", 0))

    def test_a_second_thing_to_prove_comes_before_the_word_healed(self):
        def also():
            raise lost.Lost("Whether events were lost could not be checked, or some were: words.")

        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(lost.Lost):
            proof.judge("live-aws", {"MISSING": "41:1", "PASSED": "1", "RESENT": "success", "GITHUB_RUN_ID": "7"}, lambda: ({41: DONE}, None), history(), NOW, lambda _: None, also=also)
        self.assertNotIn("healed:", out.getvalue())


class Count(unittest.TestCase):
    """The look says how many it passed on, so that a list that got lost or was cut cannot be taken for all of them."""

    ALL = {41: DONE, 42: DONE}
    NOBODY = "Whether events were lost could not be checked: "

    def test_the_list_has_to_be_as_long_as_the_look_said(self):
        for count, missing in (("2", "41:1"), ("1", "41:1 42:1"), ("3", "41:1 42:1")):
            red, _, read, _ = judged(self.ALL, missing=missing, PASSED=count)
            self.assertEqual((red, read), (self.NOBODY + "the list of missing runs is not as long as the look said.", 0), (count, missing))
        self.assertEqual(judged(self.ALL, missing="", PASSED="2")[0], self.NOBODY + "the list of missing runs is not as it should be.")

    def test_without_the_count_it_is_red(self):
        for count in ("", "0", "02", "two", "2\n"):
            self.assertEqual(judged(self.ALL, PASSED=count)[0], self.NOBODY + "the look did not say how many it passed on.", count)

    def test_nothing_to_prove_only_where_both_say_so(self):
        self.assertTrue(proof.nothing({"PASSED": "0", "MISSING": ""}))
        for env in ({}, {"MISSING": ""}, {"PASSED": "", "MISSING": ""}, {"PASSED": "1", "MISSING": ""}, {"PASSED": "0", "MISSING": "41:1"}):
            self.assertFalse(proof.nothing(env), env)

    def test_the_look_says_it_only_where_the_job_follows(self):
        for env, written in (({"PROOF": "follows", "GITHUB_EVENT_NAME": "schedule"}, "passed=0\n"), ({"GITHUB_EVENT_NAME": "schedule"}, ""), ({"PROOF": "follows"}, "")):
            with tempfile.NamedTemporaryFile("r") as output:
                proof.say(env | {"GITHUB_OUTPUT": output.name}, 0)
                self.assertEqual(pathlib.Path(output.name).read_text(), written)


class NotStored(unittest.TestCase):
    """The receiver was up, answered not stored and so could not keep it: a fault of ours. It stays red, also when it is healed."""

    ALL = {41: DONE, 42: DONE}

    def test_healed_it_stays_red_and_names_the_run(self):
        red, out, _, _ = judged(self.ALL, UNKEPT="42:1")
        self.assertEqual(red, "Events were lost. All 2 are in the store now, but the receiver had answered not stored: the fault may be ours. "
                              "Runs whose loss is not settled: 42.")
        self.assertNotIn("healed:", out)

    def test_it_is_said_beside_every_other_reason(self):
        self.assertEqual(judged({42: DONE}, UNKEPT="42:1")[0], LOST + "41. The receiver had answered not stored. Runs whose loss is not settled: 42.")

    def test_a_run_that_was_not_passed_on_says_nothing(self):
        for text in ("43:1", "41:2"):
            self.assertIsNone(judged(self.ALL, UNKEPT=text)[0], text)

    def test_a_list_that_is_not_one_is_red(self):
        self.assertIn("could not be checked", judged(self.ALL, UNKEPT="x")[0])


class TooOften(unittest.TestCase):
    ALL = {41: DONE, 42: DONE}

    def test_two_mornings_with_a_loss_in_a_week_are_settled_alone_and_the_third_is_not(self):
        self.assertIsNone(judged(self.ALL, fetch=history((1, 1, "success"), (2, 2, "skipped")))[0])
        red, out, _, _ = judged(self.ALL, fetch=history((1, 1, "success"), (2, 2, "failure")))
        self.assertEqual(red, "Events were lost. All 2 are in the store now, but this is morning 3 with a loss in the last 7 days: "
                              "more than 2 are too often for the software to settle alone. Runs whose loss is not settled: 41, 42.")
        self.assertNotIn("healed:", out)

    def test_this_run_and_what_is_older_than_a_week_do_not_count(self):
        self.assertIsNone(judged(self.ALL, fetch=history((7, 0, "success"), (1, 1, "success"), (2, 8, "success"), (3, 30, "success")))[0])

    def test_a_history_that_cannot_be_read_is_red(self):
        def broken(path):
            raise OSError("secret address")

        for fetch in (broken, lambda path: None, history((1, 1, "success"), total=2)):
            red = judged(self.ALL, fetch=fetch)[0]
            self.assertEqual(red, "Events were lost. All 2 are in the store now, but how often this happens could not be counted. Runs whose loss is not settled: 41, 42.")


class Passing(unittest.TestCase):
    """The morning's look leaves a loss to the job proof only when that job follows."""

    def test_only_when_the_workflow_says_that_the_job_proof_follows(self):
        told = []
        for env in ({}, {"PROOF": "follows"}, {"GITHUB_EVENT_NAME": "schedule"}, {"PROOF": "yes", "GITHUB_EVENT_NAME": "schedule"},
                    {"PROOF": "follows", "GITHUB_EVENT_NAME": "push"}):
            self.assertIsNot(proof.teller(env, told.append)([(41, 1)]), True, env)
        self.assertIs(proof.teller({"PROOF": "follows", "GITHUB_EVENT_NAME": "schedule"}, told.append)([(41, 1)]), True)
        self.assertEqual(len(told), 6)
        self.assertIsNone(proof.teller({"PROOF": "follows", "GITHUB_EVENT_NAME": "schedule"}, None))

    def check(self, tell):
        def fetch(path):
            runs = [{"id": 41, "run_attempt": 1, "status": "completed", "conclusion": "success", "created_at": ago(hours=5),
                     "updated_at": ago(hours=5), "head_repository": {"full_name": "oplf-svg/cloud-labs"}}]
            return {"total_count": 1, "workflow_runs": runs}

        file = pathlib.Path(tempfile.mkdtemp()) / "accepted-losses.json"
        file.write_text(json.dumps({"aws": {"since": "2026-12-17T00:00:00Z", "accepted": []}}))
        out, red, passed = io.StringIO(), None, None
        with redirect_stdout(out):
            try:
                passed = lost.check("aws", lambda: ({}, None), "cloud-labs", fetch, now=NOW, file=file, sleep=lambda _: None, tell=tell)
            except lost.Lost as problem:
                red = str(problem)
        return red, passed, out.getvalue()

    def test_a_loss_that_was_passed_on_is_named_and_not_red_yet(self):
        red, passed, out = self.check(lambda missing: True)
        self.assertEqual((red, passed), (None, True))
        self.assertIn("lost: 1 not in the store, passed on to be asked for again: 41. The job proof says whether they arrived.\n", out)
        self.assertNotIn("Events were lost", out)

    def test_every_other_loss_is_red_as_before(self):
        def broken(missing):
            raise OSError("x")

        for tell in (None, lambda missing: None, lambda missing: False, broken):
            self.assertEqual(self.check(tell)[0], LOST + "41.")


if __name__ == "__main__":
    unittest.main()
