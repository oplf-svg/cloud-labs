"""patient.py: what is asked again, how often, and for how long at most."""

import unittest
import urllib.error

import patient


def refused(code):
    return urllib.error.HTTPError("https://api.github.com/x", code, "words", {}, None)


class Ask:
    def __init__(self, *said, took=0, clock=None):
        self.said, self.tried, self.took, self.clock = list(said), 0, took, clock

    def __call__(self):
        self.tried += 1
        if self.clock:
            self.clock[0] += self.took
        said = self.said.pop(0) if len(self.said) > 1 else self.said[0]
        if isinstance(said, Exception):
            raise said
        return said


class Patience(unittest.TestCase):
    def setUp(self):
        self.waits, self.clock = [], [0]

        def sleep(wait):
            self.waits.append(wait)
            self.clock[0] += wait

        self.patience = patient.Patience(sleep=sleep, clock=lambda: self.clock[0])

    def test_one_passing_answer_or_error_is_asked_again(self):
        for bad in (502, refused(503), refused(429), OSError(), urllib.error.URLError("x")):
            ask = Ask(bad, 200)
            self.assertEqual(patient.Patience(sleep=lambda wait: None)(ask, lambda said: said), 200)
            self.assertEqual(ask.tried, 2)

    def test_a_lasting_one_comes_back_as_it_was(self):
        self.assertEqual(self.patience(Ask(502), lambda said: said), 502)
        self.assertLessEqual(sum(self.waits), 60)
        with self.assertRaises(urllib.error.HTTPError):
            self.patience(Ask(refused(502)))

    def test_a_refusal_is_never_asked_again(self):
        for code in (401, 403, 404, 422):
            ask = Ask(refused(code))
            with self.assertRaises(urllib.error.HTTPError):
                self.patience(ask)
            self.assertEqual(ask.tried, 1)
            ask = Ask(code)
            self.assertEqual((self.patience(ask, lambda said: said), ask.tried), (code, 1))

    def test_about_a_minute_for_all_questions_of_a_job(self):
        for _ in range(100):
            self.patience(Ask(502), lambda said: said)
        self.assertLessEqual(sum(self.waits), 60)

    def test_the_time_of_a_request_that_failed_counts(self):
        ask = Ask(OSError(), took=30, clock=self.clock)
        with self.assertRaises(OSError):
            self.patience(ask)
        self.assertEqual(ask.tried, 2)

    def test_it_waits_as_long_as_retry_after_says(self):
        for first in (urllib.error.HTTPError("u", 429, "w", {"Retry-After": "20"}, None), patient.answer({"retry-after": "20"}, 429)):
            self.waits.clear()
            self.patience.spent = 0
            self.patience(Ask(first, (200,)), lambda said: said[0])
            self.assertEqual(self.waits, [20])

    def test_a_retry_after_beyond_the_minute_ends_it_at_once(self):
        ask = Ask(urllib.error.HTTPError("u", 429, "w", {"Retry-After": "3600"}, None))
        with self.assertRaises(urllib.error.HTTPError):
            self.patience(ask)
        ask2 = Ask(patient.answer({"Retry-After": "61"}, 429))
        self.assertEqual(self.patience(ask2, lambda said: said[0]), (429,))
        self.assertEqual((ask.tried, ask2.tried, self.waits), (1, 1, []))

    def test_an_error_that_is_not_githubs_is_not_touched(self):
        ask = Ask(ValueError("x"))
        with self.assertRaises(ValueError):
            self.patience(ask)
        self.assertEqual(ask.tried, 1)


if __name__ == "__main__":
    unittest.main()
