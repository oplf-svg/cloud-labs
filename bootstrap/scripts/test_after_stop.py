"""after_stop.py against a pretended GitHub and a pretended cloud. Nothing real is called."""

import datetime
import unittest
from unittest import mock

import after_stop
import patient

NOW = 1_800_000_000
WHEN = lambda seconds: datetime.datetime.fromtimestamp(NOW + seconds, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
# When the calls that were too many began.
BEGAN = NOW - 7200
ENV = {"GITHUB_RUN_ID": "50", "GITHUB_RUN_ATTEMPT": "1"}
ON_AGAIN = after_stop.SWITCH_STEP


def run(number, title="x-deploy step stop", updated=-3600, event="workflow_dispatch", status="completed", conclusion="success"):
    return {"id": number, "display_title": title, "updated_at": WHEN(updated), "created_at": WHEN(updated), "event": event, "status": status,
            "conclusion": conclusion}


def earlier(number, conclusion="failure", updated=-14400, status="completed"):
    """A run of the restart's own workflow, as GitHub lists it."""
    return run(number, updated=updated, event="schedule", status=status, conclusion=conclusion)


def restarted(when, conclusion="success", step=ON_AGAIN, started=True, run_attempt=1):
    steps = [{"name": "Set up job", "conclusion": "success"}, {"name": step, "conclusion": conclusion, "started_at": WHEN(when)}] if started else []
    return {"name": "restart", "status": "completed", "conclusion": "success", "started_at": WHEN(when), "steps": steps, "run_attempt": run_attempt}


class GitHub:
    def __init__(self, dispatched=(), working=(), restarts=None, silent="", history=None):
        self.dispatched, self.working, self.restarts, self.silent, self.asked = list(dispatched), list(working), restarts or {}, silent, []
        self.history = history

    def fetch(self, path):
        answer = self.answered(path)
        for name in ("jobs", "workflow_runs"):
            if answer and name in answer:
                answer = {"total_count": len(answer[name])} | answer
        return answer

    def answered(self, path):
        self.asked.append(path)
        if self.silent and self.silent in path:
            return None
        if "/jobs" in path:
            return {"jobs": self.restarts[int(path.split("/runs/")[1].split("/")[0])]}
        if "x-restart.yml" in path and self.history is not None:
            return {"workflow_runs": self.history if path.endswith("&page=1") else []}
        if "x-restart.yml" in path:
            return {"workflow_runs": [run(number, updated=-60, event="schedule") for number in self.restarts] if path.endswith("&page=1") else []}
        if "status=" in path:
            return {"workflow_runs": [one for one in self.working if f"status={one['status']}&" in path]}
        return {"workflow_runs": self.dispatched if path.endswith("&page=1") else []}


class Cloud:
    DEPLOYS, RESTARTS = "x-deploy.yml", "x-restart.yml"

    def __init__(self, state="off", began=BEGAN, noisy=None, undone=None, unarmed=None, wrong=None, taken_off=False, sticks=False, on_switch=None):
        self.state, self.began, self.noisy, self.undone, self.unarmed, self.wrong = state, began, noisy, undone, unarmed, wrong
        self.taken_off, self.sticks, self.on_switch, self.done = taken_off, sticks, on_switch, []

    def standing(self):
        return self.state

    def cost_stop(self, now):
        return self.began

    def not_quiet(self, now):
        return self.noisy

    def undone_version(self):
        return self.undone

    def switch(self, on):
        self.done.append("on" if on else "off")
        if not on and self.sticks:
            raise RuntimeError("AWS says no")
        self.state = "on" if on else "off"
        if self.on_switch and on:
            self.on_switch()

    def arm(self):
        self.done.append("armed")
        if self.taken_off and self.state == "on":
            self.state = "off"

    def not_armed(self):
        return self.unarmed

    def wrong_answers(self):
        self.done.append("asked")
        return self.wrong


def setUpModule():
    # A new one for each question, so that no test uses up another's minute.
    quiet = mock.patch.object(after_stop, "PATIENCE", lambda *asked: patient.Patience(lambda seconds: None)(*asked))
    quiet.start()
    unittest.addModuleCleanup(quiet.stop)


def look(cloud, github):
    return after_stop.look(cloud, ENV, github.fetch, NOW)


def switch(cloud, github):
    return after_stop.come_back(cloud, ENV, github.fetch, lambda: NOW, lambda seconds: None)


class Switch(unittest.TestCase):
    def test_only_exactly_on(self):
        self.assertTrue(after_stop.switched_on({"RESTART": "on"}))
        for said in ("On", "ON", " on", "true", "", None):
            self.assertFalse(after_stop.switched_on({"RESTART": said} if said is not None else {}))


class Look(unittest.TestCase):
    def test_after_a_cost_stop_that_is_over_it_goes(self):
        go, words = look(Cloud(), GitHub())
        self.assertTrue(go, words)

    def test_each_reason_to_leave_it(self):
        for cloud, github, words in (
            (Cloud("on"), GitHub(), "nothing to do"),
            (Cloud("absent"), GitHub(), "nothing to do"),
            (Cloud(began=None), GitHub(), "no sign that the calls stopped it"),
            (Cloud(noisy="calls still come"), GitHub(), "calls still come"),
            (Cloud(undone="version 4 was undone"), GitHub(), "version 4 was undone"),
            (Cloud(), GitHub(dispatched=[run(1)]), "by hand"),
            # One from before the record had a title of its own: it may have been a stop.
            (Cloud(), GitHub(dispatched=[run(1, title="x-deploy")]), "by hand"),
            # Run again today, or still in the line.
            (Cloud(), GitHub(dispatched=[run(1, updated=-10)]), "by hand"),
            (Cloud(), GitHub(dispatched=[run(1, status="queued", updated=0)]), "by hand"),
            (Cloud(), GitHub(working=[run(2, title="x", event="push", status="in_progress")]), "at work"),
            (Cloud(), GitHub(working=[run(2, title="x-deploy step start", status="waiting")]), "at work"),
            (Cloud(), GitHub(restarts={40: [restarted(-3600)]}), "24 hours"),
        ):
            go, said = look(cloud, github)
            self.assertFalse(go, words)
            self.assertIn(words, said)
            self.assertNotIn("Stopped.", said)
            self.assertEqual(cloud.done, [])

    def test_a_try_that_did_not_work_stays_red_for_as_long_as_it_counts(self):
        # Also one that broke off, or of which nothing can be read. And where CloudWatch shows no sign of the stop any more.
        for job in (restarted(-86000, "failure"), restarted(-3600, None), restarted(-3600, "cancelled"), restarted(-3600, started=False)):
            for began in (BEGAN, None):
                cloud = Cloud(began=began)
                with self.assertRaisesRegex(after_stop.Cannot, "did not work"):
                    look(cloud, GitHub(restarts={40: [job]}))
                self.assertEqual(cloud.done, [])

    def test_the_newest_try_counts_and_a_stop_by_hand_since_it_comes_first(self):
        failed = restarted(-3600, "failure")
        self.assertIn("24 hours", look(Cloud(), GitHub(restarts={40: [restarted(-7000, "failure")], 41: [restarted(-3600)]}))[1])
        self.assertIn("by hand", look(Cloud(), GitHub(dispatched=[run(1, updated=-60)], restarts={40: [failed]}))[1])
        self.assertTrue(look(Cloud(), GitHub(restarts={40: [restarted(-86500, "failure")]}))[0])
        self.assertIn("nothing to do", look(Cloud("on"), GitHub(restarts={40: [failed]}))[1])

    def test_what_does_not_hold_it_back(self):
        for github in (
            GitHub(dispatched=[run(1, title="x-deploy step start"), run(2, title="x-deploy step deploy")]),
            GitHub(dispatched=[run(1, updated=BEGAN - NOW - 60)]),
            GitHub(working=[run(2, event="schedule", status="in_progress")]),
            GitHub(restarts={40: [restarted(-86500)]}),
            GitHub(restarts={40: [restarted(-60, "skipped")]}),
            # This run's own job, at work.
            GitHub(restarts={50: [restarted(-60, None)]}),
        ):
            self.assertTrue(look(Cloud(), github)[0])

    def test_when_github_is_silent_it_cannot_tell(self):
        for silent, github in (("workflow_dispatch", GitHub()), ("status=", GitHub()), ("x-restart.yml", GitHub()), ("/jobs", GitHub(restarts={40: [restarted(-60)]}))):
            github.silent = silent
            with self.subTest(silent), self.assertRaises(after_stop.Cannot):
                look(Cloud(), github)

    def test_part_of_an_answer_is_cannot_tell(self):
        for part in ({"workflow_runs": []}, {"total_count": 2, "workflow_runs": []}, {"total_count": 0}):
            github = GitHub()
            github.fetch = lambda path: part
            with self.subTest(part=part), self.assertRaises(after_stop.Cannot):
                look(Cloud(), github)

    def test_an_answer_that_was_not_whole_for_a_moment_is_asked_for_again(self):
        for part, where in ({"total_count": 2, "workflow_runs": []}, "x-restart.yml"), ({"total_count": 1, "workflow_runs": []}, "workflow_dispatch"), \
                ({"total_count": 1, "workflow_runs": []}, "status=queued"), ({"total_count": 1, "jobs": []}, "/jobs"), ({"total_count": 0, "jobs": []}, "/jobs"):
            github, first = GitHub(restarts={40: [restarted(-86500)]}), [part]
            whole = github.fetch
            github.fetch = lambda path: first.pop() if first and where in path else whole(path)
            with self.subTest(where=where, part=part):
                self.assertTrue(look(Cloud(), github)[0])
                self.assertEqual(first, [])

    def test_what_the_second_answer_shows_counts(self):
        github, first = GitHub(dispatched=[run(1)]), [{"total_count": 1, "workflow_runs": []}]
        whole = github.fetch
        github.fetch = lambda path: first.pop() if first and "workflow_dispatch" in path else whole(path)
        go, words = look(Cloud(), github)
        self.assertFalse(go)
        self.assertIn("stopped by hand", words)

    def test_all_the_asking_again_takes_a_minute_at_most(self):
        waited = []
        github = GitHub()
        github.fetch = lambda path: {"total_count": 2, "workflow_runs": []}
        with mock.patch.object(after_stop, "PATIENCE", patient.Patience(waited.append)):
            for _ in range(3):
                with self.assertRaisesRegex(after_stop.Cannot, "did not say all"):
                    look(Cloud(), github)
        self.assertTrue(waited)
        self.assertLessEqual(sum(waited), 60)

    def test_jobs_that_are_not_all_there_are_cannot_tell(self):
        for answer in ({}, {"total_count": 0, "jobs": []}, {"total_count": 3, "jobs": [restarted(-86500)]}):
            github = GitHub(restarts={40: []})
            whole = github.fetch
            github.fetch = lambda path: answer if "/jobs" in path else whole(path)
            with self.subTest(answer=answer), self.assertRaises(after_stop.Cannot):
                look(Cloud(), github)

    def test_a_run_that_was_skipped_needs_no_jobs(self):
        github = GitHub(restarts={40: []})
        whole = github.fetch
        def fetch(path):
            found = whole(path)
            if "x-restart.yml" in path:
                found["workflow_runs"] = [one | {"conclusion": "skipped"} for one in found["workflow_runs"]]
            return found
        github.fetch = fetch
        self.assertTrue(look(Cloud(), github)[0])

    def test_more_runs_than_can_be_read_is_cannot_tell(self):
        github = GitHub()
        github.fetch = lambda path: {"total_count": 5000, "workflow_runs": [run(n, title="x-deploy step start", updated=-90000) for n in range(100)]}
        with self.assertRaisesRegex(after_stop.Cannot, "too many"):
            look(Cloud(), github)

    def test_the_second_page_counts_and_has_to_be_whole(self):
        def paged(total):
            github = GitHub()
            whole, first = github.fetch, [run(n, title="x-deploy step start") for n in range(100)]
            def fetch(path):
                if "workflow_dispatch" not in path:
                    return whole(path)
                return {"total_count": total, "workflow_runs": first if path.endswith("&page=1") else [run(200)]}
            github.fetch = fetch
            return github
        self.assertIn("stopped by hand", look(Cloud(), paged(101))[1])
        with self.assertRaisesRegex(after_stop.Cannot, "did not say all"):
            look(Cloud(), paged(102))


class OnAfterARunThatFailed(unittest.TestCase):
    """It is on. Green would close the watcher's issue about the run that failed."""

    def test_red_while_a_stranger_gets_wrong_answers_however_old_the_failure_is(self):
        for updated in (-3600, -100_000, -20 * 86400):
            for conclusion in ("failure", "cancelled", "timed_out"):
                with self.subTest(updated=updated, conclusion=conclusion), self.assertRaisesRegex(after_stop.Cannot, "wrong answer"):
                    look(Cloud("on", wrong="a stranger gets a wrong answer"), GitHub(history=[earlier(40, conclusion, updated)]))

    def test_green_once_the_answers_are_right_again(self):
        cloud = Cloud("on")
        go, words = look(cloud, GitHub(history=[earlier(40)]))
        self.assertEqual((go, cloud.done), (False, ["asked"]))
        self.assertIn("nothing to do", words)

    def test_green_once_a_person_has_run_start_or_deploy(self):
        for step in ("start", "deploy"):
            github = GitHub(history=[earlier(40)], dispatched=[run(1, title=f"x-deploy step {step}", updated=-60)])
            self.assertIn("nothing to do", look(Cloud("on", wrong="wrong"), github)[1])

    def test_a_start_that_failed_or_came_before_or_another_step_does_not_count(self):
        for dispatched in (run(1, title="x-deploy step start", updated=-60, conclusion="failure"),
                           run(1, title="x-deploy step start", updated=-20_000), run(1, title="x-deploy step stop", updated=-60)):
            with self.subTest(dispatched=dispatched), self.assertRaises(after_stop.Cannot):
                look(Cloud("on", wrong="wrong"), GitHub(history=[earlier(40)], dispatched=[dispatched]))

    def test_only_the_newest_earlier_run_that_did_something_counts(self):
        for history in ([], [earlier(40, "success")], [earlier(40, updated=-20_000), earlier(41, "success")], [earlier(50)]):
            with self.subTest(history=history):
                cloud = Cloud("on", wrong="wrong")
                self.assertIn("nothing to do", look(cloud, GitHub(history=history))[1])
                self.assertEqual(cloud.done, [])
        # This run, one at work and one that was skipped say nothing.
        for later in (earlier(50, None, -60, "in_progress"), earlier(41, "skipped", -60), earlier(41, None, -60, "queued")):
            with self.subTest(later=later), self.assertRaises(after_stop.Cannot):
                look(Cloud("on", wrong="wrong"), GitHub(history=[later, earlier(40)]))

    def test_red_when_the_asking_breaks(self):
        class Breaks(Cloud):
            def wrong_answers(self):
                raise RuntimeError("secret address")
        with self.assertRaises(after_stop.Cannot) as said:
            look(Breaks("on"), GitHub(history=[earlier(40)]))
        self.assertNotIn("secret", str(said.exception))


class ComeBack(unittest.TestCase):
    def test_on_armed_and_asked(self):
        cloud = Cloud()
        self.assertIn("on again", switch(cloud, GitHub()))
        self.assertEqual(cloud.done, ["armed", "on", "armed", "asked"])

    def test_everything_is_looked_at_again_before_the_switch(self):
        cloud = Cloud()
        self.assertIn("by hand", switch(cloud, GitHub(dispatched=[run(1)])))
        self.assertEqual(cloud.done, [])

    def test_a_stop_that_comes_while_it_switches_wins(self):
        github = GitHub()
        cloud = Cloud(on_switch=lambda: github.dispatched.append(run(1, status="in_progress", updated=0)))
        self.assertIn("by hand", switch(cloud, github))
        self.assertEqual((cloud.done, cloud.state), (["armed", "on", "armed", "off"], "off"))

    def test_a_stop_that_comes_while_it_waits_wins(self):
        github, cloud = GitHub(), Cloud()
        said = after_stop.come_back(cloud, ENV, github.fetch, lambda: NOW, lambda seconds: github.dispatched.append(run(1, updated=0)))
        self.assertIn("by hand", said)
        self.assertEqual(cloud.done, ["armed", "on", "armed", "off"])

    def test_not_switched_on_where_the_stop_cannot_be_armed_first(self):
        # A runner that dies right after the switch leaves it on: so the stop is armed and looked at before.
        class Refuses(Cloud):
            def arm(self):
                raise RuntimeError("AWS refused cloudwatch set-alarm-state")
        for cloud in (Cloud(unarmed="the alarm x is missing"), Refuses()):
            with self.assertRaises(after_stop.Cannot) as said:
                switch(cloud, GitHub())
            self.assertNotIn("on", cloud.done)
            # The log is public: it does not say whether a stop is armed.
            self.assertNotRegex(str(said.exception), "(?i)alarm|armed|stop")

    def test_off_again_and_red(self):
        github = GitHub()
        later = Cloud()
        later.on_switch = lambda: setattr(later, "unarmed", "the alarm x is missing")
        for cloud in (later, Cloud(taken_off=True), Cloud(on_switch=lambda: setattr(github, "silent", "workflow_dispatch"))):
            github.silent = ""
            with self.assertRaises(after_stop.Cannot) as said:
                switch(cloud, github)
            self.assertEqual((cloud.done[-1], cloud.state), ("off", "off"))
            self.assertNotRegex(str(said.exception), "(?i)alarm|armed|automatic")

    def test_an_answer_that_is_not_whole_after_the_switch(self):
        part = {"total_count": 1, "workflow_runs": []}
        # For a moment: asked again, and it stays on. For good: off again, and red.
        for times, ends in ((1, "on"), (1000, "off")):
            github, cloud = GitHub(), Cloud()
            whole, left = github.fetch, [part] * times
            github.fetch = lambda path: left.pop() if left and cloud.done.count("on") and "workflow_dispatch" in path else whole(path)
            with self.subTest(times=times):
                if ends == "on":
                    self.assertIn("on again", switch(cloud, github))
                    self.assertEqual(left, [])
                else:
                    with self.assertRaisesRegex(after_stop.Cannot, "did not say all"):
                        switch(cloud, github)
                self.assertEqual(cloud.state, ends)

    def test_says_when_it_could_not_be_switched_off(self):
        cloud = Cloud(sticks=True, taken_off=True)
        with self.assertRaisesRegex(after_stop.Cannot, "NOT"):
            switch(cloud, GitHub())

    def test_wrong_answers_are_red(self):
        cloud = Cloud(wrong="a stranger gets a wrong answer")
        with self.assertRaisesRegex(after_stop.Cannot, "wrong answer"):
            switch(cloud, GitHub())
        self.assertEqual(cloud.state, "on")


if __name__ == "__main__":
    unittest.main()
