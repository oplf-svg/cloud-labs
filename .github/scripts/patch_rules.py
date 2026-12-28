"""The fixed rules for a fix that a model wrote (repair.py). A fix is a list of exact pieces to find and what stands there instead, and
one new test. It may change C# that is there under src/, and add one test class. No project file, no package, no existing test, no
script, no new file elsewhere; and nothing that a reader of the pull request would not see. The words of this file name every rule
that is broken, so they may be printed.
"""

import difflib
import re
import unicodedata

SOURCE = re.compile(r"src/Platform\.[A-Za-z]+/[A-Za-z0-9]+\.cs")
TEST = re.compile(r"tests/Platform\.Tests/([A-Za-z0-9]+Tests)\.cs")
LINES, WIDTH, CHANGES = 200, 300, 20


class Broken(Exception):
    """Why a fix is not applied, in words of this file."""


def seen(text):
    """Whether everything in it shows on a page: no control or format characters, no private ones, no other ends of lines."""
    return all(one in "\n\t" or unicodedata.category(one) not in ("Cc", "Cf", "Co", "Cn", "Cs", "Zl", "Zp") for one in text)


def words_to_the_compiler(text):
    return [line.strip() for line in text.split("\n") if line.lstrip().startswith("#")]


def places(text, piece):
    """Where it begins, counting those that overlap too."""
    return [match.start() for match in re.finditer(f"(?={re.escape(piece)})", text)]


def formed(changes):
    return isinstance(changes, list) and 0 < len(changes) <= CHANGES and all(
        isinstance(one, dict) and set(one) == {"path", "find", "replace"} and all(isinstance(value, str) for value in one.values()) for one in changes)


def examined(changes, tree):
    """(what is broken, {path: new text})."""
    if not formed(changes):
        return ["The changes are not of the form that they have to be."], {}
    broken, files, spans, tests = [], {}, {}, []
    there = {path.casefold() for path in tree}
    for one in changes:
        path, find, new = one["path"], one["find"], one["replace"]
        if not seen(new):
            broken.append("A change has a character that cannot be seen.")
        if not find:
            name = TEST.fullmatch(path)
            if not name:
                broken.append("A new file may only be a test, tests/Platform.Tests/<Name>Tests.cs.")
            elif path.casefold() in there:
                broken.append("A new test has the name of a file that is there already.")
            else:
                tests.append(path)
                files[path] = new
                if not (re.search(r"(?m)^namespace Platform\.Tests;$", new) and re.search(rf"(?m)^public (?:sealed )?class {name[1]}\b", new) and re.search(r"\[(?:Fact|Theory)\b", new)):
                    broken.append("The new file is not a test class of its own name in Platform.Tests.")
            continue
        if not SOURCE.fullmatch(path) or path not in tree:
            broken.append("A file outside the C# of src/ may not be changed.")
            continue
        at = places(tree[path], find)
        if len(at) != 1:
            broken.append("A piece to find is not there exactly once.")
        elif find == new:
            broken.append("A change changes nothing.")
        else:
            spans.setdefault(path, []).append((at[0], at[0] + len(find), new))
    for path, some in spans.items():
        some.sort()
        if any(after[0] < before[1] for before, after in zip(some, some[1:])):
            broken.append("Two changes overlap.")
            continue
        text = tree[path]
        for start, end, new in reversed(some):
            text = text[:start] + new + text[end:]
        files[path] = text
    if not spans:
        broken.append("There is no fix, only a test.")
    if len(tests) != 1:
        broken.append("There has to be exactly one new test file.")
    count = 0
    for path, text in files.items():
        old, new = tree.get(path, ""), text
        if words_to_the_compiler(old) != words_to_the_compiler(new):
            broken.append("An instruction to the compiler (#) was added, changed or taken away.")
        # The first two lines name the files, and are not of them.
        changed = [line for line in list(difflib.unified_diff(old.split("\n"), new.split("\n"), n=0, lineterm=""))[2:] if line[0] in "+-"]
        count += len(changed)
        if any(len(line) > WIDTH + 1 for line in changed if line[0] == "+"):
            broken.append(f"One of the changed lines is longer than {WIDTH} characters.")
    if count > LINES:
        broken.append(f"More than {LINES} lines differ.")
    return sorted(set(broken), key=broken.index), files


def problems(changes, tree):
    """Every broken rule. tree: {path: text} of all C# files that are there. None broken is the only yes."""
    return examined(changes, tree)[0]


def applied(changes, tree):
    """{path: new text} of each file that differs."""
    broken, files = examined(changes, tree)
    if broken:
        raise Broken(" ".join(broken))
    return files


def test_class(changes):
    """The name of the new test's class, for the runner of the tests."""
    (name,) = [TEST.fullmatch(one["path"])[1] for one in changes if not one["find"]]
    return f"Platform.Tests.{name}"
