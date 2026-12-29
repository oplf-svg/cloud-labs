"""LAWS.md names a file or a test for each law that is held. Here: that each one of this repo is still there, that every row has one,
that the numbers in its first lines are those of its tables, and that no law stands there twice. Whether a test is enough for its law
is for a reader, and so is whatever is in the other repo."""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
TEXT = (ROOT / "LAWS.md").read_text()
OTHER = "https://github.com/oplf-svg/webhook-platform"
LINK = re.compile(r"\[(`?)([^\]`]+)`?\]\(([^)]+)\)")


def part(title):
    """What stands under a heading, up to the next one."""
    return re.split(r"^## ", TEXT.split(f"\n## {title}\n")[1], flags=re.M)[0]


def rows(title):
    """The cells of each row of the only table under a heading, without its first two lines."""
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in part(title).splitlines() if line.startswith("|")][2:]


def names(text):
    return [one.strip().lower() for one in text.split(", ")]


def anchors(path):
    """The addresses inside a page, as GitHub makes them from its headings."""
    return [re.sub(r"[^\w\- ]", "", line.lstrip("# ").lower()).replace(" ", "-") for line in path.read_text().splitlines() if line.startswith("#")]


class Laws(unittest.TestCase):
    def test_every_link_leads_to_what_it_names(self):
        commits = set()
        for code, name, link in LINK.findall(TEXT):
            with self.subTest(name=name, link=link):
                if link.startswith("https://"):
                    if link != OTHER:
                        # Not looked at from here, so it has to name the commit at which it was.
                        found = re.fullmatch(re.escape(OTHER) + r"/blob/([0-9a-f]{40})/[\w./-]+", link)
                        self.assertTrue(found)
                        commits.add(found[1])
                    continue
                file, _, anchor = link.partition("#")
                path = ROOT / file
                self.assertTrue(path.is_file())
                self.assertTrue(path.read_text().strip())
                if anchor:
                    self.assertIn(anchor, anchors(path))
                if code and name != path.name:
                    text = path.read_text()
                    self.assertRegex(text, rf"def {re.escape(name)}\(" if name.startswith("test_") else rf"(?<!\w){re.escape(name)}(?!\w)")
                    self.assertNotRegex(text, rf"@unittest\.skip.*\n\s*def {re.escape(name)}\(")
        self.assertEqual(len(commits), 1)

    def test_every_law_is_sorted_once_and_counted(self):
        held = rows("Held")
        for law, by, _ in held:
            self.assertTrue(any(code for code, _, _ in LINK.findall(by)), law)
        lines = [line for line in part("Questions for every change").splitlines() if re.match(r"\d", line)]
        questions = [re.fullmatch(r"(\d+)\. \*\*.+\?\*\* \((.+)\)", line) for line in lines]
        self.assertNotIn(None, questions)
        self.assertEqual([int(one[1]) for one in questions], list(range(1, len(questions) + 1)))
        asked = [law for one in questions for law in names(one[2])]
        apart = [law for _, laws in rows("Nothing to pass or fail") for law in names(laws)]
        other = re.findall(r"[^,()]+ \([^)]+\)", part("Other names").split(": ", 1)[1])
        others = [law for one in other for law in re.split(r" and (?!leaky|coupling)", one.split(" (")[0].strip())]
        laws = [law.lower() for law, *_ in held] + asked + apart
        self.assertEqual(sorted({law for law in laws + [one.lower() for one in others] if (laws + [one.lower() for one in others]).count(law) > 1}), [])
        total = len(laws) + len(others)
        said = [int(number) for number in re.findall(r"\d+", TEXT.split("\n\n")[1])]
        self.assertEqual(said, [total, len(held), len(asked), len(questions), len(apart), len(others), total, len(questions)])
        self.assertIn(f"sorts {total} laws of engineering by what can be done with them: {len(questions)} questions", (ROOT / "README.md").read_text())
