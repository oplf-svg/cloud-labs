"""import_evidence.py against stand-ins: the importers, git, and GitHub's API. Nothing here reaches GitHub."""

import contextlib
import datetime
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import import_evidence as ie  # noqa: E402

BASE = "a" * 40
TOKEN = "ghs_a-token-never-printed"


class Fetch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name, "repo")
        for path in ie.IMPORTERS.values():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text('{"new": 1}\n')
        self.output = pathlib.Path(self.tmp.name, "output")
        self.env = {"GH_TOKEN": TOKEN, "RUNNER_TEMP": self.tmp.name, "GITHUB_OUTPUT": str(self.output)}

    def go(self, status=(), fails=None, env=None):
        calls = []
        def runner(command, cwd=None, env=None):
            calls.append((command, cwd, (env or {}).get("GH_TOKEN")))
            if fails and fails in command[-1]:
                raise ie.Stop("did not work")
            return "".join(f" M {path}\0" for path in status) if command[0] == "git" else "said\n"
        with mock.patch.object(ie, "ROOT", self.root), contextlib.redirect_stdout(io.StringIO()):
            try:
                return ie.fetch(env or self.env, runner), calls
            except ie.Stop as error:
                return error, calls

    def test_every_importer_runs_in_order_with_the_token_then_git_looks(self):
        changed, calls = self.go(status=["site/pages/src/live/copy.json"])
        self.assertEqual([command for command, _, _ in calls], [["node", f"scripts/{name}"] for name in ie.IMPORTERS] + [["git", "status", "--porcelain", "-z", "--untracked-files=all"]])
        self.assertTrue(all(cwd == self.root / "site" and token == TOKEN for _, cwd, token in calls[:-1]))
        self.assertEqual(changed, ["site/pages/src/live/copy.json"])
        self.assertEqual(self.output.read_text(), "changed=true\n")
        self.assertEqual([path.name for path in pathlib.Path(self.tmp.name, "evidence").iterdir()], ["copy.json"])

    def test_nothing_changed_is_green_and_quiet(self):
        changed, _ = self.go()
        self.assertEqual((changed, self.output.read_text()), ([], "changed=false\n"))
        self.assertEqual(list(pathlib.Path(self.tmp.name, "evidence").iterdir()), [])

    def test_a_file_that_is_not_an_importers_own_stops_it(self):
        for other in ("site/package.json", ".github/workflows/x.yml", "site/packages/core/data/other.json"):
            with self.subTest(other):
                self.output.unlink(missing_ok=True)
                error, _ = self.go(status=["site/packages/core/data/runs.json", other])
                self.assertIsInstance(error, ie.Stop)
                self.assertFalse(self.output.exists())

    def test_an_importer_that_fails_stops_it_before_the_next(self):
        error, calls = self.go(fails="import-receivers.mjs")
        self.assertIsInstance(error, ie.Stop)
        self.assertEqual(calls[-1][0], ["node", "scripts/import-receivers.mjs"])
        self.assertFalse(self.output.exists())

    def test_a_file_that_is_gone_stops_it(self):
        (self.root / "site/packages/core/data/runs.json").unlink()
        error, _ = self.go(status=["site/packages/core/data/runs.json"])
        self.assertIsInstance(error, ie.Stop)
        self.assertFalse(self.output.exists())

    def test_no_token_runs_nothing(self):
        error, calls = self.go(env={**self.env, "GH_TOKEN": ""})
        self.assertEqual((type(error), calls), (ie.Stop, []))

    def test_the_list_is_the_site_s_importers(self):
        scripts = {path.name for path in (pathlib.Path(ie.__file__).resolve().parents[2] / "site/scripts").glob("import-*.mjs") if ".test." not in path.name}
        self.assertEqual(scripts, set(ie.IMPORTERS))


