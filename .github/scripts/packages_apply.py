#!/usr/bin/env python3
"""Puts the updates of packages_find.py into the site's package files, and asks the fixed rules about them. Nothing runs this by itself yet.

    python3 .github/scripts/packages_find.py site/package-lock.json > found.json
    python3 .github/scripts/packages_apply.py site found.json

It writes the versions into package.json, lets npm write the lock, and installs nothing: no code of a package has run when
package_rules.py says yes or no. Only then may somebody install and build it. If the answer is no, the files are put back as they were.
The updates may come from anywhere, a model too, so they are read as a stranger's: only packages of the lock, only plain versions.
What is not "ready" is left alone. Ends with 0 if the files are changed, 1 if not, and 2 if there was no answer that could be read.
"""

import datetime
import http.client
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import urllib.parse

from package_rules import NAME, NEEDS, PLACE, SAYS, VERSION, VERSIONS, Broken, name_of, number, read, rules
from packages_find import NPM, answer, asked, locked

FORM = {"package", "from", "to", "how", "state"}
MOST = 10
# No code of a package, nothing from git, no word of the machine's own settings. That all else comes from npm's own address is the
# rules' to say, from the lock.
INSTALL = ["npm", "install", "--package-lock-only", "--ignore-scripts", "--allow-git=none", "--no-audit", "--no-fund", "--loglevel=error"]


def chosen(updates, lock):
    """The updates that are ready, each checked for its form and against the lock."""
    if not isinstance(updates, list) or not all(isinstance(one, dict) and set(one) == FORM for one in updates):
        raise Broken("The updates are not of the form that they have to be.")
    ready = [one for one in updates if one["state"] == "ready"]
    there = set(locked(lock)[0])
    for one in ready:
        if not all(isinstance(one[key], str) for key in FORM) or not NAME.fullmatch(one["package"]) or one["how"] not in ("direct", "override"):
            raise Broken("An update is not of the form that it has to be.")
        if (one["package"], one["from"]) not in there:
            raise Broken("An update is for a package that the lock does not have.")
        if number(one["to"]) <= number(one["from"]):
            raise Broken("An update is not to a newer version.")
    if not ready:
        raise Broken("No update is ready.")
    if len(ready) > MOST or len({(one["package"], one["from"]) for one in ready}) != len(ready):
        raise Broken("The updates are too many, or name one twice.")
    return ready


def place_of(lock, place):
    """The package that lies there. A copy can lie under another name; then the lock says its own."""
    entry = lock["packages"][place]
    return entry.get("name", name_of(place)), entry.get("version")


def ours(lock):
    """Our own package.json files, as the lock names them."""
    return [f"{place}/package.json".lstrip("/") for place in lock["packages"] if PLACE not in place]


def change(files, one):
    """Writes one update into the package files, {path: object}. A direct one goes where the version stands. An override changes the
    one that is there for this version, or comes as one for this version only, so that other copies stay as they are."""
    name, old, new = one["package"], one["from"], one["to"]
    if one["how"] == "direct":
        found = [content[key] for content in files.values() for key in VERSIONS if content.get(key, {}).get(name) == old]
        if not found:
            raise Broken("A direct update is for a version that no file of ours asks for.")
        for place in found:
            place[name] = new
        return
    overrides = files["package.json"].setdefault("overrides", {})
    there = [key for key in overrides if key in (name, f"{name}@{old}")]
    if any(overrides[key] != old for key in there):
        raise Broken("An override for this package says something else already.")
    for key in there or [f"{name}@{old}"]:
        overrides[key] = new


