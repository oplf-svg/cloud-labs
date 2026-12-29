"""Two builds are the same only if every byte is, each is made where it can do no harm, and whatever goes wrong is never a yes."""

import os
import pathlib
import subprocess
import tempfile
import unittest

import packages_compare
import packages_try

SITE = {"index.html": "a", "es/index.html": "b", "fr/index.html": "c", "assets/x.js": "d"}


def put(folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


class Compare(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.one, self.other = (pathlib.Path(place.name, name) for name in ("one", "other"))
        put(self.one, SITE)
        put(self.other, SITE)
        self.said = []

    def compare(self):
        return packages_compare.main([str(self.one), str(self.other)], self.said.append)

    def test_the_same(self):
        self.assertEqual((self.compare(), self.said), (0, ["The same: 4 files."]))

    def test_every_difference_is_one(self):
        def swap(folder):
            (folder / "assets/x.js").unlink()
            (folder / "assets/x.js").mkdir()
        for change in (lambda f: (f / "assets/x.js").write_text("e"), lambda f: (f / "assets/x.js").unlink(), lambda f: (f / "new").write_text(""), lambda f: (f / "empty").mkdir(), swap):
            for turned in (False, True):
                with self.subTest(), tempfile.TemporaryDirectory() as place:
                    one, other = pathlib.Path(place, "1"), pathlib.Path(place, "2")
                    put(one, SITE)
                    put(other, SITE)
                    change(one if turned else other)
                    self.assertEqual(packages_compare.main([str(one), str(other)], self.said.append), 1)

    def test_a_list_of_its_own_does_not_help(self):
        put(self.one, {"files.txt": "x"})
        put(self.other, {"files.txt": "x", "index.html": "other"})
        self.assertEqual(self.compare(), 1)

    def test_what_is_no_plain_site_is_never_the_same(self):
        for change in (lambda f: (f / "link").symlink_to(self.one / "index.html"), lambda f: (f / "folder").symlink_to(self.one), lambda f: os.mkfifo(f / "pipe"),
                       lambda f: (f / "es/index.html").unlink(), lambda f: (f / "index.html").write_text("")):
            with self.subTest(), tempfile.TemporaryDirectory() as place:
                other = pathlib.Path(place, "2")
                put(other, SITE)
                change(other)
                for pair in ((self.one, other), (other, self.one)):
                    self.assertEqual(packages_compare.main([str(folder) for folder in pair], self.said.append), 2)
        link = self.one.parent / "link"
        link.symlink_to(self.one)
        for argv in ([str(self.one), str(link)], [str(link), str(self.other)], [str(self.one), str(self.one)], [str(self.one), str(self.one / "gone")], [str(self.one)], []):
            with self.subTest(argv=argv):
                self.assertEqual(packages_compare.main(argv, self.said.append), 2)

    def test_a_name_cannot_give_the_log_an_order(self):
        put(self.other, {"::error::x\ny": "x"})
        self.assertEqual((self.compare(), self.said), (1, ["differs: a file with an unusual name", "1 of 8 files and folders differ."]))


class Try(unittest.TestCase):
    def setUp(self):
        self.calls, self.said, self.built = [], [], {}

    def inside(self, repo, command, network):
        self.calls.append((repo.name, command[0] if command[0] != "sh" else "build", network))
        if command[0] == "sh":
            put(repo / "site/pages/dist", SITE | self.built.get(repo.name, {}))

    def copied(self, repo):
        put(repo, {"site/package-lock.json": '{"packages": {"": {}, "node_modules/a": {}}}', "site/package.json": "{}"})

    def go(self, *argv, inside=None, applied=None):
        return packages_try.main(list(argv), self.said.append, inside or self.inside, applied or self.applied, self.copied)

    def applied(self, argv, install, say):
        self.calls.append((pathlib.Path(argv[0]).parent.name, "apply", argv[1]))
        install(pathlib.Path(argv[0]))
        pathlib.Path(argv[0], "package.json").write_text('{"overrides": {}}')
        return 0

    def test_twice(self):
        self.assertEqual(self.go("--twice"), 0)
        self.assertEqual(self.calls, [("1", "npm", True), ("1", "build", False), ("2", "npm", True), ("2", "build", False)])
        self.built = {"2": {"index.html": "other"}}
        self.assertEqual(self.go("--twice"), 1)

    def test_the_rules_say_yes_before_anything_is_installed(self):
        with tempfile.TemporaryDirectory() as folder:
            to = pathlib.Path(folder, "changed")
            self.assertEqual(self.go("found.json", str(to)), 0)
            self.assertEqual(self.calls[:3], [("2", "apply", "found.json"), ("2", "npm", True), ("1", "npm", True)])
            self.assertEqual({str(path.relative_to(to)): path.read_text() for path in to.rglob("*.json")}, {"site/package.json": '{"overrides": {}}'})
            self.calls.clear()
            for no in (1, 2):
                self.assertEqual(self.go("found.json", str(to) + "2", applied=lambda *_, **__: no), no)
            self.assertEqual(self.calls, [])

    def test_the_changed_files_are_there_only_after_a_yes(self):
        with tempfile.TemporaryDirectory() as folder:
            to = pathlib.Path(folder, "changed")
            self.built = {"2": {"index.html": "other"}}
            self.assertEqual((self.go("found.json", str(to)), to.exists()), (1, False))
            self.built = {"2": {"index.html": ""}}
            self.assertEqual((self.go("found.json", str(to)), to.exists()), (2, False))

    def test_whatever_fails_is_never_a_yes(self):
        for at in range(4):
            seen = []

            def inside(repo, command, network):
                seen.append(command)
                if len(seen) == at + 1:
                    raise packages_try.Failed("npm ci ended with 1.")
                self.inside(repo, command, network)
            self.assertEqual(self.go("--twice", inside=inside), 2)
            self.assertEqual(len(seen), at + 1)
        self.assertEqual(self.go("--twice", inside=lambda *_, **__: None), 2)
        for argv in ((), ("--once",), ("a", "b", "c")):
            self.assertEqual(self.go(*argv), 2)

    def test_a_build_cannot_show_the_other_one_as_its_own(self):
        for swapped in ("site/pages/dist", "site/pages"):
            def inside(repo, command, network):
                if repo.name == "2" and command[0] == "sh":
                    (repo / swapped).parent.mkdir(exist_ok=True)
                    (repo / swapped).symlink_to(repo.parent / "1" / swapped)
                else:
                    self.inside(repo, command, network)
            with self.subTest(swapped=swapped):
                self.assertEqual(self.go("--twice", inside=inside), 2)
                self.assertEqual(self.said[-1], "Could not tell: What was built is not where it has to be.")


class Contained(unittest.TestCase):
    def call(self, command, network, result=0):
        calls = []

        def run(call, **more):
            calls.append((call, more))
            if result is None and call[1] == "run":
                raise subprocess.TimeoutExpired(call, 1)
            return subprocess.CompletedProcess(call, result)
        try:
            packages_try.contained(pathlib.Path("/made/2"), command, network, run)
        finally:
            self.calls = calls
        return calls[0]

    def test_a_build_has_no_network_no_key_and_one_folder(self):
        call, more = self.call(packages_try.BUILD, False)
        text = " ".join(call)
        for words in ("--network none", "--cap-drop ALL", "--security-opt no-new-privileges", "--read-only", "--tmpfs /tmp:exec,mode=1777", "--pids-limit 2048", "--memory 6g", "--rm", f"--user {os.getuid()}:{os.getgid()}"):
            self.assertIn(words, text)
        self.assertEqual([call[n + 1] for n, word in enumerate(call) if word in ("--volume", "-v", "--mount")], ["/made/2:/work"])
        self.assertEqual([call[n + 1] for n, word in enumerate(call) if word in ("--env", "-e", "--env-file")], ["HOME=/tmp", "CI=true"])
        self.assertNotIn("--privileged", call)
        self.assertEqual(call[-3:], packages_try.BUILD)
        self.assertEqual(packages_try.BUILD[2], 'test "$(ls /sys/class/net)" = lo && exec npm run build')
        self.assertEqual((more["stdout"], more["stderr"]), (subprocess.DEVNULL, subprocess.DEVNULL))
        # A package that never ends its build is stopped.
        self.assertEqual(more["timeout"], packages_try.MINUTES * 60)

    def test_what_has_a_network_runs_no_code_of_a_package(self):
        self.assertIn("--network bridge", " ".join(self.call(packages_try.CI, True)[0]))
        for command in (packages_try.CI, packages_try.packages_apply.INSTALL):
            self.assertIn("--ignore-scripts", command)

    def test_it_fails_and_it_ends(self):
        with self.assertRaises(packages_try.Failed):
            self.call(packages_try.CI, True, result=1)
        with self.assertRaises(packages_try.Failed):
            self.call(packages_try.BUILD, False, result=None)
        self.assertEqual(self.calls[1][0], ["docker", "kill", self.calls[0][0][self.calls[0][0].index("--name") + 1]])

    def test_the_image_is_fixed_and_has_the_node_of_the_site(self):
        version = (packages_try.ROOT / ".node-version").read_text().strip()
        self.assertRegex(packages_try.IMAGE, rf"\Anode:{version}-[a-z]+-slim@sha256:[0-9a-f]{{64}}\Z")


class Copy(unittest.TestCase):
    def test_only_what_is_committed(self):
        with tempfile.TemporaryDirectory() as folder:
            to = pathlib.Path(folder, "1")
            packages_try.copy(to)
            self.assertTrue((to / "site/package-lock.json").is_file())
            self.assertFalse((to / ".git").exists() or (to / "site/node_modules").exists())
            with self.assertRaises(packages_try.Failed):
                packages_try.copy(pathlib.Path(folder, "2"), root=folder)


if __name__ == "__main__":
    unittest.main()
