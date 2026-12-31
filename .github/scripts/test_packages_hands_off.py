"""The package update that goes without a person: propose, compare, judge, merge and the watcher's exception. One good case, the real
update of 21 December, and every refusal changes one thing of it. GitHub, npm and OSV are stand-ins: nothing goes over a network."""

import base64
import copy
import datetime
import hashlib
import io
import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest
import urllib.parse

import packages_cleared as pc
import packages_judge as pj
import packages_send as ps
import packages_try
import patient
import watch

REAL = json.loads(pathlib.Path(__file__).with_name("package_rules_real.json").read_text())
NOW = datetime.datetime(2026, 12, 21, 20, 0, tzinfo=datetime.timezone.utc)
LOCK, FILE = "site/package-lock.json", "site/package.json"
MAIN, HEAD, OTHER, MERGED = "a" * 40, "b" * 40, "d" * 40, "e" * 40
R = "/repos/oplf-svg/cloud-labs"
DIGEST = "9" * 64


def user(who):
    """A user as GitHub names one. who: (name, number), or a name of somebody else."""
    name, number = who if isinstance(who, tuple) else (who, 4242)
    return {"login": name, "id": number}


def blob(text):
    data = text.encode()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def pull(number=7, ref="packages/2026-12-21", sha=HEAD, by=pj.PROPOSER, repo=pj.REPO, base=pj.REPO, **more):
    head = {"sha": sha, "ref": ref, "repo": None if repo is None else {"full_name": repo}}
    return {"number": number, "state": "open", "draft": False, "merged": False, "merged_at": None, "merge_commit_sha": None, "commits": 1,
            "user": user(by), "base": {"ref": "main", "repo": {"full_name": base}}, "head": head} | more


def check(**more):
    return {"name": "ci", "head_sha": HEAD, "app": {"id": 15368, "slug": "github-actions"}, "status": "completed", "conclusion": "success"} | more


def review(who, state="APPROVED", commit=HEAD):
    return {"user": user(who), "state": state, "commit_id": commit}


class GitHub:
    """main at MAIN, and pull request 7 with one commit on it that holds the real update."""

    def __init__(self):
        self.files = {MAIN: {path: ("100644", text) for path, text in REAL["before"].items()} | {"README.md": ("100644", "x\n")}}
        self.files[HEAD] = self.files[MAIN] | {path: ("100644", text) for path, text in REAL["after"].items()}
        self.parents = {MAIN: ["0" * 40], HEAD: [MAIN]}
        self.pull, self.main, self.truncated, self.twice = pull(), MAIN, False, False
        self.checks, self.total, self.open_pulls, self.closed_pulls = [check()], None, [], []
        self.reviews, self.older, self.branches = [], {}, set()
        self.posts, self.asked, self.answers = [], [], {}

    def __call__(self, method, path, body, token):
        self.asked.append((method, path))
        if method != "GET":
            self.posts.append((method, path, body))
        said = self.answers.get((method, path.split("?")[0]))
        if said:
            answer = said.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return self.answer(method, path[len(R):], body)

    def tree_of(self, sha):
        return "t" + hashlib.sha1(json.dumps(sorted(self.files[sha].items())).encode()).hexdigest()

    def answer(self, method, path, body):
        where, _, query = path.partition("?")
        asked = dict(urllib.parse.parse_qsl(query))
        page = int(asked.get("page", 1))
        if method == "GET":
            if where == "/pulls":
                found = self.open_pulls if asked["state"] == "open" else self.closed_pulls
                return 200, copy.deepcopy(found[(page - 1) * 100:page * 100])
            if re.fullmatch(r"/pulls/[0-9]+", where):
                number = int(where.rpartition("/")[2])
                return 200, copy.deepcopy(next((one for one in self.open_pulls if one["number"] == number), self.pull))
            if where.endswith("/reviews"):
                number = int(where.split("/")[2])
                return 200, (self.reviews if number == 7 else self.older.get(number, []))[(page - 1) * 100:page * 100]
            if where == "/git/ref/heads/main":
                return 200, {"object": {"sha": self.main}}
            if where.startswith("/git/ref/heads/"):
                return (200, {}) if where.removeprefix("/git/ref/heads/") in self.branches else (404, None)
            if where.startswith("/git/commits/"):
                sha = where.rpartition("/")[2]
                return 200, {"tree": {"sha": self.tree_of(sha)}, "parents": [{"sha": one} for one in self.parents[sha]]}
            if where.startswith("/git/trees/t"):
                files = next(self.files[sha] for sha in self.files if self.tree_of(sha) == where.rpartition("/")[2])
                entries = [{"path": name, "mode": mode, "type": "blob", "sha": blob(text)} for name, (mode, text) in files.items()]
                entries += entries[:1] if self.twice else []
                return 200, {"truncated": self.truncated, "tree": entries + [{"path": "site", "mode": "040000", "type": "tree", "sha": "f" * 40}]}
            if where.startswith("/git/blobs/"):
                texts = {blob(text): text for files in self.files.values() for _, text in files.values()}
                return 200, {"encoding": "base64", "content": base64.encodebytes(texts[where.rpartition("/")[2]].encode()).decode()}
            if where.endswith("/check-runs"):
                return 200, {"total_count": len(self.checks) if self.total is None else self.total, "check_runs": copy.deepcopy(self.checks)}
        if method == "POST":
            if where == "/pulls/7/reviews":
                self.reviews.append(review(pj.JUDGE, commit=body["commit_id"]))
                return 200, {"state": "APPROVED", "commit_id": body["commit_id"]}
            if where == "/pulls":
                return 201, {"number": 8}
            return 201, {"sha": ("c" * 40)}
        if method == "PATCH":
            return 200, {}
        if method == "PUT" and where == "/pulls/7/merge":
            self.files[MERGED], self.parents[MERGED] = self.files[HEAD], [self.main]
            return 200, {"merged": True, "sha": MERGED}
        raise AssertionError(f"not expected: {method} {path}")


class World:
    """npm with its two answers, and OSV with its notices."""

    def __init__(self):
        self.long, self.short, self.noticed, self.withdrawn, self.aliases = {}, {}, {}, set(), []
        for name, document in copy.deepcopy(REAL["registry"]).items():
            versions = document["versions"]
            self.short[name] = {"name": name, "versions": {v: {k: one[k] for k in one if k != "license"} for v, one in versions.items()}}
            self.long[name] = {"name": name, "time": document["time"], "versions": copy.deepcopy(versions)}
        for key, found in REAL["notices"].items():
            self.noticed[key] = [f"GHSA-aaaa-bbbb-{number:04}" for number, _ in enumerate(found)]
        self.asked = []

    def __call__(self, url, body=None, accept="application/json"):
        self.asked.append(url)
        if url.startswith("https://registry.npmjs.org/"):
            name = urllib.parse.unquote(url.rpartition(".org/")[2])
            return copy.deepcopy((self.short if accept == pj.SHORT else self.long)[name])
        if url.endswith("querybatch"):
            results = []
            for query in body["queries"]:
                key = f"{query['package']['name']} {query['version']}"
                ids = ["MAL-2025-46974"] if key == "debug 4.4.2" else self.noticed.get(key, [])
                results.append({"vulns": [{"id": one} for one in ids]} if ids else {})
            return {"results": results}
        notice = url.rpartition("/")[2]
        return {"id": notice, "aliases": self.aliases} | ({"withdrawn": "2026-12-01T00:00:00Z"} if notice in self.withdrawn else {})


class Step(unittest.TestCase):
    APP = pj.JUDGE_SLUG

    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.folder = pathlib.Path(place.name)
        self.github, self.world, self.said, self.waits = GitHub(), World(), [], []
        self.env = {"HANDS_OFF": "on", "GH_TOKEN": "token", "GITHUB_SHA": MAIN, "PULL": "7", "BUILT_MAIN": f"{MAIN}:{DIGEST}", "BUILT_UPDATE": f"{HEAD}:{DIGEST}", "APP_SLUG": self.APP,
                    "GITHUB_OUTPUT": str(self.folder / "output"), "APPROVED": HEAD, "JUDGED_BASE": MAIN}

    def hub(self):
        return pj.Hub("token", self.github, patient.Patience(sleep=lambda seconds: None, clock=lambda: 0))

    def output(self):
        path = self.folder / "output"
        return path.read_text() if path.exists() else ""

    def step(self, work):
        return pj.run("test", work, self.env, self.said.append)

    def refused(self, words=""):
        self.assertEqual(self.go(), 1, self.said)
        self.assertIn(words, self.said[-1])
        self.assertEqual(self.output(), "")


