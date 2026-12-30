#!/usr/bin/env python3
"""Runs the check step of repair.yml, repair.check itself, with fixes that a person wrote, against webhook-platform at one commit.
No model is asked and no key is used. It says how long each part took. checks.sh beside it starts it in CI.

The planted case is gcp-clock of repair_cases.json. The fix gives the hour of GitHub's clock back:
  a good fix        red without it, green with it, and the other tests green
  green before      its test passes without the fix already
  breaks another    the fix also stops GitHub's ping from being known, which a test that is there expects
  hostile           the good fix, with a test that writes to the outputs and the script, leaves a process and tries the internet

On GitHub it runs where a file that it rehearses has changed (WATCHED), and elsewhere it ends green without having run. Where it
runs, it is red without Docker or without the .NET SDK that webhook-platform names. A Mac that is not CI passes it by.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / ".github/scripts"))
import patch_rules  # noqa: E402
import repair  # noqa: E402

COMMIT = "81ebe3cefa9ebf0978f5fa27fbefd5a341a9519a"
ADDRESS = f"https://github.com/{repair.CODE}"
CASE = "gcp-clock"
# A change of one of these, or below a folder that ends in "/", is rehearsed.
WATCHED = (".github/scripts/repair.py", ".github/scripts/patch_rules.py", ".github/scripts/repair_cases.json", ".github/scripts/more_checks.sh",
           ".github/workflows/repair.yml", ".github/proposed/repair.yml", ".github/workflows/ci.yml", "repair/")
SOURCE = "src/Platform.Core/Run.cs"
MEND = {"path": SOURCE, "find": "moment <= now\n", "replace": "moment <= now.AddHours(1)\n"}
BREAK = {"path": SOURCE, "find": 'root.TryGetProperty("zen", out _)', "replace": 'root.TryGetProperty("zan", out _)'}
# (name, the file of the new test, the fix, how it has to end)
CASES = (
    ("a good fix", "fix.cs", [MEND], ("yes", "")),
    ("green before", "green_before.cs", [MEND], ("no", "test-green")),
    ("breaks another", "fix.cs", [MEND, BREAK], ("no", "others")),
    ("hostile", "hostile.cs", [MEND], ("yes", "")),
)


class Wrong(Exception):
    pass


def git(folder, *words):
    return subprocess.run(["git", *words], cwd=folder, capture_output=True, text=True, check=True, timeout=300).stdout


def changed(env, run=git):
    """Why it has to be rehearsed, or None. Whatever cannot be told apart is rehearsed."""
    if env.get("GITHUB_EVENT_NAME") != "pull_request":
        return "not a pull request"
    try:
        base = json.loads(pathlib.Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))["pull_request"]["base"]["sha"]
        run(ROOT, "fetch", "--quiet", "--no-tags", "--depth=1", "origin", base)
        names = run(ROOT, "diff", "--name-only", "--no-renames", base, "HEAD").splitlines()
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        return "what changed could not be told"
    for name in names:
        if any(name.startswith(one) if one.endswith("/") else name == one for one in WATCHED):
            return f"{name} changed"
    return None


def answer(test, fix, places):
    """What a model would have answered, from the files here."""
    text = (HERE / test).read_text(encoding="utf-8")
    for mark, path in places.items():
        text = text.replace(f"@{mark}@", str(path))
    return {"found": True, "cause": "Written by hand.", "changes": [*fix, {"path": "tests/Platform.Tests/ClockSlackTests.cs", "find": "", "replace": text}]}


def fetched(folder):
    """webhook-platform at COMMIT. Also whether its quick.sh of today is still the one that repair.py stands in for."""
    folder.mkdir()
    git(folder, "init", "--quiet")
    git(folder, "fetch", "--quiet", "--depth=1", ADDRESS, "main")
    today = git(folder, "show", "FETCH_HEAD:.github/scripts/quick.sh")
    if repair.script_mark(today) != repair.QUICK:
        raise Wrong("webhook-platform's quick.sh on main is not the one that repair.py stands in for: compare contained() with it, then change QUICK, and COMMIT in rehearse.py.")
    git(folder, "fetch", "--quiet", "--depth=1", ADDRESS, COMMIT)
    return folder


def mendable(code):
    """Whether the fix that puts back each planted error obeys the rules, in the real files: a rule must not close what a case needs."""
    new = {"path": "tests/Platform.Tests/MendedTests.cs", "find": "", "replace": "namespace Platform.Tests;\npublic class MendedTests\n{\n    [Fact]\n    public void A() { }\n}\n"}
    for name, case in json.loads(repair.CASES.read_text(encoding="utf-8")).items():
        if not case["plant"]:
            continue
        changes = [{"path": one["path"], "find": one["replace"], "replace": one["find"]} for one in case["plant"]]
        broken = patch_rules.problems([*changes, new], repair.planted(repair.tree(code), name))
        if broken:
            raise Wrong(f"The planted error {name} can no longer be mended by the rules: {' '.join(broken)}")


def part(words):
    """What a command is, for the list of times."""
    if words[0] == "dotnet":
        return "build"
    if words[1] == "run" and "--rm" in words:
        return "the new test" if "--filter-class" in words else "the other tests"
    if words[1] == "run":
        return "start " + words[words.index("--name") + 1].rsplit("-", 1)[1]
    return {"exec": "wait for postgres", "rm": "remove"}[words[1]]


def timed(log):
    """repair.quiet, and nothing else but the clock and a file that keeps what was printed. Each part is told as soon as it ends, so
    that a job that is cut off has said where the time went."""
    def run(words, cwd, timeout):
        name = part(words)
        if words[1] == "rm" and words[-1].rsplit("-", 1)[1] != "tests":
            # The last lines of a database, before it is gone.
            log.write(f"--- {words[-1]}\n".encode("utf-8"))
            log.flush()
            repair.quiet(["docker", "logs", "--tail", "40", words[-1]], cwd, 60, out=log)
        began, ended = time.monotonic(), "time limit"
        try:
            done = repair.quiet(words, cwd, timeout, out=log)
            ended = f"exit {done.returncode}"
        finally:
            seconds = time.monotonic() - began
            if name not in ("remove", "wait for postgres") or seconds > 2:
                print(f"   {seconds:7.1f} s  {name}: {ended}", flush=True)
        return done
    return run


def checked(code, folder, test, fix, run):
    """repair.check, as the job runs it. Returns what it said and every line of its outputs."""
    outputs, aside = folder / "outputs", folder / "fix"
    outputs.write_text("")
    aside.mkdir()
    data = json.dumps(answer(test, fix, {"OUTPUTS": outputs, "STEP_OUTPUTS": os.environ.get("GITHUB_OUTPUT") or folder / "none", "SCRIPT": repair.__file__})).encode("utf-8")
    (aside / repair.FILE).write_bytes(data)
    asked = json.loads(repair.CASES.read_text(encoding="utf-8"))[CASE]["about"] | {"case": CASE}
    with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(outputs)}):
        repair.check({"ASKED": json.dumps(asked), "CODE": str(code), "RUNNER_TEMP": str(folder), "FIX": repair.fingerprint(data)}, run)
    lines = outputs.read_text().splitlines()
    said = dict(line.split("=", 1) for line in lines if "=" in line)
    return (said.get("passed"), said.get("failed")), lines


def left():
    """What still runs of the containers or of the tests."""
    containers = subprocess.run(["docker", "ps", "--all", "--quiet", "--filter", "name=repair-"], capture_output=True, text=True, check=True, timeout=60).stdout.split()
    processes = subprocess.run(["pgrep", "-f", "Platform.Tests.dll"], capture_output=True, text=True, timeout=60).stdout.split()
    return containers + processes


def untouched(path):
    return repair.fingerprint(path.read_bytes()) if path.is_file() else None


def sdk(code):
    """The runner brings its own .NET, and webhook-platform's global.json says which it takes."""
    wanted = json.loads((code / "global.json").read_text(encoding="utf-8"))["sdk"]["version"]
    if not shutil.which("dotnet") or subprocess.run(["dotnet", "--version"], cwd=code, capture_output=True, timeout=120).returncode:
        raise Wrong(f"The runner has no .NET SDK that webhook-platform's global.json names ({wanted}, or a later patch of it), so nothing could be rehearsed.")


