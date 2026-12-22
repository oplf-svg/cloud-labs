"""The fixed rules for an update of the site's packages that may go to main without a person. Nothing runs this yet.

An update passes only if it ends a security notice and does nothing else. rules() gets the files before and after and says every rule
that is broken; none broken is the only yes. It installs nothing, runs nothing of a package, and believes no word of who made the
change: versions, ages and fingerprints come from npm's registry, and notices from OSV. Whether the built site is the same, byte for
byte, is asked elsewhere, by building both.
"""

import datetime
import json
import re

LOCK = "site/package-lock.json"
PACKAGE = re.compile(r"site/(?:[a-z0-9-]+/){0,2}package\.json")
NAME = re.compile(r"(?:@[a-z0-9~][a-z0-9~._-]*/)?[a-z0-9~][a-z0-9~._-]*")
VERSION = re.compile(r"(\d{1,9})\.(\d{1,9})\.(\d{1,9})")
PLACE = "node_modules/"
AGE = datetime.timedelta(days=7)
LINES = 20
GONE = object()  # Not None: a file can say null, and that is not the same as nothing.
# What a package may have in the lock. Anything else would be new to us.
ENTRY = {"version", "resolved", "integrity", "license", "engines", "funding", "bin", "dev", "optional", "devOptional", "peer", "cpu", "os", "libc", "deprecated",
         "dependencies", "optionalDependencies", "peerDependencies", "peerDependenciesMeta", "hasInstallScript"}
# What may differ in a package.json: versions of what is there already, and overrides.
VERSIONS = ("dependencies", "devDependencies", "optionalDependencies")


class Broken(Exception):
    """The files or an answer cannot be read as they have to be. Then the answer is no, too."""


def number(version):
    match = VERSION.fullmatch(str(version))
    if not match:
        raise Broken("A version is not three numbers.")
    return tuple(int(part) for part in match.groups())


def read(text):
    def once(pairs):
        if len({key for key, _ in pairs}) != len(pairs):
            raise Broken("A name stands twice in a file.")
        return dict(pairs)
    try:
        found = json.loads(text, object_pairs_hook=once)
    except ValueError as problem:
        raise Broken("A file is not JSON.") from problem
    if not isinstance(found, dict):
        raise Broken("A file is not an object.")
    return found


def name_of(place):
    return place.rpartition(PLACE)[2]


def changed_places(old, new):
    """The places in the lock that differ, but for our own packages, which hold no code of others."""
    before, after = old["packages"], new["packages"]
    return [place for place in sorted(set(before) | set(after)) if before.get(place, GONE) != after.get(place, GONE)]


def package_files(before, after, broken):
    """Only versions and overrides differ, and few. Gives back {(name, version)} that the new files ask for."""
    lines, asked = 0, set()
    for path in sorted(set(before) | set(after)):
        if path == LOCK:
            continue
        if path not in before or path not in after:
            broken.append(f"{path} is new or gone.")
            continue
        old, new = read(before[path]), read(after[path])
        for key in sorted(set(old) | set(new)):
            if old.get(key, GONE) == new.get(key, GONE):
                continue
            was, now = old.get(key, {}), new.get(key, {})
            if key not in VERSIONS + ("overrides",) or not isinstance(was, dict) or not isinstance(now, dict):
                broken.append(f"{path}: more than versions differ.")
                continue
            if key != "overrides" and set(was) != set(now):
                broken.append(f"{path}: a package was added or taken away.")
            for name in sorted(set(was) | set(now)):
                if was.get(name, GONE) == now.get(name, GONE):
                    continue
                lines += 1
                target = re.sub(r"(?<=.)@[0-9.]+\Z", "", name)
                if name not in now:
                    broken.append(f"{path}: an override was taken away.")
                elif not (NAME.fullmatch(target) and VERSION.fullmatch(str(now[name]))):
                    broken.append(f"{path}: a version is not one exact version.")
                else:
                    asked.add((target, now[name]))
    if lines > LINES:
        broken.append(f"More than {LINES} lines outside the lock differ.")
    return asked


def needs(entry):
    return set(entry.get("dependencies", {})) | set(entry.get("optionalDependencies", {})) | set(entry.get("peerDependencies", {}))


