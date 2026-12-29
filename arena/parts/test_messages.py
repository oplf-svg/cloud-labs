import http.client
import json
import pathlib
import unittest

import common
import messages

SAMPLE = json.loads((pathlib.Path(__file__).parent / "samples" / "stored.json").read_text())
ROUND, NUMBER = SAMPLE["round"], SAMPLE["number"]
SECRET = b"arena-secret-for-the-tests-0123456789"


class WhatTheRealReceiverWrote(unittest.TestCase):
    """samples/stored.json comes from webhook-platform's own program, not from here."""

    def test_the_message_is_the_one_that_it_took(self):
        self.assertEqual(messages.body(ROUND, NUMBER).decode(), SAMPLE["body"])
        self.assertEqual((SAMPLE["status"], SAMPLE["forged"]), (202, [401, 400, 401]))

    def test_the_judge_expects_exactly_what_it_wrote(self):
        record, delivery = messages.stored(ROUND, NUMBER)
        self.assertEqual(common.packed(record), SAMPLE["record"])
        self.assertEqual(common.packed(delivery), {name: value for name, value in SAMPLE["delivery"].items() if name != "received_at"})


class Messages(unittest.TestCase):
    def test_no_two_are_the_same_in_a_round_or_in_another(self):
        rounds = ["20261228-233000-abc123", "20261228-233000-abc124", "20261228-233500-abc123"]
        sent = [messages.body(round_, number) for round_ in rounds for number in [*messages.NUMBERS, *messages.FORGED, messages.TRIAL]]
        self.assertEqual(len(sent), len(set(sent)))
        self.assertEqual(len(messages.NUMBERS), 51)

    def test_forged_ones_are_of_three_kinds_and_none_is_signed_rightly(self):
        kinds = set()
        for number in messages.FORGED:
            sent, signature = messages.forged(ROUND, number, SECRET)
            self.assertNotEqual(signature, messages.sign(SECRET, sent))
            kinds.add("none" if signature is None else "changed" if sent != messages.body(ROUND, number) else "other secret")
        self.assertEqual(kinds, {"none", "changed", "other secret"})

    def test_the_id_has_githubs_form_and_no_signature_is_no_header(self):
        given = messages.headers(ROUND, 1, None)
        self.assertRegex(given["x-github-delivery"], r"\A[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-8[0-9a-f]{3}-[0-9a-f]{12}\Z")
        self.assertNotIn("x-hub-signature-256", given)


class Asking(unittest.TestCase):
    def test_no_answer_and_half_an_answer_are_the_same(self):
        for problem in (http.client.IncompleteRead(b""), http.client.BadStatusLine(""), TimeoutError(), ConnectionResetError()):
            with self.subTest(problem=type(problem).__name__):
                world = common.World()

                def broken(*_, problem=problem, **__):
                    raise problem
                world._web.open = broken
                self.assertEqual(world.ask("GET", "https://example.org/"), (0, b""))


class Settings(unittest.TestCase):
    def test_a_name_outside_the_arena_ends_the_start(self):
        import stand_in
        good = stand_in.GIVEN
        self.assertEqual(common.settings(*good, read=good.get), good)
        for name, value in (("ARENA_TARGET", "live-receiver"), ("ARENA_RECORDS", "live"), ("ARENA_ADDRESS", "https://example.org"), ("ARENA_SECRET", "/live-receiver/github-secret"),
                            ("ARENA_BROKEN", "7"), ("ARENA_ON", ""), ("ARENA_COPIES", "0"), ("ARENA_GOOD", "$LATEST"), ("ARENA_TARGET", "arena-target\n")):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                common.settings(*good, read=(good | {name: value}).get)


if __name__ == "__main__":
    unittest.main()