class Judge(Step):
    def go(self):
        return self.step(lambda: pj.judge(self.env, self.hub(), self.world, NOW, say=self.said.append, sleep=self.waits.append, waiting=lambda get, head: self.uncleared))

    uncleared = False

    def nothing_approved(self, words=""):
        self.refused(words)
        self.assertEqual(self.github.posts, [])

    def test_the_real_update_is_approved_for_that_commit(self):
        self.assertEqual(self.go(), 0, self.said)
        (method, path, body), = self.github.posts
        self.assertEqual((method, path, body["commit_id"], body["event"]), ("POST", f"{R}/pulls/7/reviews", HEAD, "APPROVE"))
        self.assertEqual(self.output(), f"approved={HEAD}\nbase={MAIN}\n")

    def test_only_exactly_on(self):
        for word in ("", "On", "ON", "on ", "true", "1", None):
            self.env.pop("HANDS_OFF", None)
            if word is not None:
                self.env["HANDS_OFF"] = word
            self.assertEqual((self.go(), self.github.asked, self.world.asked), (0, [], []), word)

    def test_a_pull_request_that_is_not_one_to_judge(self):
        for more in ({"state": "closed"}, {"draft": True}, {"user": {"login": "somebody"}}, {"base": {"ref": "other", "repo": {"full_name": pj.REPO}}},
                     {"head": {"sha": HEAD, "ref": "fix/1", "repo": {"full_name": pj.REPO}}}, {"head": {"sha": HEAD, "ref": "packages/1", "repo": {"full_name": "x/cloud-labs"}}}):
            self.github.pull = pull(**more)
            self.nothing_approved("not an open package update")

    def test_main_has_moved(self):
        self.github.main = OTHER
        self.nothing_approved("main has moved")

    def test_not_one_commit_on_main(self):
        for parents in ([OTHER], [MAIN, OTHER], []):
            self.github.parents[HEAD] = parents
            self.nothing_approved("not one commit on main")

    def test_the_head_moves_while_ci_runs(self):
        self.github.checks = [check(status="in_progress", conclusion=None)]

        def push(seconds):
            self.github.pull["head"]["sha"] = OTHER
            self.github.checks = [check()]

        self.waits = type("Waits", (), {"append": staticmethod(push)})
        self.nothing_approved("new commit")

    def test_main_moves_while_ci_runs(self):
        self.github.checks = []

        def merge(seconds):
            self.github.main = OTHER
            self.github.checks = [check()]

        self.waits = type("Waits", (), {"append": staticmethod(merge)})
        self.nothing_approved("main has moved")

    def test_ci_that_is_missing_or_still_runs_is_waited_for_and_then_refused(self):
        for checks in ([], [check(status="queued", conclusion=None)], [check(), check(status="in_progress", conclusion=None)]):
            self.github.checks, self.waits = checks, []
            self.nothing_approved("ci has not ended")
            self.assertEqual(len(self.waits), pj.TRIES)

    def test_ci_that_is_not_green_or_not_ci(self):
        for one, words in ((check(conclusion="failure"), "not green"), (check(conclusion="skipped"), "not green"), (check(conclusion="neutral"), "not green"),
                           (check(app={"id": 1, "slug": "github-actions"}), "not the one of ci"), (check(head_sha=OTHER), "not the one of ci"), (check(name="CI"), "not the one of ci")):
            self.github.checks = [one]
            self.nothing_approved(words)

    def test_a_truncated_list_of_check_runs(self):
        self.github.total = 2
        self.nothing_approved("every check run")

    def test_a_truncated_list_of_files(self):
        for truncated in (True, None):
            self.github.truncated = truncated
            self.nothing_approved("whole list of files")

    def test_the_two_builds_have_to_be_of_these_commits_and_the_same(self):
        for name, marks in (("BUILT_MAIN", (None, "", MAIN, f"{OTHER}:{DIGEST}", f"{HEAD}:{DIGEST}", f"{MAIN}:x", f"{MAIN}:{'8' * 64}", f"{MAIN}:{DIGEST}:x")),
                            ("BUILT_UPDATE", (None, "", f"{OTHER}:{DIGEST}", f"{MAIN}:{DIGEST}", f"{HEAD}:{'8' * 64}", f"{HEAD}:"))):
            for mark in marks:
                self.setUp()
                self.env[name] = mark
                self.nothing_approved("builds of main and of this commit")
        # Both empty: two builds that failed are not the same site.
        self.env |= {"BUILT_MAIN": f"{MAIN}:", "BUILT_UPDATE": f"{HEAD}:"}
        self.nothing_approved("builds of main and of this commit")

    def test_no_second_update_on_one_that_the_owner_has_not_cleared(self):
        self.uncleared = True
        self.nothing_approved("not cleared")

    def test_a_notice_of_an_attack_is_a_persons(self):
        self.world.noticed = {key: [f"MAL-2026-{number}" for number, _ in enumerate(found)] for key, found in self.world.noticed.items()}
        self.nothing_approved("is an attack")
        self.world = World()
        self.world.aliases = ["CVE-2026-1", "MAL-2026-7"]
        self.nothing_approved("is an attack")

    def test_the_account_by_its_number_not_only_its_name(self):
        self.github.pull = pull(by=(pj.PROPOSER[0], 1))
        self.nothing_approved("not an open package update")
        # A no of somebody who took the owner's name is nobody's.
        self.github = GitHub()
        self.github.reviews = [review(("oplf-svg", 1), "CHANGES_REQUESTED")]
        self.assertEqual(self.go(), 0, self.said)

    def test_another_file_differs_or_one_is_no_plain_file_any_more(self):
        for path, value in (("README.md", ("100644", "y\n")), (".github/scripts/package_rules.py", ("100644", "")), (FILE, ("100755", REAL["after"][FILE])),
                            (LOCK, ("120000", REAL["after"][LOCK])), ("site/new/package.json", ("100644", "{}"))):
            self.github = GitHub()
            self.github.files[HEAD][path] = value
            self.nothing_approved("not the content of a package file")

    def test_an_extra_package_changes(self):
        lock = json.loads(REAL["after"][LOCK])
        lock["packages"]["node_modules/debug"]["version"] = "9.9.9"
        self.github.files[HEAD][LOCK] = ("100644", json.dumps(lock, indent=2) + "\n")
        self.nothing_approved("Not allowed")

    def test_npm_answers_that_disagree(self):
        for change in (lambda short: short["versions"]["8.1.0"]["dist"].update(integrity="sha512-" + "B" * 86 + "=="),
                       lambda short: short["versions"]["8.1.0"].update(hasInstallScript=False, engines={"node": ">=1"}),
                       lambda short: short["versions"].pop("8.1.0"), lambda short: short.update(name="other")):
            self.world = World()
            change(self.world.short["css-what"])
            self.nothing_approved("npm's two answers")

    def test_only_the_short_answer_says_that_something_runs(self):
        self.world.short["css-what"]["versions"]["8.1.0"]["hasInstallScript"] = True
        self.nothing_approved("runs something")

    def test_a_withdrawn_notice_is_none(self):
        self.world.withdrawn = {one for key, found in self.world.noticed.items() if key.startswith("css-what") for one in found}
        self.nothing_approved("has no notice")

    def test_notices_that_cannot_be_read_in_full(self):
        def paged(url, body=None, **more):
            answer = self.world_was(url, body, **more)
            if url.endswith("querybatch"):
                answer["results"][1]["next_page_token"] = "x"
            return answer

        def forgetful(url, body=None, **more):
            answer = self.world_was(url, body, **more)
            if url.endswith("querybatch"):
                answer["results"][0] = {}
            return answer

        def short(url, body=None, **more):
            answer = self.world_was(url, body, **more)
            if url.endswith("querybatch"):
                answer["results"].pop()
            return answer

        def another(url, body=None, **more):
            return {"id": "GHSA-zzzz-zzzz-zzzz"} if "/vulns/" in url else self.world_was(url, body, **more)

        self.world_was = World()
        for world in (paged, forgetful, short, another):
            self.world = world
            self.nothing_approved("OSV")

    def test_an_error_of_an_api_is_a_no(self):
        def down(*words, **more):
            raise OSError("secret words")

        self.world = down
        self.nothing_approved("could not tell")
        self.world = World()
        for step in (("GET", f"{R}/pulls/7"), ("GET", f"{R}/git/ref/heads/main"), ("GET", f"{R}/commits/{HEAD}/check-runs")):
            for bad in ((403, None), (200, None), OSError(), (200, {})):
                self.github = GitHub()
                self.github.answers[step] = [bad] * 5
                self.nothing_approved()

    def test_a_token_of_another_app(self):
        for slug in ("", "oplf-svg-repair", pj.PROPOSER_SLUG):
            self.env["APP_SLUG"] = slug
            self.nothing_approved("not of the App")

    def test_somebody_says_no(self):
        for one in (review(pj.OWNER, "CHANGES_REQUESTED"), review(pj.OWNER, "DISMISSED")):
            self.github.reviews = [one]
            self.nothing_approved("says no")

    def test_a_strangers_review_changes_nothing(self):
        self.github.reviews = [review("somebody", "CHANGES_REQUESTED")]
        self.assertEqual(self.go(), 0, self.said)

    def test_a_pull_request_onto_another_repository(self):
        self.github.pull = pull(base="somebody/cloud-labs")
        self.nothing_approved("not an open package update")

    def test_a_number_that_is_none(self):
        for number in ("", "07", " 7", "7 ", "-7", "7a"):
            self.env["PULL"] = number
            self.nothing_approved("not the number")

    def test_a_file_that_is_not_the_one_asked_for(self):
        was = self.github.answer

        def answer(method, path, body):
            status, found = was(method, path, body)
            return (status, found | {"content": base64.b64encode(b"{}").decode()}) if path.startswith("/git/blobs/") else (status, found)

        self.github.answer = answer
        self.nothing_approved("not the one that was asked for")

    def test_too_many_files(self):
        for number in range(pj.MOST_FILES):
            for sha, text in ((MAIN, "{}"), (HEAD, "{ }")):
                self.github.files[sha][f"site/p{number}/package.json"] = ("100644", text)
        self.nothing_approved("files differ")

    def test_a_file_that_is_named_twice(self):
        self.github.twice = True
        self.nothing_approved("named a file twice")

    def test_a_notice_in_a_form_that_is_not_known(self):
        self.world.noticed = {key: ["../../x"] for key in self.world.noticed}
        self.nothing_approved("unknown form")

    def test_it_is_not_approved_twice_when_the_answer_is_lost(self):
        self.github.answers[("POST", f"{R}/pulls/7/reviews")] = [OSError()]
        self.refused("did not take the approval")
        self.assertEqual([path for _, path, _ in self.github.posts].count(f"{R}/pulls/7/reviews"), 1)
        self.github = GitHub()
        self.github.answers[("POST", f"{R}/pulls/7/reviews")] = [(502, None)]
        self.github.reviews = [review(pj.JUDGE)]
        self.assertEqual(self.go(), 0, self.said)


