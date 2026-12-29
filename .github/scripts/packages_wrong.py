"""As arena/parts/wrong.py, for everything that decides about a package update: makes one mistake after the other in a copy, and the tests
have to notice each."""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
RULES, FIND, APPLY = "package_rules.py", "packages_find.py", "packages_apply.py"
TRY, COMPARE = "packages_try.py", "packages_compare.py"
TESTS = ("test_package_rules", "test_packages_find", "test_packages_apply")
# The build and the comparison have tests of their own.
BUILDS = ("test_packages_try",)
NEEDED = (RULES, FIND, APPLY, TRY, COMPARE, "package_rules_real.json", *(f"{name}.py" for name in TESTS + BUILDS))
WRONG = {
    # What cannot be read.
    "a version may go on after three numbers": (RULES, "match = VERSION.fullmatch(str(version))", "match = VERSION.match(str(version))"),
    "a name may stand twice": (RULES, "        if len({key for key, _ in pairs}) != len(pairs):\n", "        if False:\n"),
    "a file that is not an object is read": (RULES, "    if not isinstance(found, dict):\n", "    if False:\n"),
    "true is one": (RULES, "json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)", "one == other"),
    "nothing and null are the same": (RULES, "return one is other or GONE not in (one, other) and json.dumps(one, sort_keys=True)", "return one is other or (None if one is GONE else one) is (None if other is GONE else other) or GONE not in (one, other) and json.dumps(one, sort_keys=True)"),
    "a file that is not JSON ends the run": (RULES, "    except ValueError as problem:\n        raise Broken(\"A file is not JSON.\")", "    except KeyError as problem:\n        raise Broken(\"A file is not JSON.\")"),
    "a broken answer is a yes": (RULES, "        broken.append(\"The files or an answer are not of the form that they have to be.\")\n", "        pass\n"),
    "what is broken is forgotten": (RULES, "        broken.append(str(problem))\n", "        pass\n"),
    # Which files, and our own package.json files.
    "any file may differ": (RULES, "    if others:\n", "    if False:\n"),
    "a package.json may lie anywhere": (RULES, "PACKAGE.fullmatch(path)]", "path.endswith(\"package.json\")]"),
    "the lock may be gone": (RULES, "    if LOCK not in before or LOCK not in after:\n        return [\"The lock does not differ, or is gone.\"]", "    if False:\n        return []"),
    "a new or lost file passes": (RULES, "            broken.append(f\"{path} is new or gone.\")\n", ""),
    "the order of a file is free": (RULES, "            broken.append(f\"{path}: the order differs.\")\n        for key", "            pass\n        for key"),
    "the order inside the values is free": (RULES, "json.dumps(one) == json.dumps(other)", "json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)"),
    "any part of a package.json may differ": (RULES, "                broken.append(f\"{path}: more than versions differ.\")\n", ""),
    "peer versions may differ": (RULES, "VERSIONS = (\"dependencies\", ", "VERSIONS = (\"peerDependencies\", \"dependencies\", "),
    "a package may be added": (RULES, "                broken.append(f\"{path}: a package was added or taken away.\")\n", "                pass\n"),
    "the order of the packages is free": (RULES, "                broken.append(f\"{path}: the order differs.\")\n            for name", "                pass\n            for name"),
    "an override may be taken away": (RULES, "                    broken.append(f\"{path}: an override was taken away.\")\n", "                    pass\n"),
    "a range is replaced": (RULES, "                    broken.append(f\"{path}: what stood there was more than one exact version.\")\n", "                    pass\n"),
    "any version is asked for": (RULES, "                    broken.append(f\"{path}: a version is not one exact version.\")\n", "                    pass\n"),
    "any number of lines": (RULES, "    if lines > LINES:\n", "    if False:\n"),
    # The lock.
    "the lock's settings are free": (RULES, "            broken.append(\"The lock's own settings differ.\")\n", "            pass\n"),
    "a version may be asked for and not come": (RULES, "        if asked - placed:\n", "        if False:\n"),
    "a package may come or go": (RULES, "    if set(before) != set(after):\n", "    if not set(before) <= set(after):\n"),
    "a package may move": (RULES, "    if set(before) != set(after):\n", "    if len(before) != len(after):\n"),
    "our own packages are not looked at": (RULES, "            broken += our_rules(before[place], after[place], asked)\n", "            pass\n"),
    "nothing new is a yes": (RULES, "        return broken + [\"No package has a new version.\"]", "        return broken"),
    "our own package differs in more": (RULES, "        return [\"One of our own packages differs in more than versions.\"]", "        return []"),
    "the lock asks for what we do not": (RULES, "            return [\"The lock asks for something that our own files do not ask for.\"]", "            return []"),
    "no answer about notices is no notice": (RULES, "        raise Broken(\"There is no answer about notices.\")", "        return False"),
    "another copy keeps its notice": (RULES, "            return [f\"{name}: a copy of it still has a notice.\"]", "            return []"),
    "a copy under another name is overlooked": (RULES, "        name = after[place].get(\"name\", name_of(place))\n", "        name = name_of(place)\n"),
    # Each package that changes.
    "any name is a package": (RULES, "if not NAME.fullmatch(name) or not", "if not"),
    "a changed entry may hold anything": (RULES, "<= set(entry) <= ENTRY:", "<= set(entry):"),
    "the same version with another content": (RULES, "        return [f\"{shown} differs, and its version does not.\"]", "        return []"),
    "an older version": (RULES, "        broken.append(f\"{shown}: it is not newer.\")\n", "        pass\n"),
    "a package without a notice is updated": (RULES, "        broken.append(f\"{shown}: the version before it has no notice.\")\n", "        pass\n"),
    "more than the version differs": (RULES, "        broken.append(f\"{shown}: more than its version differs.\")\n", "        pass\n"),
    "npm may answer about another package": (RULES, "if document[\"name\"] != name or known is None:", "if known is None:"),
    "npm does not have it": (RULES, "        return broken + [f\"{shown}: npm does not have it.\"]", "        return broken"),
    "the lock may name another address": (RULES, "if entry[\"resolved\"] != tarball or", "if"),
    "npm may name another address": (RULES, " or known[\"dist\"][\"tarball\"] != tarball:", ":"),
    "a weak fingerprint": (RULES, "if not re.fullmatch(r\"sha512-[A-Za-z0-9+/]{86}==\", str(entry[\"integrity\"])) or", "if"),
    "another fingerprint than npm's": (RULES, " or entry[\"integrity\"] != known[\"dist\"][\"integrity\"]:", ":"),
    "what it says of itself is free": (RULES, "            broken.append(f\"{shown}: its {key} is not what npm says.\")\n", "            pass\n"),
    "funding as words is refused": (RULES, "        if key == \"funding\" and isinstance(theirs, str):\n", "        if False:\n"),
    "what it needs is not compared": (RULES, "            broken.append(f\"{shown}: what it needs is not what npm says.\")\n", "            pass\n"),
    "it may need something new": (RULES, "not set(theirs) <= set(was.get(key, {})) or ", ""),
    "it may need an address": (RULES, " or not all(RANGE.fullmatch(str(wanted)) for wanted in theirs.values())", ""),
    "the version before may be unknown": (RULES, "if earlier is None or any(", "if earlier is not None and any("),
    "its commands may change": (RULES, "STAYS = (\"bin\", ", "STAYS = ("),
    "where it runs may change": (RULES, "STAYS = (\"bin\", \"cpu\", \"os\", \"libc\", ", "STAYS = (\"bin\", "),
    "what is optional may change": (RULES, ", \"libc\", \"peerDependenciesMeta\")\nRANGE", ", \"libc\")\nRANGE"),
    "the lock's word on a script is ignored": (RULES, "if entry.get(\"hasInstallScript\") or ", "if "),
    "npm's word on a script is ignored": (RULES, " or known.get(\"hasInstallScript\") or", " or"),
    "a preinstall runs": (RULES, "{\"preinstall\", \"install\", \"postinstall\"}", "{\"install\", \"postinstall\"}"),
    "an install runs": (RULES, "{\"preinstall\", \"install\", \"postinstall\"}", "{\"preinstall\", \"postinstall\"}"),
    "a postinstall runs": (RULES, "{\"preinstall\", \"install\", \"postinstall\"}", "{\"preinstall\", \"install\"}"),
    "a bundle passes": (RULES, "HIDES = (\"bundleDependencies\", ", "HIDES = ("),
    "a bundle by its other name passes": (RULES, "\"bundledDependencies\", \"_hasShrinkwrap\"", "\"_hasShrinkwrap\""),
    "a lock of its own passes": (RULES, "\"_hasShrinkwrap\", \"gypfile\"", "\"gypfile\""),
    "something to build passes": (RULES, "\"gypfile\", \"deprecated\")\n# What may differ", "\"deprecated\")\n# What may differ"),
    "a deprecated one passes": (RULES, "\"gypfile\", \"deprecated\")\n# What may differ", "\"gypfile\")\n# What may differ"),
    "a version with a notice": (RULES, "        broken.append(f\"{shown}: it has a notice itself.\")\n", "        pass\n"),
    "a lower version is skipped": (RULES, "        broken.append(f\"{shown}: a lower version ends the notice too.\")\n", "        pass\n"),
    # The wait of seven days.
    "six days are enough": (RULES, "AGE = datetime.timedelta(days=7)", "AGE = datetime.timedelta(days=6)"),
    "eight days are needed": (RULES, "AGE = datetime.timedelta(days=7)", "AGE = datetime.timedelta(days=8)"),
    "the rules do not wait": (RULES, "        broken.append(f\"{shown}: it is less than {AGE.days} days old.\")\n", "        pass\n"),
    "the finder does not wait": (FIND, "\"ready\" if now - since >= AGE else \"young\"", "\"ready\""),
    "the finder waits a second too long": (FIND, "if now - since >= AGE", "if now - since > AGE"),
    # The lowest version.
    "the highest version is taken": (FIND, "        for _, other in newer:\n", "        for _, other in reversed(newer):\n"),
    "a later version replaces the lowest": (FIND, "                break\n", ""),
    "versions are sorted as words": (FIND, "newer = sorted((number(other), other)", "newer = sorted((other, other)"),
    "an older version is taken": (FIND, " and number(other) > number(version))", ")"),
    "a version with a notice is taken": (FIND, "            if not notices(name, other):\n", "            if True:\n"),
    "a young one is passed over": (FIND, "                break\n", "                if one[\"state\"] == \"ready\":\n                    break\n"),
    "an early version is read as plain": (FIND, "        if not VERSION.fullmatch(version):\n", "        if False:\n"),
    "everything is an override": (FIND, "\"direct\" if (name, version) in ours else \"override\"", "\"override\""),
    # No answer is an error, never "nothing found".
    "a short answer is taken": (FIND, "        if len(results) != len(some):\n", "        if False:\n"),
    "silence about the known attack is taken": (FIND, "        if not any(one[\"id\"].startswith(\"MAL-\") for one in results[0].get(\"vulns\", [])):\n", "        if False:\n"),
    "more pages are no notice": (FIND, "result.get(\"vulns\") or result.get(\"next_page_token\")", "result.get(\"vulns\")"),
    "only the first question is asked": (FIND, "range(0, len(packages), AT_ONCE)", "range(0, 1)"),
    "an answer without end is read": (FIND, "    if len(text) > LARGEST:\n", "    if False:\n"),
    "a refused answer ends well": (FIND, "        say(f\"Not answered: {problem}\")\n        return 1", "        say(f\"Not answered: {problem}\")\n        return 0"),
    "no answer ends well": (FIND, "        say(f\"Not answered: {type(problem).__name__}.\")\n        return 1", "        say(\"[]\")\n        return 0"),
    "no answer is quoted": (FIND, "        say(f\"Not answered: {type(problem).__name__}.\")", "        say(f\"Not answered: {problem}.\")"),
    "another package's answer is taken": (FIND, "        if document[\"name\"] != name:\n", "        if False:\n"),
    "a lock without packages has none noticed": (FIND, "    if not found:\n        raise", "    if False:\n        raise"),
    "anything in the lock is a package": (FIND, "            if not NAME.fullmatch(name) or not re.fullmatch(", "            if False and not re.fullmatch("),
    "the lock may ask for less than we do": (RULES, "if set(old) != set(new) or any(", "if any("),
    "other digits are digits": (RULES, "VERSION = re.compile(r\"([0-9]{1,9})\\.", "VERSION = re.compile(r\"(\\d{1,9})\\."),
    "a range may name no version": (RULES, "r\"(?=.*[0-9*])[0-9.^", "r\"[0-9.^"),
    "the rules wait a second too long": (RULES, "Z\", \"+00:00\")) < AGE:", "Z\", \"+00:00\")) <= AGE:"),
    # The files are put back.
    "nothing is put back": (APPLY, "                path.write_text(text, encoding=\"utf-8\")\n", "                pass\n"),
    "only the lock is put back": (APPLY, "            for path, text in before.items():\n", "            for path, text in [(lock_path, before[lock_path])]:\n"),
    "the lock is not put back": (APPLY, "            for path, text in before.items():\n", "            for path, text in [one for one in before.items() if one[0] != lock_path]:\n"),
    "a broken rule keeps the files": (APPLY, "        kept = not broken\n", "        kept = True\n"),
    "a failure keeps the files": (APPLY, "    kept = False\n    try:", "    kept = True\n    try:"),
    "only a refusal puts them back, another failure does not": (APPLY, """        kept = not broken
        return broken
    finally:
        if not kept:
            for path, text in before.items():
                path.write_text(text, encoding="utf-8")
""", """        if broken:
            for path, text in before.items():
                path.write_text(text, encoding="utf-8")
        return broken
    except Broken:
        for path, text in before.items():
            path.write_text(text, encoding="utf-8")
        raise
"""),
    # Two builds are the same only if every byte is.
    "a different byte is no difference": (COMPARE, " or one[name] != other[name])", ")"),
    "a new file is no difference": (COMPARE, "for name in set(one) | set(other) if", "for name in set(one) if"),
    "a lost file is no difference": (COMPARE, "for name in set(one) | set(other) if", "for name in set(other) if"),
    "only sizes are compared": (COMPARE, "one[name] != other[name]", "len(one[name] or b\"\") != len(other[name] or b\"\")"),
    "differences end well": (COMPARE, "return 1 if found else 0", "return 0"),
    "folders are not compared": (COMPARE, "                found[name + \"/\"] = None\n", ""),
    "a link is left out": (COMPARE, "                raise Unsure(\"Something in a folder is neither a file nor a folder.\")", "                pass"),
    "a folder that is a link is read": (COMPARE, "    if os.path.islink(folder):\n", "    if False:\n"),
    "anything is a whole site": (COMPARE, "    if not all(found.get(name) for name in HAS_TO):\n", "    if False:\n"),
    "one page makes a site": (COMPARE, "HAS_TO = (\"index.html\", \"es/index.html\", \"fr/index.html\")", "HAS_TO = (\"index.html\",)"),
    "a folder is compared with itself": (COMPARE, "        if os.path.samefile(first, second):\n", "        if False:\n"),
    "not being sure is a yes": (COMPARE, "        say(f\"Could not tell: {problem}\")\n        return 2", "        say(f\"Could not tell: {problem}\")\n        return 0"),
    "not being able to read is a yes": (COMPARE, "        say(f\"Could not tell: {type(problem).__name__}.\")\n        return 2", "        say(f\"Could not tell: {type(problem).__name__}.\")\n        return 0"),
    "a name gives the log an order": (COMPARE, "{name if PLAIN.fullmatch(name) else 'a file with an unusual name'}", "{name}"),
    # The builds.
    "a no of the rules is built all the same": (TRY, "                if no:\n                    return no\n", ""),
    "the changed files are kept after a no": (TRY, "            if not differ and not twice:\n", "            if not twice:\n"),
    "a difference ends well": (TRY, "            return differ\n", "            return 0\n"),
    "the same folder is built twice": (TRY, "for repo in (one, other)]", "for repo in (one, one)]"),
    "not being told is a yes": (TRY, "        say(f\"Could not tell: {problem}\")\n    except", "        say(f\"Could not tell: {problem}\")\n        return 0\n    except"),
    "a failure is a yes": (TRY, "        say(f\"Could not tell: {type(problem).__name__}.\")\n    return 2", "        say(f\"Could not tell: {type(problem).__name__}.\")\n    return 0"),
    "a build shows what lies elsewhere": (TRY, " or built.resolve() != repo.resolve() / \"site/pages/dist\":", ":"),
    "packages run their scripts while the network is there": (TRY, "CI = [\"npm\", \"ci\", \"--ignore-scripts\", ", "CI = [\"npm\", \"ci\", "),
    "the build has a network": (TRY, "inside(repo, BUILD, network=False)", "inside(repo, BUILD, network=True)"),
    "no network is asked for and one is given": (TRY, "\"bridge\" if network else \"none\"", "\"bridge\""),
    "the build does not look for a way out": (TRY, "'test \"$(ls /sys/class/net)\" = lo && exec npm run build'", "'exec npm run build'"),
    "the container keeps its rights": (TRY, "\"--cap-drop\", \"ALL\", ", ""),
    "the container may gain rights": (TRY, "\"--security-opt\", \"no-new-privileges\",", ""),
    "the container may write anywhere": (TRY, "\"--read-only\", ", ""),
    "the container gets the keys of the machine": (TRY, "\"--env\", \"CI=true\",", "\"--env\", \"CI=true\", \"--env\", \"GITHUB_TOKEN\","),
    "the container gets another folder": (TRY, "\"--workdir\", \"/work/site\",", "\"--workdir\", \"/work/site\", \"--volume\", \"/:/host\","),
    "a container has no end": (TRY, "timeout=MINUTES * 60)", "timeout=None)"),
    "a container that hangs stays": (TRY, "        run([\"docker\", \"kill\", name],", "        run([\"docker\", \"ps\"],"),
    "a command that failed is well": (TRY, "    if done.returncode:\n", "    if False:\n"),
    "the image may change under its name": (TRY, "bookworm-slim@sha256:b506e7321f176aae77317f99d67a24b272c1f09f1d10f1761f2773447d8da26c", "bookworm-slim"),
    "what is not committed is built": (TRY, "[\"git\", \"archive\", \"HEAD\"]", "[\"tar\", \"-c\", \".\"]"),
    "a copy that failed is used": (TRY, "    if archive.wait() or unpacked.returncode:\n", "    if False:\n"),
}


