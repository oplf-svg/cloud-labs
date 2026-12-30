"""Who may start, end and judge a round. The same tests run against the stand-in and, where docker is, against DynamoDB's own local version."""

import calendar
import itertools
import json
import os
import pathlib
import subprocess
import time
import unittest
import urllib.error
import urllib.request

import common
import rounds as rounds_
import stand_in
from rounds import FREE, JUDGING, RESETTING, RUNNING, STARTING, STUCK, SURVIVED, UNJUDGED, WON, Rounds

NOON = calendar.timegm((2026, 12, 28, 12, 0, 0))
IMAGE = "a" * 40
VERDICT = {"result": SURVIVED, "why": [], "down": 6, "sent": 51, "stored": 51}


NUMBERS = itertools.count(1)


def somebody():
    """An address that has not come yet."""
    number = next(NUMBERS)
    return f"192.0.{number // 250}.{number % 250 + 1}"


class Rules:
    def make(self):
        raise NotImplementedError

    def setUp(self):
        self.rounds = Rounds(self.make(), "arena-rounds")
        self.rounds.first()

    def free(self, now=NOON):
        """As after a reset that went well."""
        was = self.rounds.now()
        self.assertTrue(self.rounds.take_for_reset(was["round"], was["state"], was["lease"], now))
        self.assertTrue(self.rounds.finish(was["round"], int(now) + common.RESET_LEASE, True))

    def test_nobody_can_start_before_the_first_reset_went_well(self):
        self.assertEqual(self.rounds.now()["state"], STUCK)
        self.assertIsNone(self.rounds.start("off", "visitor", NOON, address=somebody()))
        self.free()
        self.assertTrue(self.rounds.start("off", "visitor", NOON, address=somebody()))

    def test_the_first_item_is_not_written_over(self):
        self.free()
        self.rounds.first()
        self.assertEqual(self.rounds.now()["state"], FREE)

    def test_only_one_of_two_gets_the_place(self):
        self.free()
        name = self.rounds.start("off", "visitor", NOON, address=somebody())
        self.assertRegex(name, common.ROUND)
        self.assertIsNone(self.rounds.start("record", "visitor", NOON, address=somebody()))
        self.assertIsNone(self.rounds.start("record", "owner", NOON + 1000))
        now = self.rounds.now()
        self.assertEqual((now["state"], now["round"], now["attack"], now["by"], now["lease"], now["visitors"]), (STARTING, name, "off", "visitor", int(NOON) + 60, 1))

    def test_five_minutes_from_start_to_start(self):
        self.free()
        self.rounds.start("off", "visitor", NOON, address=somebody())
        self.free(NOON + 130)
        self.assertIsNone(self.rounds.start("off", "visitor", NOON + 299, address=somebody()))
        self.assertTrue(self.rounds.start("off", "visitor", NOON + 300, address=somebody()))

    def test_twenty_for_visitors_and_five_for_the_owner_and_each_day_anew(self):
        self.free()
        at = NOON
        for by, most in (("visitor", 20), ("owner", 5)):
            for _ in range(most):
                self.assertTrue(self.rounds.start("off", by, at, address=somebody()))
                self.free(at + 130)
                at += 300
            self.assertIsNone(self.rounds.start("off", by, at, address=somebody()))
        self.assertIsNone(self.rounds.start("off", "visitor", at, address=somebody()))
        at = NOON + 86400
        self.assertTrue(self.rounds.start("off", "owner", at))
        now = self.rounds.now()
        self.assertEqual((now["owners"], now["visitors"], now["day"]), (1, 0, "2026-12-29"))
        self.free(at + 130)
        self.assertTrue(self.rounds.start("off", "visitor", at + 300, address=somebody()))
        self.assertEqual(self.rounds.now()["owners"], 1)

    def many(self, by, at, most=40, **more):
        """How many rounds this one gets from then on, and when the last try was."""
        for given in range(most):
            if not self.rounds.start("off", by, at, address=somebody(), **more):
                return given, at
            self.free(at + 130)
            at += 300
        return most, at

    def test_alone_the_owner_has_both_shares_and_the_day_no_more(self):
        self.free()
        given, at = self.many("owner", NOON, alone=True)
        self.assertEqual(given, 25)
        self.assertEqual(self.many("visitor", at)[0], 0)
        self.assertEqual((self.rounds.now()["owners"], self.rounds.now()["visitors"]), (5, 20))
        self.assertEqual(self.many("owner", NOON + 86400, alone=True)[0], 25)

    def test_what_visitors_have_used_the_owner_does_not_get_again(self):
        self.free()
        given, at = self.many("visitor", NOON)
        self.assertEqual(given, 20)
        self.assertEqual(self.many("owner", at, alone=True)[0], 5)

    def test_a_clock_that_goes_back_a_day_gives_no_new_rounds(self):
        self.free()
        self.assertTrue(self.rounds.start("off", "visitor", NOON, address=somebody()))
        self.free(NOON + 130)
        self.assertIsNone(self.rounds.start("off", "visitor", NOON - 86400, address=somebody()))

    def test_a_repeat_needs_one_that_is_left_and_counts_in_the_day(self):
        self.free()
        self.assertIsNone(self.rounds.start("off", "again", NOON))
        name = self.rounds.start("off", "visitor", NOON, address=somebody())
        self.free(NOON + 130)
        self.assertTrue(self.rounds.first_loss("off", IMAGE))
        self.assertIsNone(self.rounds.start("record", "again", NOON + 300, IMAGE))
        self.assertIsNone(self.rounds.start("off", "again", NOON + 300, "b" * 40))
        # Too soon: then none of them is used up.
        self.assertIsNone(self.rounds.start("off", "again", NOON + 299, IMAGE))
        for time_, left in ((1, 2), (2, 1), (3, 0)):
            self.assertTrue(self.rounds.start("off", "again", NOON + 300 * time_, IMAGE))
            self.assertEqual([(one["sk"], one["left"]) for one in self.rounds.of(f"again#{IMAGE}")], [("off", left)])
            self.free(NOON + 300 * time_ + 130)
        self.assertIsNone(self.rounds.start("off", "again", NOON + 1200, IMAGE))
        self.assertEqual(self.rounds.now()["visitors"], 4)
        # Losing again brings no new ones.
        self.assertFalse(self.rounds.first_loss("off", IMAGE))
        self.assertIsNone(self.rounds.start("off", "again", NOON + 1200, IMAGE))

    def test_each_part_takes_the_round_once_and_only_in_time(self):
        self.free()
        name = self.rounds.start("off", "visitor", NOON, address=somebody())
        self.assertFalse(self.rounds.judging(name, NOON))
        self.assertFalse(self.rounds.play(name, "record", NOON))
        self.assertFalse(self.rounds.play("20261228-000000-aaaaaa", "off", NOON))
        self.assertFalse(self.rounds.play(name, "off", NOON + 60))
        self.assertTrue(self.rounds.play(name, "off", NOON + 59))
        self.assertFalse(self.rounds.play(name, "off", NOON + 59))
        self.assertEqual((self.rounds.now()["state"], self.rounds.now()["lease"]), (RUNNING, NOON + 59 + 210))
        self.assertFalse(self.rounds.judging("20261228-000000-aaaaaa", NOON + 100))
        self.assertFalse(self.rounds.judging(name, NOON + 269))
        self.assertTrue(self.rounds.judging(name, NOON + 268))
        self.assertFalse(self.rounds.judging(name, NOON + 268))
        self.assertEqual((self.rounds.now()["state"], self.rounds.now()["lease"]), (JUDGING, NOON + 268 + 60))
        # What the clock saw before the judge took it is not there any more.
        self.assertFalse(self.rounds.take_for_reset(name, RUNNING, NOON + 269, NOON + 270))
        self.assertTrue(self.rounds.take_for_reset(name, JUDGING, NOON + 328, NOON + 270))

    def test_only_one_reset_and_only_of_what_it_saw(self):
        self.free()
        name = self.rounds.start("off", "visitor", NOON, address=somebody())
        lease = int(NOON) + 60
        self.assertFalse(self.rounds.take_for_reset("20261228-000000-aaaaaa", STARTING, lease, NOON))
        self.assertFalse(self.rounds.take_for_reset(name, STARTING, lease - 1, NOON))
        self.assertTrue(self.rounds.take_for_reset(name, STARTING, lease, NOON + 1))
        self.assertFalse(self.rounds.take_for_reset(name, STARTING, lease, NOON + 2))
        self.assertFalse(self.rounds.finish(name, lease, True))
        self.assertEqual(self.rounds.now()["state"], RESETTING)

    def test_after_a_bad_try_it_is_stuck_and_tried_again_later(self):
        self.free()
        name = self.rounds.start("off", "visitor", NOON, address=somebody())
        self.rounds.take_for_reset(name, STARTING, int(NOON) + 60, NOON)
        self.assertTrue(self.rounds.finish(name, int(NOON) + 180, False, now=NOON))
        self.assertEqual((self.rounds.now()["state"], self.rounds.now()["lease"]), (STUCK, int(NOON) + 300))
        self.assertIsNone(self.rounds.start("off", "visitor", NOON + 1000, address=somebody()))

    def played(self, address, at):
        name = self.rounds.start("off", "visitor", at, address=address)
        if name:
            self.free(at + 130)
        return bool(name)

    def test_one_address_has_three_of_the_day_and_each_day_anew(self):
        self.free()
        self.assertEqual([self.played("203.0.113.7", NOON + 300 * number) for number in range(3)], [True] * 3)
        self.assertIs(self.rounds.start("off", "visitor", NOON + 900, address="203.0.113.7"), False)
        self.assertEqual((self.rounds.now()["state"], self.rounds.now()["visitors"]), (FREE, 3))
        self.assertTrue(self.played("203.0.113.8", NOON + 900))
        self.assertTrue(self.rounds.start("off", "owner", NOON + 1200))
        self.free(NOON + 1330)
        self.assertTrue(self.played("203.0.113.7", NOON + 86400))

    def test_of_ipv6_the_first_half_of_the_address_counts(self):
        self.free()
        for number, address in enumerate(("2001:db8:1:2::1", "2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:0db8:0001:0002::9")):
            self.assertTrue(self.played(address, NOON + 300 * number))
        self.assertIs(self.rounds.start("off", "visitor", NOON + 900, address="2001:db8:1:2::2"), False)
        self.assertTrue(self.played("2001:db8:1:3::1", NOON + 900))
        # An IPv4 address that comes written as IPv6 is the same visitor.
        key = "00" * 32
        self.assertEqual(rounds_.mark(key, "::ffff:203.0.113.7"), rounds_.mark(key, "203.0.113.7"))

    def test_a_visitor_without_an_address_does_not_start(self):
        self.free()
        for address in (None, "", "somebody"):
            with self.assertRaises(ValueError):
                self.rounds.start("off", "visitor", NOON, address=address)
        self.assertEqual(self.rounds.now()["state"], FREE)

    def visitors(self):
        return self.rounds._visitors()

    def test_the_table_holds_keyed_hashes_and_a_new_day_a_new_key(self):
        self.free()
        self.played("203.0.113.7", NOON)
        first = self.visitors()
        self.assertEqual((first["day"], len(first["key"]), first["seen"]), ("2026-12-28", 64, {rounds_.mark(first["key"], "203.0.113.7"): 1}))
        self.assertNotEqual(rounds_.mark(first["key"], "203.0.113.7"), rounds_.mark("00" * 32, "203.0.113.7"))
        self.played("203.0.113.7", NOON + 86400)
        second = self.visitors()
        self.assertNotEqual(second["key"], first["key"])
        self.assertEqual((second["day"], list(second["seen"].values())), ("2026-12-29", [1]))

    def test_an_earlier_days_key_and_hashes_are_wiped(self):
        self.free()
        self.rounds.forget("2026-12-28")  # Nothing there yet.
        self.assertEqual(self.visitors(), {})
        self.played("203.0.113.7", NOON)
        was = self.visitors()
        self.rounds.forget("2026-12-28")
        self.assertEqual(self.visitors(), was)
        self.rounds.forget("2026-12-29")
        self.assertEqual([self.visitors()[name] for name in ("day", "key", "seen")], ["", "", {}])
        self.assertTrue(self.played("203.0.113.7", NOON + 86400))

    def test_a_round_that_did_not_begin_counts_for_nobody(self):
        self.free()
        stale = self.rounds.now()
        self.rounds.start("off", "owner", NOON)
        self.rounds.now = lambda: stale  # As it was read a moment before somebody else took the place.
        self.assertIsNone(self.rounds.start("off", "visitor", NOON + 1000, address="203.0.113.7"))
        self.assertEqual(self.visitors(), {})

    def test_the_write_decides_and_not_what_was_read_before(self):
        self.free()
        stale = self.rounds.now()
        self.rounds.start("off", "visitor", NOON, address=somebody())
        read, self.rounds.now = self.rounds.now, lambda: stale
        self.assertIsNone(self.rounds.start("off", "owner", NOON + 1000))  # A round is under way.
        self.rounds.now = read
        self.free(NOON + 130)
        stale = self.rounds.now() | {"next": 0, "visitors": 0}
        self.rounds.now = lambda: stale
        self.assertIsNone(self.rounds.start("off", "visitor", NOON + 299, address=somebody()))  # Too soon.
        self.rounds.now = read
        for number in range(1, common.VISITORS):
            self.assertTrue(self.played(somebody(), NOON + 300 * number))
        self.rounds.now = lambda: stale
        self.assertIsNone(self.rounds.start("off", "visitor", NOON + 300 * common.VISITORS, address=somebody()))  # The day is used up.

    def test_a_start_that_cannot_happen_writes_nothing(self):
        self.free()
        for number in range(3):
            self.played("203.0.113.7", NOON + 300 * number)
        self.rounds.start("off", "owner", NOON + 900)
        writes = []
        self.rounds._change = lambda *given: writes.append(given)
        self.assertIsNone(self.rounds.start("off", "visitor", NOON + 1000, address=somebody()))
        del self.rounds._change
        self.free(NOON + 1030)
        self.rounds._change = lambda *given: writes.append(given)
        self.assertIsNone(self.rounds.start("off", "visitor", NOON + 1100, address=somebody()))
        self.assertIs(self.rounds.start("off", "visitor", NOON + 1200, address="203.0.113.7"), False)
        self.assertEqual(writes, [])

    def test_of_two_starts_that_clash_one_gets_a_no(self):
        self.free()
        def clash(**_):
            raise stand_in.Refused("TransactionCanceledException", [{"Code": "TransactionConflict"}, {"Code": "None"}])
        self.rounds.dynamo.transact_write_items = clash
        self.assertIsNone(self.rounds.start("off", "visitor", NOON, address=somebody()))
        def other(**_):
            raise stand_in.Refused("TransactionCanceledException", [{"Code": "ThrottlingError"}, {"Code": "None"}])
        self.rounds.dynamo.transact_write_items = other
        with self.assertRaises(stand_in.Refused):
            self.rounds.start("off", "visitor", NOON, address=somebody())
        del self.rounds.dynamo.transact_write_items
        def busy(**_):
            raise stand_in.Refused("TransactionConflictException")
        self.rounds.dynamo.update_item = busy
        self.assertIsNone(self.rounds.start("off", "owner", NOON))
        del self.rounds.dynamo.update_item

    def test_the_first_verdict_is_the_last(self):
        name = "20261228-120000-abcdef"
        self.assertTrue(self.rounds.judge(name, "off", "visitor", IMAGE, VERDICT))
        self.assertFalse(self.rounds.judge(name, "off", "visitor", IMAGE, VERDICT | {"result": WON}))
        self.assertEqual(self.rounds.verdict(name)["result"], SURVIVED)
        self.assertEqual([(item["sk"], item[SURVIVED]) for item in self.rounds.of("count")], [("off", 1)])
        self.assertEqual((len(self.rounds.of("rounds")), len(self.rounds.of("lost"))), (1, 0))

    def test_lost_ones_have_a_list_of_their_own_newest_first(self):
        for minute, result in enumerate((WON, SURVIVED, WON, UNJUDGED)):
            self.rounds.judge(f"20261228-120{minute}00-abcdef", "off", "visitor", IMAGE, VERDICT | {"result": result})
        self.assertEqual([item["sk"][12] for item in self.rounds.of("lost", 30)], ["2", "0"])
        self.assertEqual([item["sk"][12] for item in self.rounds.of("rounds", 2)], ["3", "2"])
        self.assertEqual({name: value for name, value in self.rounds.of("count")[0].items() if name not in ("pk", "sk")}, {WON: 2, SURVIVED: 1, UNJUDGED: 1})

    def test_a_first_loss_is_one_for_each_attack_and_image(self):
        self.assertEqual([self.rounds.first_loss(*one) for one in (("off", IMAGE), ("off", IMAGE), ("record", IMAGE), ("off", "b" * 40))], [True, False, True, True])

    def test_a_step_is_written_once_and_kept_in_order(self):
        for number in (2, 1, 10):
            self.rounds.step("20261228-120000-abcdef", number, {"kind": "second", "taken": [1, 2], "refused": 0})
        with self.assertRaises(Exception):
            self.rounds.step("20261228-120000-abcdef", 2, {"kind": "other"})
        self.assertEqual([(step["sk"], step["taken"]) for step in self.rounds.of("20261228-120000-abcdef")], [("s#0001", [1, 2]), ("s#0002", [1, 2]), ("s#0010", [1, 2])])

    def test_other_trouble_is_not_taken_for_a_no(self):
        self.rounds.table = "arena-nowhere"
        self.nowhere()
        with self.assertRaises(Exception):
            self.rounds.start("off", "visitor", NOON, address=somebody())

    def nowhere(self):
        pass