def rules(before, after, registry, notices, now):
    """Every broken rule, in words of this file. before and after: {path: text} of all files that differ. registry(name): npm's
    document of a package. notices(name, version): the ids that OSV has for it."""
    broken = []
    others = [path for path in sorted(set(before) | set(after)) if path != LOCK and not PACKAGE.fullmatch(path)]
    if others:
        return [f"{len(others)} files that are not the site's package files differ."]
    if LOCK not in before or LOCK not in after:
        return ["The lock does not differ, or is gone."]
    try:
        asked = package_files(before, after, broken)
        old, new = read(before[LOCK]), read(after[LOCK])
        if {key: old[key] for key in old if key != "packages"} != {key: new[key] for key in new if key != "packages"}:
            broken.append("The lock's own settings differ.")
        broken += lock_rules(old, new, registry, notices, now)
        placed = {(name_of(place), new["packages"][place].get("version")) for place in changed_places(old, new) if place in new["packages"]}
        if asked - placed:
            broken.append("A version is asked for that the lock does not bring.")
    except Broken as problem:
        broken.append(str(problem))
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
        broken.append("The files or an answer are not of the form that they have to be.")
    return broken


def lock_rules(old, new, registry, notices, now):
    broken, places = [], changed_places(old, new)
    before, after = old["packages"], new["packages"]
    theirs = [place for place in places if PLACE in place]
    ours = [place for place in places if PLACE not in place]
    for place in ours:
        same = ({key: value for key, value in entry.items() if key not in VERSIONS} for entry in (before.get(place, {}), after.get(place, {})))
        if place not in before or place not in after or next(same) != next(same):
            broken.append("One of our own packages differs in more than versions.")
    if not theirs:
        return broken + ["No package has a new version."]

    # The packages that have a notice today, and what their new versions need.
    noticed = {name_of(place) for place in theirs if place in before and "version" in before[place] and notices(name_of(place), before[place]["version"])}
    reached, waiting = set(), set(noticed)
    while waiting:
        name = waiting.pop()
        reached.add(name)
        for place in theirs:
            if name_of(place) == name and place in after:
                waiting |= needs(after[place]) - reached
    for place in theirs:
        name = name_of(place)
        if place not in after:
            if name not in reached and not any(name in needs(before[one]) for one in theirs if one in before):
                broken.append(f"{name} is gone, and had nothing to do with a notice.")
            continue
        broken += entry_rules(name, before.get(place), after[place], name in noticed, name in reached, registry, notices, now)
    return sorted(set(broken), key=broken.index)


def entry_rules(name, was, entry, noticed, reached, registry, notices, now):
    broken = []
    if not NAME.fullmatch(name) or not {"version", "resolved", "integrity"} <= set(entry) <= ENTRY:
        raise Broken("A changed package is not a plain package of npm.")
    version, shown = entry["version"], f"{name} {entry['version']}"
    number(version)
    if was and was.get("version") == version:
        return [f"{shown} differs, and its version does not."]
    if not reached:
        broken.append(f"{shown}: it has no notice, and nothing with one needs it.")
    document = registry(name)
    known = document["versions"].get(version)
    if document["name"] != name or known is None:
        return broken + [f"{shown}: npm does not have it."]
    tarball = f"https://registry.npmjs.org/{name}/-/{name.rpartition('/')[2]}-{version}.tgz"
    if entry.get("resolved") != tarball or known["dist"]["tarball"] != tarball:
        broken.append(f"{shown}: it does not come from npm's own address.")
    if not re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", str(entry.get("integrity"))) or entry["integrity"] != known["dist"]["integrity"]:
        broken.append(f"{shown}: its fingerprint is not npm's.")
    for key in ("dependencies", "optionalDependencies", "peerDependencies"):
        if entry.get(key, {}) != {one: wanted for one, wanted in known.get(key, {}).items() if key != "dependencies" or one not in known.get("optionalDependencies", {})}:
            broken.append(f"{shown}: what it needs is not what npm says.")
    if entry.get("hasInstallScript") or known.get("hasInstallScript") or {"preinstall", "install", "postinstall"} & set(known.get("scripts", {})):
        broken.append(f"{shown}: it runs something when it is installed.")
    if now - datetime.datetime.fromisoformat(document["time"][version].replace("Z", "+00:00")) < AGE:
        broken.append(f"{shown}: it is less than {AGE.days} days old.")
    if notices(name, version):
        broken.append(f"{shown}: it has a notice itself.")
    if was:
        before = number(was["version"])
        if number(version) <= before:
            broken.append(f"{shown}: it is not newer.")
        elif noticed:
            between = sorted(number(one) for one in document["versions"] if VERSION.fullmatch(one) and before < number(one) < number(version))
            if any(not notices(name, ".".join(map(str, one))) for one in between):
                broken.append(f"{shown}: a lower version ends the notice too.")
    return broken
