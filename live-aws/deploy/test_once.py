"""once.py against a pretended table. Nothing real is called."""

import io
import unittest
from contextlib import redirect_stdout

import once


def run(repository, number, seen):
    return {"pk": {"S": f"r#{repository}#{number}"}, "seen": {"N": str(seen)}}


def delivery(fingerprint, repository=None, number=None):
    item = {"pk": {"S": f"d#{fingerprint}"}}
    if repository:
        item["about"] = {"S": f"r#{repository}#{number}"}
    return item


class Pretended:
    """The aws command of deploy.py, for the scan alone. It keeps what it was asked."""

    def __init__(self, items=(), missing=False, readings=None):
        # readings: what each scan finds, one after the other; the last one stays. Else the same items each time.
        self.readings = list(readings) if readings else [list(items)]
        self.missing, self.asked = missing, []

    def __call__(self, *arguments, missing=None):
        self.asked.append((arguments, missing))
        if self.missing:
            return None
        items = self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]
        if items is None:
            return None
        return {"Items": items, "Count": len(items)}


def checked(table, **options):
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            once.check(table, **options)
        except once.Broken as problem:
            return out.getvalue(), str(problem)
    return out.getvalue(), None


class Once(unittest.TestCase):
    def test_each_delivery_counted_once_is_green(self):
        table = Pretended([run("oplf-svg/cloud-labs", 41, 3), *(delivery(c * 64, "oplf-svg/cloud-labs", 41) for c in "abc"),
                           run("oplf-svg/cloud-labs", 42, 1), delivery("d" * 64, "oplf-svg/cloud-labs", 42),
                           # A ping is stored too, about no run.
                           delivery("e" * 64)])
        out, broken = checked(table)
        self.assertIsNone(broken)
        self.assertEqual(out, "once: runs checked 2, seen==stored 2, mismatches 0\n")

    def test_a_delivery_worked_on_twice_is_red(self):
        # seen 2, but one delivery stored: the same one was counted twice. Read twice, red both times.
        table = Pretended([run("oplf-svg/cloud-labs", 41, 2), delivery("a" * 64, "oplf-svg/cloud-labs", 41)])
        out, broken = checked(table)
        self.assertEqual(broken, "once does not hold: runs checked 1, seen==stored 0, mismatches 1.")
        self.assertIn("reading again", out)
        self.assertEqual(len(table.asked), 2)

    def test_a_delivery_that_came_between_two_pages_is_not_red(self):
        # The first reading caught the delivery but not the run's count; the second reading has both.
        first = [run("oplf-svg/cloud-labs", 41, 1), *(delivery(c * 64, "oplf-svg/cloud-labs", 41) for c in "ab")]
        second = [run("oplf-svg/cloud-labs", 41, 2), *(delivery(c * 64, "oplf-svg/cloud-labs", 41) for c in "ab")]
        out, broken = checked(Pretended(readings=[first, second]))
        self.assertIsNone(broken)
        self.assertTrue(out.endswith("once: runs checked 1, seen==stored 1, mismatches 0\n"))

    def test_a_stored_delivery_that_was_not_counted_is_red(self):
        _, broken = checked(Pretended([run("oplf-svg/cloud-labs", 41, 1), *(delivery(c * 64, "oplf-svg/cloud-labs", 41) for c in "ab")]))
        self.assertIsNotNone(broken)

    def test_a_delivery_about_a_run_that_is_not_there_is_red(self):
        _, broken = checked(Pretended([delivery("a" * 64, "oplf-svg/cloud-labs", 41)]))
        self.assertEqual(broken, "once does not hold: runs checked 0, seen==stored 0, mismatches 1.")

    def test_no_table_yet_is_nothing_to_check(self):
        out, broken = checked(Pretended(missing=True))
        self.assertIsNone(broken)
        self.assertEqual(out, "once: nothing was checked: there is no table yet.\n")

    def test_a_table_without_a_run_is_nothing_checked_and_no_three_numbers(self):
        # A ping is stored too: still no run.
        for items in ((), (delivery("e" * 64),)):
            out, broken = checked(Pretended(items))
            self.assertIsNone(broken)
            self.assertEqual(out, "once: nothing was checked: the table holds no run.\n")

    def test_where_runs_are_expected_nothing_checked_is_red(self):
        for table, why in ((Pretended(missing=True), "there is no table yet"), (Pretended(), "the table holds no run")):
            out, broken = checked(table, expected=True)
            self.assertEqual(broken, f"once was not counted: {why}.")
            self.assertNotIn("runs checked", out)

    def test_a_mismatch_is_not_cleared_by_a_table_that_is_gone_or_emptied(self):
        first = [run("oplf-svg/cloud-labs", 41, 2), delivery("a" * 64, "oplf-svg/cloud-labs", 41)]
        for second in (None, [], [delivery("a" * 64)]):
            with self.subTest(second=second):
                _, broken = checked(Pretended(readings=[first, second]))
                self.assertEqual(broken, "once does not hold, or could not be counted: the table lost what it held between two readings.")

    def test_a_delivery_between_two_pages_does_not_hide_a_mismatch(self):
        # Counted twice: seen 2, one stored. The second reading takes the run before a new delivery and the deliveries after it,
        # which looks equal. The third shows it again.
        def held(seen, names):
            return [run("oplf-svg/cloud-labs", 41, seen), *(delivery(c * 64, "oplf-svg/cloud-labs", 41) for c in names)]

        _, broken = checked(Pretended(readings=[held(2, "a"), held(2, "ab"), held(3, "ab")]))
        self.assertEqual(broken, "once does not hold: runs checked 1, seen==stored 0, mismatches 1.")

    def test_a_run_that_goes_off_while_another_is_read_again_is_red_too(self):
        def held(seen41, names41, seen42):
            return [run("oplf-svg/cloud-labs", 41, seen41), *(delivery(c * 64, "oplf-svg/cloud-labs", 41) for c in names41),
                    run("oplf-svg/cloud-labs", 42, seen42), delivery("f" * 64, "oplf-svg/cloud-labs", 42)]

        # 41 was only read between two pages, and settles. 42 is counted twice from the second reading on.
        _, broken = checked(Pretended(readings=[held(1, "ab", 1), held(2, "ab", 2)]))
        self.assertEqual(broken, "once does not hold: runs checked 2, seen==stored 1, mismatches 1.")

    def test_a_run_that_never_stands_still_is_not_green(self):
        readings = [[run("oplf-svg/cloud-labs", 41, n + 1), *(delivery(str(i).zfill(64), "oplf-svg/cloud-labs", 41) for i in range(n))]
                    for n in range(1, 20)]
        table = Pretended(readings=readings)
        _, broken = checked(table)
        self.assertEqual(broken, "once does not hold, or could not be counted: a run that was off changed at every reading.")
        self.assertEqual(len(table.asked), once.READINGS)

    def test_another_run_that_is_busy_does_not_keep_it_from_being_judged(self):
        def held(seen, busy):
            return [run("oplf-svg/cloud-labs", 41, seen), delivery("a" * 64, "oplf-svg/cloud-labs", 41),
                    run("oplf-svg/cloud-labs", 42, busy), *(delivery(str(i).zfill(64), "oplf-svg/cloud-labs", 42) for i in range(busy))]

        table = Pretended(readings=[held(2, n) for n in range(1, 8)])
        _, broken = checked(table)
        self.assertIn("once does not hold: ", broken)
        self.assertEqual(len(table.asked), 2)

    def test_it_only_scans_the_one_table_and_only_three_fields(self):
        table = Pretended()
        checked(table)
        ((arguments, missing),) = table.asked
        self.assertEqual(arguments[:5], ("dynamodb", "scan", "--table-name", "live", "--consistent-read"))
        self.assertIn('{"#k":"pk","#a":"about","#s":"seen"}', arguments)
        self.assertEqual(missing, {"ResourceNotFoundException"})

    def test_nothing_but_the_numbers_is_printed(self):
        secret = "f" * 64
        out, broken = checked(Pretended([run("oplf-svg/cloud-labs", 987654321, 2), delivery(secret, "oplf-svg/cloud-labs", 987654321)]))
        for word in (secret, "987654321", "oplf-svg", "r#"):
            self.assertNotIn(word, out + broken)


