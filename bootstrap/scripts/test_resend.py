"""resend.py against a pretended GitHub. Nothing real is called."""

import datetime
import http.server
import io
import json
import os
import pathlib
import re
import tempfile
import threading
import unittest
import urllib.parse
from contextlib import redirect_stdout
from unittest import mock

import lost
import patient
import resend

NOW = datetime.datetime(2027, 1, 20, 7, 40, tzinfo=datetime.timezone.utc)
HOME = "/repos/oplf-svg/cloud-labs"
URLS = {"azure": "https://ca.example.uksouth.azurecontainerapps.io", "aws": "https://abc.lambda-url.eu-west-2.on.aws", "gcp": "https://live-abc.a.run.app"}
HOOKS = {"azure": 1, "aws": 2, "gcp": 3}


def ago(**how):
    return (NOW - datetime.timedelta(**how)).strftime("%Y-%m-%dT%H:%M:%SZ")


def sent(number, run=41, attempt=1, code=502, at=None, guid=None, again=False, event="workflow_run", action="completed", repo="oplf-svg/cloud-labs"):
    """One delivery as GitHub lists it, and what it carried."""
    return {"id": number, "guid": guid or f"g{number}", "delivered_at": at or ago(hours=20), "redelivery": again, "status_code": code,
            "status": "OK" if code == 202 else "Invalid HTTP Response: 502", "event": event, "action": action,
            "payload": {"action": action, "repository": {"full_name": repo}, "workflow_run": {"id": run, "run_attempt": attempt}}}


# What our receiver answers where it could not store a delivery.
NOT_STORED = '{"result":"not stored"}'


def refused(number, payload=NOT_STORED, code=503, **more):
    return sent(number, code=code, **more) | {"response": {"headers": {}, "payload": payload}}


# The receiver takes what GitHub sends now.
WELL = sent(900, run=999, code=202, at=ago(minutes=5))


class GitHub:
    def __init__(self, *deliveries, hooks=None, page=100, answer=202, broken=None, then=lambda number: 202):
        # then(number): what the receiver answers to the number-th delivery that is sent again. None: GitHub does not list it.
        self.then, self.again = then, 0
        self.deliveries = sorted(deliveries, key=lambda one: one["delivered_at"], reverse=True)
        self.hooks = hooks if hooks is not None else [{"id": HOOKS[cloud], "active": True, "config": {"url": url + "/hooks/github-cloud-labs"}} for cloud, url in URLS.items()]
        self.page, self.answer, self.broken, self.calls = page, answer, broken, []

    def __call__(self, method, url, headers):
        parts = urllib.parse.urlsplit(url)
        assert (parts.scheme, parts.netloc) == ("https", "api.github.com"), url
        assert headers["Authorization"] == "Bearer tok-en", headers
        self.calls.append((method, parts.path))
        if self.broken and self.broken(method, parts.path):
            raise OSError("secret address https://x")
        query = dict(urllib.parse.parse_qsl(parts.query))
        said = lambda body, more={}, status=200: (status, more, json.dumps(body).encode())
        if (method, parts.path) == ("GET", f"{HOME}/hooks"):
            return said(self.hooks)
        rest = parts.path.removeprefix(f"{HOME}/hooks/").split("/")
        if rest[1:] == ["deliveries"] and method == "GET":
            # A cursor that needs quoting: it has to come back as it was given.
            start = int(re.fullmatch(r"c(\d+)&x=\+", query.get("cursor", "c0&x=+"))[1])
            end = start + self.page
            link = {"link": f'<https://api.github.com{parts.path}?per_page=100&cursor={urllib.parse.quote(f"c{end}&x=+", safe="")}>; rel="next"'} if end < len(self.deliveries) else {}
            return said([{key: value for key, value in one.items() if key not in ("payload", "detail_guid")} for one in self.deliveries[start:end]], link)
        found = next(one for one in self.deliveries if one["id"] == int(rest[2]))
        if len(rest) == 3 and method == "GET":
            said_of = {key: value for key, value in found.items() if key not in ("payload", "detail_guid")}
            return said(said_of | {"guid": found.get("detail_guid", found["guid"]), "request": {"headers": {}, "payload": found["payload"]}})
        assert (method, rest[3:]) == ("POST", ["attempts"]), (method, url)
        self.again += 1
        status = self.then(self.again)
        if self.answer == 202 and status is not None:
            self.deliveries.insert(0, found | {"id": 100000 + self.again, "redelivery": True, "status_code": status, "delivered_at": ago(seconds=-self.again)})
        return said({}, status=self.answer)

    def asked(self):
        return [int(path.split("/")[-2]) for method, path in self.calls if method == "POST"]