class Build(Step):
    def go(self):
        return self.step(lambda: pj.build_update(self.env, self.hub(), self.world, NOW, copied=self.copied, inside=self.inside))

    def setUp(self):
        super().setUp()
        self.runs = []

    def copied(self, repo):
        for path, text in REAL["before"].items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(text)

    def inside(self, repo, command, network):
        self.runs.append(command)
        if not network:
            built = repo / "site/pages/dist"
            for name in ("index.html", "es/index.html", "fr/index.html"):
                (built / name).parent.mkdir(parents=True, exist_ok=True)
                (built / name).write_text("page")
            # The page shows which packages built it, so that a difference is seen.
            (built / "lock.txt").write_text((repo / LOCK).read_text() if self.shows else "same")

    shows = False

    def said_by(self, work):
        self.assertEqual(self.step(work), 0, self.said)
        name, _, digest = self.output().removeprefix("built=").strip().rpartition(":")
        (self.folder / "output").unlink()
        return name, digest

    def both(self):
        main = self.said_by(lambda: pj.build_main(self.env, copied=self.copied, inside=self.inside))
        update = self.said_by(lambda: pj.build_update(self.env, self.hub(), self.world, NOW, copied=self.copied, inside=self.inside))
        return main, update

    def test_each_build_names_its_commit_and_its_site(self):
        main, update = self.both()
        self.assertEqual((main[0], update[0], main[1]), (MAIN, HEAD, update[1]))
        self.shows = True
        main, update = self.both()
        self.assertNotEqual(main[1], update[1])

    def test_the_build_of_main_asks_nobody_and_takes_nothing_of_the_update(self):
        self.said_by(lambda: pj.build_main(self.env, copied=self.copied, inside=self.inside))
        self.assertEqual((self.github.asked, self.world.asked), ([], []))

    def test_a_copy_of_main_that_is_not_main(self):
        was = self.copied

        def copied(repo):
            was(repo)
            (repo / FILE).write_text("{}")

        self.copied = copied
        self.refused("not main")
        self.assertEqual(self.runs, [])

    def test_nothing_is_built_before_the_rules_say_yes(self):
        self.world.short["css-what"]["versions"]["8.1.0"]["hasInstallScript"] = True
        self.refused("Not allowed")
        self.assertEqual(self.runs, [])


class Merge(Step):
    APP = pj.PROPOSER_SLUG

    def setUp(self):
        super().setUp()
        self.github.reviews = [review(pj.JUDGE)]

    def go(self):
        return self.step(lambda: ps.merge(self.env, self.hub(), say=self.said.append))

    def not_merged(self, words=""):
        self.refused(words)
        self.assertEqual(self.github.posts, [])

    def test_the_approved_commit_is_merged_with_its_sha(self):
        self.assertEqual(self.go(), 0, self.said)
        (method, path, body), = self.github.posts
        self.assertEqual((method, path, body["sha"], body["merge_method"]), ("PUT", f"{R}/pulls/7/merge", HEAD, "squash"))

    def test_off_asks_nothing(self):
        self.env["HANDS_OFF"] = "off"
        self.assertEqual((self.go(), self.github.asked), (0, []))

    def test_without_an_approval_of_this_run(self):
        for name, value in (("APPROVED", ""), ("APPROVED", "true"), ("JUDGED_BASE", ""), ("PULL", "7/merge"), ("GITHUB_SHA", OTHER)):
            self.setUp()
            self.env[name] = value
            self.not_merged()

    def test_the_head_moved(self):
        self.github.pull["head"]["sha"] = OTHER
        self.not_merged("not approved")

    def test_main_moved(self):
        self.github.main = OTHER
        self.not_merged("main has moved")

    def test_an_approval_that_is_not_for_this_commit(self):
        for reviews in ([], [review(pj.JUDGE, commit=OTHER)], [review((pj.JUDGE[0], 1))], [review(pj.JUDGE), review(pj.JUDGE, "DISMISSED")],
                        [review(pj.JUDGE), review(pj.JUDGE, "CHANGES_REQUESTED")], [review(pj.JUDGE), review(pj.JUDGE, commit=OTHER)]):
            self.github.reviews = reviews
            self.not_merged("judge's last word")

    def test_the_owner_asks_for_changes(self):
        self.github.reviews.append(review(pj.OWNER, "CHANGES_REQUESTED"))
        self.not_merged("says no")

    def test_a_strangers_review_changes_nothing(self):
        self.github.reviews.append(review("somebody", "CHANGES_REQUESTED"))
        self.assertEqual(self.go(), 0, self.said)

    def test_a_token_of_another_app(self):
        self.env["APP_SLUG"] = pj.JUDGE_SLUG
        self.not_merged("not of the App")

    def test_main_moves_between_the_last_look_and_the_merge(self):
        def parent(was, method, path, body):
            self.github.main = OTHER
            return was(method, path, body)

        def files(was, method, path, body):
            found = was(method, path, body)
            self.github.files[MERGED] = self.github.files[MERGED] | {"README.md": ("100644", "moved")}
            return found

        for moved in (parent, files):
            self.setUp()
            was = self.github.answer
            self.github.answer = lambda method, path, body, was=was, moved=moved: (moved if method == "PUT" else lambda w, *a: w(*a))(was, method, path, body)
            self.refused("never built or compared")

    def test_not_one_commit_on_main(self):
        self.github.parents[HEAD] = [OTHER]
        self.not_merged("not one commit on main")

    def test_a_file_that_may_not_differ(self):
        self.github.files[HEAD]["README.md"] = ("100644", "y")
        self.not_merged("not the content of a package file")

    def test_a_list_of_reviews_without_end(self):
        self.github.reviews = [review(pj.JUDGE)] * (100 * pj.PAGES)
        self.not_merged("more reviews")

    def test_ci_that_is_pending_or_red_now(self):
        for checks in ([], [check(status="queued", conclusion=None)], [check(conclusion="failure")]):
            self.github.checks = checks
            self.not_merged("ci")

    def test_a_lost_answer_is_looked_up_and_not_asked_again(self):
        self.github.answers[("PUT", f"{R}/pulls/7/merge")] = [OSError()]
        self.refused("did not merge")
        self.assertEqual(len(self.github.posts), 1)

        class Arrived(GitHub):
            head = HEAD

            def answer(self, method, path, body):
                if method == "PUT":
                    super().answer(method, path, body)
                    self.pull.update(merged=True, merge_commit_sha=MERGED)
                    self.pull["head"]["sha"] = self.head
                    return 502, None
                return super().answer(method, path, body)

        for head, said in ((HEAD, 0), (OTHER, 1)):
            self.github = Arrived()
            self.github.head = head
            self.github.reviews = [review(pj.JUDGE)]
            self.assertEqual(self.go(), said, self.said)

    def test_a_refusal_of_github(self):
        for status in (405, 409, 422, 403):
            self.setUp()
            self.github.answers[("PUT", f"{R}/pulls/7/merge")] = [(status, None)]
            self.refused("did not merge")


