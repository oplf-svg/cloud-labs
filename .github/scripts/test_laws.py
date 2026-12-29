"""LAWS.md names a file or a test for each law that is held. Here: that each one of this repo is still there, that the numbers in its
first lines are those of its tables, and that no law stands there twice. Whether a test is enough for its law is for a reader."""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
TEXT = (ROOT / "LAWS.md").read_text()
OTHER = "https://github.com/oplf-svg/webhook-platform"


def names(text):
    return [one.strip() for one in text.split(", ")]


class Laws(unittest.TestCase):
    def test_what_holds_a_law_is_there(self):
        found = re.findall(r"\[`([^`]+)`\]\(([^)]+)\)", TEXT)
        self.assertGreater(len(found), 50)
        for name, link in found:
            with self.subTest(name=name, link=link):
                if link.startswith(OTHER):
                    # Not looked at from here, so it has to name the commit at which it was.
                    self.assertRegex(link, r"/blob/[0-9a-f]{40}/")
                    continue
                path = ROOT / link
                self.assertTrue(path.is_file())
                self.assertTrue(name == path.name or re.search(rf"\b{re.escape(name)}\b", path.read_text()))

    def test_the_numbers_are_those_of_the_tables(self):
        held = re.findall(r"^\| ([^|]+) \| \[`", TEXT, re.M)
        questions = re.findall(r"^\d+\. \*\*.+\*\* \((.+)\)$", TEXT, re.M)
        asked = [law for line in questions for law in names(line)]
        apart = [law for line in re.findall(r"^\| [^|]+ \| ([^|`\[]+) \|$", TEXT.split("## Nothing to pass or fail")[1], re.M) if line != "Laws" and "---" not in line for law in names(line)]
        said = [int(number) for number in re.findall(r"\d+", TEXT.split("\n\n")[1])]
        total, *parts = said[:6]
        self.assertEqual(parts[:1] + parts[1:4], [len(held), len(asked), len(questions), len(apart)])
        self.assertEqual(total, len(held) + len(asked) + len(apart) + parts[4])
        laws = [law.lower() for law in held + asked + apart]
        self.assertEqual(sorted(law for law in set(laws) if laws.count(law) > 1), [])