def go(github, missing="41:1", cloud="aws", sleep=lambda wait: None, clock=lambda: 0, **env):
    out = io.StringIO()
    with redirect_stdout(out):
        code = resend.main([cloud], env={"RESEND": "on", "HOOKS_TOKEN": "tok-en", "MISSING": missing} | env, send=github, now=NOW, patience=patient.Patience(sleep=lambda wait: None), sleep=sleep, clock=clock)
    return code, out.getvalue()


class Moment:
    """GitHub as above, which first gives these answers: a status, or an error of the network."""

    def __init__(self, github, *bad, method="GET"):
        self.github, self.bad, self.method, self.tried = github, list(bad), method, 0

    def __call__(self, method, url, headers):
        if method == self.method:
            self.tried += 1
            if self.bad:
                said = self.bad.pop(0)
                if isinstance(said, Exception):
                    raise said
                return said, {}, b""
        return self.github(method, url, headers)


class Passing(unittest.TestCase):
    def one(self, *bad, method="GET"):
        github = Moment(GitHub(sent(1), WELL), *bad, method=method)
        return go(github), github

    def test_one_passing_answer_is_not_a_broken_resend(self):
        for bad in (502, 503, 504, 500, 429, OSError("x"), TimeoutError()):
            (code, said), github = self.one(bad)
            self.assertEqual((code, github.github.asked()), (0, [1]), f"{bad}: {said}")

    def test_a_lasting_one_is_still_told_in_the_same_words(self):
        (code, said), github = self.one(*[502] * 20)
        self.assertEqual((code, said, github.tried), (1, "resend: nothing more is asked: GitHub answered 502.\n", 4))

    def test_a_refusal_is_not_asked_again(self):
        for bad in (401, 403, 404, 422):
            (code, said), github = self.one(bad)
            self.assertEqual((code, said, github.tried), (1, f"resend: nothing more is asked: GitHub answered {bad}.\n", 1))

    def test_a_request_for_a_resend_is_never_made_twice(self):
        for bad in (502, 429, OSError("x")):
            (code, _), github = self.one(bad, method="POST")
            self.assertEqual((code, github.tried), (1, 1), bad)


class Switch(unittest.TestCase):
    def test_off_unless_exactly_on_and_then_nothing_is_asked(self):
        for value in (None, "", "On", "ON", "true", "on ", "off", "1"):
            with self.subTest(value=value):
                github, out = GitHub(sent(7), WELL), io.StringIO()
                env = {"HOOKS_TOKEN": "tok-en", "MISSING": "41:1"} | ({} if value is None else {"RESEND": value})
                with redirect_stdout(out):
                    code = resend.main(["aws"], env=env, send=github, now=NOW)
                self.assertEqual((code, out.getvalue(), github.calls), (0, "resend: off.\n", []))

    def test_a_job_that_is_run_again_asks_nothing(self):
        github = GitHub(sent(7), WELL)
        self.assertEqual(go(github, GITHUB_RUN_ATTEMPT="2")[0], 1)
        self.assertEqual(github.calls, [])

    def test_a_list_of_missing_runs_that_is_not_one_asks_nothing(self):
        for text in ("", "41", "41:0", "0:1", "41:1,42:1", "41:1 41:2", "41:1 x", "41:1\n"):
            with self.subTest(text=text):
                github = GitHub(sent(7), WELL)
                self.assertEqual(go(github, missing=text)[0], 1)
                self.assertEqual(github.calls, [])