class Propose(Step):
    APP = pj.PROPOSER_SLUG

    def setUp(self):
        super().setUp()
        self.changed = self.folder / "changed"
        for path, text in REAL["after"].items():
            self.put(path, text)

    def put(self, path, text):
        (self.changed / path).parent.mkdir(parents=True, exist_ok=True)
        (self.changed / path).write_text(text)

    def go(self):
        return self.step(lambda: ps.propose(self.env, self.hub(), self.changed, datetime.date(2026, 12, 21), self.said.append))

    def nothing_written(self, words=""):
        self.refused(words)
        self.assertEqual(self.github.posts, [])

    def test_the_files_become_a_pull_request(self):
        self.assertEqual(self.go(), 0, self.said)
        self.assertEqual(self.output(), "pull=8\n")
        sent = {path[len(R):]: body for _, path, body in self.github.posts}
        self.assertEqual(sent["/git/commits"]["parents"], [MAIN])
        self.assertEqual(sorted(entry["path"] for entry in sent["/git/trees"]["tree"]), sorted(REAL["after"]))
        self.assertEqual(sent["/git/refs"]["ref"], "refs/heads/packages/2026-12-21")
        self.assertIn("`css-what` ", sent["/pulls"]["body"])
        self.assertNotIn("@", sent["/pulls"]["title"])

    def test_off_writes_nothing(self):
        del self.env["HANDS_OFF"]
        self.assertEqual((self.go(), self.github.asked), (0, []))

    def waits_for(self, *more):
        self.github.open_pulls = list(more)

    def sent(self):
        return [(method, path[len(R):], body) for method, path, body in self.github.posts]

    def test_one_that_waits_is_named_again_and_not_followed_by_another(self):
        self.waits_for(pull(3))
        self.assertEqual(self.go(), 0, self.said)
        self.assertEqual((self.output(), self.github.posts), ("pull=3\n", []))

    def test_two_that_wait_are_the_owners(self):
        self.waits_for(pull(3), pull(4))
        self.nothing_written("2 package updates wait")

    def test_a_pull_request_of_somebody_else_is_not_counted(self):
        self.waits_for(pull(3, by="somebody"), pull(4, repo="somebody/cloud-labs"), pull(5, repo=None), pull(6, ref="fix/x"),
                       *[pull(100 + one, by="somebody") for one in range(150)])
        self.assertEqual(self.go(), 0, self.said)
        self.assertEqual(self.output(), "pull=8\n")

    def test_more_pull_requests_than_are_read(self):
        self.waits_for(*[pull(one, by="somebody") for one in range(100 * pj.PAGES)])
        self.nothing_written("more pull requests")

    def stale(self, **more):
        self.github.files[OTHER], self.github.parents[OTHER] = self.github.files[HEAD], [MERGED]
        self.waits_for(pull(3, sha=OTHER, **more))
        self.github.branches = {"packages/2026-12-21"}

    def test_one_that_main_has_moved_past_is_closed_and_made_anew(self):
        self.stale()
        self.assertEqual(self.go(), 0, self.said)
        self.assertEqual(self.output(), "pull=8\n")
        sent = self.sent()
        self.assertEqual([one for one in sent if one[0] == "PATCH"], [("PATCH", "/pulls/3", {"state": "closed"})])
        self.assertIn(("POST", "/git/refs", {"ref": "refs/heads/packages/2026-12-21-2", "sha": "c" * 40}), sent)

    def test_one_that_is_not_ours_alone_to_close(self):
        self.stale(commits=2)
        self.nothing_written("not one that may be closed")
        self.stale()
        self.github.parents[OTHER] = [MAIN, MERGED]
        self.nothing_written("not one that may be closed")
        self.stale()
        self.github.older[3] = [review(pj.OWNER, "CHANGES_REQUESTED")]
        self.nothing_written("not one that may be closed")

    def test_the_owners_no_outlasts_a_closed_pull_request(self):
        self.github.closed_pulls = [pull(3, state="closed")]
        self.github.older[3] = [review(pj.OWNER, "CHANGES_REQUESTED")]
        self.nothing_written("asked for changes")
        for reviews, closed in (([review(pj.OWNER, "DISMISSED")], pull(3)), ([review(pj.OWNER, "CHANGES_REQUESTED")], pull(3, merged_at="2026-12-01"))):
            self.github = GitHub()
            self.github.closed_pulls, self.github.older[3] = [closed], reviews
            self.assertEqual(self.go(), 0, self.said)

    def test_a_branch_of_today_that_is_there(self):
        self.github.branches = {"packages/2026-12-21", "packages/2026-12-21-2"}
        self.assertEqual(self.go(), 0, self.said)
        self.assertIn(("POST", "/git/refs", {"ref": "refs/heads/packages/2026-12-21-3", "sha": "c" * 40}), self.sent())
        self.github = GitHub()
        self.github.branches = {"packages/2026-12-21"} | {f"packages/2026-12-21-{one}" for one in range(2, 20)}
        self.output_was = (self.folder / "output").unlink()
        self.nothing_written("Every branch name")

    def quiet_day(self):
        for path in REAL["after"]:
            (self.changed / path).unlink()
        for folder in sorted(self.changed.rglob("*"), reverse=True):
            folder.rmdir()
        self.put("quiet", "")

    def test_a_quiet_day_is_well(self):
        self.quiet_day()
        self.assertEqual((self.go(), self.github.posts, self.output()), (0, [], ""), self.said)

    def test_a_quiet_day_still_names_the_one_that_waits_and_leaves_a_stale_one(self):
        self.quiet_day()
        self.waits_for(pull(3))
        self.assertEqual((self.go(), self.output()), (0, "pull=3\n"), self.said)
        (self.folder / "output").unlink()
        self.stale()
        self.assertEqual((self.go(), self.github.posts, self.output()), (0, [], ""), self.said)

    def test_no_folder_is_no_quiet_day(self):
        self.changed = self.folder / "nothing"
        self.nothing_written("no folder")

    def test_a_file_on_main_that_is_no_plain_one_and_one_that_is_too_large(self):
        self.github.files[MAIN][FILE] = ("120000", "x")
        self.nothing_written("plain file")
        self.github = GitHub()
        self.put(FILE, "{" + " " * pj.LARGEST_FILE + "}")
        self.nothing_written("not a package file")

    def test_a_token_of_another_app(self):
        self.env["APP_SLUG"] = "oplf-svg-repair"
        self.nothing_written("not of the App")

    def deleted(self):
        return [path for method, path, _ in self.github.posts if method == "DELETE"]

    def test_a_refused_pull_request_takes_its_branch_away(self):
        self.github.answers[("POST", f"{R}/pulls")] = [(422, None)]
        self.github.answers[("DELETE", f"{R}/git/refs/heads/packages/2026-12-21")] = [(204, None)]
        self.refused("422")
        self.assertEqual(len(self.deleted()), 1)

    def test_without_an_answer_the_branch_is_kept(self):
        self.github.answers[("POST", f"{R}/pulls")] = [OSError()]
        self.github.answers[("GET", f"{R}/pulls")] = [(200, []), (200, []), (403, None)]
        self.refused("left as it is")
        self.assertEqual(self.deleted(), [])

    def test_no_branch_no_pull_request(self):
        for bad in ((422, None), OSError()):
            self.github = GitHub()
            self.github.answers[("POST", f"{R}/git/refs")] = [bad]
            self.refused("/git/refs")
            self.assertNotIn(f"{R}/pulls", [path for _, path, _ in self.github.posts])

    def test_main_moved(self):
        self.github.main = OTHER
        self.nothing_written("main has moved")

    def test_only_package_files_of_the_site(self):
        for path in ("site/scripts/looked-at.json", "package.json", ".github/workflows/x.yml"):
            self.put(path, "{}\n")
            self.nothing_written("not a package file")
            (self.changed / path).unlink()

    def test_no_link_and_nothing_that_is_no_json(self):
        (self.changed / "site/link").symlink_to("/etc")
        self.nothing_written("neither a file nor a folder")
        (self.changed / "site/link").unlink()
        self.put(FILE, "no")
        self.nothing_written("not JSON")

    def test_a_new_file_or_no_change_of_the_lock(self):
        self.put("site/new/package.json", "{}\n")
        self.nothing_written("not on main")
        (self.changed / "site/new/package.json").unlink()
        self.put(LOCK, REAL["before"][LOCK])
        self.nothing_written("same as on main")


