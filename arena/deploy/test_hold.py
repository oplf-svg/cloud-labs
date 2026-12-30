"""deploy.py's hold, release and rounds against the arena's own parts: their Rounds, their reset and their door, in the stand-in
world of arena/parts. The rules of the table also run against DynamoDB's own local version, in CI, as in test_rounds.py."""

import io
import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

import deploy

sys.path.append(str(deploy.ARENA / "parts"))
import common
import door
import stand_in
import test_rounds
from rounds import FREE, RUNNING, STARTING, STUCK, UNJUDGED, Rounds


def ticking(world):
    """Sleeps, and AWS's clock starts the reset once a minute meanwhile."""
    def sleep(seconds):
        world.run()
        minute = world.now() // 60
        world.sleep(seconds)
        if world.now() // 60 != minute:
            world.clock()
    return sleep


def cli(world):
    """The few commands of AWS's that deploy.py gives here, handed to the world: nothing of the rules is made up."""

    def aws(service, what, *rest, missing=None):
        flags = {name: rest[place + 1] for place, name in enumerate(rest) if name.startswith("--") and name != "--consistent-read"}
        if what == "get-function":
            return {"Concurrency": {"ReservedConcurrentExecutions": world.copies}}
        if what == "invoke":
            answer = door.handler(json.loads(flags["--payload"]), None, world, world.given)
            pathlib.Path(rest[-1]).write_text(json.dumps(answer))
            return {"StatusCode": 200}
        request = {"TableName": flags["--table-name"], "Key": json.loads(flags["--key"])}
        try:
            if what == "get-item":
                return world.dynamo.get_item(**request, ConsistentRead=True)
            world.dynamo.update_item(**request, UpdateExpression=flags["--update-expression"], ConditionExpression=flags["--condition-expression"],
                                     ExpressionAttributeNames=json.loads(flags["--expression-attribute-names"]),
                                     ExpressionAttributeValues=json.loads(flags["--expression-attribute-values"]))
            return {}
        except stand_in.Refused as problem:
            if missing and common.code_of(problem) in missing:
                return None
            raise

    return aws


class Case(unittest.TestCase):
    def world(self, **more):
        door.KEPT.clear()
        door.DONE.clear()
        return stand_in.World(**more)

    @staticmethod
    def rounds(world):
        return Rounds(world.dynamo, "arena-rounds")

    def quietly(self, work):
        said = io.StringIO()
        with redirect_stdout(said):
            result = work()
        return result, said.getvalue()


class Held(Case):
    def held(self, world):
        return self.quietly(lambda: deploy.hold(cli(world), world.sleep, world.now))[0]

    def test_while_the_arena_is_held_nobody_starts_and_the_clock_leaves_it(self):
        world = self.world()
        world.clock()
        world.sleep(1)
        until = self.held(world)
        now = self.rounds(world).now()
        self.assertEqual((now["state"], now["lease"]), (STUCK, until))
        self.assertEqual(until, int(world.now()) + deploy.HELD)
        for by in ("visitor", "owner"):
            self.assertIsNone(self.rounds(world).start("off", by, world.now() + 400))
        self.assertEqual(world.start("off")[0], 409)
        # As a deploy half way might leave the receiver: the clock must not put anything back under its hands.
        world.copies, world.pointer = 0, "8"
        while world.now() < until - 60:
            world.sleep(60)
            self.quietly(world.clock)
        self.assertEqual((self.rounds(world).now(), world.copies, world.pointer, world.started), (now, 0, "8", []))
        deploy.release(cli(world), until)
        _, said = self.quietly(world.clock)
        self.assertIn('\\"well\\": true', said)
        self.assertEqual((self.rounds(world).now()["state"], world.copies, world.pointer), (FREE, 5, "7"))
        self.assertTrue(self.rounds(world).start("off", "visitor", world.now() + 400, address="203.0.113.7"))

    def test_a_deploy_that_dies_holding_it_keeps_it_no_longer_than_its_lease(self):
        world = self.world()
        world.clock()
        until = self.held(world)
        world.sleep(until - world.now() + 1)
        self.quietly(world.clock)
        self.assertEqual(self.rounds(world).now()["state"], FREE)

    def test_an_arena_without_any_item_is_not_held_and_the_clock_makes_it_free(self):
        world = self.world()
        self.assertIsNone(self.held(world))
        self.assertIsNone(self.rounds(world).now())
        for _ in range(2):
            self.quietly(world.clock)
            world.sleep(60)
        self.assertEqual(self.rounds(world).now()["state"], FREE)

    def test_a_round_under_way_is_waited_for_and_one_whose_lease_ended_is_taken_and_judged(self):
        for dead, state in (("arena-round", STARTING), ("arena-judge", RUNNING)):
            with self.subTest(dead=dead):
                world = self.world()
                world.clock()
                world.dead = {dead}
                name = world.start("off")[1]["round"]
                self.quietly(world.run)
                now = self.rounds(world).now()
                self.assertEqual(now["state"], state)
                came = world.now()
                with self.assertRaises(deploy.Stop):
                    deploy.hold(cli(world), lambda _: None, world.now, tries=3)
                self.assertEqual(self.rounds(world).now(), now)
                until = self.held(world)
                self.assertGreaterEqual(world.now(), now["lease"])
                self.assertGreater(world.now(), came)
                world.dead = set()
                deploy.release(cli(world), until)
                self.quietly(world.clock)
                self.assertEqual(self.rounds(world).verdict(name)["result"], UNJUDGED)
                self.assertEqual(self.rounds(world).now()["state"], FREE)


