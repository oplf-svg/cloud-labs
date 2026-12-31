"""unlike.py: what a deploy says when its plan is not the one that was looked at."""

import json
import unittest

import unlike

ENV = {"GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "7", "GITHUB_RUN_ATTEMPT": "1"}
APP = "azapi_resource.app[0]"


def change(image="ghcr.io/one", url="signature-of-before", actions=("update",), **after):
    return {"actions": list(actions), "before": {"body": {"url": url}, "tags": {}}, "after": {"body": {"image": image}, "tags": {}} | after, "after_unknown": {"output": True}}


def looked(*moves, settings=None, env=ENV):
    return unlike.handed(list(moves) or [(APP, change())], settings or {"on": True}, env, "key")


def said(then, *moves, settings=None, env=ENV, key="key"):
    return unlike.differences(then, list(moves) or [(APP, change())], settings or {"on": True}, env, key)


class Unlike(unittest.TestCase):
    def test_the_resource_and_the_path_are_named(self):
        self.assertEqual(said(looked(), (APP, change(image="ghcr.io/two"))), [f"{APP}: differs at after.body.image"])
        self.assertEqual(said(looked(), (APP, change(url="signature-of-now"))), [f"{APP}: differs at before.body.url"])

    def test_no_value_and_no_path_is_handed_over_or_said(self):
        handed = looked()
        self.assertNotIn("signature", handed)
        self.assertNotIn("ghcr", handed)
        self.assertNotIn("body", handed)
        self.assertNotIn("\n", handed)
        self.assertNotIn("signature", "".join(said(handed, (APP, change(url="signature-of-now")))))

    def test_equal_values_at_two_paths_do_not_look_equal(self):
        entries = json.loads(looked((APP, change(image="same", url="same"))))[APP]
        values = [entries[start + 8 : start + 16] for start in range(0, len(entries), 16)]
        self.assertEqual(len(values), len(set(values)))

    def test_a_path_that_only_one_of_the_two_has(self):
        self.assertEqual(said(looked(), (APP, change(extra=1))), [f"{APP}: differs at after.extra"])
        self.assertEqual(said(looked((APP, change(extra=1)))), [f"{APP}: differs at 1 path(s) that only the looked-at plan has"])

    def test_an_empty_list_is_not_nothing(self):
        self.assertEqual(said(looked(), (APP, change(extra=[]))), [f"{APP}: differs at after.extra"])

    def test_a_resource_that_only_one_of_the_two_changes(self):
        both = [(APP, change()), ("azapi_resource.lost[0]", change())]
        self.assertEqual(said(looked(), *both), ["azapi_resource.lost[0]: only this plan changes it"])
        self.assertEqual(said(looked(*both)), ["azapi_resource.lost[0]: only the looked-at plan changes it"])

    def test_the_actions_the_settings_and_the_run(self):
        self.assertEqual(said(looked(), (APP, change(actions=("delete", "create")))), [f"{APP}: differs at actions[0], actions[1]"])
        self.assertEqual(said(looked(), settings={"on": False}), ["the settings file: differs at on"])
        self.assertEqual(said(looked(), env=ENV | {"GITHUB_RUN_ATTEMPT": "2"}), ["the run: differs at GITHUB_RUN_ATTEMPT"])

    def test_a_long_list_is_cut_and_a_path_stays_on_its_line(self):
        many = {f"k{number}": number for number in range(50)}
        line, = said(looked(), (APP, change(**many)))
        self.assertTrue(line.endswith("and 20 more"), line)
        line, = said(looked(), (APP, change(**{"a\n::error::b": 1})))
        self.assertNotIn("\n", line)

    def test_what_cannot_be_compared_says_so(self):
        for then in ("", "no json", "[]", '{"a": 1}', '{"a": "zz"}', '{"a\\nb": ""}', "1" * 5000, "[" * 5000):
            with self.subTest(then=then[:20]):
                self.assertEqual(said(then), [unlike.NOTHING])

    def test_too_much_is_not_handed_over(self):
        self.assertEqual(looked((APP, change(**{f"k{number}": number for number in range(3000)}))), "")

    def test_nothing_found_says_so(self):
        self.assertEqual(said(looked()), [unlike.NOWHERE])


if __name__ == "__main__":
    unittest.main()
