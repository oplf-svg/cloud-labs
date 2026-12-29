"""The update of 21 December 2026 comes out as a person made it, and what is not allowed leaves the files as they were."""

import copy
import json
import pathlib
import tempfile
import unittest
import unittest.mock

import packages_apply
from package_rules import Broken
from test_package_rules import FILE, LOCK, NOW, REAL
from test_packages_find import CSS, SEMVER

PAGES = {"pages": {"dependencies": {"left-pad": "1.0.0"}}}


class Apply(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site = pathlib.Path(folder.name)
        self.registry, self.notices = copy.deepcopy(REAL["registry"]), copy.deepcopy(REAL["notices"])
        lock = json.loads(REAL["before"][LOCK])
        lock["packages"] |= PAGES
        # Every package.json that the lock names, as the lock repeats it.
        for name in packages_apply.ours(lock):
            place = name.removesuffix("package.json").rstrip("/")
            (self.site / name).parent.mkdir(parents=True, exist_ok=True)
            kept = {key: value for key, value in lock["packages"][place].items() if key in packages_apply.VERSIONS}
            (self.site / name).write_text(REAL["before"][FILE] if name == "package.json" else packages_apply.written(kept))
        (self.site / "package-lock.json").write_text(packages_apply.written(lock))
        self.before = self.files()

    def files(self):
        return {str(path.relative_to(self.site)): path.read_text() for path in self.site.rglob("*.json")}

    def apply(self, updates, install=lambda site: None, now=NOW):
        return packages_apply.apply(self.site, updates, self.registry.__getitem__, lambda name, version: self.notices.get(f"{name} {version}", []), now, install)

    def refused(self, updates, words, **more):
        with self.assertRaisesRegex(Broken, words):
            self.apply(updates, **more)
        self.assertEqual(self.files(), self.before)

    def test_the_real_update_comes_out_as_the_person_made_it(self):
        self.assertEqual(self.apply([CSS, SEMVER]), [])
        self.assertEqual(json.loads((self.site / "package-lock.json").read_text()), json.loads(REAL["after"][LOCK]) | {"packages": json.loads(REAL["after"][LOCK])["packages"] | PAGES})
        after = json.loads((self.site / "package.json").read_text())
        self.assertEqual(after.pop("overrides"), {"css-what@7.0.0": "8.1.0", "semver@7.7.4": "7.8.6"})
        self.assertEqual(after, {key: value for key, value in json.loads(REAL["after"][FILE]).items() if key != "overrides"})
        self.assertEqual({name for name, text in self.files().items() if text != self.before[name]}, {"package.json", "package-lock.json"})

    def test_a_broken_rule_puts_everything_back(self):
        self.notices["css-what 8.1.0"] = ["GHSA-new"]
        self.assertIn("css-what 8.1.0: it has a notice itself.", self.apply([CSS]))
        self.assertEqual(self.files(), self.before)

    def test_a_new_command_waits_for_a_person_although_the_lock_does_not_show_it(self):
        self.registry["css-what"]["versions"]["8.1.0"]["bin"] = {"tsc": "x.js"}
        self.assertEqual(len(self.apply([CSS])), 1)
        self.assertEqual(self.files(), self.before)

    def test_npm_has_to_find_nothing_more_to_change(self):
        def more(site):
            lock = json.loads((site / "package-lock.json").read_text())
            lock["packages"]["node_modules/new"] = {"version": "1.0.0"}
            (site / "package-lock.json").write_text(json.dumps(lock))
        self.refused([CSS], "more than these updates", install=more)

        def fails(site):
            raise Broken("npm could not write the lock.")
        self.refused([CSS], "could not write", install=fails)

    def test_whatever_goes_wrong_puts_everything_back(self):
        # npm may hang, not be there, or be stopped by a person.
        for problem in (OSError, TimeoutError, ValueError, KeyboardInterrupt):
            def fails(site, problem=problem):
                raise problem
            with self.subTest(problem=problem.__name__):
                with self.assertRaises(problem):
                    self.apply([CSS], install=fails)
                self.assertEqual(self.files(), self.before)

    def test_npm_may_not_touch_a_file_that_is_not_part_of_the_update(self):
        def other(site):
            path = site / "pages/package.json"
            path.write_text(packages_apply.written(json.loads(path.read_text()) | {"scripts": {"postinstall": "x"}}))
        self.assertTrue(self.apply([CSS], install=other))
        self.assertEqual(self.files(), self.before)

    def test_what_is_not_ready_is_left_alone(self):
        self.refused([CSS | {"state": "young"}, SEMVER | {"to": None, "state": "none"}], "No update is ready")
        self.assertEqual(self.apply([CSS | {"state": "young"}, SEMVER]), [])
        self.assertEqual(json.loads((self.site / "package.json").read_text())["overrides"], {"semver@7.7.4": "7.8.6"})

    def test_a_strange_answer_is_refused(self):
        for updates, words in (
            ("text", "form"), ([], "No update"), ([CSS | {"more": 1}], "form"), ([["css-what"]], "form"), ([CSS | {"to": 8}], "form"), ([CSS | {"how": "force"}], "form"),
            ([CSS | {"package": "../css-what"}], "form"), ([CSS | {"to": "latest"}], "three numbers"), ([CSS | {"to": "8.1.0 || *"}], "three numbers"),
            ([CSS | {"to": "7.0.0"}], "newer"), ([CSS | {"to": "6.0.0"}], "newer"), ([CSS | {"from": "7.0.1"}], "does not have"), ([CSS | {"package": "left-pad"}], "does not have"),
            ([CSS, CSS], "twice"), ([CSS | {"to": "8.9.9"}], "npm does not have"), ([CSS | {"how": "direct"}], "no file of ours"),
        ):
            with self.subTest(updates=updates):
                self.refused(updates, words)

    def test_too_many_wait_for_a_person(self):
        with unittest.mock.patch.object(packages_apply, "MOST", 1):
            self.refused([CSS, SEMVER], "too many")

    def test_an_override_that_is_there_is_changed_and_another_one_is_not(self):
        for there, after in (({"css-what": "7.0.0"}, {"css-what": "8.1.0"}), ({"css-what@7.0.0": "7.0.0"}, {"css-what@7.0.0": "8.1.0"}),
                             ({"css-what-more": "7.0.0"}, {"css-what-more": "7.0.0", "css-what@7.0.0": "8.1.0"})):
            files = {"package.json": {"overrides": dict(there)}}
            packages_apply.change(files, CSS)
            self.assertEqual(files["package.json"]["overrides"], after)
        for there in ({"css-what": "6.0.0"}, {"css-what": {"nth-check": "1.0.0"}}):
            with self.subTest(there=there), self.assertRaisesRegex(Broken, "something else"):
                packages_apply.change({"package.json": {"overrides": there}}, CSS)

    def test_a_direct_update_goes_where_the_version_stands_and_into_the_lock(self):
        one = CSS | {"how": "direct"}
        files = {"package.json": {"devDependencies": {"css-what": "7.0.0"}}, "pages/package.json": {"dependencies": {"css-what": "6.0.0"}}}
        packages_apply.change(files, one)
        self.assertEqual(files, {"package.json": {"devDependencies": {"css-what": "8.1.0"}}, "pages/package.json": {"dependencies": {"css-what": "6.0.0"}}})
        lock = {"packages": {"": {"devDependencies": {"css-what": "7.0.0"}}, "node_modules/css-what": {"version": "7.0.0"}, "node_modules/x/node_modules/css-what": {"version": "6.0.0"}}}
        packages_apply.moved(lock, [one], self.registry.__getitem__)
        self.assertEqual(lock["packages"][""]["devDependencies"], {"css-what": "8.1.0"})
        self.assertEqual([lock["packages"][place]["version"] for place in ("node_modules/css-what", "node_modules/x/node_modules/css-what")], ["8.1.0", "6.0.0"])

    def test_the_words_of_npm_replace_the_old_ones(self):
        dist = {"tarball": "t", "integrity": "i"}
        known = {"versions": {"2.0.0": {"dist": dist, "funding": "https://a.example", "dependencies": {"b": "1", "c": "1"}, "optionalDependencies": {"c": "1"}}}}
        lock = {"packages": {"node_modules/a": {"version": "1.0.0", "license": "MIT", "dev": True, "dependencies": {"b": "0"}}}}
        packages_apply.moved(lock, [{"package": "a", "from": "1.0.0", "to": "2.0.0", "how": "override"}], lambda name: known)
        self.assertEqual(lock["packages"]["node_modules/a"], {"version": "2.0.0", "resolved": "t", "integrity": "i", "dev": True, "funding": {"url": "https://a.example"}, "dependencies": {"b": "1"}, "optionalDependencies": {"c": "1"}})


class Run(unittest.TestCase):
    def test_no_answer_and_a_strange_file_are_no(self):
        with tempfile.TemporaryDirectory() as folder:
            site, updates = pathlib.Path(folder, "site"), pathlib.Path(folder, "found.json")
            site.mkdir()
            (site / "package.json").write_text(REAL["before"][FILE])
            (site / "package-lock.json").write_text(REAL["before"][LOCK])
            for text in ("", "null", "{", '[{"package": "a", "package": "b"}]', json.dumps([CSS])):
                updates.write_text(text)
                said = []

                def nobody(*_):
                    raise OSError("a secret address")
                self.assertEqual(packages_apply.main([str(site), str(updates)], get=nobody, now=NOW, install=lambda site: None, say=said.append), 2 if "css" in text else 1)
                self.assertRegex(said[0], r"\ANot applied: ")
                self.assertNotIn("secret", said[0])
            self.assertEqual((site / "package-lock.json").read_text(), REAL["before"][LOCK])
        self.assertEqual(packages_apply.main([], say=lambda line: None), 2)

    def test_npm_gets_no_key_and_runs_nothing_of_a_package(self):
        with unittest.mock.patch.dict("os.environ", {"GITHUB_TOKEN": "x", "NODE_OPTIONS": "x"}), unittest.mock.patch("subprocess.run") as run:
            run.return_value.returncode = 0
            packages_apply.npm(pathlib.Path("."))
            self.assertEqual(set(run.call_args.kwargs["env"]), {"PATH", "HOME", "npm_config_userconfig", "npm_config_cache"})
            for word in ("--package-lock-only", "--ignore-scripts", "--allow-git=none"):
                self.assertIn(word, run.call_args.args[0])
            run.return_value.returncode = 1
            with self.assertRaises(Broken):
                packages_apply.npm(pathlib.Path("."))


if __name__ == "__main__":
    unittest.main()