class AJudgeThatDied(Case):
    """It had taken the round and written nothing. All that it would have counted is still there."""

    def lost(self):
        world = self.world(healer=False)
        world.clock()
        world.dead = {"arena-judge"}
        name = world.start("record")[1]["round"]
        self.quietly(world.run)
        self.assertTrue(self.rounds(world).judging(name, world.now()))
        world.sleep(self.rounds(world).now()["lease"] - world.now() + 1)
        return world, name

    def test_a_deploy_waits_until_the_clocks_reset_has_judged_it(self):
        world, name = self.lost()
        self.quietly(lambda: deploy.hold(cli(world), ticking(world), world.now))
        self.assertEqual(self.rounds(world).verdict(name)["result"], "won")

    def test_where_no_reset_runs_a_deploy_takes_it_in_the_end(self):
        world, name = self.lost()
        lease, came = self.rounds(world).now()["lease"], world.now()
        until = self.quietly(lambda: deploy.hold(cli(world), world.sleep, world.now))[0]
        self.assertGreaterEqual(world.now(), lease + common.RESET_LEASE)
        self.assertEqual(self.rounds(world).now()["lease"], until)


class Routed:
    """The table of rounds in DynamoDB's local version, the others in the stand-in."""

    def __init__(self, local, others):
        self.local, self.others = local, others
        # The stand-in's healer reads the records and the copy directly.
        self.tables = others.tables

    def __getattr__(self, name):
        def call(**request):
            table = request.get("TableName") or next(iter(request["TransactItems"][0].values()))["TableName"]
            return getattr(self.local if table == "arena-rounds" else self.others, name)(**request)
        return call


@unittest.skipUnless(test_rounds.os.environ.get("CI") or test_rounds.os.environ.get("ARENA_TEST_DYNAMODB"), "only in CI, or where ARENA_TEST_DYNAMODB says where one is")
class HeldAgainstDynamoDb(Held):
    """The same, with the conditions judged by DynamoDB itself."""

    name = None

    @classmethod
    def setUpClass(cls):
        test_rounds.AgainstDynamoDb.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        test_rounds.AgainstDynamoDb.tearDownClass.__func__(cls)

    def world(self, **more):
        world = super().world(**more)
        world.dynamo = Routed(test_rounds.AgainstDynamoDb.make(self), world.dynamo)
        return world


class TheOwnersRounds(Case):
    def run_rounds(self, attacks, prepare=lambda world: None, **more):
        world = self.world(given={"ARENA_ON": "no"}, **more)
        world.clock()
        prepare(world)

        sleep = ticking(world)
        said = io.StringIO()
        stopped = None
        with redirect_stdout(said):
            try:
                deploy.play_rounds(cli(world), pathlib.Path(tempfile.mkdtemp()), attacks, sleep, world.now)
            except deploy.Stop as problem:
                stopped = str(problem)
        lines = [line for line in said.getvalue().split("\n") if line.startswith(("Round", "     ", "Rounds"))]
        return world, stopped, lines

    def test_every_attack_once_one_after_the_other(self):
        world, stopped, lines = self.run_rounds(list(common.ATTACKS))
        self.assertIsNone(stopped, lines)
        self.assertEqual([item["by"] for item in self.rounds(world).of("rounds")], ["owner"] * 5)
        self.assertEqual(lines[-1], "Rounds: 5. Lost to the attack: 0. Could not be judged: 0.")
        self.assertRegex(lines[1], r"^     off, [0-9]{8}-[0-9]{6}-[a-z0-9]{6}: survived; why: -; down [0-9]+ s; sent 51; stored 51$")
        self.assertLess(world.now() - stand_in.messages.begun("20261228-120000"), 30 * 60)

    def test_a_lost_round_is_a_result_and_said_plainly(self):
        _, stopped, lines = self.run_rounds(["record", "record"], healer=False)
        self.assertIsNone(stopped, lines)
        self.assertIn("THE ATTACK WON", lines[1])
        self.assertIn("why: changed", lines[1])
        self.assertEqual(lines[-1], "Rounds: 2. Lost to the attack: 2. Could not be judged: 0.")

    def test_a_round_that_could_not_be_judged_is_red_after_the_rest(self):
        def healer_dies_once(world):
            heal = world.heal

            def once(*given):
                world.heal = heal

                def never():
                    raise TimeoutError
                return never
            world.heal = once

        _, stopped, lines = self.run_rounds(["forged", "forged"], healer_dies_once)
        self.assertEqual(stopped, "A round could not be judged.", lines)
        self.assertIn("could not be judged; why: part_died", lines[1])
        self.assertIn("survived", lines[3])

    def test_a_refusal_and_a_stuck_arena_are_red(self):
        def used_up(world):
            item = world.dynamo.tables["arena-rounds"]["now", "now"]
            item.update(common.packed({"day": common.day_of(world.now()), "visitors": 20, "owners": 5}))

        def stuck(world):
            world.dynamo.tables["arena-rounds"]["now", "now"].update(common.packed({"state": "stuck", "lease": int(world.now()) + 3000}))

        for prepare, words in ((used_up, "used up"), (stuck, "stuck")):
            with self.subTest(words=words):
                _, stopped, lines = self.run_rounds(["off"], prepare)
                self.assertIn(words, stopped)
                self.assertEqual(lines, [])


if __name__ == "__main__":
    unittest.main()