class Stand:
    """GitHub's API, as far as propose asks it."""

    def __init__(self, branch_there=404, same_tree=False, fail=None, open_pulls=()):
        self.calls, self.branch_there, self.same_tree, self.fail, self.open_pulls = [], branch_there, same_tree, fail, open_pulls

    def __call__(self, method, path, body, token):
        self.calls.append((method, path, body, token))
        if self.fail and self.fail == (method, path.split("/repos/oplf-svg/cloud-labs")[1]):
            return 500, None
        if "/pulls?head=" in path:
            return 200, []
        if path.endswith("/pulls?state=open&per_page=100"):
            return 200, [{"head": {"ref": ref}} for ref in self.open_pulls]
        if method == "DELETE":
            return 204, None
        if "/git/ref/heads/" in path:
            return self.branch_there, None
        if method == "GET" and "/git/commits/" in path:
            return 200, {"tree": {"sha": "t" * 40}}
        if path.endswith("/git/blobs"):
            return 201, {"sha": f"b{len(self.calls)}"}
        if path.endswith("/git/trees"):
            return 201, {"sha": "t" * 40 if self.same_tree else "n" * 40}
        if path.endswith("/git/commits"):
            return 201, {"sha": "c" * 40}
        if path.endswith("/git/refs"):
            return 201, {"ref": body["ref"]}
        if path.endswith("/pulls"):
            return 201, {"html_url": "https://github.com/oplf-svg/cloud-labs/pull/1"}
        return 404, None