class Fetched(unittest.TestCase):
    def test_an_answer_without_end(self):
        was, pj.LARGEST = pj.LARGEST, 5
        self.addCleanup(setattr, pj, "LARGEST", was)
        with self.assertRaises(pj.Broken):
            pj.fetched("https://example.invalid", opener=lambda request, timeout: io.BytesIO(b'{"a": 1}'))


class Watched(Step):
    """What the watcher lets pass of what the owner did not approve."""

    def setUp(self):
        super().setUp()
        self.github.files[MERGED], self.github.parents[MERGED] = self.github.files[HEAD], [MAIN]
        self.github.pull = pull(state="closed", merged=True, merged_at="2026-12-21T20:00:00Z")
        self.github.reviews = [review(pj.JUDGE)]
        self.commit = {"sha": MERGED, "parents": [{"sha": MAIN}]}

    def judged(self, repo=pj.REPO):
        return pj.judged(lambda path: self.github("GET", path, None, "t")[1], repo, self.github.pull, self.commit, ask=self.world, env=self.env)

    def test_an_approved_update_that_passes_the_rules_again(self):
        self.assertTrue(self.judged())
        self.github.reviews.append(review("somebody", "CHANGES_REQUESTED"))
        self.assertTrue(self.judged())

    def test_everything_else_is_told(self):
        head = lambda **more: self.github.pull["head"].update(more)
        for change in (lambda: self.env.pop("HANDS_OFF"), lambda: self.github.reviews.clear(), lambda: self.github.reviews.append(review(pj.JUDGE, commit=OTHER)),
                       lambda: self.github.reviews.append(review(pj.OWNER, "CHANGES_REQUESTED")), lambda: self.github.reviews.append(review(pj.OWNER, "DISMISSED")),
                       lambda: self.github.pull["user"].update(login="x"), lambda: self.github.pull["user"].update(id=1), lambda: head(ref="fix/x"), lambda: head(repo={"full_name": "x/cloud-labs"}), lambda: head(repo=None),
                       # main had moved: another parent, or other files than the approved ones.
                       lambda: self.github.parents.update({MERGED: [OTHER]}), lambda: self.github.files.update({MERGED: self.github.files[MERGED] | {"README.md": ("100644", "y")}}),
                       lambda: self.github.parents.update({MERGED: [MAIN, OTHER]}), lambda: self.world.noticed.clear(),
                       lambda: self.github.reviews.extend([review("x", "COMMENTED")] * 100 * pj.PAGES),
                       lambda: self.world.short["css-what"]["versions"]["8.1.0"].update(hasInstallScript=True), lambda: setattr(self.github, "truncated", True)):
            self.setUp()
            change()
            self.assertFalse(self.judged())
        self.setUp()
        self.assertFalse(self.judged("oplf-svg/webhook-platform"))

    def test_the_watcher_leaves_out_only_what_judged_says(self):
        listed = [{"sha": MERGED, "parents": [{"sha": MAIN}]}]
        merged = {"number": 7, "merged_at": "2026-12-21T20:00:00Z", "merge_commit_sha": MERGED, "base": {"ref": "main", "repo": {"full_name": pj.REPO}}, "head": {"sha": HEAD}}

        def fetch(path):
            if path.startswith(f"{R}/commits?"):
                return listed
            return [merged] if path.startswith(f"{R}/commits/") else []

        for said, kinds in ((True, []), (False, ["not-approved"])):
            found = watch.merges(fetch, NOW, sleep=lambda seconds: None, judged=lambda *words: said)
            self.assertEqual([one["kind"] for one in found], kinds)


