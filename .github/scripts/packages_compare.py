#!/usr/bin/env python3
"""Whether two built sites are the same, byte for byte. Nothing runs this by itself yet.

    python3 .github/scripts/packages_compare.py main/ update/

Ends with 0 only if they are. 1: they differ. 2: it could not tell. It believes nothing that a build says of itself:
it reads every file of both. It has to run where neither was built, from main's code, because a package that is bad could change it.
The same bytes say that this update changes nothing for visitors. They do not say that a package is harmless: that is what the age, the
notices and the fingerprints in package_rules.py are for.
"""

import os
import pathlib
import re
import stat
import sys

# A folder without these is no site.
HAS_TO = ("index.html", "es/index.html", "fr/index.html")
SHOWN = 20
PLAIN = re.compile(r"[A-Za-z0-9._/-]{1,150}")


class Unsure(Exception):
    """A folder is not a built site. Then nothing can be said."""


def files(folder):
    """Every file and folder below, {path: bytes, or None for a folder}. Links and the like are not files of a site."""
    found = {}

    def walk(at, prefix):
        for entry in sorted(os.scandir(at), key=lambda one: one.name):
            name, mode = prefix + entry.name, entry.stat(follow_symlinks=False).st_mode
            if stat.S_ISDIR(mode):
                found[name + "/"] = None
                walk(entry.path, name + "/")
            elif stat.S_ISREG(mode):
                found[name] = pathlib.Path(entry.path).read_bytes()
            else:
                raise Unsure("Something in a folder is neither a file nor a folder.")
    if os.path.islink(folder):
        raise Unsure("A folder is a link.")
    walk(folder, "")
    if not all(found.get(name) for name in HAS_TO):
        raise Unsure("A folder is not a whole site.")
    return found


def differences(one, other):
    return sorted(name for name in set(one) | set(other) if name not in one or name not in other or one[name] != other[name])


def main(argv, say=print):
    try:
        first, second = argv
        if os.path.samefile(first, second):
            raise Unsure("Both are the same folder.")
        one, other = files(first), files(second)
    except Unsure as problem:
        say(f"Could not tell: {problem}")
        return 2
    except (OSError, ValueError, RecursionError) as problem:
        say(f"Could not tell: {type(problem).__name__}.")
        return 2
    found = differences(one, other)
    for name in found[:SHOWN]:
        say(f"differs: {name if PLAIN.fullmatch(name) else 'a file with an unusual name'}")
    say(f"{len(found)} of {len(set(one) | set(other))} files and folders differ." if found else f"The same: {sum(content is not None for content in one.values())} files.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