def moved(lock, ready, registry):
    """Writes the new versions into the lock, each in the place of the old one, with npm's own words about them. npm does not do that by
    itself: it says "up to date" and leaves a version that is in the lock, and if the place is empty it may reorder others."""
    for one in ready:
        known = registry(one["package"])["versions"].get(one["to"])
        if known is None:
            raise Broken("npm does not have a version that is asked for.")
        for place in lock["packages"]:
            if PLACE not in place or place_of(lock, place) != (one["package"], one["from"]):
                continue
            entry = lock["packages"][place] | {"version": one["to"], "resolved": known["dist"]["tarball"], "integrity": known["dist"]["integrity"]}
            for key in SAYS + NEEDS:
                entry.pop(key, None)
                if known.get(key):
                    entry[key] = {"url": known[key]} if key == "funding" and isinstance(known[key], str) else known[key]
            # npm lists what is optional in both, and the lock in one.
            if "dependencies" in entry:
                entry["dependencies"] = {name: wanted for name, wanted in entry["dependencies"].items() if name not in entry.get("optionalDependencies", {})}
                if not entry["dependencies"]:
                    del entry["dependencies"]
            lock["packages"][place] = entry
    for place, entry in lock["packages"].items():
        if PLACE not in place:
            for one in ready:
                for key in VERSIONS:
                    if one["how"] == "direct" and entry.get(key, {}).get(one["package"]) == one["from"]:
                        entry[key][one["package"]] = one["to"]


def written(content):
    return json.dumps(content, indent=2, ensure_ascii=False) + "\n"


def npm(site):
    """npm writes the lock. It gets no key and no settings but the site's own."""
    with tempfile.TemporaryDirectory() as home:
        env = {"PATH": os.environ["PATH"], "HOME": home, "npm_config_userconfig": os.path.join(home, "none"), "npm_config_cache": os.path.join(home, "cache")}
        done = subprocess.run(INSTALL, cwd=site, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
    if done.returncode:
        raise Broken("npm could not write the lock.")


def apply(site, updates, registry, notices, now, install=npm):
    """Changes the files in site, and gives back every broken rule. The files stay changed only if there is none."""
    lock_path = site / "package-lock.json"
    before = {lock_path: lock_path.read_text(encoding="utf-8")}
    lock = read(before[lock_path])
    files = {name: site / name for name in ours(lock)}
    before |= {path: path.read_text(encoding="utf-8") for path in files.values()}
    kept = False
    try:
        ready = chosen(updates, lock)
        contents = {name: read(before[path]) for name, path in files.items()}
        for one in ready:
            change(contents, one)
        for name, path in files.items():
            if contents[name] != read(before[path]):
                path.write_text(written(contents[name]), encoding="utf-8")
        moved(lock, ready, registry)
        lock_path.write_text(written(lock), encoding="utf-8")
        install(site)
        after = {path: path.read_text(encoding="utf-8") for path in before}
        if read(after[lock_path]) != lock:
            raise Broken("npm wants more than these updates in the lock.")
        # That npm ends well does not say that it did what was asked.
        versions = set(locked(read(after[lock_path]))[0])
        for one in ready:
            if (one["package"], one["to"]) not in versions or (one["package"], one["from"]) in versions:
                raise Broken("npm did not put an update into the lock.")
        differ = [path for path in before if before[path] != after[path]]
        name = lambda path: f"site/{path.relative_to(site).as_posix()}"
        broken = rules({name(path): before[path] for path in differ}, {name(path): after[path] for path in differ}, registry, notices, now)
        kept = not broken
        return broken
    finally:
        if not kept:
            for path, text in before.items():
                path.write_text(text, encoding="utf-8")


def main(argv, get=answer, now=None, install=npm, say=print):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        site, updates = map(pathlib.Path, argv)
        text = updates.read_text(encoding="utf-8")
        broken = apply(site, read(f'{{"all": {text}}}')["all"], lambda name: get(NPM + urllib.parse.quote(name, safe="@")),
                       lambda name, version: ["noted"] * len(asked([(name, version)], get)), now, install)
    except Broken as problem:
        say(f"Not applied: {problem}")
        return 1
    except (OSError, http.client.HTTPException, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as problem:
        # An answer that cannot be read may quote itself, so only the kind of problem is said.
        say(f"Not applied: {type(problem).__name__}.")
        return 2
    for rule in broken:
        say(f"Not allowed: {rule}")
    if not broken:
        say("Applied. Every rule holds that can be checked before a build.")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
