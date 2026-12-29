"""Whether the made-up rounds in the site's fixtures are still what the parts write. Apart from test_arena.py, because wrong.py must not run it: it
would notice every mistake, and so hide a rule that no other test holds."""

import json
import unittest

import made_up


class MadeUp(unittest.TestCase):
    """The rounds that the site's tests are fed with. They are the parts' own, so the page is tried with what the parts really write."""

    def test_they_are_what_the_parts_write_today(self):
        there = {file.stem: file.read_text() for file in made_up.FOLDER.glob("*.json")}
        self.assertEqual(there, {case: made_up.text(value) for case, value in made_up.rounds().items()}, "run made_up.py")

    def test_each_names_the_image_that_no_real_one_has(self):
        self.assertEqual({json.loads((made_up.FOLDER / f"{case}.json").read_text())["image"] for case in made_up.CASES}, {"0" * 40})
