#!/usr/bin/env python3
"""Which packages of the site have a security notice, and the smallest update that ends each. Nothing runs this by itself yet.

    python3 .github/scripts/packages_find.py site/package-lock.json

It holds no key and changes nothing. It asks OSV about every package version in the lock, and npm about those that have a notice.
For each it names the lowest newer version without one, which is the only one that package_rules.py lets through. If that version is
younger than seven days, it waits: a hijacked package is usually found within days. Sends only public names and versions, and prints
nothing that is not in a known form. No answer is an error, never "nothing found". "ready" says only that the version is there and old
enough: package_rules.py has the last word, and refuses more (one that npm calls deprecated, or another copy that keeps its notice).
"""

import datetime
import http.client
import json
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from package_rules import AGE, NAME, PLACE, VERSION, VERSIONS, Broken, name_of, number, read

OSV = "https://api.osv.dev/v1/"
NPM = "https://registry.npmjs.org/"
# An attack that OSV knows. If it does not know this one, its silence about the others means nothing.
KNOWN = ("debug", "4.4.2")
AT_ONCE = 500
LARGEST = 100_000_000


def locked(lock):
    """Every (name, version) of npm in the lock, once, and those of them that our own package.json files ask for."""
    found, ours, first = set(), set(), set()
    for place, entry in lock["packages"].items():
        if PLACE not in place:
            ours |= {name for key in VERSIONS for name in entry.get(key, {})}
        elif not entry.get("link"):
            name = entry.get("name", name_of(place))
            if not NAME.fullmatch(name) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.+-]+)?", str(entry.get("version"))):
                raise Broken("The lock holds something that is not a package with a version.")
            found.add((name, entry["version"]))
            if place.count(PLACE) == 1:
                first.add((name_of(place), entry["version"]))
    if not found:
        raise Broken("The lock holds no package.")
    return sorted(found), {one for one in first if one[0] in ours}


def find(lock, noticed, registry, notices, now):
    """What to do about each noticed package version. noticed(packages): those of them that have a notice. registry and notices as in
    package_rules.py. state is ready, young (the version is there, and has to wait), none (no newer version is without a notice) or
    early (what we have is no plain version, such as 1.0.0-rc.4, so a person looks)."""
    packages, ours = locked(lock)
    found = []
    for name, version in noticed(packages):
        one = {"package": name, "from": version, "to": None, "how": "direct" if (name, version) in ours else "override", "state": "none"}
        found.append(one)
        if not VERSION.fullmatch(version):
            one["state"] = "early"
            continue
        document = registry(name)
        if document["name"] != name:
            raise Broken("npm answered about another package.")
        newer = sorted((number(other), other) for other in document["versions"] if VERSION.fullmatch(other) and number(other) > number(version))
        for _, other in newer:
            if not notices(name, other):
                since = datetime.datetime.fromisoformat(document["time"][other].replace("Z", "+00:00"))
                one |= {"to": other, "state": "ready" if now - since >= AGE else "young"}
                break
    return found


def answer(url, body=None, opener=urllib.request.urlopen):
    data = None if body is None else json.dumps(body).encode()
    with opener(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}), timeout=60) as reply:
        text = reply.read(LARGEST + 1)
    if len(text) > LARGEST:
        raise Broken("An answer is too long.")
    return json.loads(text)


def asked(packages, get=answer):
    """The packages that OSV has a notice for. The known attack is in each question, so that none is answered with nothing."""
    found = []
    for start in range(0, len(packages), AT_ONCE):
        some = [KNOWN, *packages[start:start + AT_ONCE]]
        results = get(OSV + "querybatch", {"queries": [{"package": {"ecosystem": "npm", "name": name}, "version": version} for name, version in some]})["results"]
        if len(results) != len(some):
            raise Broken("OSV did not answer every question.")
        if not any(one["id"].startswith("MAL-") for one in results[0].get("vulns", [])):
            raise Broken("OSV does not know an attack that it has to know.")
        found += [package for package, result in zip(some[1:], results[1:]) if result.get("vulns") or result.get("next_page_token")]
    return found


def main(argv, get=answer, now=None, say=print):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        (path,) = argv
        lock = read(pathlib.Path(path).read_text(encoding="utf-8"))
        found = find(lock, lambda packages: asked(packages, get), lambda name: get(NPM + urllib.parse.quote(name, safe="@")),
                     lambda name, version: asked([(name, version)], get), now)
    except Broken as problem:
        say(f"Not answered: {problem}")
        return 1
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError) as problem:
        # An answer that cannot be read may quote itself, so only the kind of problem is said.
        say(f"Not answered: {type(problem).__name__}.")
        return 1
    say(json.dumps(found, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