class Asking(unittest.TestCase):
    def test_a_missing_run_whose_delivery_failed_is_asked_for_once_and_said(self):
        github = GitHub(sent(7), WELL)
        code, out = go(github)
        self.assertEqual((code, github.asked()), (0, [7]), out)
        self.assertIn("resend: asking GitHub to send the delivery of run 41, attempt 1, again.\n", out)
        self.assertIn("resend: GitHub took 1 request.", out)

    def test_a_job_that_asked_for_nothing_is_not_green(self):
        # The watcher takes a green job as a sign that resend works again: GitHub has to have taken a request.
        for deliveries, missing in (((sent(7, at=ago(hours=71, minutes=1)), WELL), "41:1"), ((sent(7, code=202), WELL), "41:1"), ((WELL,), "41:1 42:1")):
            github = GitHub(*deliveries)
            code, out = go(github, missing=missing)
            self.assertEqual((code, github.asked()), (1, []), out)
            self.assertIn("resend: nothing more is asked: no missing run has a delivery that can be asked for.\n", out)
            self.assertNotIn("GitHub took", out)

    def test_each_cloud_asks_only_its_own_hook(self):
        for cloud, hook in HOOKS.items():
            github = GitHub(sent(7), WELL)
            go(github, cloud=cloud)
            self.assertEqual({path.split("/")[5] for _, path in github.calls if len(path.split("/")) > 5}, {str(hook)})

    def test_without_exactly_one_hook_of_its_own_nothing_is_asked(self):
        mine = {"id": 2, "active": True, "config": {"url": URLS["aws"] + "/hooks/github-cloud-labs"}}
        for hooks in ([], [mine, mine | {"id": 5}], [mine | {"active": False}], [mine | {"config": {"url": "https://evil.example/hooks/github-cloud-labs"}}],
                      [mine | {"config": {"url": URLS["aws"] + "/other"}}], [mine | {"config": {"url": "http://abc.on.aws/hooks/github-cloud-labs"}}], {"message": "no"}):
            with self.subTest(hooks=hooks):
                github = GitHub(sent(7), WELL, hooks=hooks)
                self.assertEqual(go(github)[0], 1)
                self.assertEqual(github.asked(), [])

    def test_never_a_second_time(self):
        # Also when a person pressed Redeliver, and when the second one failed too.
        for code in (502, 202):
            github = GitHub(sent(7, guid="g", at=ago(hours=30)), sent(8, guid="g", again=True, code=code, at=ago(hours=6)), WELL)
            self.assertEqual(go(github)[0], 1)
            self.assertEqual(github.asked(), [])

    def test_a_guid_that_is_there_twice_is_not_sent_again_whatever_it_says(self):
        github = GitHub(sent(7, guid="g", at=ago(hours=30)), sent(8, guid="g", at=ago(hours=6)), WELL)
        go(github)
        self.assertEqual(github.asked(), [])

    def test_a_delivery_that_the_receiver_took_is_not_sent_again(self):
        github = GitHub(sent(7, code=202), WELL)
        code, out = go(github)
        self.assertEqual((code, github.asked()), (1, []))
        self.assertIn("resend: run 41, attempt 1: not asked.", out)

    def test_nothing_that_is_not_that_run_that_attempt_and_its_end(self):
        for other in (sent(7, run=42), sent(7, attempt=2), sent(7, action="requested"), sent(7, event="ping", action=None),
                      sent(7, repo="someone/cloud-labs")):
            with self.subTest(other=other):
                github = GitHub(other, WELL)
                go(github)
                self.assertEqual(github.asked(), [])

    def test_two_deliveries_of_the_same_end_are_unclear(self):
        github = GitHub(sent(7), sent(8), WELL)
        go(github)
        self.assertEqual(github.asked(), [])

    def test_near_or_past_three_days_old_is_left(self):
        github = GitHub(sent(7, at=ago(hours=71, minutes=1)), WELL)
        go(github)
        self.assertEqual(github.asked(), [])
        github = GitHub(sent(7, at=ago(hours=70)), WELL)
        go(github)
        self.assertEqual(github.asked(), [7])

    def test_a_receiver_that_did_not_take_the_newest_delivery_may_be_down(self):
        github = GitHub(sent(7), sent(9, run=50, at=ago(minutes=1)), WELL)
        code, out = go(github)
        self.assertEqual((code, github.asked()), (1, []), out)

    def lost_in_a_stop(self, count):
        """count runs whose end did not get in, one after the other: the first is the oldest."""
        github = GitHub(*(sent(n, run=n, at=ago(minutes=2000 - n)) for n in range(1, count + 1)), WELL)
        return github, " ".join(f"{n}:1" for n in range(count, 0, -1))

    def test_two_mornings_take_all_that_a_busy_day_long_stop_can_lose(self):
        # GitHub had up to 171 runs of the repo in one day (30 December 2026), and allows 3 days.
        github, missing = self.lost_in_a_stop(171)
        code, out = go(github, missing=missing)
        self.assertEqual((code, github.asked()), (0, list(range(1, resend.MOST_ASKED + 1))), out[-500:])
        self.assertLessEqual(171, 2 * resend.MOST_ASKED)
        github.calls.clear()
        code, out = go(github, missing=" ".join(f"{n}:1" for n in range(resend.MOST_ASKED + 1, 172)))
        self.assertEqual((code, github.asked()), (0, list(range(resend.MOST_ASKED + 1, 172))), out[-500:])

    def test_a_cap_and_the_oldest_first_and_what_is_left_is_said(self):
        github, missing = self.lost_in_a_stop(resend.MOST_ASKED + 2)
        code, out = go(github, missing=missing)
        self.assertEqual((code, github.asked()), (0, list(range(1, resend.MOST_ASKED + 1))))
        self.assertIn(f"resend: GitHub took {resend.MOST_ASKED} requests. 2 more are not asked for now. "
                      "Some may run out of GitHub's 3 days before they are asked for: a person has to look.\n", out)

    def test_a_pause_stands_between_two_requests(self):
        github, missing = self.lost_in_a_stop(3)
        happened = []

        def send(method, url, headers):
            if method == "POST":
                happened.append("request")
            return github(method, url, headers)

        go(send, missing=missing, sleep=lambda wait: happened.append(wait))
        self.assertEqual(happened, ["request", resend.APART_ASKED, "request", resend.APART_ASKED, "request"])
        # GitHub asks for at least a second between two requests that change something.
        self.assertGreaterEqual(resend.APART_ASKED, 1)

    def test_one_request_that_fails_stops_the_rest(self):
        github, missing = self.lost_in_a_stop(4)
        tried = []

        def send(method, url, headers):
            if method == "POST":
                tried.append(url)
                if len(tried) == 2:
                    return 403, {}, b""
            return github(method, url, headers)

        code, out = go(send, missing=missing)
        self.assertEqual((code, len(tried)), (1, 2), out)
        self.assertIn("resend: nothing more is asked: GitHub answered 403.\n", out)

    def test_three_clouds_at_once_stay_under_what_github_allows(self):
        # GitHub: 80 requests that make something in a minute, 500 in an hour. Azure's look can name at most the 50 runs of its list.
        self.assertLessEqual(2 * resend.MOST_ASKED + 50, 500)
        self.assertLessEqual(3 * 60 / (resend.APART_ASKED + 0.25), 80)

    def test_every_page_is_read_before_anything_is_asked(self):
        github = GitHub(sent(7), sent(9, run=50, code=202, at=ago(hours=1)), WELL, page=1)
        go(github)
        self.assertEqual(github.asked(), [7])

    def test_reading_stops_at_what_is_too_old_to_matter(self):
        github = GitHub(WELL, sent(1, run=1, at=ago(days=4)), sent(2, run=2, at=ago(days=5)), page=1)
        go(github)
        self.assertEqual(len([path for _, path in github.calls if path.endswith("/deliveries")]), 2)

    def test_more_than_can_be_read_is_unclear(self):
        for github in (GitHub(sent(7), WELL, *(sent(n, run=n, code=202) for n in range(100, 100 + resend.PAGES)), page=1),
                       GitHub(WELL, *(sent(n, run=n) for n in range(1, resend.MOST_READ + 2)))):
            code, out = go(github, missing="1:1")
            self.assertEqual((code, github.asked()), (1, []), out)

    def test_it_only_reads_and_asks_for_a_resend(self):
        github = GitHub(sent(7), WELL)
        go(github)
        for method, path in github.calls:
            self.assertTrue(method == "GET" or (method, path.endswith("/attempts")) == ("POST", True), (method, path))


