"""The finder picks what a person picked on 21 December 2026, and never takes silence for good news."""

import copy
import datetime
import json
import pathlib
import tempfile
import unittest

import package_rules
import packages_find
from test_package_rules import LOCK, NOW, REAL

BEFORE = json.loads(REAL["before"][LOCK])
CSS = {"package": "css-what", "from": "7.0.0", "to": "8.1.0", "how": "override", "state": "ready"}
SEMVER = {"package": "semver", "from": "7.7.4", "to": "7.8.6", "how": "override", "state": "ready"}


class Find(unittest.TestCase):
    def setUp(self):
        self.lock, self.registry, self.notices = copy.deepcopy(BEFORE), copy.deepcopy(REAL["registry"]), copy.deepcopy(REAL["notices"])

    def find(self, now=NOW):
        noted = lambda name, version: self.notices[f"{name} {version}"]
        noticed = lambda packages: [(name, version) for name, version in packages if self.notices.get(f"{name} {version}")]
        return packages_find.find(self.lock, noticed, self.registry.__getitem__, noted, now)

    def test_it_picks_what_the_person_picked_and_the_rules_let_it_through(self):
        self.assertEqual(self.find(), [CSS, SEMVER])
        after = json.loads(REAL["after"][LOCK])["packages"]
        for one in self.find():
            self.assertIn(one["to"], {entry["version"] for place, entry in after.items() if package_rules.name_of(place) == one["package"]})
        self.assertEqual(package_rules.rules(REAL["before"], REAL["after"], REAL["registry"].__getitem__, lambda name, version: REAL["notices"].get(f"{name} {version}", []), NOW), [])

    def test_a_young_version_waits_and_no_other_is_taken_for_it(self):
        self.registry["css-what"]["versions"]["9.0.0"] = {}
        self.registry["css-what"]["time"] |= {"8.1.0": (NOW - datetime.timedelta(days=6, hours=23)).isoformat(), "9.0.0": "2020-01-01T00:00:00Z"}
        self.notices["css-what 9.0.0"] = []
        self.assertEqual(self.find()[0], CSS | {"state": "young"})
        self.registry["css-what"]["time"]["8.1.0"] = (NOW - datetime.timedelta(days=7)).isoformat()
        self.assertEqual(self.find()[0], CSS)

    def test_a_notice_that_nothing_ends(self):
        self.notices["css-what 8.1.0"] = ["GHSA-x"]
        self.assertEqual(self.find()[0], CSS | {"to": None, "state": "none"})

    def test_never_an_older_or_an_early_version(self):
        self.registry["css-what"]["versions"] |= {"6.0.0": {}, "8.0.1-beta.1": {}}
        self.notices |= {"css-what 6.0.0": [], "css-what 8.0.1-beta.1": []}
        self.assertEqual(self.find()[0], CSS)

    def test_numbers_are_compared_as_numbers(self):
        self.registry["css-what"]["versions"]["10.0.0"] = {}
        self.registry["css-what"]["time"]["10.0.0"] = "2020-01-01T00:00:00Z"
        self.notices["css-what 10.0.0"] = []
        self.assertEqual(self.find()[0], CSS)

    def test_what_we_ask_for_ourselves(self):
        self.lock["packages"][""].setdefault("devDependencies", {})["css-what"] = "7.0.0"
        self.assertEqual(self.find()[0], CSS | {"how": "direct"})
        # Ours is fine, and the one with the notice lies below another package.
        packages = self.lock["packages"]
        packages["node_modules/a/node_modules/css-what"] = packages["node_modules/css-what"]
        packages["node_modules/css-what"] = packages["node_modules/css-what"] | {"version": "8.1.0"}
        self.assertEqual(self.find()[0], CSS)

    def test_an_early_version_goes_to_a_person(self):
        self.lock["packages"]["node_modules/css-what"]["version"] = "7.0.0-rc.4"
        self.notices["css-what 7.0.0-rc.4"] = ["GHSA-x"]
        self.assertEqual(self.find()[0], CSS | {"from": "7.0.0-rc.4", "to": None, "state": "early"})

    def test_a_copy_under_another_name_and_a_link(self):
        packages = {"node_modules/b": {"name": "css-what", "version": "7.0.0"}, "node_modules/ours": {"link": True}}
        self.assertEqual(packages_find.locked({"packages": packages})[0], [("css-what", "7.0.0")])

    def test_an_answer_about_another_package(self):
        self.registry["css-what"]["name"] = "css-who"
        with self.assertRaises(package_rules.Broken):
            self.find()

    def test_a_lock_that_is_not_one(self):
        for packages in ({}, {"": {}}, {"node_modules/a": {}}, {"node_modules/a b": {"version": "1.0.0"}}, {"node_modules/a": {"version": "file:../x"}}, {"node_modules/a": {"version": "\uff17.0.0"}}):
            with self.subTest(packages), self.assertRaises(package_rules.Broken):
                packages_find.locked({"packages": packages})