class Propose(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.aside = pathlib.Path(self.tmp.name, "evidence")
        self.aside.mkdir()
        self.env = {"GH_TOKEN": TOKEN, "GITHUB_SHA": BASE, "RUNNER_TEMP": self.tmp.name}

    def put(self, name="runs.json", text='{"runs": []}\n'):
        (self.aside / name).write_text(text)

    def go(self, stand=None, env=None, day=datetime.date(2026, 12, 9)):
        stand = stand or Stand()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                self.waits = []
                result = ie.propose(env or self.env, stand, day, ie.patient.Patience(sleep=self.waits.append))
            except ie.Stop as error:
                result = error
        self.assertNotIn(TOKEN, out.getvalue() + str(result))
        return result, stand

    def test_one_commit_on_top_of_the_run_s_commit_and_a_pull_request(self):
        self.put("runs.json"); self.put("copy.json", '{"asked": "x"}\n')
        commit, stand = self.go()
        self.assertEqual(commit, "c" * 40)
        methods = [(method, path.split("cloud-labs")[1]) for method, path, _, _ in stand.calls]
        self.assertEqual(methods, [("GET", "/pulls?state=open&per_page=100"), ("GET", "/git/ref/heads/import/2026-12-09"), ("GET", f"/git/commits/{BASE}"), ("POST", "/git/blobs"), ("POST", "/git/blobs"),
                                   ("POST", "/git/trees"), ("POST", "/git/commits"), ("POST", "/git/refs"), ("POST", "/pulls")])
        tree = stand.calls[5][2]
        self.assertEqual(tree["base_tree"], "t" * 40)
        self.assertEqual([(entry["path"], entry["mode"]) for entry in tree["tree"]], [("site/packages/core/data/runs.json", "100644"), ("site/pages/src/live/copy.json", "100644")])
        self.assertEqual(stand.calls[6][2]["parents"], [BASE])
        self.assertEqual(stand.calls[7][2], {"ref": "refs/heads/import/2026-12-09", "sha": "c" * 40})
        pull = stand.calls[8][2]
        # Each blob holds the file's own bytes.
        self.assertEqual([call[2] for call in stand.calls[3:5]], [{"content": '{"runs": []}\n', "encoding": "utf-8"}, {"content": '{"asked": "x"}\n', "encoding": "utf-8"}])
        # The week begins on Monday, 7 December.
        self.assertEqual((pull["title"], pull["head"], pull["base"]), ("Evidence on file, week of 2026-12-07", "import/2026-12-09", "main"))
        self.assertTrue(all(token == TOKEN for *_, token in stand.calls))
        self.assertTrue(all(path.startswith("/repos/oplf-svg/cloud-labs/") for _, path, _, _ in stand.calls))

    def test_a_branch_that_is_there_changes_nothing(self):
        self.put()
        for status in (200, 500, 403):
            error, stand = self.go(Stand(branch_there=status))
            self.assertIsInstance(error, ie.Stop)
            self.assertEqual({method for method, *_ in stand.calls}, {"GET"})

    def test_an_import_that_still_waits_is_not_followed_by_another(self):
        self.put()
        error, stand = self.go(Stand(open_pulls=("other", "import/2026-12-02")))
        self.assertIn("import/2026-12-02 still waits", str(error))
        self.assertEqual(len(stand.calls), 1)
        self.assertIsInstance(self.go(Stand(open_pulls=("other",)))[0], str)

    def test_a_branch_without_its_pull_request_is_taken_away(self):
        self.put()
        error, stand = self.go(Stand(fail=("POST", "/pulls")))
        self.assertIsInstance(error, ie.Stop)
        self.assertEqual(stand.calls[-1][:2], ("DELETE", "/repos/oplf-svg/cloud-labs/git/refs/heads/import/2026-12-09"))

    def test_the_same_files_as_on_main_change_nothing(self):
        self.put()
        result, stand = self.go(Stand(same_tree=True))
        self.assertIsNone(result)
        self.assertFalse(any(path.endswith(("/git/commits", "/git/refs", "/pulls")) for _, path, _, _ in stand.calls))

    def test_only_the_five_files_and_only_json(self):
        for name, text in (("package.json", "{}\n"), ("import.yml", "x\n"), ("runs.json", "not json\n"), ("runs.json", '{"a": 1}'), ("runs.json", "\udcff"), ("runs.json", '{"a": NaN}\n')):
            with self.subTest(name=name, text=text):
                for path in self.aside.iterdir():
                    path.unlink()
                (self.aside / name).write_bytes(text.encode("utf-8", "surrogateescape"))
                error, stand = self.go()
                self.assertIsInstance(error, ie.Stop)
                self.assertFalse(any(method == "POST" for method, *_ in stand.calls))

    def test_a_link_or_a_folder_is_not_taken(self):
        (self.aside / "runs.json").symlink_to("/etc/hosts")
        self.assertIsInstance(self.go()[0], ie.Stop)
        (self.aside / "runs.json").unlink()
        (self.aside / "deploys.json").mkdir()
        self.assertIsInstance(self.go()[0], ie.Stop)

    def test_nothing_put_aside_is_a_failure(self):
        self.assertIsInstance(self.go()[0], ie.Stop)

    def test_too_large(self):
        self.put("runs.json", " " * (ie.LARGEST + 1) + "\n")
        self.assertIsInstance(self.go()[0], ie.Stop)

    def test_without_a_token_or_a_commit_it_asks_nothing(self):
        self.put()
        for env in ({**self.env, "GH_TOKEN": ""}, {**self.env, "GITHUB_SHA": "main"}, {**self.env, "GITHUB_SHA": ""}):
            error, stand = self.go(env=env)
            self.assertEqual((type(error), stand.calls), (ie.Stop, []))

    def test_any_refusal_stops_it(self):
        self.put()
        for step in (("GET", f"/git/commits/{BASE}"), ("POST", "/git/blobs"), ("POST", "/git/trees"), ("POST", "/git/commits"), ("POST", "/git/refs"), ("POST", "/pulls")):
            with self.subTest(step=step):
                error, stand = self.go(Stand(fail=step))
                self.assertIsInstance(error, ie.Stop)
                last = [call for call in stand.calls if call[0] != "DELETE" and "?head=" not in call[1]][-1]
                self.assertEqual(last[1].split("cloud-labs")[1], step[1])


class Bumpy(Stand):
    """Answers as said for one request, one for each time it is made, then as GitHub does."""

    def __init__(self, step, *bad):
        super().__init__()
        self.step, self.bad = step, list(bad)

    def __call__(self, method, path, body, token):
        answer = super().__call__(method, path, body, token)
        if (method, path.split("cloud-labs")[1]) == self.step and self.bad:
            said = self.bad.pop(0)
            if isinstance(said, Exception):
                raise said
            return said, None
        return answer

    def times(self):
        return sum((method, path.split("cloud-labs")[1]) == self.step for method, path, _, _ in self.calls)


class Patient(Propose):
    REPEATED = (("GET", "/pulls?state=open&per_page=100"), ("GET", f"/git/commits/{BASE}"), ("POST", "/git/blobs"), ("POST", "/git/trees"), ("POST", "/git/commits"))
    ONCE = (("POST", "/git/refs"), ("POST", "/pulls"))

    def test_one_bad_answer_passes_where_asking_twice_does_no_harm(self):
        self.put()
        for step in self.REPEATED:
            for bad in (502, TimeoutError()):
                with self.subTest(step=step, bad=bad):
                    result, stand = self.go(Bumpy(step, bad))
                    self.assertEqual((result, stand.times()), ("c" * 40, 2))

    def test_the_branch_and_the_pull_request_are_asked_for_once(self):
        self.put()
        for step in self.ONCE:
            for bad in (502, TimeoutError()):
                with self.subTest(step=step, bad=bad):
                    result, stand = self.go(Bumpy(step, bad))
                    self.assertIsInstance(result, ie.Stop)
                    self.assertEqual(stand.times(), 1)

    def test_answers_that_stay_bad_are_red_within_the_budget_and_say_what(self):
        self.put()
        result, stand = self.go(Bumpy(("GET", "/pulls?state=open&per_page=100"), *[502] * 20))
        self.assertIn("GitHub answered 502 to GET /pulls", str(result))
        self.assertLessEqual(sum(self.waits), 60)
        self.assertEqual(len(stand.calls), stand.times())
        result, _ = self.go(Bumpy(("GET", "/pulls?state=open&per_page=100"), *[OSError()] * 20))
        self.assertIn("GitHub did not answer GET /pulls", str(result))

    def test_a_refusal_is_asked_once(self):
        self.put()
        for code in (403, 404):
            result, stand = self.go(Bumpy(("GET", f"/git/commits/{BASE}"), code, code))
            self.assertIsInstance(result, ie.Stop)
            self.assertEqual(stand.times(), 1)

    def test_a_delete_that_fails_does_not_hide_why(self):
        self.put()
        delete = ("DELETE", "/git/refs/heads/import/2026-12-09")

        class Both(Bumpy):
            def __call__(self, method, path, body, token):
                if path.endswith("/pulls") and method == "POST":
                    return 422, None
                return super().__call__(method, path, body, token)

        result, stand = self.go(Both(delete, 502))
        self.assertEqual((str(result), stand.times()), ("GitHub answered 422 to POST /pulls.", 2))
        result, _ = self.go(Both(delete, *[OSError()] * 20))
        self.assertEqual(str(result), "GitHub answered 422 to POST /pulls.")


class Unsure(Propose):
    """POST /pulls without a clear answer: the branch goes only if no pull request was made."""

    DELETE = ("DELETE", "/repos/oplf-svg/cloud-labs/git/refs/heads/import/2026-12-09")

    def stand(self, said, found, looked=200, delete=()):
        deletes = list(delete)

        class Lost(Stand):
            def __call__(self, method, path, body, token):
                answer = super().__call__(method, path, body, token)
                if method == "POST" and path.endswith("/pulls"):
                    if isinstance(said, Exception):
                        raise said
                    return said, None
                if "/pulls?head=oplf-svg%3Aimport%2F2026-12-09&state=open" in path:
                    return looked, found
                if method == "DELETE" and deletes:
                    return deletes.pop(0), None
                return answer

        return Lost()

    def deleted(self, stand):
        return [call[:2] for call in stand.calls].count(self.DELETE)

    def test_one_that_was_made_all_the_same_is_kept_and_gone_on_with(self):
        self.put()
        for said in (TimeoutError(), 502, 500):
            result, stand = self.go(self.stand(said, [{"html_url": "u"}]))
            self.assertEqual((result, self.deleted(stand)), ("c" * 40, 0), said)

    def test_none_made_so_the_branch_goes(self):
        self.put()
        for said in (TimeoutError(), 502):
            result, stand = self.go(self.stand(said, []))
            self.assertEqual((type(result), self.deleted(stand)), (ie.Stop, 1), said)

    def test_it_cannot_be_told_so_the_branch_stays_and_is_named(self):
        self.put()
        for looked in (502, 403):
            result, stand = self.go(self.stand(TimeoutError(), None, looked))
            self.assertIn("the branch import/2026-12-09 is left as it is", str(result))
            self.assertEqual(self.deleted(stand), 0)

    def test_a_refusal_made_nothing_and_is_not_looked_into(self):
        self.put()
        result, stand = self.go(self.stand(422, [{"html_url": "u"}]))
        self.assertEqual((str(result), self.deleted(stand)), ("GitHub answered 422 to POST /pulls.", 1))
        self.assertFalse(any("?head=" in path for _, path, _, _ in stand.calls))

    def test_gone_at_the_second_delete_is_gone(self):
        self.put()
        for second, left in ((422, False), (404, False), (403, True)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                with self.assertRaises(ie.Stop):
                    ie.propose(self.env, self.stand(422, [], delete=(502, second)), datetime.date(2026, 12, 9), ie.patient.Patience(sleep=lambda wait: None))
            self.assertEqual("left behind" in out.getvalue(), left, second)


for name in [name for name in vars(Propose) if name.startswith("test_")]:
    setattr(Unsure, name, None)


# Propose's own tests run once, not again as Patient's.
for name in [name for name in vars(Propose) if name.startswith("test_")]:
    setattr(Patient, name, None)


class Api(unittest.TestCase):
    def test_no_redirect_carries_the_token(self):
        self.assertTrue(any(isinstance(one, ie.NoRedirect) for one in ie.OPEN.__self__.handlers))
        self.assertIsNone(ie.NoRedirect().redirect_request(None, None, 302, "", {}, "https://elsewhere.example/"))

    def test_the_token_is_in_the_header_only(self):
        seen = []
        class Answer(io.BytesIO):
            status = 201
            def __enter__(self): return self
            def __exit__(self, *a): return False
        def open_(request, timeout):
            seen.append(request); return Answer(b'{"sha": "x"}')
        with mock.patch.object(ie, "OPEN", open_):
            self.assertEqual(ie.github("POST", "/repos/oplf-svg/cloud-labs/git/blobs", {"content": "x"}, TOKEN), (201, {"sha": "x"}))
        self.assertEqual(seen[0].full_url, "https://api.github.com/repos/oplf-svg/cloud-labs/git/blobs")
        self.assertEqual(seen[0].get_header("Authorization"), f"Bearer {TOKEN}")
        self.assertNotIn(TOKEN, seen[0].full_url + seen[0].data.decode())

    def test_monday(self):
        for day, week in ((datetime.date(2026, 12, 7), "2026-12-07"), (datetime.date(2026, 12, 13), "2026-12-07"), (datetime.date(2026, 12, 14), "2026-12-14")):
            self.assertEqual(ie.monday(day), week)

    def test_arguments(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ie.main([]), 2)
            self.assertEqual(ie.main(["fetch", "propose"]), 2)


if __name__ == "__main__":
    unittest.main()