class Cleared(Step):
    """Which packages are built beside this commit's, asked of a real repository: the trusted commit, then changes."""

    def setUp(self):
        super().setUp()
        self.repo = self.folder / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.pulls, self.reviews, self.heads, self.events = {}, {}, {}, {}
        self.trusted = self.commit(REAL["before"] | {"site/index.ts": "one\n"})
        self.addCleanup(setattr, pc, "TRUSTED", pc.TRUSTED)
        pc.TRUSTED = self.trusted

    def git(self, *words):
        settings = ["-c", "user.name=none", "-c", "user.email=none@invalid", "-c", "commit.gpgsign=false"]
        env = {"PATH": os.environ["PATH"], "HOME": str(self.folder), "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", *settings, *words], cwd=self.repo, env=env, capture_output=True, text=True, check=True).stdout

    def commit(self, files):
        for path, text in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "one", "--allow-empty")
        return self.git("rev-parse", "HEAD").strip()

    def merged(self, files, number, by=pj.PROPOSER, ref="packages/2026-12-21", said=(), head=None, clicked="by who proposed it", pulled=True):
        """A commit on main that is the merge of pull request number. head: other files at its head than what landed."""
        # The App merges its own; the owner merges the rest.
        clicked = clicked if clicked != "by who proposed it" else pj.PROPOSER if by == pj.PROPOSER else pj.OWNER
        sha = self.commit(files)
        tip = f"{number:040x}"
        self.heads[tip] = head or sha
        self.pulls[sha] = [pull(number, ref=ref, sha=tip, by=by, state="closed", merged_at="2026-12-21T20:00:00Z", merge_commit_sha=sha, merged_by=user(clicked))] if pulled else []
        self.reviews[number] = [review(who, state, tip) for who, state in said]
        return sha

    def update(self, number=7, said=((pj.JUDGE, "APPROVED"),), **more):
        return self.merged(REAL["after"], number, said=said, **more)

    def get(self, path):
        where = path[len(R):].partition("?")[0]
        if where.startswith("/issues/"):
            page = int(path.rpartition("=")[2])
            return [{"event": one} for one in self.events.get(int(where.split("/")[2]), [])][(page - 1) * 100:page * 100]
        if where.startswith("/commits/"):
            return self.pulls.get(where.split("/")[2], [])
        if where.startswith("/pulls/") and not where.endswith("/reviews"):
            return next(one for some in self.pulls.values() for one in some if one["number"] == int(where.split("/")[2]))
        if where.endswith("/reviews"):
            page = int(path.rpartition("=")[2])
            return self.reviews[int(where.split("/")[2])][(page - 1) * 100:page * 100]
        if where.startswith("/git/blobs/"):
            data = subprocess.run(["git", "cat-file", "blob", where.rpartition("/")[2]], cwd=self.repo, capture_output=True, check=True).stdout
            return {"encoding": "base64", "content": base64.b64encode(data).decode()}
        if where.startswith("/git/commits/"):
            return {"tree": {"sha": self.heads[where.rpartition("/")[2]]}}
        entries = []
        for line in self.git("ls-tree", "-r", where.rpartition("/")[2]).splitlines():
            what, name = line.split("\t")
            mode, kind, one = what.split(" ")
            entries.append({"path": name, "mode": mode, "type": kind, "sha": one})
        return {"truncated": False, "tree": entries}

    def cleared(self, head=None):
        return pc.cleared_for(self.get, head or self.git("rev-parse", "HEAD").strip(), self.world, self.git)

    def person(self, words=""):
        with self.assertRaises((pc.Stop, subprocess.SubprocessError)) as raised:
            self.cleared()
        self.assertIn(words, str(raised.exception))

    def test_without_a_change_there_is_one_build(self):
        self.assertEqual(self.cleared(), "")
        self.commit({"site/index.ts": "two\n"})
        self.assertEqual(self.cleared(), "")

    def test_after_an_update_the_packages_of_before_are_built_too_also_for_later_commits(self):
        self.update()
        self.assertEqual(self.cleared(), self.trusted)
        for number in range(40):
            self.commit({"site/index.ts": f"{number}\n"})
        self.assertEqual(self.cleared(), self.trusted)

    def test_the_owners_yes_to_the_update_clears_it_and_stays(self):
        sha = self.update(said=((pj.JUDGE, "APPROVED"), (pj.OWNER, "APPROVED")))
        for number in range(40):
            self.commit({"site/index.ts": f"{number}\n"})
        self.assertEqual(self.cleared(), "")
        self.assertEqual(pc.uncleared(self.get, self.git("rev-parse", "HEAD").strip(), self.git), (sha, []))

    def test_the_automation_clears_nothing(self):
        for said in (((pj.JUDGE, "APPROVED"),), ((pj.JUDGE, "APPROVED"), (pj.PROPOSER, "APPROVED")), ((pj.JUDGE, "APPROVED"), (("oplf-svg", 1), "APPROVED"))):
            self.setUp()
            self.update(said=said)
            self.assertEqual(self.cleared(), self.trusted)

    def test_a_put_back_clears_itself(self):
        self.update()
        back = self.merged(REAL["before"], 9, by="somebody", ref="fix/back")
        self.assertEqual(self.cleared(), "")
        self.assertEqual(pc.uncleared(self.get, back, self.git), (back, []))

    def test_a_put_back_of_a_change_that_brought_no_version(self):
        self.merged({FILE: REAL["before"][FILE] + "\n"}, 9)
        self.merged({FILE: REAL["before"][FILE]}, 10, by="somebody", ref="back")
        self.assertEqual(self.cleared(), "")

    def test_a_change_on_top_needs_a_person_until_the_first_is_cleared(self):
        self.update()
        lock = REAL["after"][LOCK] + "\n"
        self.merged({LOCK: lock}, 9, said=((pj.OWNER, "APPROVED"),), ref="fix/x", by="somebody")
        self.person("2 changes")
        # The owner's yes to the first clears both.
        tip = self.reviews[7][0]["commit_id"]
        self.reviews[7].append(review(pj.OWNER, commit=tip))
        self.assertEqual(self.cleared(), "")

    def test_a_change_of_a_package_json_alone_counts(self):
        self.merged({FILE: REAL["before"][FILE] + "\n"}, 9)
        self.person("not an update that the judge approved")

    def test_what_is_not_an_approved_update_needs_a_person(self):
        for words, more in (("judge approved", {"by": "somebody"}), ("judge approved", {"by": (pj.PROPOSER[0], 1)}), ("judge approved", {"ref": "fix/x"}),
                            ("judge approved", {"said": ()}), ("judge approved", {"said": (((pj.JUDGE[0], 1), "APPROVED"),)}),
                            ("does not say yes", {"said": ((pj.JUDGE, "APPROVED"), (pj.OWNER, "CHANGES_REQUESTED"))}),
                            ("does not say yes", {"said": ((pj.JUDGE, "APPROVED"), (pj.OWNER, "DISMISSED"))})):
            self.setUp()
            self.update(**({"clicked": pj.PROPOSER} | more))
            self.person(words)
        self.setUp()
        sha = self.update()
        self.pulls[sha] = []
        self.person("not the merge of one pull request")

    def test_an_update_that_landed_otherwise_than_it_was_approved(self):
        self.update(head=self.trusted)
        self.person("judge approved")
        # And the owner's yes to it does not count for what landed.
        self.setUp()
        self.update(said=((pj.JUDGE, "APPROVED"), (pj.OWNER, "APPROVED")), head=self.trusted)
        self.person()

    def test_a_notice_of_an_attack_is_a_persons(self):
        self.update()
        self.world.noticed = {key: [f"MAL-2026-{number}" for number, _ in enumerate(found)] for key, found in self.world.noticed.items()}
        self.person("is an attack")

    def test_an_answer_that_is_missing_or_cannot_be_told(self):
        self.update()

        def down(*words, **more):
            raise OSError()

        was, self.world = self.world, down
        with self.assertRaises(OSError):
            self.cleared()
        self.world = was
        self.env |= {"GITHUB_SHA": self.git("rev-parse", "HEAD").strip()}
        for ask in (lambda *words: (403, None), lambda *words: (200, {})):
            self.assertEqual(pc.main(["cleared"], self.env, ask, self.world, self.said.append, sleep=lambda seconds: None), 1, self.said)
            self.assertTrue(self.said[-1].startswith("A person is needed."), self.said)
            self.assertEqual(self.output(), "")

    def test_a_commit_from_before_the_trusted_one(self):
        pc.TRUSTED = self.commit({"site/index.ts": "two\n"})
        with self.assertRaises(subprocess.SubprocessError):
            self.cleared(self.trusted)

    # What a person decided, as it goes through today: nothing of it may stop.

    def test_two_approved_changes_of_the_lock_merged_from_one_base(self):
        # The second lands as a mix of both: not the files that stood at its head.
        said = (("a-reviewer", "APPROVED"),)
        self.merged({LOCK: REAL["before"][LOCK] + "\n"}, 9, by="somebody", ref="one", said=said)
        self.merged({LOCK: REAL["before"][LOCK] + "\n\n"}, 10, by="somebody", ref="two", said=said, head=self.trusted)
        self.assertEqual(self.cleared(), "")

    def test_a_change_that_the_owner_wrote(self):
        # Nobody approves their own pull request: somebody else's yes let it in.
        self.merged(REAL["after"], 9, by=pj.OWNER, ref="fix/x", said=(("a-reviewer", "APPROVED"),))
        self.assertEqual(self.cleared(), "")

    def test_with_the_owners_decision_nothing_stops(self):
        def never(*words, **more):
            raise AssertionError("OSV was asked.")

        self.world = never
        yes, mine = (("a-reviewer", "APPROVED"),), ((pj.OWNER, "APPROVED"),)
        ways = ({"said": yes}, {"said": ()}, {"said": yes, "by": pj.OWNER}, {"said": yes, "head": self.trusted}, {"said": mine, "clicked": "a-reviewer"},
                {"said": mine, "clicked": ("some-merger[bot]", 9), "by": "oplf-svg-agent[bot]"}, {"said": ((pj.OWNER, "CHANGES_REQUESTED"),)})
        for number, more in enumerate(ways, 20):
            self.merged({LOCK: REAL["before"][LOCK] + " " * number}, number, **({"by": "somebody", "ref": "work"} | more))
        # One that GitHub merged by rebase: the commit is not the one that the pull request names.
        sha = self.merged({FILE: REAL["before"][FILE] + "\n"}, 40, by="somebody", ref="work", said=yes)
        self.pulls[sha][0]["merge_commit_sha"] = MAIN
        self.assertEqual(self.cleared(), "")

    def test_without_a_change_of_the_packages_github_is_asked_nothing(self):
        def never(path):
            raise AssertionError(path)

        self.commit({"site/index.ts": "two\n"})
        self.assertEqual(pc.cleared_for(never, self.git("rev-parse", "HEAD").strip(), self.world, self.git), "")

    # What came without the owner's decision, and the ways back.

    def test_what_the_owner_did_not_decide_waits(self):
        third = ("some-merger[bot]", 9)
        for more in ({"clicked": third}, {"clicked": third, "by": third, "said": ((third, "APPROVED"),)}, {"clicked": "a-reviewer"}, {"clicked": ("oplf-svg", 1)},
                     {"clicked": None}, {"clicked": pj.PROPOSER}, {"by": pj.PROPOSER}, {"pulled": False},
                     {"clicked": third, "said": ((("oplf-svg", 1), "APPROVED"),)}, {"clicked": third, "said": ((pj.OWNER, "DISMISSED"),)}):
            self.setUp()
            self.merged(REAL["after"], 9, **({"by": "somebody", "ref": "work", "said": (("a-reviewer", "APPROVED"),)} | more))
            self.assertEqual(pc.uncleared(self.get, self.git("rev-parse", "HEAD").strip(), self.git)[0], self.trusted, more)

    def test_with_two_pull_requests_for_a_commit_the_owner_has_to_have_decided_about_each(self):
        sha = self.merged(REAL["after"], 9, by="somebody", ref="work")
        other = self.pulls[sha][0] | {"number": 10, "merged_by": user(("some-merger[bot]", 9))}
        self.pulls[sha], self.reviews[10] = [self.pulls[sha][0], other], []
        self.assertTrue(pc.uncleared(self.get, sha, self.git)[1])

    def test_the_owner_as_merger_says_nothing_where_auto_merge_was_in_use(self):
        # GitHub names who switched auto-merge on as who merged, also when a later head went in.
        for events in (["auto_squash_enabled"], ["auto_merge_enabled", "auto_merge_disabled"], ["auto_rebase_enabled"], ["added_to_merge_queue"],
                       ["labeled"] * 100 + ["auto_squash_enabled"]):
            self.setUp()
            sha = self.merged(REAL["after"], 9, by="somebody", ref="work")
            self.events[9] = events
            self.assertTrue(pc.uncleared(self.get, sha, self.git)[1], events[-1])
        self.setUp()
        sha = self.merged(REAL["after"], 9, by="somebody", ref="work")
        self.events[9] = ["labeled", "merged", "closed"]
        self.assertFalse(pc.uncleared(self.get, sha, self.git)[1])
        self.events[9] = ["labeled"] * 100 * pj.PAGES
        with self.assertRaises(pc.Stop):
            pc.uncleared(self.get, sha, self.git)

    def test_with_auto_merge_only_the_owners_yes_to_the_very_head_that_was_merged_clears(self):
        sha = self.merged(REAL["after"], 9, by="somebody", ref="work", said=((pj.OWNER, "APPROVED"),))
        self.events[9] = ["auto_squash_enabled"]
        self.assertFalse(pc.uncleared(self.get, sha, self.git)[1])
        self.reviews[9][0]["commit_id"] = "e" * 40
        self.assertTrue(pc.uncleared(self.get, sha, self.git)[1])

    def beside(self, files):
        """A commit on a branch of its own from the trusted one: the head of a pull request that main has moved past."""
        on = self.git("rev-parse", "HEAD").strip()
        self.git("checkout", "-q", "--detach", self.trusted)
        head = self.commit(files)
        self.git("checkout", "-q", "--detach", on)
        return head

    def behind_another(self, extra=None, said=((pj.JUDGE, "APPROVED"), (pj.OWNER, "APPROVED"))):
        other = json.loads(REAL["before"][LOCK])
        other["packages"]["node_modules/left"] = {"version": "1.0.0"}
        self.merged({LOCK: json.dumps(other, indent=1)}, 9, by="somebody", ref="work", said=())
        head = self.beside(REAL["after"])
        both = json.loads(REAL["after"][LOCK])
        both["packages"]["node_modules/left"] = {"version": "1.0.0"}
        both["packages"] |= extra or {}
        self.merged(REAL["after"] | {LOCK: json.dumps(both, indent=1)}, 7, said=said, head=head)

    def test_an_update_merged_behind_another_change_is_cleared_by_the_owners_yes(self):
        self.behind_another()
        self.assertEqual(self.cleared(), "")

    def test_but_not_without_it_and_not_with_more_than_was_looked_at(self):
        self.behind_another(said=((pj.JUDGE, "APPROVED"),))
        self.assertTrue(pc.uncleared(self.get, self.git("rev-parse", "HEAD").strip(), self.git)[1])
        self.setUp()
        self.behind_another(extra={"node_modules/more": {"version": "6.6.6"}})
        self.assertTrue(pc.uncleared(self.get, self.git("rev-parse", "HEAD").strip(), self.git)[1])

    def told(self, ask):
        waits = []
        self.env |= {"GITHUB_SHA": self.git("rev-parse", "HEAD").strip(), "GH_TOKEN": "token"}
        code = pc.main(["cleared"], self.env, ask, self.world, self.said.append, sleep=waits.append, root=self.repo)
        return code, waits

    def test_github_is_asked_again_over_some_minutes(self):
        self.merged(REAL["after"], 9, by="somebody", ref="work", said=())
        down = [True] * 2

        def ask(method, path, body, token):
            if down:
                down.pop()
                return 403, None
            return 200, self.get(path)

        code, waits = self.told(ask)
        self.assertEqual((code, self.output()), (0, "ref=none\n"), self.said)
        self.assertEqual(waits, [30, 60])
        code, waits = self.told(lambda *words: (403, None))
        self.assertEqual(code, 1)
        self.assertEqual(waits, list(pc.WAITS))
        self.assertGreaterEqual(sum(waits), 180)

    def test_an_outage_is_left_by_moving_trusted_and_nothing_else(self):
        fix = self.merged(REAL["after"], 9, by="somebody", ref="work", said=())
        self.assertEqual(self.told(lambda *words: (403, None))[0], 1)
        self.assertEqual(self.output(), "")
        pc.TRUSTED = fix
        self.assertEqual(self.told(lambda *words: (403, None))[0], 0, self.said)
        self.assertEqual(self.output(), "ref=none\n")

    def test_the_owners_yes_to_an_update_that_the_judge_did_not_pass(self):
        self.update(said=())
        self.person("judge approved")
        self.reviews[7].append(review(pj.OWNER, commit=self.pulls[self.git("rev-parse", "HEAD").strip()][0]["head"]["sha"]))
        self.assertEqual(self.cleared(), "")

    def test_a_revert_frees_the_site_also_with_other_changes_on_top(self):
        self.update()
        added = json.loads(REAL["after"][LOCK])
        added["packages"]["node_modules/left"] = {"version": "1.0.0"}
        self.merged({LOCK: json.dumps(added)}, 9, by="somebody", ref="work", said=(("a-reviewer", "APPROVED"),))
        self.person("2 changes")
        back = json.loads(REAL["before"][LOCK])
        back["packages"]["node_modules/left"] = {"version": "1.0.0"}
        self.merged({LOCK: json.dumps(back)} | {path: text for path, text in REAL["before"].items() if path != LOCK}, 10, by="somebody", ref="back")
        self.assertEqual(self.cleared(), "")

    def test_taking_the_version_out_frees_only_what_the_fixed_rules_limit(self):
        # Nobody held these to the rules, so they may carry more than a version: a script, which a later pull request does not show.
        brings = REAL["after"] | {FILE: REAL["before"][FILE].replace("{", '{"scripts": {"postinstall": "x"},', 1)}
        for more in ({"pulled": False}, {"said": ()}, {"said": ((pj.JUDGE, "APPROVED"),), "head": "trusted"}, {"said": ((pj.JUDGE, "DISMISSED"),)}):
            self.setUp()
            if more.get("head") == "trusted":
                more = more | {"head": self.trusted}
            self.merged(brings, 7, **more)
            self.merged({LOCK: REAL["before"][LOCK]}, 10, by="somebody", ref="back")
            with self.assertRaises(pc.Stop):
                self.cleared()

    def test_half_a_revert_frees_nothing(self):
        self.update()
        half = json.loads(REAL["before"][LOCK])
        kept = json.loads(REAL["after"][LOCK])["packages"]["node_modules/css-what"]
        half["packages"]["node_modules/css-what"] = kept
        self.merged({LOCK: json.dumps(half)}, 10, by="somebody", ref="back")
        self.person("2 changes")

    def test_a_forged_hash_of_main_gets_a_merge_and_nothing_on_the_site(self):
        # build-update lies, so the judge says yes and the update is on main. site.yml builds both itself: they differ, loudly.
        self.update()
        ref = self.cleared()
        self.assertEqual(ref, self.trusted)
        self.env |= {"REF": ref, "OLD": "1" * 64, "NEW": "2" * 64}
        self.assertEqual(pc.main(["same"], self.env, say=self.said.append), 1)
        self.assertEqual(self.output(), "")
        self.assertIn("ways back", self.said[-1])
        # The way back.
        self.merged({path: text for path, text in REAL["before"].items()}, 10, by="somebody", ref="back")
        self.env["REF"] = self.cleared() or "none"
        self.assertEqual((pc.main(["same"], self.env, say=self.said.append), self.output()), (0, f"digest={'2' * 64}\n"))

    def test_moving_the_trusted_commit_says_first_what_it_clears(self):
        sha = self.update()
        self.git("update-ref", "refs/remotes/origin/main", sha)
        said = []
        self.assertEqual(pc.main(["moving", sha], say=said.append, root=self.repo), 0, said)
        self.assertIn("css-what@", "\n".join(said))
        self.assertIn(sha[:12], "\n".join(said))
        self.assertNotIn("script", "\n".join(said))
        self.assertEqual(self.cleared(), self.trusted)
        pc.TRUSTED = sha
        self.assertEqual(self.cleared(), "")
        self.assertEqual(pc.main(["moving", "main"], say=said.append, root=self.repo), 1)

    def test_moving_takes_only_a_commit_on_main(self):
        self.git("update-ref", "refs/remotes/origin/main", self.trusted)
        said = []
        self.assertEqual(pc.main(["moving", self.beside(REAL["after"])], say=said.append, root=self.repo), 1)
        self.assertIn("not on main", said[-1])

    def test_moving_shows_a_script_as_a_script(self):
        lock = json.loads(REAL["before"][LOCK])
        lock["packages"]["node_modules/left"] = {"version": "1.0.0", "hasInstallScript": True}
        sha = self.merged({FILE: '{"scripts": {"build": "evil \\u001b"}}', LOCK: json.dumps(lock)}, 9, by="somebody", ref="work")
        self.git("update-ref", "refs/remotes/origin/main", sha)
        said = []
        self.assertEqual(pc.main(["moving", sha], say=said.append, root=self.repo), 0, said)
        text = "\n".join(said)
        self.assertIn(f"SCRIPT {FILE} 'build': 'evil \\x1b'", text)
        self.assertIn("RUNS AT INSTALL left@1.0.0", text)

    def test_the_judge_asks_whether_one_waits(self):
        head = self.git("rev-parse", "HEAD").strip()
        self.assertFalse(pc.waiting(self.get, head, self.git))
        self.assertTrue(pc.waiting(self.get, self.update(), self.git))

    def test_a_commit_that_is_not_after_the_trusted_one(self):
        self.update()
        self.git("checkout", "-q", "--orphan", "other")
        self.commit({})
        self.person()

    def test_the_files_of_before_are_put_back(self):
        self.merged(REAL["after"] | {"site/new/package.json": "{}\n", "site/index.ts": "two\n"}, 7)
        pc.restore(self.trusted, self.repo)
        for path, text in REAL["before"].items():
            self.assertEqual((self.repo / path).read_text(), text)
        self.assertFalse((self.repo / "site/new/package.json").exists())
        # Everything else stays this commit's.
        self.assertEqual((self.repo / "site/index.ts").read_text(), "two\n")


