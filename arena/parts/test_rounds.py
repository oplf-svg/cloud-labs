"""Who may start, end and judge a round. The same tests run against the stand-in and, where docker is, against DynamoDB's own local version."""

import calendar
import json
import os
import pathlib
import subprocess
import time
import unittest
import urllib.error
import urllib.request

import common
import stand_in
from rounds import FREE, JUDGING, RESETTING, RUNNING, STARTING, STUCK, SURVIVED, UNJUDGED, WON, Rounds

NOON = calendar.timegm((2026, 12, 28, 12, 0, 0))
IMAGE = "a" * 40
VERDICT = {"result": SURVIVED, "why": [], "down": 6, "sent": 51, "stored": 51}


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
        self.assertIsNone(self.rounds.start("off", "visitor", NOON))
        self.free()
        self.assertTrue(self.rounds.start("off", "visitor", NOON))

    def test_the_first_item_is_not_written_over(self):
        self.free()
        self.rounds.first()
        self.assertEqual(self.rounds.now()["state"], FREE)

    def test_only_one_of_two_gets_the_place(self):
        self.free()
        name = self.rounds.start("off", "visitor", NOON)
        self.assertRegex(name, common.ROUND)
        self.assertIsNone(self.rounds.start("record", "visitor", NOON))
        self.assertIsNone(self.rounds.start("record", "owner", NOON + 1000))
        now = self.rounds.now()
        self.assertEqual((now["state"], now["round"], now["attack"], now["by"], now["lease"], now["visitors"]), (STARTING, name, "off", "visitor", int(NOON) + 60, 1))

    def test_five_minutes_from_start_to_start(self):
        self.free()
        self.rounds.start("off", "visitor", NOON)
        self.free(NOON + 130)
        self.assertIsNone(self.rounds.start("off", "visitor", NOON + 299))
        self.assertTrue(self.rounds.start("off", "visitor", NOON + 300))

    def test_twenty_for_visitors_and_five_for_the_owner_and_each_day_anew(self):
        self.free()
        at = NOON
        for by, most in (("visitor", 20), ("owner", 5)):
            for _ in range(most):
                self.assertTrue(self.rounds.start("off", by, at))
                self.free(at + 130)
                at += 300
            self.assertIsNone(self.rounds.start("off", by, at))
        self.assertIsNone(self.rounds.start("off", "visitor", at))
        at = NOON + 86400
        self.assertTrue(self.rounds.start("off", "owner", at))
        now = self.rounds.now()
        self.assertEqual((now["owners"], now["visitors"], now["day"]), (1, 0, "2026-12-29"))
        self.free(at + 130)
        self.assertTrue(self.rounds.start("off", "visitor", at + 300))
        self.assertEqual(self.rounds.now()["owners"], 1)

    def many(self, by, at, most=40, **more):
        """How many rounds this one gets from then on, and when the last try was."""
        for given in range(most):
            if not self.rounds.start("off", by, at, **more):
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
        self.assertTrue(self.rounds.start("off", "visitor", NOON))
        self.free(NOON + 130)
        self.assertIsNone(self.rounds.start("off", "visitor", NOON - 86400))

    def test_a_repeat_needs_one_that_is_left_and_counts_in_the_day(self):
        self.free()
        self.assertIsNone(self.rounds.start("off", "again", NOON))
        name = self.rounds.start("off", "visitor", NOON)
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
        name = self.rounds.start("off", "visitor", NOON)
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
        name = self.rounds.start("off", "visitor", NOON)
        lease = int(NOON) + 60
        self.assertFalse(self.rounds.take_for_reset("20261228-000000-aaaaaa", STARTING, lease, NOON))
        self.assertFalse(self.rounds.take_for_reset(name, STARTING, lease - 1, NOON))
        self.assertTrue(self.rounds.take_for_reset(name, STARTING, lease, NOON + 1))
        self.assertFalse(self.rounds.take_for_reset(name, STARTING, lease, NOON + 2))
        self.assertFalse(self.rounds.finish(name, lease, True))
        self.assertEqual(self.rounds.now()["state"], RESETTING)

    def test_after_a_bad_try_it_is_stuck_and_tried_again_later(self):
        self.free()
        name = self.rounds.start("off", "visitor", NOON)
        self.rounds.take_for_reset(name, STARTING, int(NOON) + 60, NOON)
        self.assertTrue(self.rounds.finish(name, int(NOON) + 180, False, now=NOON))
        self.assertEqual((self.rounds.now()["state"], self.rounds.now()["lease"]), (STUCK, int(NOON) + 300))
        self.assertIsNone(self.rounds.start("off", "visitor", NOON + 1000))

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
            self.rounds.start("off", "visitor", NOON)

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