class NotStored(unittest.TestCase):
    LINE = "resend: run 41, attempt 1: the receiver answered not stored.\n"
    NEWEST = "resend: the receiver answered the newest delivery: not stored.\n"

    def test_our_own_answer_is_said(self):
        for payload in (NOT_STORED, '{"result": "not stored"}', {"result": "not stored"}):
            out = go(GitHub(refused(7, payload), WELL))[1]
            self.assertIn(self.LINE, out, payload)
        # Also for a run that is not asked for.
        self.assertIn(self.LINE, go(GitHub(refused(7), refused(8), WELL))[1])

    def test_nothing_else_counts_and_nothing_of_it_is_printed(self):
        for payload, code in ((NOT_STORED, 500), (NOT_STORED, 502), (NOT_STORED, 429), ("", 503), (None, 503), ("Service Unavailable", 503), ('{"result":"not stored","more":1}', 503),
                              ('["not stored"]', 503), ('{"Message":null}', 503), (5, 503), ("[" * 100_000, 503)):
            with self.subTest(payload=str(payload)[:40], code=code):
                out = go(GitHub(refused(7, payload, code), WELL))[1]
                self.assertNotIn("not stored", out)
                self.assertIn("asking GitHub", out)
        for response in (None, "x", [], {}):
            self.assertNotIn("not stored", go(GitHub(sent(7, code=503) | {"response": response}, WELL))[1])

    def test_the_newest_delivery_too(self):
        github = GitHub(sent(7), refused(9, run=50, at=ago(minutes=1)), WELL)
        code, out = go(github)
        self.assertEqual((code, github.asked()), (1, []), out)
        self.assertEqual(out, self.NEWEST + "resend: nothing more is asked: the receiver did not take the newest delivery, so it may be down.\n")
        # Where it cannot be read, the stop says the same as ever: the watcher knows it by its words.
        github = GitHub(refused(9, run=50, at=ago(minutes=1)), broken=lambda method, path: path.endswith("/9"))
        self.assertEqual(go(github)[1], "resend: nothing more is asked: the receiver did not take the newest delivery, so it may be down.\n")

    def test_what_is_asked_is_the_same_with_and_without(self):
        calls = []
        for payload in (NOT_STORED, "x"):
            github = GitHub(refused(7, payload), refused(8, payload, run=42), WELL)
            go(github, missing="41:1 42:1")
            calls.append(github.calls)
        self.assertEqual(calls[0], calls[1])