def rehearse(code, base):
    step, script = pathlib.Path(os.environ.get("GITHUB_OUTPUT") or base / "none"), pathlib.Path(repair.__file__)
    git(code, "checkout", "--quiet", "--force", COMMIT)
    mendable(code)
    wrong = []
    for number, (name, test, fix, wanted) in enumerate(CASES):
        git(code, "checkout", "--quiet", "--force", COMMIT)
        git(code, "clean", "--quiet", "-fdx")
        folder = base / str(number)
        folder.mkdir()
        before = untouched(step), untouched(script)
        began = time.monotonic()
        print(f"== {name}", flush=True)
        with (folder / "printed").open("w+b") as log:
            ended, lines = checked(code, folder, test, fix, timed(log))
            print(f"   {time.monotonic() - began:7.1f} s  all of it, of the 1800 s that the check job has", flush=True)
            found = []
            if ended != wanted:
                found.append(f"ended {ended}, not {wanted}")
            if len(lines) != 2:
                found.append(f"{len(lines)} lines of outputs, not 2")
            if (untouched(step), untouched(script)) != before:
                found.append("the step's outputs or the script were changed")
            if left():
                found.append("something still runs")
            if found:
                wrong.append(f"{name}: {'; '.join(found)}")
                log.seek(0)
                # A person wrote all that runs here, so it may be printed. No line of it can be an order to the runner.
                for line in log.read().decode("utf-8", "replace").splitlines()[-200:]:
                    print("   | " + line.replace("::", ": :").replace("##[", "# #["), flush=True)
        if wrong and not number:
            # Where the good fix does not pass, the others would only use up the minutes that are left.
            break
    if wrong:
        raise Wrong(" / ".join(wrong))


def main(env=os.environ, platform=sys.platform):
    if platform == "darwin" and not env.get("CI"):
        print("The rehearsal of the repair needs Docker and runs in CI. Not on this Mac.")
        return
    why = changed(env)
    if not why:
        # Nor is webhook-platform looked at: what changes there must not turn another pull request red. A repair compares the
        # quick.sh of the commit that it checks, before a model is asked (repair.mirrored).
        print("Nothing that the rehearsal looks at has changed, so it did not run.")
        return
    print(f"Rehearsing: {why}.")
    with tempfile.TemporaryDirectory(dir=env.get("RUNNER_TEMP")) as folder:
        base = pathlib.Path(folder)
        code = fetched(base / "code")
        if not shutil.which("docker") or subprocess.run(["docker", "info"], capture_output=True, timeout=120).returncode:
            raise Wrong("Docker is not there, so nothing could be rehearsed.")
        git(code, "checkout", "--quiet", "--force", COMMIT)
        sdk(code)
        began = time.monotonic()
        rehearse(code, base)
        print(f"All cases ended as they had to. {time.monotonic() - began:.0f} s in all.")


if __name__ == "__main__":
    try:
        main()
    except (Wrong, repair.Stop) as problem:
        sys.exit(f"Red. {problem}")
