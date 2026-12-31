"""arrived.py against pretended receivers, a pretended GitHub and a pretended clock. Nothing real is called."""

import contextlib
import io
import json
import pathlib
import tempfile
import unittest
import unittest.mock

import arrived
from arrived import ABSENT, BROKEN, CALL, DONE, KEEP, OFF, SEEN, SILENT, UNDO

RECEIVERS = json.loads(arrived.RECEIVERS.read_text())
RUN = 51660011276
DIGEST = "sha256:" + "1" * 64


def settings(test, number=None, digest=DIGEST, cloud="aws", **more):
    """The receivers' files for this test, of which one may order a rehearsal: never the repo's own, which may do so on the day of one."""
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    paths = {one: pathlib.Path(folder.name) / f"{one}.json" for one in arrived.SETTINGS}
    for one, path in paths.items():
        path.write_text(json.dumps({"image": {"digest": DIGEST}} | ({"rehearsal": {"number": number, "digest": digest} | more} if number and one == cloud else {})))
    changed = unittest.mock.patch.object(arrived, "SETTINGS", paths)
    changed.start()
    test.addCleanup(changed.stop)


def listed(*runs):
    """A receiver's /live.json, in the form that it really has: the newest first."""
    return json.dumps({"repository": arrived.REPO, "source": "webhook", "runs": [
        {"run": number, "attempt": 1, "workflow": "probe", "event": "workflow_dispatch", "status": status, "conclusion": None, "created_at": f"2026-12-24T20:{59 - place}:00Z"}
        for place, (number, status) in enumerate(runs)]}).encode()


BEFORE = (51660011000, "completed")


