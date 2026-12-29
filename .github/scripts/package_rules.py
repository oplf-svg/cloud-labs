"""The fixed rules for an update of the site's packages that may go to main without a person. Nothing runs this yet.

An update passes only if it ends a security notice and does nothing else: packages that are there already, and have a notice, get a
newer version in the same place. One that brings, takes away or moves a package waits for a person. rules() gets the files before and after and says every rule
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
VERSION = re.compile(r"([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})")
PLACE = "node_modules/"
AGE = datetime.timedelta(days=7)
LINES = 20
GONE = object()  # Not None: a file can say null, and that is not the same as nothing.
# What a package may have in the lock. Anything else would be new to us.
ENTRY = {"version", "resolved", "integrity", "license", "engines", "funding", "bin", "dev", "optional", "devOptional", "peer", "cpu", "os", "libc", "deprecated",
         "dependencies", "optionalDependencies", "peerDependencies", "peerDependenciesMeta", "hasInstallScript"}
# What may differ in a package that changes. Its commands (bin), where it runs and whether it is needed stay as they were.
DIFFERS = {"version", "resolved", "integrity", "license", "engines", "funding", "dependencies", "optionalDependencies", "peerDependencies"}
SAYS = ("license", "engines", "funding")  # Words of the package itself. They have to be npm's.
NEEDS = ("dependencies", "optionalDependencies", "peerDependencies")
# What npm says of a package that decides what it brings or where it runs. It has to be the same in both versions: the lock alone does
# not show it, because whoever writes a lock can leave the old words there.
STAYS = ("bin", "cpu", "os", "libc", "peerDependenciesMeta")
RANGE = re.compile(r"(?=.*[0-9*])[0-9.^~<>=|*x -]{1,100}")  # Only versions: no address, no other name, no tag.
# What npm says of a package that hides something from the lock, or builds something.
HIDES = ("bundleDependencies", "bundledDependencies", "_hasShrinkwrap", "gypfile", "deprecated")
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


def same(one, other):
    """As text, because Python takes true for 1, and 3 for 3.0."""
    return one is other or GONE not in (one, other) and json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)


def in_order(one, other):
    """The same, and in the same order: in "exports" and in "overrides" the order decides."""
    return one is other or GONE not in (one, other) and json.dumps(one) == json.dumps(other)


def name_of(place):
    return place.rpartition(PLACE)[2]


def changed_places(old, new):
    """The places in the lock that differ."""
    before, after = old["packages"], new["packages"]
    return [place for place in sorted(set(before) | set(after)) if not same(before.get(place, GONE), after.get(place, GONE))]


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
        if [key for key in old if key in new] != [key for key in new if key in old]:
            broken.append(f"{path}: the order differs.")
        for key in sorted(set(old) | set(new)):
            if in_order(old.get(key, GONE), new.get(key, GONE)):
                continue
            was, now = old.get(key, {}), new.get(key, {})
            if key not in VERSIONS + ("overrides",) or not isinstance(was, dict) or not isinstance(now, dict):
                broken.append(f"{path}: more than versions differ.")
                continue
            if key != "overrides" and set(was) != set(now):
                broken.append(f"{path}: a package was added or taken away.")
            if [name for name in was if name in now] != [name for name in now if name in was]:
                broken.append(f"{path}: the order differs.")
            for name in sorted(set(was) | set(now)):
                if in_order(was.get(name, GONE), now.get(name, GONE)):
                    continue
                lines += 1
                target = re.sub(r"(?<=.)@[0-9.]+\Z", "", name)
                if name not in now:
                    broken.append(f"{path}: an override was taken away.")
                elif name in was and not (isinstance(was[name], str) and VERSION.fullmatch(was[name])):
                    broken.append(f"{path}: what stood there was more than one exact version.")
                elif not (NAME.fullmatch(target) and VERSION.fullmatch(str(now[name]))):
                    broken.append(f"{path}: a version is not one exact version.")
                else:
                    asked.add((target, now[name]))
    if lines > LINES:
        broken.append(f"More than {LINES} lines outside the lock differ.")
    return asked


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
        if not same({key: old[key] for key in old if key != "packages"}, {key: new[key] for key in new if key != "packages"}):
            broken.append("The lock's own settings differ.")
        broken += lock_rules(old, new, asked, registry, notices, now)
        placed = {(name_of(place), new["packages"][place].get("version")) for place in changed_places(old, new) if place in new["packages"]}
        if asked - placed:
            broken.append("A version is asked for that the lock does not bring.")
    except Broken as problem:
        broken.append(str(problem))
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
        broken.append("The files or an answer are not of the form that they have to be.")
    return broken


def lock_rules(old, new, asked, registry, notices, now):
    before, after = old["packages"], new["packages"]
    # Every place is one that main has. So no new package, no path of somebody's choice, and none that is gone while it is needed.
    if set(before) != set(after):
        return ["A package comes, goes or moves in the lock. A person looks at that."]
    broken, places = [], changed_places(old, new)
    theirs = [place for place in places if PLACE in place]
    for place in places:
        if PLACE not in place:
            broken += our_rules(before[place], after[place], asked)
    if not theirs:
        return broken + ["No package has a new version."]
    for place in theirs:
        broken += entry_rules(name_of(place), before[place], after[place], registry, notices, now)
    if broken:
        return sorted(set(broken), key=broken.index)
    # The notice has to end: no other copy of the same package may keep one.
    changed = {name_of(place) for place in theirs}
    for place in after:
        # A copy can lie under another name. Then the lock says its own.
        name = after[place].get("name", name_of(place))
        if name in changed and PLACE in place and noted(notices, name, after[place]["version"]):
            return [f"{name}: a copy of it still has a notice."]
    return []


def our_rules(was, entry, asked):
    """The lock repeats what our own package.json files ask for. Only what they ask for may differ, and only in its version."""
    if not same({key: was[key] for key in was if key not in VERSIONS}, {key: entry[key] for key in entry if key not in VERSIONS}):
        return ["One of our own packages differs in more than versions."]
    for key in VERSIONS:
        old, new = was.get(key, {}), entry.get(key, {})
        if set(old) != set(new) or any(not same(old[name], new[name]) and (name, new[name]) not in asked for name in new):
            return ["The lock asks for something that our own files do not ask for."]
    return []


def noted(notices, name, version):
    found = notices(name, version)
    if not isinstance(found, list):
        raise Broken("There is no answer about notices.")
    return bool(found)


def entry_rules(name, was, entry, registry, notices, now):
    broken = []
    if not NAME.fullmatch(name) or not {"version", "resolved", "integrity"} <= set(entry) <= ENTRY:
        raise Broken("A changed package is not a plain package of npm.")
    version, shown = entry["version"], f"{name} {entry['version']}"
    if number(version) == number(was["version"]):
        return [f"{shown} differs, and its version does not."]
    if number(version) < number(was["version"]):
        broken.append(f"{shown}: it is not newer.")
    if not noted(notices, name, was["version"]):
        broken.append(f"{shown}: the version before it has no notice.")
    if not same({key: was[key] for key in was if key not in DIFFERS}, {key: entry[key] for key in entry if key not in DIFFERS}):
        broken.append(f"{shown}: more than its version differs.")
    document = registry(name)
    known = document["versions"].get(version)
    if document["name"] != name or known is None:
        return broken + [f"{shown}: npm does not have it."]
    tarball = f"https://registry.npmjs.org/{name}/-/{name.rpartition('/')[2]}-{version}.tgz"
    if entry["resolved"] != tarball or known["dist"]["tarball"] != tarball:
        broken.append(f"{shown}: it does not come from npm's own address.")
    if not re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", str(entry["integrity"])) or entry["integrity"] != known["dist"]["integrity"]:
        broken.append(f"{shown}: its fingerprint is not npm's.")
    for key in SAYS:
        theirs = known.get(key)
        if key == "funding" and isinstance(theirs, str):
            theirs = {"url": theirs}  # As npm writes it in the lock.
        if not same(entry.get(key), theirs):
            broken.append(f"{shown}: its {key} is not what npm says.")
    for key in NEEDS:
        theirs = {one: wanted for one, wanted in known.get(key, {}).items() if key != "dependencies" or one not in known.get("optionalDependencies", {})}
        if entry.get(key, {}) != theirs:
            broken.append(f"{shown}: what it needs is not what npm says.")
        if not set(theirs) <= set(was.get(key, {})) or not all(RANGE.fullmatch(str(wanted)) for wanted in theirs.values()):
            broken.append(f"{shown}: it needs something that the version before it did not.")
    earlier = document["versions"].get(was["version"])
    if earlier is None or any(not same(earlier.get(key), known.get(key)) for key in STAYS):
        broken.append(f"{shown}: its commands, where it runs or what is optional are not what they were.")
    if entry.get("hasInstallScript") or known.get("hasInstallScript") or {"preinstall", "install", "postinstall"} & set(known.get("scripts", {})):
        broken.append(f"{shown}: it runs something when it is installed.")
    if any(known.get(key) for key in HIDES):
        broken.append(f"{shown}: npm says something of it that a person has to look at.")
    if now - datetime.datetime.fromisoformat(document["time"][version].replace("Z", "+00:00")) < AGE:
        broken.append(f"{shown}: it is less than {AGE.days} days old.")
    if noted(notices, name, version):
        broken.append(f"{shown}: it has a notice itself.")
    between = sorted(number(one) for one in document["versions"] if VERSION.fullmatch(one) and number(was["version"]) < number(one) < number(version))
    if any(not noted(notices, name, ".".join(map(str, one))) for one in between):
        broken.append(f"{shown}: a lower version ends the notice too.")
    return broken
