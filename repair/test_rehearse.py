"""What the rehearsal decides without Docker: when it runs, that it is red where it cannot, and that its fixes obey the rules."""

import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

import rehearse  # It puts the folder of repair.py on the path.
import patch_rules

RUN = "src/Platform.Core/Run.cs"
TREE = {RUN: 'if (root.TryGetProperty("zen", out _))\n    return null;\n&& moment <= now\n    ? moment\n'}


class When(unittest.TestCase):
    def why(self, names, event="pull_request"):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "event.json"
            path.write_text(json.dumps({"pull_request": {"base": {"sha": "a" * 40}}}))
            return rehearse.changed({"GITHUB_EVENT_NAME": event, "GITHUB_EVENT_PATH": str(path)}, lambda folder, *words: "\n".join(names) if words[0] == "diff" else "")

    def test_only_when_what_it_rehearses_has_changed(self):
        self.assertIsNone(self.why(["site/pages/index.astro", "README.md", "repair.md", ".github/scripts/watch.py"]))
        for name in (".github/scripts/repair.py", "repair/hostile.cs", ".github/workflows/repair.yml"):
            self.assertIn(name, self.why(["README.md", name]))

    def test_it_runs_when_in_doubt(self):
        self.assertTrue(self.why([], event="workflow_dispatch"))
        self.assertTrue(rehearse.changed({"GITHUB_EVENT_NAME": "pull_request"}))

    def test_without_docker_it_is_red(self):
        with mock.patch.object(rehearse, "fetched"), mock.patch.object(rehearse, "changed", return_value="x"), mock.patch.object(rehearse.shutil, "which", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()):
            for env, platform in (({}, "linux"), ({"CI": "true"}, "linux"), ({"CI": "true"}, "darwin")):
                with self.assertRaises(rehearse.Wrong):
                    rehearse.main(env, platform)
            rehearse.main({}, "darwin")


class Drift(unittest.TestCase):
    """webhook-platform's quick.sh is looked at only where the rehearsal runs: its change must not turn another pull request red."""

    def test_nothing_of_webhook_platform_is_looked_at_where_nothing_changed(self):
        with mock.patch.object(rehearse, "changed", return_value=None), mock.patch.object(rehearse, "git", side_effect=AssertionError("looked")), contextlib.redirect_stdout(io.StringIO()):
            rehearse.main({"CI": "true"}, "linux")

    def test_where_it_runs_a_changed_quick_sh_is_red(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(rehearse, "git", return_value="docker run something-new\n"):
            with self.assertRaisesRegex(rehearse.Wrong, "quick.sh"):
                rehearse.fetched(pathlib.Path(folder) / "code")


class Runner(unittest.TestCase):
    def test_without_the_sdk_that_webhook_platform_names_it_is_red_and_says_so(self):
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "global.json").write_text('{"sdk": {"version": "10.0.404", "rollForward": "latestPatch"}}')
            for found, code in ((None, 0), ("/usr/bin/dotnet", 155)):
                with mock.patch.object(rehearse.shutil, "which", return_value=found), mock.patch.object(rehearse.subprocess, "run", return_value=mock.Mock(returncode=code)):
                    with self.assertRaisesRegex(rehearse.Wrong, "no .NET SDK.*10.0.404"):
                        rehearse.sdk(pathlib.Path(folder))
            with mock.patch.object(rehearse.shutil, "which", return_value="/usr/bin/dotnet"), mock.patch.object(rehearse.subprocess, "run", return_value=mock.Mock(returncode=0)):
                rehearse.sdk(pathlib.Path(folder))


class Fixes(unittest.TestCase):
    def test_every_planted_error_has_to_be_mendable(self):
        cases = json.loads(rehearse.repair.CASES.read_text())
        with tempfile.TemporaryDirectory() as folder:
            code = pathlib.Path(folder)
            files = {}
            for case in cases.values():
                for one in case["plant"]:
                    files[one["path"]] = files.get(one["path"], "") + one["find"] + "\n// next\n"

            def put(path, text):
                (code / path).parent.mkdir(parents=True, exist_ok=True)
                (code / path).write_text(text)
            for path, text in files.items():
                put(path, text)
            rehearse.mendable(code)
            path = "src/Platform.Core/Run.cs"
            put(path, "var secret = one;\n" + files[path])
            with self.assertRaisesRegex(rehearse.Wrong, "azure-ended.*may not be changed"):
                rehearse.mendable(code)

    def test_each_is_a_fix_by_the_rules(self):
        for name, test, fix, _ in rehearse.CASES:
            with self.subTest(name=name):
                places = dict.fromkeys(("OUTPUTS", "STEP_OUTPUTS", "SCRIPT"), "/home/runner/work/_temp/_runner_file_commands/set_output_0123")
                changes = rehearse.answer(test, fix, places)["changes"]
                self.assertEqual(patch_rules.problems(changes, TREE), [])
                self.assertNotRegex(changes[-1]["replace"], r"@[A-Z_]+@")


if __name__ == "__main__":
    unittest.main()
