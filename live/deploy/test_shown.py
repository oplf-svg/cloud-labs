"""shown.py against a pretended receiver. Nothing real is called."""

import json
import unittest

import shown

HERE = "https://ca-live.example.uksouth.azurecontainerapps.io"
HOME = "oplf-svg/cloud-labs"


def one(number, created="2026-12-20T00:00:00Z", attempt=1, status="completed"):
    return {"run": number, "attempt": attempt, "status": status, "created_at": created}


def github(number, created="2026-12-20T00:00:00Z", fork=False):
    return {"run": number, "attempt": 1, "created": created, "fork": fork}


class Receiver:
    def __init__(self, *runs, repository=HOME, script=None):
        self.body, self.script, self.asked = json.dumps({"repository": repository, "runs": list(runs)}).encode(), list(script or ()), []

    def __call__(self, method, url, headers=None, body=None):
        self.asked.append((method, url, headers, body))
        answer = self.script.pop(0) if self.script else (200, self.body)
        if isinstance(answer, Exception):
            raise answer
        return answer[0], {}, answer[1]


def read(receiver):
    return shown.runs(HERE, receiver, HOME, lambda _: None)


FULL = [one(number) for number in range(150, 100, -1)]


class Shown(unittest.TestCase):
    def test_the_runs(self):
        receiver = Receiver(one(42, attempt=2), one(41, status="in_progress"))
        self.assertEqual(read(receiver)[0], {42: (2, "completed"), 41: (1, "in_progress")})
        self.assertEqual(receiver.asked, [("GET", f"{HERE}/live.json", {"Accept": "application/json"}, None)])

    def test_a_full_list_is_cut_off_after_its_oldest(self):
        found, could = read(Receiver(*FULL))
        self.assertEqual(len(found), 50)
        self.assertTrue(could(github(120)))
        self.assertTrue(could(github(1, "2026-12-20T00:00:01Z")))
        self.assertFalse(could(github(999, "2026-12-19T23:59:59Z")))
        # Made in the same second as the oldest one shown: the number decides, as in the receiver's own order.
        self.assertTrue(could(github(101)))
        self.assertFalse(could(github(100)))

    def test_a_short_list_would_show_every_run(self):
        # Else a database that lost its rows would be green.
        for runs in ((), (one(42),), FULL[:49]):
            self.assertTrue(read(Receiver(*runs))[1](github(1, "2026-12-17T00:00:00Z")))

    def test_a_forks_run_is_never_shown(self):
        self.assertFalse(read(Receiver(one(42)))[1](github(43, fork=True)))

    def test_it_asks_again_and_then_says_no_address(self):
        self.assertEqual(read(Receiver(one(42), script=[OSError(HERE), (503, b"")]))[0], {42: (1, "completed")})
        with self.assertRaises(shown.Unread) as red:
            read(Receiver(script=[OSError(HERE), (503, b""), (404, HERE.encode())]))
        self.assertNotIn("azurecontainerapps", str(red.exception))

    def test_another_answer_is_refused(self):
        wrong = [Receiver(one(42), repository="oplf-svg/other"), Receiver(one(42), one(42)), Receiver(one(41), one(42)), Receiver(*(one(n) for n in range(151, 100, -1))),
                 Receiver(one(42) | {"run": "42"}), Receiver(one(42) | {"run": True}), Receiver(one(42) | {"attempt": None}), Receiver(one(42) | {"created_at": "today"}),
                 Receiver(one(42) | {"status": None}), Receiver({"run": 42}), *(Receiver(script=[(200, body)]) for body in (b"", b"[]", b"{}", b"null", b"<html>"))]
        for number, receiver in enumerate(wrong):
            with self.subTest(number=number), self.assertRaises(shown.Unread):
                read(receiver)


if __name__ == "__main__":
    unittest.main()