class Runs(unittest.TestCase):
    """What lost.py compares with GitHub's list."""

    def test_number_attempt_and_status_of_that_repository_only(self):
        def kept(repository, number, attempt, status):
            return {"pk": {"S": f"r#{repository}#{number}"}, "attempt": {"N": str(attempt)}, "status": {"S": status}}

        table = Pretended([kept("oplf-svg/cloud-labs", 41, 2, "completed"), kept("oplf-svg/cloud-labs", 42, 1, "in_progress"),
                           kept("oplf-svg/cloud-labs-2", 43, 1, "completed"), kept("oplf-svg/other", 44, 1, "completed"),
                           # A run that only a hand could make, and a delivery.
                           {"pk": {"S": "r#oplf-svg/cloud-labs#45"}}, delivery("a" * 64)])
        self.assertEqual(once.runs(table, "oplf-svg/cloud-labs"), {41: (2, "completed"), 42: (1, "in_progress"), 45: (0, "")})
        (arguments, missing), = table.asked
        self.assertEqual(arguments[:2], ("dynamodb", "scan"))
        self.assertIn("--consistent-read", arguments)
        self.assertEqual(missing, {"ResourceNotFoundException"})

    def test_no_table(self):
        self.assertIsNone(once.runs(Pretended(missing=True), "oplf-svg/cloud-labs"))


if __name__ == "__main__":
    unittest.main()