class World:
    """The clock, and each receiver: what it answers from which second on, as (seconds, status, body) or (seconds, an exception)."""

    def __init__(self, **clouds):
        self.now, self.asked, self.clouds = 0, [], {cloud: [(0, 200, listed(BEFORE))] for cloud in RECEIVERS} | clouds

    def sleep(self, seconds):
        self.now += seconds

    def clock(self):
        return self.now

    def send(self, method, url, headers=None, body=None):
        (cloud,) = [cloud for cloud, address in RECEIVERS.items() if url == f"{address}/live.json"]
        assert (method, body) == ("GET", None) and "Authorization" not in headers
        self.asked.append(cloud)
        _, answer, *more = [step for step in self.clouds[cloud] if step[0] <= self.now][-1]
        if isinstance(answer, Exception):
            raise answer
        return answer, {}, more[0] if more else b""

    def wait(self, cloud="aws", run=str(RUN), how="wait"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = arrived.main([how, cloud], {"PROBE_RUN": run}, self.send, self.sleep, self.clock)
        return code, out.getvalue()


def has(status="completed", since=0):
    return [(0, 200, listed(BEFORE)), (since, 200, listed((RUN, status), BEFORE))]


class Wait(unittest.TestCase):
    def setUp(self):
        settings(self)

    def test_it_ends_when_the_runs_end_is_there(self):
        world = World(aws=[*has("queued", 10), *has("completed", 40)[1:]])
        code, out = world.wait()
        self.assertEqual((code, world.now, set(world.asked)), (0, 45, {"aws"}), out)
        self.assertIn("arrived, up to the run's end", out)

    def test_each_cloud_is_asked_at_its_own_address(self):
        for cloud in RECEIVERS:
            world = World(**{cloud: has()})
            self.assertEqual((world.wait(cloud)[0], world.asked), (0, [cloud]))

    def test_a_version_that_stores_nothing_is_to_be_undone(self):
        for others in ({"azure": has(), "gcp": has()}, {"gcp": has("queued")}, {"azure": [(0, 500)], "gcp": has()}):
            world = World(**others)
            code, out = world.wait()
            self.assertEqual((code, world.now), (1, 600))
            self.assertIn("Stopped. The arrival test did not pass: What GitHub sent arrived at another receiver, and not here. If this deploy changed the receiver, the new version should not stay: ", out)
            self.assertIn("start the job probe again", out)

    def test_a_list_that_cannot_be_read_is_red_and_the_owner_looks(self):
        for broken in ((0, 500), (0, 200, b"<html>"), (0, 200, b"{}"), (0, 502)):
            code, out = World(aws=[broken], azure=has()).wait()
            self.assertEqual(code, 1)
            self.assertIn("This receiver's list cannot be read", out)
            self.assertNotIn("should not stay", out)

    def test_github_that_sends_nothing_blames_no_version(self):
        code, out = World().wait()
        self.assertEqual(code, 1)
        self.assertIn("arrived at no receiver, so the trouble may be GitHub's. This does not show for sure that the new version is at fault. This test undoes nothing itself.", out)

    def test_a_receiver_that_is_off_or_was_stopped_blames_no_version(self):
        for status in (429, 404, 403):
            code, out = World(aws=[(0, 200, listed(BEFORE)), (100, status)], azure=has(), gcp=has()).wait()
            self.assertEqual(code, 1)
            self.assertIn("off, was stopped", out)
            self.assertNotIn("should not stay", out)

    def test_no_answer_blames_no_version(self):
        code, out = World(aws=[(0, OSError("https://secret.example"))], azure=has()).wait()
        self.assertEqual(code, 1)
        self.assertIn("Nobody answers", out)
        self.assertNotIn("secret", out)
        self.assertNotIn("should not stay", out)

    def test_right_after_a_deploy_it_may_still_wake(self):
        code, _ = World(aws=[(0, 503), (30, OSError()), (60, 200, listed((RUN, "completed"), BEFORE))]).wait()
        self.assertEqual(code, 0)

    def test_the_last_moment_counts(self):
        self.assertEqual(World(aws=has(since=600), azure=has()).wait()[0], 0)
        self.assertEqual(World(aws=has(since=601), azure=has()).wait()[0], 1)
        # Also what arrives while the others are asked.
        world, answers = World(), iter([ABSENT, DONE])
        world.now = 1
        self.assertEqual(arrived.wait(lambda: next(answers), [lambda: DONE], world.sleep, iter([0, 600]).__next__), (DONE, [DONE]))

    def test_without_a_run_to_wait_for_it_is_red(self):
        for run in ("", "0", "-1", "7x", "7\n8", " 7"):
            world = World(aws=has())
            code, out = world.wait(run=run)
            self.assertEqual((code, world.asked), (1, []))
            self.assertIn("Stopped. The arrival test did not pass: nobody said which run", out)

    def test_the_log_holds_no_address(self):
        for world in (World(), World(aws=has()), World(aws=[(0, 500)], azure=has())):
            self.assertNotRegex(world.wait()[1], r"https?:|\.on\.aws|\.run\.app|containerapps")


class Rehearsal(unittest.TestCase):
    """The cloud's own file names one: the arrival test there takes what is there for missing, and nothing else is made up."""
    MARK = r"(?m)^This is rehearsal 2 of the undo: "

    def test_what_arrived_is_taken_for_missing(self):
        settings(self, 2)
        for status in ("completed", "queued"):
            world = World(**{cloud: has(status) for cloud in RECEIVERS})
            code, out = world.wait()
            self.assertEqual((code, world.now), (1, 600))
            self.assertRegex(out, self.MARK)
            self.assertIn("Stopped. The arrival test did not pass: What GitHub sent arrived at another receiver, and not here.", out)

    def test_after_the_undo_nothing_is_made_up(self):
        settings(self, 2)
        code, out = World(aws=has()).wait(how="again")
        self.assertEqual((code, "rehearsal" in out), (0, False), out)
        self.assertEqual(World(azure=has()).wait(how="again")[0], 1)

    def test_the_other_clouds_have_none(self):
        for ordered, others in (("aws", ("azure", "gcp")), ("azure", ("aws", "gcp"))):
            settings(self, 2, cloud=ordered)
            for cloud in others:
                code, out = World(**{cloud: has()}).wait(cloud)
                self.assertEqual((code, "rehearsal" in out), (0, False), out)

    def test_azure_has_its_own(self):
        settings(self, 2, cloud="azure")
        code, out = World(aws=has(), azure=has()).wait("azure")
        self.assertEqual(code, 1)
        self.assertRegex(out, self.MARK)
        code, out = World(azure=has()).wait("azure", how="again")
        self.assertEqual((code, "rehearsal" in out), (0, False), out)

    def test_each_file_is_the_one_that_its_cloud_deploys_from(self):
        self.assertEqual({cloud: str(path.relative_to(arrived.ROOT)) for cloud, path in arrived.SETTINGS.items()}, {"aws": "live-aws/live-aws.json", "azure": "live/live.json"})

    def test_a_receiver_that_is_really_in_trouble_is_no_rehearsal(self):
        settings(self, 2)
        for broken, words in (((0, 429), "is off, was stopped"), ((0, 500), "cannot be read"), ((0, OSError()), "Nobody answers")):
            out = World(aws=[broken], azure=has()).wait()[1]
            self.assertIn(words, out)
            self.assertNotRegex(out, self.MARK)

    def test_only_what_was_made_up_is_called_a_rehearsal(self):
        # The watcher files what carries the mark as no real failure.
        settings(self, 2)
        for world in (World(azure=has(), gcp=has()), World(aws=has()), World()):
            code, out = world.wait()
            self.assertEqual(code, 1)
            self.assertIn("Rehearsal 2 of the undo is ordered", out)
            self.assertNotRegex(out, self.MARK)

    def test_one_for_another_image_does_not_count(self):
        settings(self, 2, "sha256:" + "2" * 64)
        self.assertEqual(World(aws=has()).wait()[0], 0)

    def test_where_the_deploy_is_the_one_to_fail_nothing_is_made_up_here(self):
        settings(self, 2, fails="deploy")
        for how in ("wait", "again"):
            code, out = World(aws=has()).wait(how=how)
            self.assertEqual((code, "ehearsal" in out), (0, False), out)


class TurnedAway(unittest.TestCase):
    """The receiver answered 429 while the test waited: the cloud's own word that it was not taking all calls."""
    WORDS = "Stopped. The arrival test did not pass: the receiver turned calls away while it was tested, so this does not show whether the new version works."

    def setUp(self):
        settings(self)

    def go(self, cloud="aws", how="wait", **clouds):
        world = World(**clouds)
        with tempfile.NamedTemporaryFile("r") as output, contextlib.redirect_stdout(io.StringIO()) as out:
            code = arrived.main([how, cloud], {"PROBE_RUN": str(RUN), "GITHUB_OUTPUT": output.name}, world.send, world.sleep, world.clock)
            return code, output.read(), out.getvalue()

    def turned(self, status=429, until=60, then=(BEFORE,)):
        return [(0, status), (until, 200, listed(*then))]

    def test_it_is_said_in_one_line_and_written_down(self):
        for cloud, others in (("aws", ("azure", "gcp")), ("azure", ("aws", "gcp"))):
            # Two looks are enough: at once and 15 seconds later.
            for until in (20, 60):
                code, wrote, out = self.go(cloud, **{cloud: self.turned(until=until)}, **{one: has() for one in others})
                self.assertEqual((code, wrote), (1, "slowed=yes\n"), out)
                self.assertEqual([line for line in out.splitlines() if line.startswith("Stopped.")], [f"{self.WORDS} This test undoes nothing itself."])
                self.assertNotIn("should not stay", out)

    def test_one_look_is_no_sign_yet(self):
        code, wrote, out = self.go(aws=self.turned(until=5), azure=has(), gcp=has())
        self.assertEqual((code, wrote), (1, ""), out)
        self.assertIn("should not stay", out)

    def test_looks_that_do_not_follow_each_other_explain_nothing(self):
        # Turned away at once and 45 seconds later, and fine between and after.
        code, wrote, out = self.go(aws=[(0, 429), (5, 200, listed(BEFORE)), (45, 429), (50, 200, listed(BEFORE))], azure=has(), gcp=has())
        self.assertEqual((code, wrote), (1, ""), out)
        self.assertIn("should not stay", out)

    def test_what_comes_after_the_news_was_due_explains_nothing(self):
        for since, wanted in ((arrived.DUE - 15, "slowed=yes\n"), (arrived.DUE, ""), (300, "")):
            code, wrote, out = self.go(aws=[(0, 200, listed(BEFORE)), (since, 429), (since + 60, 200, listed(BEFORE))], azure=has(), gcp=has())
            self.assertEqual((code, wrote), (1, wanted), out)
            self.assertEqual("should not stay" in out, not wanted)

    def test_a_429_that_a_second_question_got_past_counts_too(self):
        # look() asks again at once. Each look is turned away first and answered then.
        world, asked = World(azure=has(), gcp=has()), []

        def send(method, url, *more):
            if url.startswith(RECEIVERS["aws"]) and world.now <= 15:
                asked.append(world.now)
                if asked.count(world.now) == 1:
                    return 429, {}, b""
            return world.send(method, url, *more)
        with tempfile.NamedTemporaryFile("r") as output, contextlib.redirect_stdout(io.StringIO()):
            arrived.main(["wait", "aws"], {"PROBE_RUN": str(RUN), "GITHUB_OUTPUT": output.name}, send, world.sleep, world.clock)
            self.assertEqual((asked, output.read()), ([0, 0, 15, 15], "slowed=yes\n"))

    def test_what_arrived_after_all_is_fine(self):
        code, wrote, out = self.go(aws=self.turned(then=((RUN, "completed"), BEFORE)), azure=has())
        self.assertEqual((code, wrote), (0, ""), out)

    def test_it_is_written_down_also_where_the_owner_is_called(self):
        # The undo asks again, and may then see more than this test did.
        code, wrote, out = self.go(aws=self.turned())
        self.assertEqual((code, wrote), (1, "slowed=yes\n"), out)
        self.assertIn("arrived at no receiver", out)
        self.assertIn("It also turned calls away", out)

    def test_no_other_answer_counts(self):
        for status in (403, 404, 500, 503):
            code, wrote, out = self.go(aws=self.turned(status), azure=has(), gcp=has())
            self.assertEqual((code, wrote), (1, ""), out)
            self.assertIn("should not stay", out)
        # Nor what another receiver says of itself.
        code, wrote, out = self.go(azure=self.turned(), gcp=has())
        self.assertEqual((code, wrote), (1, ""), out)
        self.assertIn("should not stay", out)

    def test_a_rehearsal_stays_what_it_is(self):
        settings(self, 2)
        code, wrote, out = self.go(aws=self.turned(then=((RUN, "completed"), BEFORE)), azure=has())
        self.assertEqual((code, wrote), (1, ""), out)
        self.assertRegex(out, Rehearsal.MARK)

    def test_after_the_undo_it_changes_nothing(self):
        code, wrote, out = self.go(how="again", aws=self.turned(), azure=has())
        self.assertEqual((code, wrote), (1, ""), out)
        self.assertIn("after the undo did not pass", out)


class Decide(unittest.TestCase):
    def test_every_case(self):
        for here, others, wanted in (
                (DONE, [], KEEP), (DONE, [ABSENT, ABSENT], KEEP),
                (SEEN, [SEEN, ABSENT], KEEP), (SEEN, [ABSENT, ABSENT], KEEP), (SEEN, [DONE, SEEN], CALL), (SEEN, [SEEN, OFF], CALL), (SEEN, [], CALL),
                (OFF, [DONE, DONE], CALL), (SILENT, [DONE, DONE], CALL), (OFF, [ABSENT, ABSENT], CALL),
                (ABSENT, [DONE, OFF], UNDO), (ABSENT, [BROKEN, SEEN], UNDO), (BROKEN, [DONE, DONE], CALL),
                (ABSENT, [ABSENT, ABSENT], CALL), (ABSENT, [ABSENT, SILENT], CALL), (ABSENT, [OFF, BROKEN], CALL), (BROKEN, [ABSENT, ABSENT], CALL), (ABSENT, [], CALL)):
            with self.subTest(here=here, others=others):
                self.assertEqual(arrived.decide(here, others)[0], wanted)

    def test_it_blames_github_only_when_all_have_said_no(self):
        self.assertIn("GitHub's", arrived.decide(ABSENT, [ABSENT, ABSENT])[1])
        for others in ([ABSENT, OFF], [SILENT, ABSENT], []):
            self.assertNotIn("GitHub's", arrived.decide(ABSENT, others)[1])


class Start(unittest.TestCase):
    def start(self, answer, **env):
        self.asked = []

        def send(*args):
            self.asked.append(args)
            if isinstance(answer, Exception):
                raise answer
            return answer
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(out):
            output = pathlib.Path(folder) / "output"
            code = arrived.main(["start"], {"GITHUB_TOKEN": "a-token-never-printed", "GITHUB_OUTPUT": str(output)} | env, send)
            wrote = output.read_text() if output.exists() else ""
        self.assertNotIn("a-token", out.getvalue())
        return code, wrote, out.getvalue()

    def test_the_run_that_github_names(self):
        code, wrote, _ = self.start((200, {}, json.dumps({"workflow_run_id": RUN, "run_url": "u", "html_url": "h"}).encode()))
        self.assertEqual((code, wrote), (0, f"number={RUN}\n"))
        ((method, url, headers, body),) = self.asked
        self.assertEqual((method, url), ("POST", "https://api.github.com/repos/oplf-svg/cloud-labs/actions/workflows/probe.yml/dispatches"))
        self.assertEqual(json.loads(body), {"ref": "main", "return_run_details": True})
        self.assertEqual(headers["Authorization"], "Bearer a-token-never-printed")

    def test_anything_else_is_red_and_names_no_run(self):
        for answer in ((204, {}, b""), (403, {}, b""), (404, {}, b""), (200, {}, b""), (200, {}, b"[]"), (200, {}, b"{}"), (200, {}, b'{"workflow_run_id": "7"}'),
                       (200, {}, b'{"workflow_run_id": true}'), (200, {}, b'{"workflow_run_id": 0}'), OSError("https://secret.example")):
            with self.subTest(answer=answer):
                code, wrote, out = self.start(answer)
                self.assertEqual((code, wrote), (1, ""))
                self.assertRegex(out, r"\AStopped\. The arrival test could not start: GitHub ")
                self.assertNotIn("secret", out)

    def test_a_dispatch_is_never_sent_twice(self):
        # A second one would start a second run, and send GitHub's news twice.
        for answer in ((502, {}, b""), (429, {}, b""), TimeoutError()):
            self.assertEqual((self.start(answer)[0], len(self.asked)), (1, 1))

    def test_without_a_token_nothing_is_asked(self):
        self.assertEqual(self.start((200, {}, b""), GITHUB_TOKEN="")[0], 1)
        self.assertEqual(self.asked, [])

    def test_any_other_words_are_refused(self):
        for argv in ([], ["wait"], ["wait", "moon"], ["start", "aws"], ["stop"]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(arrived.main(argv, {}, self.fail), 2)


if __name__ == "__main__":
    unittest.main()