class AgainstTheStandIn(Rules, unittest.TestCase):
    def make(self):
        self.table = stand_in.Table()
        return self.table

    def nowhere(self):
        self.table.broken.add("arena-nowhere")


class Local:
    """DynamoDB's own local version, spoken to as AWS's library does: one POST for each call. It looks at no signature."""

    def __init__(self, address):
        self.address = address

    def __getattr__(self, name):
        def call(**request):
            asked = urllib.request.Request(self.address, data=json.dumps(request).encode(), headers={
                "x-amz-target": "DynamoDB_20120810." + "".join(word.capitalize() for word in name.split("_")), "content-type": "application/x-amz-json-1.0",
                "authorization": "AWS4-HMAC-SHA256 Credential=local/20261228/eu-west-2/dynamodb/aws4_request, SignedHeaders=host, Signature=00"})
            try:
                with urllib.request.urlopen(asked, timeout=10) as answer:
                    return json.load(answer)
            except urllib.error.HTTPError as problem:
                told = json.load(problem)
                raise stand_in.Refused(told["__type"].split("#")[-1], told.get("CancellationReasons")) from None
        return call


@unittest.skipUnless(os.environ.get("CI") or os.environ.get("ARENA_TEST_DYNAMODB"), "only in CI, or where ARENA_TEST_DYNAMODB says where one is")
class AgainstDynamoDb(Rules, unittest.TestCase):
    name = None

    @classmethod
    def setUpClass(cls):
        cls.address = os.environ.get("ARENA_TEST_DYNAMODB")
        if not cls.address:
            image = (pathlib.Path(__file__).parent / "dynamodb-image").read_text().strip()
            cls.name = subprocess.run(["docker", "run", "--detach", "--rm", "--publish", "127.0.0.1::8000", image, "-jar", "DynamoDBLocal.jar", "-inMemory", "-sharedDb"],
                                      check=True, capture_output=True, text=True).stdout.strip()
            cls.address = "http://" + subprocess.run(["docker", "port", cls.name, "8000"], check=True, capture_output=True, text=True).stdout.split()[0]

    @classmethod
    def tearDownClass(cls):
        if cls.name:
            subprocess.run(["docker", "rm", "--force", cls.name], check=True, capture_output=True)

    def make(self):
        local = Local(self.address)
        for attempt in range(60):
            try:
                if "arena-rounds" in local.list_tables()["TableNames"]:
                    local.delete_table(TableName="arena-rounds")
                break
            except (OSError, urllib.error.URLError):
                if attempt == 59:
                    raise
                time.sleep(0.5)
        local.create_table(TableName="arena-rounds", BillingMode="PAY_PER_REQUEST", KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
                           AttributeDefinitions=[{"AttributeName": name, "AttributeType": "S"} for name in ("pk", "sk")])
        return local


if __name__ == "__main__":
    unittest.main()
