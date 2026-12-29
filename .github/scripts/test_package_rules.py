"""The rules for a package update without a person: the real update of 21 December 2026 passes, and each way to misuse one is refused."""

import copy
import datetime
import json
import pathlib
import unittest

import package_rules

REAL = json.loads(pathlib.Path(__file__).with_name("package_rules_real.json").read_text())
NOW = datetime.datetime(2026, 12, 21, 20, 0, tzinfo=datetime.timezone.utc)
FILE, LOCK, WHAT, SEMVER = "site/package.json", "site/package-lock.json", "node_modules/css-what", "node_modules/semver"


class Update:
    """The real update, as objects that a test may change."""

    def __init__(self):
        real = copy.deepcopy(REAL)
        self.before, self.after = ({path: json.loads(text) for path, text in real[side].items()} for side in ("before", "after"))
        self.registry, self.notices = real["registry"], real["notices"]
        self.lock = self.after[LOCK]["packages"]
        self.notices[f"debug {self.lock['node_modules/debug']['version']}"] = []

    def add(self, place, version="1.0.0", days=100, **more):
        """A package that npm has, new in the lock."""
        name = place.rpartition("node_modules/")[2]
        dist = {"tarball": f"https://registry.npmjs.org/{name}/-/{name.rpartition('/')[2]}-{version}.tgz", "integrity": "sha512-" + "A" * 86 + "=="}
        document = self.registry.setdefault(name, {"name": name, "time": {}, "versions": {}})
        document["versions"][version] = {"dist": dist} | more
        document["time"][version] = (NOW - datetime.timedelta(days=days)).isoformat().replace("+00:00", "Z")
        self.notices.setdefault(f"{name} {version}", [])
        self.lock[place] = {"version": version, "resolved": dist["tarball"], "integrity": dist["integrity"]} | {key: value for key, value in more.items() if key != "scripts"}

    def broken(self, now=NOW):
        text = lambda files: {path: content if isinstance(content, str) else json.dumps(content) for path, content in files.items()}
        return package_rules.rules(text(self.before), text(self.after), self.registry.__getitem__, lambda name, version: self.notices[f"{name} {version}"], now)


