"""once.py against a pretended Firestore. Nothing real is called."""

import hashlib
import io
import unittest
import urllib.parse
from contextlib import redirect_stdout

import once

PROJECT = "showcase-live-test"


def run(repository, number, seen):
    name = hashlib.sha256(f"{repository}#{number}".encode()).hexdigest()
    return {"name": f"projects/{PROJECT}/databases/(default)/documents/runs/{name}", "fields": {"seen": {"integerValue": str(seen)}}}


def delivery(fingerprint, repository=None, number=None):
    document = {"name": f"projects/{PROJECT}/databases/(default)/documents/deliveries/{fingerprint}"}
    if repository:
        document["fields"] = {"about": {"stringValue": f"{repository}#{number}"}}
    return document


class Pretended:
    """deploy.py's google() for Firestore alone: each collection's documents, a few to a page. It keeps the URLs it was asked."""

    def __init__(self, runs=(), deliveries=(), missing=False, page=2):
        self.collections = {"runs": list(runs), "deliveries": list(deliveries)}
        self.missing, self.page, self.asked = missing, page, []

    def __call__(self, method, url, body=None, missing=False):
        self.asked.append((method, url, missing))
        if self.missing:
            return None
        parts = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parts.query)
        documents = self.collections[parts.path.rsplit("/", 1)[-1]]
        start = int(query.get("pageToken", ["0"])[0])
        answer = {"documents": documents[start:start + self.page]} if documents[start:start + self.page] else {}
        if start + self.page < len(documents):
            answer["nextPageToken"] = str(start + self.page)
        return answer


def checked(store, **options):
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            once.check(store, PROJECT, **options)
        except once.Broken as problem:
            return out.getvalue(), str(problem)
    return out.getvalue(), None


class Once(unittest.TestCase):
    def test_each_delivery_counted_once_is_green_over_several_pages(self):
        store = Pretended([run("oplf-svg/cloud-labs", 41, 3), run("oplf-svg/cloud-labs", 42, 1), run("oplf-svg/cloud-labs", 43, 1)],
                          [*(delivery(c * 64, "oplf-svg/cloud-labs", 41) for c in "abc"), delivery("d" * 64, "oplf-svg/cloud-labs", 42),
                           delivery("e" * 64, "oplf-svg/cloud-labs", 43), delivery("0" * 64)])
        out, broken = checked(store)
        self.assertIsNone(broken)
        self.assertEqual(out, "once: runs checked 3, seen==stored 3, mismatches 0\n")
        self.assertEqual(len(store.asked), 2 + 3)

    def test_a_delivery_worked_on_twice_is_red(self):
        out, broken = checked(Pretended([run("oplf-svg/cloud-labs", 41, 2)], [delivery("a" * 64, "oplf-svg/cloud-labs", 41)]))
        self.assertEqual(broken, "once does not hold: runs checked 1, seen==stored 0, mismatches 1.")
        self.assertIn("mismatches 1", out)

    def test_a_stored_delivery_that_was_not_counted_is_red(self):
        _, broken = checked(Pretended([run("oplf-svg/cloud-labs", 41, 1)], [delivery(c * 64, "oplf-svg/cloud-labs", 41) for c in "ab"]))
        self.assertIsNotNone(broken)

    def test_a_delivery_about_a_run_that_is_not_there_is_red(self):
        _, broken = checked(Pretended([], [delivery("a" * 64, "oplf-svg/cloud-labs", 41)]))
        self.assertEqual(broken, "once does not hold: runs checked 0, seen==stored 0, mismatches 1.")

    def test_no_database_yet_is_nothing_to_check(self):
        out, broken = checked(Pretended(missing=True))
        self.assertIsNone(broken)
        self.assertEqual(out, "once: nothing was checked: there is no database yet.\n")

    def test_a_database_without_a_run_is_nothing_checked_and_no_three_numbers(self):
        # A ping is stored too: still no run.
        for deliveries in ((), (delivery("e" * 64),)):
            out, broken = checked(Pretended([], deliveries))
            self.assertIsNone(broken)
            self.assertEqual(out, "once: nothing was checked: the database holds no run.\n")

    def test_where_runs_are_expected_nothing_checked_is_red(self):
        for store, why in ((Pretended(missing=True), "there is no database yet"), (Pretended(), "the database holds no run")):
            out, broken = checked(store, expected=True)
            self.assertEqual(broken, f"once was not counted: {why}.")
            self.assertNotIn("runs checked", out)

    def test_it_only_reads_and_only_one_field_of_each(self):
        store = Pretended([run("oplf-svg/cloud-labs", 41, 1)], [delivery("a" * 64, "oplf-svg/cloud-labs", 41)])
        checked(store)
        for method, url, missing in store.asked:
            self.assertEqual(method, "GET")
            self.assertTrue(missing)
            parts = urllib.parse.urlsplit(url)
            self.assertEqual(parts.netloc, "firestore.googleapis.com")
            field = {"runs": ["seen"], "deliveries": ["about"]}[parts.path.rsplit("/", 1)[-1]]
            self.assertEqual(urllib.parse.parse_qs(parts.query)["mask.fieldPaths"], field)

    def test_both_collections_are_read_at_the_same_moment_just_past(self):
        import datetime
        store = Pretended([run("oplf-svg/cloud-labs", 41, 1)] * 3, [delivery("a" * 64, "oplf-svg/cloud-labs", 41)])
        out = io.StringIO()
        with redirect_stdout(out):
            try:
                once.check(store, PROJECT, now=datetime.datetime(2026, 12, 6, 15, 0, 0, 500000, tzinfo=datetime.timezone.utc))
            except once.Broken:
                pass
        moments = {urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["readTime"][0] for _, url, _ in store.asked}
        self.assertEqual(moments, {"2026-12-06T14:59:58Z"})

    def test_nothing_but_the_numbers_is_printed(self):
        secret = "f" * 64
        out, broken = checked(Pretended([run("oplf-svg/cloud-labs", 987654321, 2)], [delivery(secret, "oplf-svg/cloud-labs", 987654321)]))
        for word in (secret, "987654321", "oplf-svg", PROJECT, hashlib.sha256(b"oplf-svg/cloud-labs#987654321").hexdigest()):
            self.assertNotIn(word, out + broken)


class Runs(unittest.TestCase):
    """What lost.py compares with GitHub's list."""

    def test_number_attempt_and_status_of_that_repository_only_over_several_pages(self):
        def kept(repository, number, attempt, status):
            return {"name": "x/" + str(number), "fields": {"repository": {"stringValue": repository}, "run": {"integerValue": str(number)},
                                                           "attempt": {"integerValue": str(attempt)}, "status": {"stringValue": status}}}

        store = Pretended([kept("oplf-svg/cloud-labs", 41, 2, "completed"), kept("oplf-svg/other", 44, 1, "completed"), {"name": "x/0"},
                           kept("oplf-svg/cloud-labs", 42, 1, "in_progress")])
        self.assertEqual(once.runs(store, PROJECT, "oplf-svg/cloud-labs"), {41: (2, "completed"), 42: (1, "in_progress")})
        for method, url, _ in store.asked:
            self.assertEqual(method, "GET")
            self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["mask.fieldPaths"], ["repository", "run", "attempt", "status"])

    def test_no_database(self):
        self.assertIsNone(once.runs(Pretended(missing=True), PROJECT, "oplf-svg/cloud-labs"))


if __name__ == "__main__":
    unittest.main()