def repository(folder):
    """The smallest repository that the tests of the copy need: one commit, and nothing of this machine's settings."""
    (folder / "site").mkdir()
    (folder / "site/package-lock.json").write_text("{}")
    shutil.copy(HERE.parents[1] / ".node-version", folder)
    env = {"PATH": os.environ["PATH"], "HOME": str(folder), "GIT_CONFIG_NOSYSTEM": "1"}
    for words in (["init", "-q"], ["add", "site"], ["-c", "user.name=none", "-c", "user.email=none@invalid", "commit", "-qm", "one"]):
        subprocess.run(["git", *words], cwd=folder, env=env, check=True)


def noticed(what):
    tests = TESTS + BUILDS if what is None else BUILDS if WRONG[what][0] in (TRY, COMPARE) else TESTS
    with tempfile.TemporaryDirectory() as folder:
        top = pathlib.Path(folder).resolve()
        copy = top / ".github/scripts"
        copy.mkdir(parents=True)
        for name in NEEDED:
            shutil.copy(HERE / name, copy / name)
        if BUILDS[0] in tests:
            repository(top)
        if what:
            file, old, new = WRONG[what]
            text = (copy / file).read_text(encoding="utf-8")
            if text.count(old) != 1:
                return f"{what}: the place is there {text.count(old)} times"
            changed = text.replace(old, new)
            # A copy that cannot be read is red for the wrong reason.
            try:
                compile(changed, file, "exec")
            except SyntaxError:
                return f"{what}: the mistake is not Python"
            (copy / file).write_text(changed, encoding="utf-8")
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", "--failfast", *tests], cwd=copy, capture_output=True, text=True, timeout=300)
    if what is None:
        return None if run.returncode == 0 else f"the tests are red without any mistake:\n{run.stderr[-3000:]}"
    return f"{what}: nobody noticed" if run.returncode == 0 else None


def main():
    if bad := noticed(None):
        sys.exit(bad)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        bad = [one for one in pool.map(noticed, WRONG) if one]
    print(f"{len(WRONG)} mistakes, {len(WRONG) - len(bad)} noticed")
    if bad:
        sys.exit("\n".join(bad))


if __name__ == "__main__":
    main()