class Rules(unittest.TestCase):
    def setUp(self):
        self.update = Update()

    def refused(self, words, now=NOW):
        broken = self.update.broken(now)
        self.assertTrue(any(words in one for one in broken), broken)

    def test_the_real_update_passes(self):
        self.assertEqual(self.update.broken(), [])

    def test_other_files(self):
        for path in ("site/scripts/looked-at.json", ".github/scripts/package_rules.py", "package.json", "site/../dns/package.json", "site/a/b/c/package.json", "site/package.json\n"):
            self.update = Update()
            self.update.before[path] = self.update.after[path] = {}
            self.refused("not the site's package files")

    def test_more_than_versions(self):
        for part in ({"scripts": {"build": "curl example.org"}}, {"workspaces": []}, {"type": "commonjs"}, {"bin": {"a": "b"}}, {"overrides": "x"}, {"exports": None}):
            self.update = Update()
            self.update.after[FILE].update(part)
            self.refused("more than versions differ")

    def test_a_new_or_lost_package_or_override(self):
        self.update.after[FILE]["devDependencies"]["left-pad"] = "1.3.0"
        self.refused("was added or taken away")
        self.update = Update()
        self.update.before[FILE]["overrides"] = {"debug": "4.4.3"}
        self.refused("an override was taken away")
        self.update = Update()
        del self.update.after[FILE]
        self.refused("is new or gone")

    def test_a_version_that_is_not_exact_or_not_npms(self):
        for version in ("^8.1.0", "*", "latest", "8.1.0-beta.1", "git+https://example.org/a.git", "npm:other@8.1.0", "file:../x", {"a": "8.1.0"}, None):
            self.update = Update()
            self.update.after[FILE]["overrides"]["css-what"] = version
            self.refused("not one exact version")

    def test_a_version_that_the_lock_does_not_bring(self):
        self.update.after[FILE]["overrides"]["debug"] = "4.4.2"
        self.refused("that the lock does not bring")

    def test_too_many_lines(self):
        self.update.after[FILE]["overrides"].update({f"p{n}": "1.0.0" for n in range(19)})
        self.refused("More than 20 lines")

    def test_a_package_without_a_notice(self):
        for side, version in (("before", "4.4.2"), ("after", "4.4.9")):
            self.update.lock = self.update.__dict__[side][LOCK]["packages"]
            self.update.add("node_modules/debug", version)
        self.refused("debug 4.4.9: the version before it has no notice")

    def test_a_package_that_comes_goes_or_moves(self):
        # Also as a path that npm might write to, and as a second copy that no longer counts as an update of the first.
        for place in ("node_modules/left-pad", "node_modules/css-select/node_modules/css-what", "../../../x/node_modules/css-what", "/etc/node_modules/css-what",
                      "site/../../.github/node_modules/css-what", "evilnode_modules/css-what"):
            with self.subTest(place=place):
                self.update = Update()
                self.update.add(place)
                self.refused("comes, goes or moves")
        for place in ("node_modules/debug", WHAT):
            self.update = Update()
            del self.update.lock[place]
            self.refused("comes, goes or moves")

    def known(self):
        return self.update.registry["css-what"]["versions"]["8.1.0"]

    def test_it_may_not_need_anything_new(self):
        for key in ("dependencies", "optionalDependencies", "peerDependencies"):
            self.update = Update()
            for entry in (self.update.lock[WHAT], self.known()):
                entry[key] = {"debug": "^4.0.0"}
            self.refused("needs something that the version before it did not")
            self.update.before[LOCK]["packages"][WHAT][key] = {"debug": "^3.0.0", "other": "1.0.0"}
            self.assertEqual(self.update.broken(), [])
            for wanted in ("git+https://example.org/a.git", "npm:other@1.0.0", "latest", "file:../x", "https://example.org/a.tgz", ""):
                self.update.lock[WHAT][key]["debug"] = self.known()[key]["debug"] = wanted
                self.refused("needs something that the version before it did not")

    def test_a_version_has_plain_digits(self):
        for version in ("\uff18.1.0", "8.1.\u0660"):
            with self.assertRaises(package_rules.Broken):
                package_rules.number(version)

    def test_only_the_lists_of_what_is_installed_may_differ(self):
        self.update.before[FILE]["peerDependencies"], self.update.after[FILE]["peerDependencies"] = {"css-what": "7.0.0"}, {"css-what": "8.1.0"}
        self.refused("more than versions differ")
        for key in ("dependencies", "devDependencies", "optionalDependencies"):
            for side in ("before", "after"):
                self.update = Update()
                self.update.before[FILE][key], self.update.after[FILE][key] = {}, {}
                getattr(self.update, side)[FILE][key]["css-what"] = "8.1.0"
                self.refused("a package was added or taken away")

    def test_a_range_says_a_version(self):
        for wanted in ("..", ".", "~", "x", " "):
            self.update = Update()
            for entry in (self.update.lock[WHAT], self.known(), self.update.before[LOCK]["packages"][WHAT]):
                entry["dependencies"] = {"debug": wanted}
            self.refused("needs something that the version before it did not")

    def test_what_it_says_of_itself_is_what_npm_says(self):
        for key, value in (("funding", {"url": "https://example.org"}), ("license", "x"), ("engines", {"node": "<1"})):
            self.update = Update()
            self.update.lock[WHAT][key] = value
            self.refused(f"its {key} is not what npm says")
            del self.update.lock[WHAT][key]
            self.refused(f"its {key} is not what npm says")
        self.update = Update()
        self.known()["funding"], self.update.lock[WHAT]["funding"] = "https://a.test", {"url": "https://a.test"}
        self.assertEqual(self.update.broken(), [])

    def test_the_order_counts_in_our_own_files(self):
        before, after = self.update.before[FILE], self.update.after[FILE]
        before["exports"], after["exports"] = {".": {"node": "./a.js", "default": "./b.js"}}, {".": {"default": "./b.js", "node": "./a.js"}}
        self.refused("more than versions differ")
        self.update = Update()
        before, after = self.update.before[FILE], self.update.after[FILE]
        before["overrides"] = {"debug": "4.4.3", "ms": "2.1.3"}
        after["overrides"] = {"ms": "2.1.3", "debug": "4.4.3"} | after["overrides"]
        self.refused("the order differs")
        self.update = Update()
        self.update.after[FILE] = dict(reversed(self.update.after[FILE].items()))
        self.refused("the order differs")

    def test_an_override_with_more_in_it_is_not_replaced(self):
        for was in ({"debug": "4.4.3"}, "^7.0.0", None, 7):
            self.update = Update()
            self.update.before[FILE]["overrides"] = {"css-what": was}
            self.refused("more than one exact version")
        self.update = Update()
        self.update.before[FILE]["overrides"] = {"css-what": "7.0.0"}
        self.assertEqual(self.update.broken(), [])

    def test_a_copy_under_another_name_keeps_its_notice(self):
        for side in (self.update.before, self.update.after):
            side[LOCK]["packages"]["node_modules/other-name"] = self.update.before[LOCK]["packages"][WHAT] | {"name": "css-what"}
        self.refused("a copy of it still has a notice")

    def test_what_npm_says_it_needs(self):
        for key in ("dependencies", "optionalDependencies", "peerDependencies"):
            self.update = Update()
            self.known()[key] = {"debug": "^4.0.0"}
            self.refused("what it needs is not what npm says")

    def test_more_than_its_version(self):
        for part in ({"bin": {"tsc": "x.js"}}, {"os": ["win32"]}, {"optional": True}, {"dev": True}, {"peer": True}, {"devOptional": True}, {"cpu": ["x64"]}, {"libc": ["musl"]}, {"hasInstallScript": True}, {"peerDependenciesMeta": {}}, {"deprecated": "x"}):
            self.update = Update()
            self.update.lock[WHAT].update(part)
            self.refused("css-what 8.1.0: more than its version differs")

    def test_what_npm_says_that_it_brings_stays_as_it_was(self):
        # The lock keeps the old words here, so it cannot show it.
        for key, value in (("bin", {"css-what": "other.js"}), ("os", ["linux"]), ("cpu", ["x64"]), ("libc", ["musl"]), ("peerDependenciesMeta", {"k": {"optional": True}})):
            for version in ("7.0.0", "8.1.0"):
                with self.subTest(key=key, version=version):
                    self.setUp()
                    self.update.registry["css-what"]["versions"][version][key] = value
                    self.refused("not what they were")
            self.setUp()
            for version in ("7.0.0", "8.1.0"):
                self.update.registry["css-what"]["versions"][version][key] = value
            self.assertEqual(self.update.broken(), [])
        self.setUp()
        del self.update.registry["css-what"]["versions"]["7.0.0"]
        self.refused("not what they were")

    def test_what_npm_would_hide(self):
        for part in ({"bundleDependencies": ["evil"]}, {"bundledDependencies": True}, {"_hasShrinkwrap": True}, {"gypfile": True}, {"deprecated": "hijacked"}):
            self.update = Update()
            self.known().update(part)
            self.refused("a person has to look at")

    def test_the_notice_has_to_end(self):
        old = self.update.before[LOCK]["packages"]
        for lock in (old, self.update.lock):
            lock["node_modules/css-select/node_modules/css-what"] = copy.deepcopy(old[WHAT])
        self.refused("css-what: a copy of it still has a notice")

    def test_no_word_about_notices_is_no_yes(self):
        for version in ("7.0.0", "8.1.0"):
            for answer in (None, {}, "", False):
                self.update = Update()
                self.update.notices[f"css-what {version}"] = answer
                self.refused("no answer about notices")

    def test_what_the_lock_says_that_we_ask_for(self):
        for wanted in ("https://example.org/e.tgz", "git+https://example.org/e.git", "99.0.0"):
            for name in ("evil", "typescript"):
                self.update = Update()
                self.update.lock[""].setdefault("devDependencies", {})[name] = wanted
                self.refused("our own files do not ask for")

    def test_our_own_files_may_ask_for_the_new_version(self):
        for key in ("dependencies", "devDependencies", "optionalDependencies"):
            self.update = Update()
            for files, version in ((self.update.before, "7.0.0"), (self.update.after, "8.1.0")):
                files[FILE].setdefault(key, {})["css-what"] = version
                files[LOCK]["packages"][""].setdefault(key, {})["css-what"] = version
            self.assertEqual(self.update.broken(), [])
            self.update.lock[""][key]["css-what"] = "8.0.0"
            self.refused("our own files do not ask for")

    def test_true_is_not_one(self):
        self.update.after[FILE]["private"] = 1
        self.refused("more than versions differ")
        self.update = Update()
        self.update.after[LOCK]["lockfileVersion"] = float(self.update.after[LOCK]["lockfileVersion"])
        self.refused("own settings differ")

    def test_npm_answers_of_another_package(self):
        self.update.registry["css-what"]["name"] = "other"
        self.refused("npm does not have it")
        self.update = Update()
        self.known()["dist"]["tarball"] = "https://example.org/css-what-8.1.0.tgz"
        self.refused("npm's own address")
        self.update = Update()
        self.known()["hasInstallScript"] = True
        self.refused("runs something when it is installed")
        self.update = Update()
        self.update.lock[WHAT]["integrity"] = self.known()["dist"]["integrity"] = "sha1-abc"
        self.refused("fingerprint")

    def test_versions_and_names_that_are_not_plain(self):
        self.update.lock[WHAT]["version"] = "8.1.0-beta.1"
        self.refused("not three numbers")
        for lock in (self.update.before[LOCK]["packages"], self.update.lock):
            lock["node_modules/Css What"] = lock.pop(WHAT)
        self.refused("not a plain package")

    def test_too_young(self):
        released = datetime.datetime.fromisoformat(REAL["registry"]["css-what"]["time"]["8.1.0"].replace("Z", "+00:00"))
        self.refused("css-what 8.1.0: it is less than 7 days old", released + datetime.timedelta(days=7, seconds=-1))
        self.assertEqual(self.update.broken(released + datetime.timedelta(days=7)), [])

    def test_not_the_lowest(self):
        self.update.notices["semver 7.8.5"] = []
        self.refused("semver 7.8.6: a lower version ends the notice too")
        self.update = Update()
        self.update.notices["semver 7.8.1"] = []
        self.refused("semver 7.8.6: a lower version ends the notice too")

    def test_older_or_with_a_notice_itself(self):
        self.update.notices["css-what 8.1.0"] = ["GHSA-2222-2222-2222"]
        self.refused("css-what 8.1.0: it has a notice itself")
        self.update = Update()
        self.update.before[LOCK]["packages"][WHAT]["version"] = "9.0.0"
        self.update.notices["css-what 9.0.0"] = ["GHSA-2222-2222-2222"]
        self.refused("it is not newer")

    def test_something_that_runs_at_installation(self):
        for script in ("preinstall", "install", "postinstall"):
            self.update = Update()
            self.update.registry["css-what"]["versions"]["8.1.0"]["scripts"] = {script: "node x"}
            self.refused("it runs something when it is installed")
        self.update = Update()
        self.update.lock[WHAT]["hasInstallScript"] = True
        self.refused("it runs something when it is installed")

    def test_another_source_or_fingerprint(self):
        for part, words in (({"resolved": "https://example.org/css-what-8.1.0.tgz"}, "npm's own address"), ({"resolved": "https://registry.npmjs.org/other/-/other-8.1.0.tgz"}, "npm's own address"),
                            ({"integrity": "sha512-" + "A" * 86 + "=="}, "fingerprint"), ({"integrity": "sha1-abc"}, "fingerprint"), ({"dependencies": {"evil": "1.0.0"}}, "not what npm says"),
                            ({"name": "other"}, "not a plain package"), ({"link": True}, "not a plain package"), ({"inBundle": True}, "not a plain package"), ({"scripts": {}}, "not a plain package"), ({"version": "8.1.1"}, "npm does not have it")):
            with self.subTest(part=part):
                self.update = Update()
                self.update.lock[WHAT].update(part)
                self.refused(words)

    def test_the_same_version_with_another_content(self):
        self.update.lock["node_modules/debug"]["integrity"] = "sha512-" + "A" * 86 + "=="
        self.refused("differs, and its version does not")

    def test_the_locks_own_settings_and_our_own_packages(self):
        self.update.after[LOCK]["lockfileVersion"] = 2
        self.refused("own settings differ")
        self.update = Update()
        self.update.lock[""]["workspaces"] = ["../x"]
        self.refused("One of our own packages")

    def test_nothing_new(self):
        self.update.after[LOCK] = self.update.before[LOCK]
        self.refused("No package has a new version")
        del self.update.after[LOCK]
        self.refused("or is gone")

    def test_what_cannot_be_read_is_a_no(self):
        for path, text in ((FILE, "{"), (FILE, "[]"), (LOCK, "{}"), (LOCK, '{"packages": []}'), (FILE, '{"overrides": {}, "overrides": {}}'), (LOCK, "[" * 100000)):
            self.update = Update()
            self.update.after[path] = text
            self.assertNotEqual(self.update.broken(), [], text[:40])
        self.update = Update()
        self.update.registry["css-what"] = {}
        self.refused("not of the form")

    def test_a_file_that_is_not_an_object(self):
        # The same in both, so that no line of it differs: the rest of the update would pass.
        for text in ("[]", '""', "[1]"):
            self.update = Update()
            self.update.before[FILE] = self.update.after[FILE] = text
            self.refused("A file is not an object")

    def test_nothing_is_not_null(self):
        for compare in (package_rules.same, package_rules.in_order):
            self.assertFalse(compare(package_rules.GONE, None))
            self.assertFalse(compare(None, package_rules.GONE))

    def test_a_package_that_moves_is_said_to_move(self):
        self.update.lock["node_modules/css-select/node_modules/css-what"] = self.update.lock.pop(WHAT)
        self.refused("comes, goes or moves")

    def test_the_lock_may_not_ask_for_less_than_before(self):
        for files in (self.update.before, self.update.after):
            files[LOCK]["packages"][""].setdefault("devDependencies", {})["kept"] = "1.0.0"
        self.assertEqual(self.update.broken(), [])
        del self.update.lock[""]["devDependencies"]["kept"]
        self.refused("our own files do not ask for")

    def test_a_name_that_stands_twice(self):
        # Two programs may read such a file differently: one the first, one the last.
        self.update.after[FILE] = json.dumps(self.update.after[FILE])[:-1] + ', "type": "module"}'
        self.refused("stands twice")

    def test_no_answer_is_no_yes(self):
        def fails(*_):
            raise OSError

        with self.assertRaises(OSError):
            package_rules.rules(REAL["before"], REAL["after"], REAL["registry"].__getitem__, fails, NOW)


if __name__ == "__main__":
    unittest.main()
