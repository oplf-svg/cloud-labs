#!/usr/bin/env python3
"""Builds the site as it is and with a package update, and says whether both are the same, byte for byte. Nothing runs this by itself yet.

    python3 .github/scripts/packages_try.py found.json changed/     the updates of packages_find.py; after a yes the changed files are in changed/
                                                                    if none is ready, changed/ holds one file, quiet, and that is well
    python3 .github/scripts/packages_try.py --job                   for packages.yml: both of the above into $RUNNER_TEMP, in one step
    python3 .github/scripts/packages_try.py --twice                 the site as it is, two times: the comparison is worth nothing if they differ

Ends with 0 only if every rule holds and nothing differs. 1: no. 2: it could not tell. Each build has a container of its own, from the same
image and at the same path. A package can run code only while the site is being built. By then its container has no network, no key and
no file but its own copy of the repository, and the fixed rules have said yes. What was built is read from outside. The package check of
site/deploy/build.sh is left out, because it would stop on the very notice that is being repaired. Everything else of it that decides
what is built is the one command below. The site is not deployed from here: it is built again, and asks a person if it changed.
"""

import os
import pathlib
import subprocess
import sys
import tempfile
import uuid

import packages_apply
import packages_compare
import packages_find

ROOT = pathlib.Path(__file__).resolve().parents[2]
# Node 24.14.1 on Debian 12, by its fingerprint. test_packages_try.py holds it against .node-version.
IMAGE = "node:24.14.1-bookworm-slim@sha256:b506e7321f176aae77317f99d67a24b272c1f09f1d10f1761f2773447d8da26c"
CI = ["npm", "ci", "--ignore-scripts", "--allow-git=none", "--no-audit", "--no-fund"]
# Only the machine talking to itself may be left. If there is any other way out, nothing is built.
BUILD = ["sh", "-c", 'test "$(ls /sys/class/net)" = lo && exec npm run build']
MINUTES = 15


class Failed(Exception):
    """A step did not end well. Then nothing can be said."""


def contained(repo, command, network, run=subprocess.run):
    """Runs a command in the site's folder of a copy of the repository. The container gets that copy and nothing else."""
    name = f"packages-{uuid.uuid4().hex}"
    call = ["docker", "run", "--rm", "--name", name, "--network", "bridge" if network else "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "2048", "--memory", "6g", "--user", f"{os.getuid()}:{os.getgid()}", "--read-only", "--tmpfs", "/tmp:exec,mode=1777",
            "--env", "HOME=/tmp", "--env", "CI=true", "--volume", f"{repo}:/work", "--workdir", "/work/site", IMAGE, *command]
    try:
        # What a package prints is not shown: a line of its own could give the log an order.
        done = run(call, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=MINUTES * 60)
    except subprocess.TimeoutExpired:
        run(["docker", "kill", name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        raise Failed(f"{command[0]} took longer than {MINUTES} minutes.") from None
    if done.returncode:
        raise Failed(f"{' '.join(command[:2])} ended with {done.returncode}.")


def copy(repo, root=ROOT):
    """What is committed, and nothing else that lies in the folder."""
    repo.mkdir()
    archive = subprocess.Popen(["git", "archive", "HEAD"], cwd=root, stdout=subprocess.PIPE)
    unpacked = subprocess.run(["tar", "-x", "-C", str(repo)], stdin=archive.stdout, check=False)
    archive.stdout.close()
    if archive.wait() or unpacked.returncode:
        raise Failed("The repository could not be copied.")


def build(repo, inside=contained):
    inside(repo, CI, network=True)
    inside(repo, BUILD, network=False)
    built = repo / "site/pages/dist"
    # A package could have put a link in the place of a folder above it, to the other build.
    if not built.is_dir() or built.resolve() != repo.resolve() / "site/pages/dist":
        raise Failed("What was built is not where it has to be.")
    return built


def lock_by_npm(repo, inside=contained):
    return lambda site: inside(repo, packages_apply.INSTALL, network=True)


def write(files, to):
    to.mkdir(parents=True)
    for path, text in files.items():
        (to / path).parent.mkdir(parents=True, exist_ok=True)
        (to / path).write_text(text, encoding="utf-8")


def package_files(repo):
    lock = packages_apply.read((repo / "site/package-lock.json").read_text(encoding="utf-8"))
    return {f"site/{name}": (repo / "site" / name).read_text(encoding="utf-8") for name in ["package-lock.json", *packages_apply.ours(lock)]}


def nothing_ready(path):
    """Whether packages_find.py answered in full and no update is ready. Anything that is not such an answer is no."""
    try:
        found = packages_apply.read(f'{{"all": {pathlib.Path(path).read_text(encoding="utf-8")}}}')["all"]
        return isinstance(found, list) and all(set(one) == packages_apply.FORM and one["state"] in ("young", "none", "early") for one in found)
    except (OSError, ValueError, TypeError, packages_apply.Broken):
        return False


def main(argv, say=print, inside=contained, applied=packages_apply.main, copied=copy):
    twice = argv == ["--twice"]
    if not twice and len(argv) != 2:
        say("Which updates, and where to?")
        return 2
    if not twice and nothing_ready(argv[0]):
        write({"quiet": ""}, pathlib.Path(argv[1]))
        say("Nothing is ready to be updated.")
        return 0
    try:
        # The path has a fixed length in both, and is the same inside.
        with tempfile.TemporaryDirectory() as place:
            one, other = (pathlib.Path(place).resolve() / name for name in ("1", "2"))
            copied(one)
            copied(other)
            if not twice:
                before = package_files(other)
                no = applied([str(other / "site"), argv[0]], install=lock_by_npm(other, inside), say=say)
                if no:
                    return no
                # Read before any code of a package runs, so they are what the rules saw.
                changed = {path: text for path, text in package_files(other).items() if text != before[path]}
            built = [build(repo, inside) for repo in (one, other)]
            differ = packages_compare.main([str(folder) for folder in built], say)
            if not differ and not twice:
                write(changed, pathlib.Path(argv[1]))
            return differ
    except Failed as problem:
        say(f"Could not tell: {problem}")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, packages_apply.Broken) as problem:
        say(f"Could not tell: {type(problem).__name__}.")
    return 2


def job(env, say=print, find=packages_find.main, then=main):
    """What packages_find.py finds, tried. A step of a workflow starts one script (test_red.py). Nothing unless HANDS_OFF is exactly
    "on": it says on=yes or on=no, and the jobs after it go by that, not by the workflow's own comparison."""
    on = env.get("HANDS_OFF") == "on"
    with open(env["GITHUB_OUTPUT"], "a") as file:
        file.write(f"on={'yes' if on else 'no'}\n")
    if not on:
        say("HANDS_OFF is not on. Nothing was looked for or tried.")
        return 0
    folder, said = pathlib.Path(env["RUNNER_TEMP"]), []
    code = find([str(ROOT / "site/package-lock.json")], say=said.append)
    say("\n".join(said))
    if code:
        return code
    (folder / "found.json").write_text("\n".join(said), encoding="utf-8")
    return then([str(folder / "found.json"), str(folder / "changed")])


if __name__ == "__main__":
    sys.exit(job(os.environ) if sys.argv[1:] == ["--job"] else main(sys.argv[1:]))