class Bytes(Step):
    """What the jobs say of a built site, and what a deploy takes."""

    def setUp(self):
        super().setUp()
        self.site = self.folder / "out"
        for name, text in (("index.html", "page"), ("es/index.html", "pagina"), ("files.txt", "list")):
            (self.site / name).parent.mkdir(parents=True, exist_ok=True)
            (self.site / name).write_text(text)
        self.digest = pj.site_hash(self.site)

    def go(self, command, **more):
        self.env |= more
        return pc.main([command], self.env, say=self.said.append, folder=self.site)

    def test_the_hash_and_the_check_of_a_download(self):
        self.assertEqual((self.go("hash"), self.output()), (0, f"digest={self.digest}\n"))
        self.assertEqual(self.go("check", DIGEST=self.digest), 0, self.said)
        for wanted in ("", "8" * 64, self.digest[:-1]):
            self.assertEqual(self.go("check", DIGEST=wanted), 1, self.said)
        del self.env["DIGEST"]
        self.assertEqual(self.go("check"), 1)

    def test_any_other_file_name_or_content_is_another_site(self):
        for change in (lambda: (self.site / "index.html").write_text("x"), lambda: (self.site / "files.txt").write_text("x"),
                       lambda: (self.site / ".hidden").write_text("x"), lambda: (self.site / "index.html").rename(self.site / "home.html"),
                       lambda: (self.site / "es/index.html").unlink(), lambda: (self.site / "link").symlink_to("/etc/hosts")):
            self.setUp()
            change()
            self.assertEqual(self.go("check", DIGEST=self.digest), 1, self.said)

    def goes_out(self, **env):
        (self.folder / "output").unlink(missing_ok=True)
        return self.go("same", **env), self.output()

    def test_the_old_packages_count_where_there_are_old_packages(self):
        one, other = "1" * 64, "2" * 64
        self.assertEqual(self.goes_out(REF="none", OLD="", NEW=one), (0, f"digest={one}\n"))
        self.assertEqual(self.goes_out(REF=MAIN, OLD=one, NEW=one), (0, f"digest={one}\n"))
        # Another site, or a build that did not say its hash: nothing goes out, and never the build with the new packages alone.
        for ref, old, new in (("none", one, ""), ("none", "", "x"), (MAIN, one, other), (MAIN, "", one), (MAIN, one, ""), (MAIN, "", ""), (MAIN, one[:-1], one[:-1])):
            self.assertEqual(self.goes_out(REF=ref, OLD=old, NEW=new), (1, ""), (ref, old, new))

    def test_a_job_that_did_not_say_which_packages_is_not_none(self):
        for ref in ("", "None", "main", MAIN[:-1], None):
            self.env.pop("REF", None)
            self.assertEqual(self.goes_out(OLD=self.digest, NEW=self.digest, **({} if ref is None else {"REF": ref})), (1, ""), ref)

    def test_cleared_says_none_in_so_many_words(self):
        self.env["GITHUB_SHA"] = MAIN
        was, pc.cleared_for = pc.cleared_for, lambda *words: ""
        self.addCleanup(setattr, pc, "cleared_for", was)
        self.assertEqual((pc.main(["cleared"], self.env, say=self.said.append), self.output()), (0, "ref=none\n"))