class Trouble(unittest.TestCase):
    def test_trouble_stops_and_says_no_address(self):
        for broken in (lambda method, path: path.endswith("/hooks"), lambda method, path: path.endswith("/deliveries"),
                       lambda method, path: path.endswith("/7")):
            github = GitHub(sent(7), WELL, broken=broken)
            code, out = go(github)
            self.assertEqual((code, github.asked()), (1, []), out)
            self.assertNotIn("https", out)

    def test_a_request_that_failed_is_not_sent_again_and_nothing_follows(self):
        for github in (GitHub(sent(7, at=ago(hours=30)), sent(8, run=42), WELL, answer=422),
                       GitHub(sent(7, at=ago(hours=30)), sent(8, run=42), WELL, broken=lambda method, path: method == "POST")):
            code, out = go(github, missing="41:1 42:1")
            self.assertEqual((code, github.asked()), (1, [7]), out)
            self.assertIn("resend: asking GitHub to send the delivery of run 41", out)
            self.assertNotIn("GitHub took", out)

    def test_answers_that_are_not_as_they_should_be(self):
        wrong = sent(7)
        wrong["status_code"] = "502"
        github = GitHub(wrong, WELL)
        self.assertEqual(go(github)[0], 1)
        self.assertEqual(github.asked(), [])

    def test_the_token_never_follows_a_redirect(self):
        self.assertIsNone(resend.NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.example"))


class Doubt(unittest.TestCase):
    """Each of these is a reason to ask for nothing."""

    def nothing(self, github, **options):
        code, out = go(github, **options)
        self.assertEqual(github.asked(), [], out)
        return code, out

    def test_a_time_that_has_not_come(self):
        for deliveries in ((sent(7, at=ago(minutes=-6)), WELL), (sent(7), sent(900, run=999, code=202, at=ago(minutes=-6)))):
            self.assertEqual(self.nothing(GitHub(*deliveries))[0], 1)
        # Two clocks that differ a little are not doubt.
        github = GitHub(sent(7), sent(900, run=999, code=202, at=ago(minutes=-4)))
        go(github)
        self.assertEqual(github.asked(), [7])

    def test_the_same_end_was_already_taken_or_sent_again(self):
        for twins in ([sent(8, code=202)], [sent(8, again=True)], [sent(8, guid="t", at=ago(hours=20)), sent(9, guid="t", again=True, at=ago(hours=2))]):
            with self.subTest(twins=twins):
                out = self.nothing(GitHub(sent(7), *twins, WELL))[1]
                self.assertIn("resend: run 41, attempt 1: not asked.", out)
        # An end of another run, taken at the same moment, says nothing about this one.
        github = GitHub(sent(7), sent(8, run=42, code=202), WELL)
        go(github)
        self.assertEqual(github.asked(), [7])

    def test_more_twins_than_can_be_read(self):
        self.assertEqual(self.nothing(GitHub(sent(7), *(sent(n, run=n, code=202) for n in range(1000, 1001 + resend.MOST_TWINS)), WELL))[0], 1)

    def test_a_delivery_marked_as_sent_again_is_not_sent_whatever_else_is_listed(self):
        self.nothing(GitHub(sent(7, again=True), WELL))

    def test_a_delivery_that_answers_with_another_guid(self):
        self.assertEqual(self.nothing(GitHub(sent(7) | {"detail_guid": "other"}, WELL))[0], 1)

    def test_a_host_that_only_holds_the_clouds_name(self):
        for host in ("abc.on.aws.evil.example", "on.aws.evil.example"):
            self.nothing(GitHub(sent(7), WELL, hooks=[{"id": 2, "active": True, "config": {"url": f"https://{host}/hooks/github-cloud-labs"}}]))

    def test_a_hundred_webhooks_may_not_be_all(self):
        mine = {"id": 2, "active": True, "config": {"url": URLS["aws"] + "/hooks/github-cloud-labs"}}
        other = {"id": 3, "active": True, "config": {"url": "https://example.com/x"}}
        self.assertEqual(self.nothing(GitHub(sent(7), WELL, hooks=[mine] + [other] * 99))[0], 1)

    def test_a_next_page_that_cannot_be_told(self):
        for link in ('<https://api.github.com/x?per_page=100>; rel="next"', 'https://api.github.com/x?cursor=1; rel="next"'):
            github = GitHub(sent(7), WELL)

            def send(method, url, headers, github=github):
                status, more, body = github(method, url, headers)
                return status, {"link": link} if "/deliveries?" in url else more, body

            code, out = go(send)
            self.assertEqual((code, github.asked()), (1, []), out)


class DuringABatch(unittest.TestCase):
    """A delivery that was sent again is never asked for by itself again. So a receiver that fails in the middle stops the rest."""

    DOWN = "resend: nothing more is asked: the receiver did not take the newest delivery, so it may be down.\n"

    def lost_in_a_stop(self, count, **more):
        github = GitHub(*(sent(n, run=n, at=ago(minutes=2000 - n)) for n in range(1, count + 1)), WELL, **more)
        return github, " ".join(f"{n}:1" for n in range(1, count + 1))

    def test_the_first_has_to_be_taken_before_the_second_is_asked_for(self):
        github, missing = self.lost_in_a_stop(5, then=lambda number: 502)
        code, out = go(github, missing=missing)
        self.assertEqual((code, github.asked()), (1, [1]), out)
        self.assertIn("resend: GitHub took 1 request. 4 more are not asked for now.", out)
        self.assertTrue(out.endswith(self.DOWN), out)

    def test_a_receiver_that_fails_later_stops_the_rest_soon(self):
        github, missing = self.lost_in_a_stop(100, then=lambda number: 202 if number < 30 else 503)
        code, out = go(github, missing=missing)
        self.assertEqual(code, 1, out[-500:])
        self.assertLessEqual(len(github.asked()), 30 + resend.LOOK_EVERY)
        self.assertTrue(out.endswith(self.DOWN), out[-500:])

    def test_it_waits_until_github_lists_the_first(self):
        github, missing = self.lost_in_a_stop(3, then=lambda number: None if number == 1 else 202)
        waited = []

        def sleep(wait):
            waited.append(wait)
            if waited.count(resend.APART_LOOK) == 2:
                github.deliveries.insert(0, sent(1, run=1) | {"id": 100001, "redelivery": True, "status_code": 202, "delivered_at": ago(seconds=-9)})

        code, out = go(github, missing=missing, sleep=sleep)
        self.assertEqual((code, github.asked()), (0, [1, 2, 3]), out)

    def test_what_github_never_lists_ends_the_batch_without_calling_the_resend_broken(self):
        github, missing = self.lost_in_a_stop(3, then=lambda number: None)
        waited = []
        code, out = go(github, missing=missing, sleep=waited.append)
        self.assertEqual((code, github.asked()), (0, [1]), out)
        self.assertEqual(waited, [resend.APART_LOOK] * (resend.LOOKS - 1))
        self.assertIn("resend: GitHub does not show yet whether the receiver took what was sent again.\n", out)
        self.assertIn("2 more are not asked for now. Some may run out", out)

    def test_it_stops_asking_in_good_time_and_says_how_many_are_left(self):
        github, missing = self.lost_in_a_stop(10)
        now = [0]
        code, out = go(github, missing=missing, sleep=lambda wait: now.__setitem__(0, now[0] + 100), clock=lambda: now[0])
        self.assertEqual(code, 0, out)
        self.assertEqual(github.asked(), [1, 2, 3, 4, 5])
        self.assertIn("resend: the job's time is short.\n", out)
        self.assertIn("5 more are not asked for now.", out)
        self.assertLess(resend.ASK_UNTIL, 10 * 60 - 60)

    def test_with_no_time_left_after_the_reading_nothing_is_asked(self):
        github, missing = self.lost_in_a_stop(2)
        times = iter([0] + [resend.ASK_UNTIL + 1] * 100)
        code, out = go(github, missing=missing, clock=lambda: next(times))
        self.assertEqual((code, github.asked()), (1, []), out)
        self.assertIn("resend: nothing more is asked: there was no time left to ask.\n", out)
        # The reading stops too: not one delivery was opened.
        self.assertEqual([path for _, path in github.calls if path.split("/")[-2] == "deliveries"], [])


class Unkept(unittest.TestCase):
    """What the receiver answered not stored is handed to the job proof, as well as said."""

    def written(self, *deliveries, missing="41:1"):
        with tempfile.NamedTemporaryFile("r") as output:
            go(GitHub(*deliveries, WELL), missing=missing, GITHUB_OUTPUT=output.name)
            return pathlib.Path(output.name).read_text()

    def test_the_runs_that_were_not_stored(self):
        self.assertEqual(self.written(refused(7), sent(8, run=42, at=ago(hours=19)), refused(9, run=43, at=ago(hours=18)), missing="41:1 42:1 43:1"),
                         "unkept=41:1 43:1\n")

    def test_nothing_where_the_receiver_did_not_say_it(self):
        self.assertEqual(self.written(sent(7)), "")


class Wire(unittest.TestCase):
    """The requests as they really leave, against a server on this machine."""

    def setUp(self):
        self.requests, self.answer = [], None
        case = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def serve(self):
                case.requests.append((self.command, self.path))
                status, headers, body = case.answer(self.command, self.path, self.headers)
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = serve

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"
        no_proxy = mock.patch.dict(os.environ, {"no_proxy": "*", "NO_PROXY": "*"})
        no_proxy.start()
        self.addCleanup(no_proxy.stop)

    def test_no_redirect_is_followed(self):
        for status in (301, 302, 303, 307, 308):
            for method in ("GET", "POST"):
                with self.subTest(status=status, method=method):
                    self.requests.clear()
                    self.answer = lambda *_: (status, {"Location": f"{self.base}/onward"}, b"")
                    self.assertEqual(resend.answered(method, f"{self.base}/x", {"Authorization": "Bearer tok-en"})[0], status)
                    self.assertEqual(self.requests, [(method, "/x")])

    def whole(self, posted):
        github = GitHub(sent(7), WELL)

        def answer(method, path, headers):
            if method == "POST" and posted:
                return posted
            return github(method, f"https://api.github.com{path}", {"Authorization": headers.get("Authorization")})

        self.answer = answer
        out = io.StringIO()
        with mock.patch.object(resend, "API", self.base), redirect_stdout(out), mock.patch("sys.stderr", out):
            code = resend.main(["aws"], env={"RESEND": "on", "HOOKS_TOKEN": "tok-en", "MISSING": "41:1"}, now=NOW)
        self.assertNotIn("tok-en", out.getvalue())
        return code, out.getvalue()

    def test_one_post_and_the_token_in_no_output(self):
        code, out = self.whole(None)
        self.assertEqual(code, 0, out)
        hooks = f"{HOME}/hooks"
        self.assertEqual(self.requests, [("GET", f"{hooks}?per_page=100"), ("GET", f"{hooks}/2/deliveries?per_page=100"),
                                         ("GET", f"{hooks}/2/deliveries/7"), ("POST", f"{hooks}/2/deliveries/7/attempts")])

    def test_a_post_that_is_sent_elsewhere_goes_nowhere(self):
        for status in (301, 302, 307, 308):
            with self.subTest(status=status):
                self.requests.clear()
                code, out = self.whole((status, {"Location": f"{self.base}/onward"}, b""))
                self.assertEqual(code, 1, out)
                self.assertEqual([path for method, path in self.requests if method == "POST" or "onward" in path], [f"{HOME}/hooks/2/deliveries/7/attempts"])


class Teller(unittest.TestCase):
    def test_only_when_on(self):
        for value in (None, "On", "true", "on "):
            self.assertIsNone(resend.teller({"GITHUB_OUTPUT": "x"} | ({} if value is None else {"RESEND": value})))

    def test_it_writes_runs_and_attempts(self):
        with tempfile.NamedTemporaryFile("r") as output:
            resend.teller({"RESEND": "on", "GITHUB_OUTPUT": output.name})([(41, 1), (42, 3)])
            self.assertEqual(pathlib.Path(output.name).read_text(), "missing=41:1 42:3\n")

    def test_nothing_but_numbers_can_reach_the_output(self):
        for missing in ([("41\nbad=1", 1)], [(41, "1\nbad=1")]):
            with tempfile.NamedTemporaryFile("r") as output:
                with self.assertRaises(ValueError):
                    resend.teller({"RESEND": "on", "GITHUB_OUTPUT": output.name})(missing)
                self.assertEqual(pathlib.Path(output.name).read_text(), "")

    def check(self, tell, stored, could=None):
        run = {"id": 41, "run_attempt": 2, "status": "completed", "conclusion": "success", "updated_at": ago(hours=20), "created_at": ago(hours=21),
               "head_repository": {"full_name": "oplf-svg/cloud-labs"}}
        file = pathlib.Path(tempfile.mkdtemp()) / "accepted-losses.json"
        file.write_text(json.dumps({"aws": {"since": "2026-12-17T00:00:00Z", "accepted": []}}))
        with redirect_stdout(io.StringIO()):
            lost.check("aws", lambda: (stored, could), "cloud-labs", lambda path: {"total_count": 1, "workflow_runs": [run]} if "2027-01-19" in path or "..2027-01-20" in path else {"total_count": 0, "workflow_runs": []},
                       now=NOW, file=file, tell=tell)

    def test_lost_tells_only_what_it_proves_missing(self):
        told = []
        with self.assertRaisesRegex(lost.Lost, "not in the store: 41"):
            self.check(told.append, {})
        self.assertEqual(told, [[(41, 2)]])
        told.clear()
        self.check(told.append, {41: (2, "completed")})
        self.check(told.append, {}, could=lambda run: False)
        self.assertEqual(told, [])

    def test_a_real_loss_brings_no_accepted_unseen_or_stored_run_with_it(self):
        def run(number):
            return {"id": number, "run_attempt": 1, "status": "completed", "conclusion": "success", "updated_at": ago(hours=20), "created_at": ago(hours=21),
                    "head_repository": {"full_name": "oplf-svg/cloud-labs"}}

        file = pathlib.Path(tempfile.mkdtemp()) / "accepted-losses.json"
        file.write_text(json.dumps({"aws": {"since": "2026-12-17T00:00:00Z", "accepted": [{"run": 43, "attempt": 1, "why": "It was sent to a receiver that was off."}]}}))
        told, runs = [], [run(41), run(42), run(43), run(44)]
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(lost.Lost, "not in the store: 41[.]"):
            lost.check("aws", lambda: ({44: (1, "completed")}, lambda one: one["run"] != 42), "cloud-labs",
                       lambda path: {"total_count": 4, "workflow_runs": runs} if "2027-01-19" in path or "..2027-01-20" in path else {"total_count": 0, "workflow_runs": []},
                       now=NOW, file=file, tell=told.append)
        self.assertEqual(told, [[(41, 1)]])

    def test_a_telling_that_fails_hides_nothing(self):
        def fails(missing):
            raise OSError("no file")

        with self.assertRaisesRegex(lost.Lost, "not in the store: 41"):
            self.check(fails, {})


if __name__ == "__main__":
    unittest.main()