class Asked(unittest.TestCase):
    """What goes to OSV and npm, and what is made of the answers."""

    def osv(self, notices, known="MAL-2025-1", drop=0, last=None):
        def get(url, body=None):
            self.sent.append((url, body))
            if body is None:
                return REAL["registry"][url.removeprefix(packages_find.NPM)]
            results = []
            for query in body["queries"]:
                name, version = query["package"]["name"], query["version"]
                ids = [known] if (name, version) == packages_find.KNOWN else notices.get(f"{name} {version}", [])
                results.append({"vulns": [{"id": one} for one in ids]} if ids else {})
            return {"results": results[drop:last]}
        self.sent = []
        return get

    def run_main(self, get, text=None):
        said = []
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder, "lock.json")
            path.write_text(text or REAL["before"][LOCK])
            return packages_find.main([str(path)], get, NOW, said.append), "\n".join(said)

    def test_the_whole_way(self):
        code, said = self.run_main(self.osv(REAL["notices"]))
        self.assertEqual((code, json.loads(said)), (0, [CSS, SEMVER]))
        self.assertTrue(all(url.startswith(("https://api.osv.dev/v1/querybatch", "https://registry.npmjs.org/")) for url, _ in self.sent))
        self.assertTrue(all(len(body["queries"]) <= packages_find.AT_ONCE + 1 for _, body in self.sent if body))

    def test_nothing_found_is_said_only_when_osv_knows_the_known_attack(self):
        self.assertEqual(self.run_main(self.osv({})), (0, "[]"))
        self.assertEqual(self.run_main(self.osv({}, known="GHSA-1"))[0], 1)
        self.assertEqual(self.run_main(self.osv({}, drop=1))[0], 1)
        self.assertEqual(self.run_main(self.osv({}, last=-1))[0], 1)

    def test_every_package_is_asked_about_also_past_the_first_five_hundred(self):
        packages = [(f"p{i}", "1.0.0") for i in range(1201)]
        self.assertEqual(packages_find.asked(packages, self.osv({"p1200 1.0.0": ["GHSA-1"]})), [("p1200", "1.0.0")])

    def test_an_answer_with_more_pages_is_a_notice(self):
        def get(url, body):
            return {"results": [{"vulns": [{"id": "MAL-1"}]}, {"next_page_token": "x"}]}
        self.assertEqual(packages_find.asked([("a", "1.0.0")], get), [("a", "1.0.0")])

    def test_what_goes_wrong_is_never_nothing_found_and_quotes_nothing(self):
        def broken(problem):
            def get(url, body=None):
                raise problem
            return get
        for problem in (OSError("secret"), ValueError("secret"), KeyError("secret"), TimeoutError("secret")):
            code, said = self.run_main(broken(problem))
            self.assertEqual(code, 1)
            self.assertNotIn("secret", said)
        self.assertEqual(self.run_main(self.osv({}), "[")[0], 1)
        self.assertEqual(self.run_main(lambda url, body=None: [])[0], 1)

    def test_an_answer_without_end(self):
        class Reply:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def read(self, most): return b" " * most
        largest, packages_find.LARGEST = packages_find.LARGEST, 10
        self.addCleanup(setattr, packages_find, "LARGEST", largest)
        with self.assertRaises(package_rules.Broken):
            packages_find.answer("https://x.test", opener=lambda *_, **__: Reply())


if __name__ == "__main__":
    unittest.main()