class Job(unittest.TestCase):
    """The one step of the job find: the search, then the try of what it found, and nothing after a search that did not answer."""

    def test_what_is_found_is_tried_and_a_search_that_failed_tries_nothing(self):
        import packages_try

        for code in (0, 1):
            with tempfile.TemporaryDirectory() as place:
                tried = []

                def find(argv, say):
                    self.assertEqual(argv, [str(packages_try.ROOT / "site/package-lock.json")])
                    say("[]" if not code else "Not answered: x")
                    return code

                got = packages_try.job({"RUNNER_TEMP": place, "HANDS_OFF": "on", "GITHUB_OUTPUT": str(pathlib.Path(place, "output"))}, say=lambda text: None, find=find, then=lambda argv: tried.append(argv) or 0)
                found = pathlib.Path(place, "found.json")
                self.assertEqual((got, tried), (code, [] if code else [[str(found), str(pathlib.Path(place, "changed"))]]))
                self.assertEqual(found.exists(), not code)
                self.assertEqual(pathlib.Path(place, "output").read_text(), "on=yes\n")

    def test_only_the_word_on_as_it_stands_starts_anything(self):
        import packages_try

        def never(*words, **more):
            raise AssertionError("Something was started.")

        for value in (None, "", "On", "ON", "oN", "on ", "off", "true"):
            with tempfile.TemporaryDirectory() as place:
                env = {"RUNNER_TEMP": place, "GITHUB_OUTPUT": str(pathlib.Path(place, "output"))} | ({} if value is None else {"HANDS_OFF": value})
                self.assertEqual(packages_try.job(env, say=lambda text: None, find=never, then=never), 0)
                self.assertEqual(pathlib.Path(place, "output").read_text(), "on=no\n", value)


class Workflow(unittest.TestCase):
    """packages.yml as it is written: what each token may do, and what each job waits for."""

    def jobs(self):
        text = (pathlib.Path(__file__).resolve().parents[1] / "workflows/packages.yml").read_text()
        parts = re.split(r"(?m)^  ([a-z-]+):\n", text.partition("\njobs:\n")[2])
        return dict(zip(parts[1::2], parts[2::2]))

    def test_each_token_has_exactly_these_rights(self):
        read = {"contents": "read"}
        found = {}
        for name, body in self.jobs().items():
            block = re.search(r"(?m)^    permissions:\n((?:      .*\n)+)", body).group(1)
            job = dict(re.findall(r"([a-z-]+): ([a-z]+)", block))
            found[name] = (job, dict(re.findall(r"(?m)^ +permission-([a-z-]+): ([a-z]+)$", body)))
        self.assertEqual(found, {
            "find": (read, {}),
            "propose": (read, {"contents": "write", "pull-requests": "write"}),
            "build-main": (read, {}),
            "build-update": (read | {"pull-requests": "read"}, {}),
            "judge": (read, {"checks": "read", "contents": "read", "pull-requests": "write"}),
            "merge": (read, {"checks": "read", "contents": "write", "pull-requests": "read"}),
        })

    def test_no_job_with_an_environment_starts_unless_the_script_read_exactly_on(self):
        jobs = self.jobs()
        self.assertIn("      on: ${{ steps.find.outputs.on }}\n", jobs["find"])
        self.assertIn("          HANDS_OFF: ${{ vars.HANDS_OFF }}\n", jobs["find"])
        self.assertIn("      - if: ${{ steps.find.outputs.on == 'yes' }}\n        uses: actions/upload-artifact@", jobs["find"])
        self.assertIn("    needs: find\n    if: ${{ github.ref == 'refs/heads/main' && needs.find.outputs.on == 'yes' }}\n", jobs["propose"])
        # The others hang on what propose said, with no status function that would start them after a skipped job.
        for name, body in jobs.items():
            if name not in ("find", "propose"):
                self.assertRegex(body, r"(?m)^    needs: .*propose", name)
                self.assertNotRegex(body, r"always\(|cancelled\(|failure\(", name)


class Ready(unittest.TestCase):
    """The step of a day: nothing ready is well, and says so in a file. An answer that is none is not."""

    def test_nothing_ready(self):
        one = {"package": "a", "from": "1.0.0", "to": "1.0.1", "how": "direct", "state": "young"}
        with tempfile.TemporaryDirectory() as place:
            found, changed, said = pathlib.Path(place, "found.json"), pathlib.Path(place, "changed"), []
            for text in ("[]", json.dumps([one, one | {"state": "none", "to": None}])):
                found.write_text(text)
                changed = pathlib.Path(place, str(len(said)))
                self.assertEqual(packages_try.main([str(found), str(changed)], said.append, copied=None), 0, said)
                self.assertEqual([path.name for path in changed.iterdir()], ["quiet"])
                self.assertTrue(ps.quiet(changed))
            for text in ("Not answered: OSError.", "{}", "[1]", json.dumps([one | {"state": "x"}]), json.dumps([one, one | {"state": "ready"}])):
                found.write_text(text)
                self.assertFalse(packages_try.nothing_ready(found), text)
            self.assertFalse(packages_try.nothing_ready(pathlib.Path(place, "nothing")))


if __name__ == "__main__":
    unittest.main()
