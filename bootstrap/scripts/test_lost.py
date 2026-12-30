"""lost.py against a pretended GitHub and a pretended store. Nothing real is called."""

import datetime
import io
import json
import pathlib
import re
import tempfile
import unittest
import urllib.error
import urllib.parse
from contextlib import redirect_stdout

import github_checks
import lost

NOW = datetime.datetime(2027, 1, 20, 7, 40, tzinfo=datetime.timezone.utc)
HOME = "oplf-svg/cloud-labs"


def said(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def run(number, ago=datetime.timedelta(days=2), made=None, attempt=1, status="completed", origin=HOME, conclusion="success"):
    """A run that ended `ago`, and was made `made` ago (a minute earlier if not said)."""
    return {"id": number, "run_attempt": attempt, "status": status, "conclusion": conclusion, "updated_at": said(NOW - ago),
            "created_at": said(NOW - (made or ago + datetime.timedelta(minutes=1))),
            "head_repository": {"full_name": origin} if origin else None}


class GitHub:
    """Answers as the API does: by the days the runs were made, a page at a time, at most 1000 to one question."""

    def __init__(self, *runs, total=None):
        self.runs, self.total, self.asked = runs, total, []

    def __call__(self, path):
        self.asked.append(path)
        parts = urllib.parse.urlsplit(path)
        assert parts.path == f"/repos/{HOME}/actions/runs", path
        query = {key: value for key, (value,) in urllib.parse.parse_qs(parts.query).items()}
        first, last = query["created"].split("..")
        those = [one for one in self.runs if first <= one["created_at"][:10] <= last]
        size, page = int(query["per_page"]), int(query["page"])
        return {"total_count": self.total if self.total and those else len(those), "workflow_runs": those[:1000][size * (page - 1):size * page]}


def file(**part):
    path = pathlib.Path(tempfile.mkdtemp()) / "accepted-losses.json"
    path.write_text(json.dumps({"aws": {"since": "2026-12-17T00:00:00Z", "accepted": []} | part}))
    return path


def checked(github, stored, could=None, **part):
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            lost.check("aws", lambda: (stored, could), "cloud-labs", github, now=NOW, file=file(**part), sleep=lambda _: None)
        except lost.Lost as problem:
            return out.getvalue(), str(problem)
    return out.getvalue(), None


DONE = (1, "completed")
HOURS = lambda n: datetime.timedelta(hours=n)
DAYS = lambda n: datetime.timedelta(days=n)


class Numbers(unittest.TestCase):
    def test_every_run_stored_is_green(self):
        self.assertEqual(checked(GitHub(run(41), run(42)), {41: DONE, 42: DONE}), ("lost: runs at GitHub 2, stored 2, missing 0\n", None))

    def test_a_missing_run_is_red_and_named(self):
        out, red = checked(GitHub(run(41), run(42), run(43)), {41: DONE})
        self.assertEqual(out, "lost: runs at GitHub 3, stored 1, missing 2\n")
        self.assertEqual(red, "Events were lost. Finished runs of GitHub's that are not in the store: 42, 43.")

    def test_every_missing_run_is_named(self):
        red = checked(GitHub(*(run(n) for n in range(1, 301))), {})[1]
        self.assertEqual([int(n) for n in re.findall(r"\d+", red.split("store: ")[1])], list(range(1, 301)))

    def test_a_run_whose_end_was_lost_is_missing(self):
        for status in ("requested", "queued", "in_progress", "waiting", ""):
            with self.subTest(status=status):
                self.assertIn("not in the store: 41", checked(GitHub(run(41)), {41: (1, status)})[1])

    def test_attempts(self):
        again = GitHub(run(41, attempt=2))
        self.assertIn("41", checked(again, {41: (1, "completed")})[1])
        self.assertIsNone(checked(again, {41: (2, "completed")})[1])
        # The store knows a newer attempt than GitHub's list, which is behind for a moment.
        self.assertIsNone(checked(again, {41: (3, "in_progress")})[1])

    def test_a_run_that_is_not_over_is_not_looked_for(self):
        self.assertEqual(checked(GitHub(run(41), run(42, status="waiting")), {41: DONE})[0], "lost: runs at GitHub 1, stored 1, missing 0\n")

    def test_a_strangers_run_that_nobody_allowed_is_not_looked_for(self):
        # Else anybody could turn the mornings red with a pull request.
        self.assertEqual(checked(GitHub(run(41), run(42, origin="someone/cloud-labs", conclusion="action_required")), {41: DONE})[0], "lost: runs at GitHub 1, stored 1, missing 0\n")

    def test_the_last_hour_is_not_looked_at(self):
        self.assertIsNone(checked(GitHub(run(41, ago=datetime.timedelta(minutes=59))), {})[1])
        self.assertIsNotNone(checked(GitHub(run(41, ago=HOURS(1))), {})[1])

    def test_thirty_days_since_the_end(self):
        self.assertIsNotNone(checked(GitHub(run(41, ago=DAYS(30))), {})[1])
        self.assertIsNone(checked(GitHub(run(41, ago=DAYS(30) + HOURS(1))), {})[1])

    def test_a_run_that_waited_weeks_for_a_yes_is_looked_for(self):
        self.assertIsNotNone(checked(GitHub(run(41, ago=HOURS(2), made=DAYS(33))), {})[1])
        later = NOW + DAYS(120)
        old = GitHub(run(41, ago=-DAYS(119), made=-DAYS(30)))
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(lost.Lost, "not in the store: 41"):
            lost.check("aws", lambda: ({}, None), "cloud-labs", old, now=later, file=file())

    def test_since(self):
        github = GitHub(run(41), run(42, ago=HOURS(3)))
        self.assertIsNone(checked(github, {42: DONE}, since=said(NOW - DAYS(1)))[1])
        self.assertIn("41", checked(github, {42: DONE}, since=github.runs[0]["created_at"])[1])
        # Made on the same day, but before it.
        self.assertIsNone(checked(GitHub(run(41, ago=HOURS(6))), {}, since=said(NOW - HOURS(5)))[1])


class NotSeen(unittest.TestCase):
    def test_what_the_store_would_not_show_is_said_and_never_called_stored(self):
        out, red = checked(GitHub(run(41), run(42), run(43)), {43: DONE}, could=lambda one: one["run"] > 41)
        self.assertEqual(out, "lost: runs at GitHub 3, stored 1, missing 1, not seen 1\n")
        self.assertIn("store: 42.", red)

    def test_a_forks_run(self):
        for origin, fork in ((HOME, False), ("someone/cloud-labs", True), (None, True)):
            found, = lost.finished("cloud-labs", NOW - DAYS(9), NOW, GitHub(run(41, origin=origin)))
            self.assertEqual(found["fork"], fork)


class Accepted(unittest.TestCase):
    WHY = "The receiver was off for the rehearsal."

    def test_an_accepted_loss_is_said_and_green(self):
        out, red = checked(GitHub(run(41), run(42)), {42: DONE}, accepted=[{"run": 41, "attempt": 1, "why": self.WHY}])
        self.assertEqual((out, red), ("lost: runs at GitHub 2, stored 1, missing 0, accepted 1\n", None))

    def test_a_later_attempt_is_not_accepted_with_it(self):
        self.assertIn("store: 41.", checked(GitHub(run(41, attempt=2)), {41: DONE}, accepted=[{"run": 41, "attempt": 1, "why": self.WHY}])[1])

    def test_one_that_is_stored_after_all_does_no_harm(self):
        self.assertEqual(checked(GitHub(run(41)), {41: DONE}, accepted=[{"run": 41, "attempt": 1, "why": self.WHY}]),
                         ("lost: runs at GitHub 1, stored 1, missing 0\n", None))

    def test_a_wrong_file_is_red(self):
        for part in ({"accepted": [{"run": 41, "why": self.WHY}]}, {"accepted": [{"run": 41, "attempt": 1, "why": " "}]}, {"accepted": [{"run": "41", "attempt": 1, "why": self.WHY}]},
                     {"accepted": [{"run": 41, "attempt": 0, "why": self.WHY}]},
                     {"accepted": [{"run": True, "attempt": 1, "why": self.WHY}]}, {"accepted": [{"run": 41, "attempt": 1, "why": self.WHY}] * 2}, {"accepted": ["all"]},
                     {"accepted": [{"run": 41, "attempt": 1, "why": self.WHY, "until": "x"}]}, {"since": "yesterday"}, {"since": None}, {"all": True}):
            with self.subTest(part=part):
                self.assertIn("accepted-losses.json is not as it should be", checked(GitHub(run(41)), {41: DONE}, **part)[1])

    def test_the_real_file(self):
        self.assertEqual(set(json.loads(lost.FILE.read_text())), set(github_checks.CLOUDS))
        for cloud in github_checks.CLOUDS:
            self.assertGreaterEqual(lost.accepted(cloud)[0], datetime.datetime(2026, 12, 17, tzinfo=datetime.timezone.utc))


class CouldNotTell(unittest.TestCase):
    """Nobody could tell is never green."""

    def test_github_says_nothing(self):
        def refuses(problem):
            def fetch(path):
                raise problem
            return fetch

        for fetch, word in ((lambda path: None, "TypeError"), (lambda path: {}, "KeyError"), (refuses(github_checks.LimitReached()), "LimitReached"),
                            (refuses(OSError("https://secret.example")), "OSError")):
            with self.subTest(word=word):
                red = checked(fetch, {})[1]
                self.assertEqual(red, f"Whether events were lost could not be checked: GitHub did not say its runs ({word}).")

    def test_one_bad_moment_of_the_network_is_not_red(self):
        github, bad = GitHub(run(41)), [OSError(), TimeoutError()]

        def fetch(path):
            if bad:
                raise bad.pop()
            return github(path)

        self.assertIsNone(checked(fetch, {41: DONE})[1])

    def test_a_refusal_is_not_asked_again(self):
        for code, times in ((401, 1), (404, 1), (422, 1), (502, 3)):
            asked = []

            def fetch(path):
                asked.append(path)
                raise urllib.error.HTTPError("https://api.github.com" + path, code, "words", {}, None)

            self.assertIn("GitHub did not say its runs (HTTPError)", checked(fetch, {})[1])
            self.assertEqual(len(asked), times, code)

    def test_github_names_no_run(self):
        self.assertIn("no run at all", checked(GitHub(), {})[1])

    def test_github_gives_fewer_than_it_says(self):
        self.assertIn("GitHub gave 1 runs of 7", checked(GitHub(run(41), total=7), {41: DONE})[1])

    def test_the_store_cannot_be_read(self):
        def stored():
            raise RuntimeError("arn:aws:secret")

        with redirect_stdout(io.StringIO()), self.assertRaises(lost.Lost) as red:
            lost.check("aws", stored, "cloud-labs", GitHub(run(41)), now=NOW, file=file())
        self.assertEqual(str(red.exception), "Whether events were lost could not be checked: the store could not be read (RuntimeError).")

    def test_only_words_that_are_safe_are_said(self):
        def stored():
            raise ArithmeticError("AWS refused dynamodb scan: AccessDenied.")

        with redirect_stdout(io.StringIO()), self.assertRaises(lost.Lost) as red:
            lost.check("aws", stored, "cloud-labs", GitHub(run(41)), safe=(ArithmeticError,), now=NOW, file=file())
        self.assertEqual(str(red.exception), "Whether events were lost could not be checked: AWS refused dynamodb scan: AccessDenied.")


class Asked(unittest.TestCase):
    def test_every_day_once_and_every_page(self):
        many = [run(n, ago=DAYS(n % 28) + HOURS(2)) for n in range(1, 351)]
        github = GitHub(*many)
        self.assertEqual(len(lost.finished("cloud-labs", NOW - DAYS(60), NOW, github)), 350)
        days = [re.search(r"created=([\d-]+)\.\.([\d-]+)", path).groups() for path in github.asked if path.endswith("&page=1")]
        for (_, last), (first, _) in zip(days, days[1:]):
            self.assertEqual(datetime.date.fromisoformat(first) - datetime.date.fromisoformat(last), DAYS(1))
        self.assertEqual(days[-1][1], str(NOW.date()))

    def test_a_week_of_more_than_a_thousand_is_asked_for_in_halves(self):
        github = GitHub(*(run(n, ago=DAYS(n % 6) + HOURS(2)) for n in range(1, 2501)))
        self.assertEqual(len(lost.finished("cloud-labs", NOW - DAYS(6), NOW, github)), 2500)

    def test_a_day_of_more_than_a_thousand_is_red(self):
        with self.assertRaisesRegex(lost.Lost, "1000 runs of 1001"):
            lost.finished("cloud-labs", NOW - DAYS(1), NOW, GitHub(*(run(n, ago=HOURS(2)) for n in range(1, 1002))))


class Every(unittest.TestCase):
    def test_no_reason_hides_another(self):
        done = []

        def stops(problem):
            def step():
                raise problem
            return step

        lines = lost.every((stops(lost.Lost("a")), stops(KeyError("https://secret.example")), lambda: done.append(1), stops(ArithmeticError("b"))), (ArithmeticError,))
        self.assertEqual((lines, done), (["Stopped. a", "Stopped by KeyError.", "Stopped. b"], [1]))
        self.assertEqual(lost.every((lambda: None,), ()), [])


if __name__ == "__main__":
    unittest.main()
