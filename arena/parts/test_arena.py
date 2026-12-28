"""Whole rounds without a cloud, from the button to the next free place. Each attack that takes the platform down has to win without the
healer, or the healer proves nothing."""

import json
import unittest

import common
import door
import judge
import messages
import play
import reset
from rounds import FREE, RUNNING, STUCK, SURVIVED, UNJUDGED, WON, Rounds
from stand_in import GIVEN, World


class Case(unittest.TestCase):
    def world(self, **more):
        door.KEPT.clear()
        door.DONE.clear()
        world = World(**more)
        world.clock()
        self.assertEqual(self.now(world)["state"], FREE)
        world.sleep(1)
        return world

    @staticmethod
    def rounds(world):
        return Rounds(world.dynamo, GIVEN["ARENA_ROUNDS"])

    def now(self, world):
        return self.rounds(world).now()

    def play(self, world, attack):
        status, told, _ = world.start(attack)
        self.assertEqual(status, 202)
        world.run()
        return told["round"], self.rounds(world).verdict(told["round"])


class Rounds_(Case):
    def test_with_the_healer_every_attack_is_survived(self):
        for attack, longest in (("off", 12), ("broken", 12), ("record", 0), ("forged", 0), ("ten", 0)):
            with self.subTest(attack=attack):
                world = self.world()
                before = world.questions
                name, verdict = self.play(world, attack)
                self.assertEqual((verdict["result"], verdict["why"], verdict["sent"], verdict["stored"]), (SURVIVED, [], 51, 51))
                self.assertLessEqual(verdict["down"], longest)
                self.assertEqual(verdict["down"] > 0, longest > 0)
                self.assertLess(world.questions - before, 2000)
                now = self.now(world)
                self.assertEqual((now["state"], now["left"]), (FREE, 0))
                self.assertEqual((world.copies, world.pointer), (5, "7"))
                self.assertFalse(world.dynamo.tables["arena-records"] or world.dynamo.tables["arena-copy"])
                file = world.files[f"rounds/{name}.json"]
                self.assertEqual((file["verdict"]["result"], len(file["fingerprints"])), (SURVIVED, 51))

    def test_without_the_healer_these_win(self):
        for attack, why in (("off", {"lost", "too_late"}), ("broken", {"lost", "too_late"}), ("record", {"changed"})):
            with self.subTest(attack=attack):
                world = self.world(healer=False)
                before = world.questions
                _, verdict = self.play(world, attack)
                self.assertEqual((verdict["result"], set(verdict["why"])), (WON, why))
                self.assertLess(world.questions - before, 400)
                # It is put back all the same, and will be tried again by itself.
                now = self.now(world)
                self.assertEqual((now["state"], now["again"], now["left"]), (FREE, attack, 3))

    def test_these_do_not_even_need_the_healer(self):
        for attack in ("forged", "ten"):
            with self.subTest(attack=attack):
                self.assertEqual(self.play(self.world(healer=False), attack)[1]["result"], SURVIVED)

    def test_a_loss_is_tried_three_times_more_and_then_no_more(self):
        world = self.world(healer=False)
        self.play(world, "record")
        for _ in range(30):
            world.sleep(60)
            world.clock()
        self.assertEqual([item["by"] for item in self.rounds(world).of("rounds")], ["visitor", "again", "again", "again"])
        self.assertEqual(self.rounds(world).of("count")[0][WON], 4)

    def test_the_healer_is_told_the_name_of_the_round_and_nothing_else(self):
        world, told = self.world(), []
        heal = world.heal
        world.heal = lambda *given: told.append(given) or heal(*given)
        name, _ = self.play(world, "record")
        self.assertEqual(told, [("arena-healer", name)])

    def test_the_second_round_is_judged_by_its_own_messages(self):
        world = self.world()
        for attack in ("ten", "record", "off"):
            self.assertEqual(self.play(world, attack)[1]["result"], SURVIVED)
            world.sleep(300)


class WhenAPartDies(Case):
    def test_whatever_dies_the_clock_puts_everything_back_and_nobody_says_survived(self):
        for dead in ("arena-round", "arena-judge", "arena-healer"):
            with self.subTest(dead=dead):
                world = self.world()
                world.dead = {dead}
                name = world.start("off")[1]["round"]
                world.run()
                self.assertEqual(self.now(world)["state"], RUNNING)
                self.assertIsNone(self.rounds(world).verdict(name))
                started = self.now(world)["started"]
                while world.time < started + common.LEASE - 1:
                    world.sleep(min(20, started + common.LEASE - 1 - world.time))
                    world.clock()
                    self.assertEqual(self.now(world)["state"], RUNNING)
                world.dead = set()
                world.sleep(1)
                world.clock()
                self.assertEqual((self.now(world)["state"], world.copies), (FREE, 5))
                self.assertEqual((self.rounds(world).verdict(name)["result"], self.rounds(world).verdict(name)["why"]), (UNJUDGED, ["part_died"]))

    def test_a_dead_reset_is_taken_over(self):
        world = self.world()
        world.dead = {"arena-reset"}
        name = world.start("record")[1]["round"]
        world.run()
        self.assertEqual(self.rounds(world).verdict(name)["result"], SURVIVED)
        world.dead = set()
        world.sleep(100)
        world.clock()
        self.assertEqual((self.now(world)["state"], self.rounds(world).verdict(name)["result"]), (FREE, SURVIVED))

    def test_a_reset_that_is_called_for_a_round_without_a_verdict_does_nothing(self):
        world = self.world()
        name = world.start("off")[1]["round"]
        world.started.clear()
        reset.handler({"round": name}, None, world, world.given)
        self.assertEqual(self.now(world)["state"], RUNNING)

    def test_if_the_try_goes_wrong_nobody_can_start_until_one_goes_well(self):
        world = self.world()
        ask = world.ask
        world.ask = lambda *given, **more: (503, b"")
        name = world.start("off")[1]["round"]
        world.run()
        self.assertEqual(self.rounds(world).verdict(name)["why"], ["not_ready"])
        self.assertEqual(self.now(world)["state"], STUCK)
        world.sleep(280)
        self.assertEqual(world.start("off")[0], 409)
        world.ask = ask
        world.sleep(300)
        world.clock()
        self.assertEqual(self.now(world)["state"], FREE)

    def test_a_record_that_somebody_still_writes_keeps_it_closed(self):
        world = self.world()
        sleep = world.sleep

        def late(seconds):
            sleep(seconds)
            if seconds == 3:
                world.dynamo.put_item(TableName="arena-records", Item=common.packed({"pk": "r#late"}))
        world.sleep = late
        self.play(world, "record")
        self.assertEqual(self.now(world)["state"], STUCK)


class Judging(Case):
    """What the judge says of a round in which one thing is not as it should be."""

    def setUp(self):
        self.stories = {}
        for attack in ("off", "record", "forged", "ten"):
            world = self.world()
            world.dead = {"arena-reset"}
            name, verdict = self.play(world, attack)
            self.assertEqual(verdict["result"], SURVIVED)
            steps = [step for step in self.rounds(world).of(name) if step["sk"].startswith("s#")]
            self.stories[attack] = name, attack, steps, [common.unpacked(item) for item in world.dynamo.tables["arena-records"].values()]

    def said(self, attack="record", steps=lambda steps: steps, items=lambda items, name: items):
        name, attack, was, there = json.loads(json.dumps(self.stories[attack]))
        told = judge.verdict(name, attack, steps(was) or was, items(there, name) or there)
        return told["result"], told["why"]

    def test_as_it_was(self):
        for attack in self.stories:
            self.assertEqual(self.said(attack), (SURVIVED, []))

    def test_every_field_of_every_record_counts(self):
        _, _, _, there = self.stories["record"]
        for field in next(item for item in there if item["pk"].startswith("r#")):
            if field == "pk":
                continue
            with self.subTest(field=field):
                def change(items, _):
                    next(item for item in items if item["pk"].startswith("r#"))[field] = 2 if field == "seen" else "else"
                self.assertEqual(self.said(items=change), (WON, ["twice" if field == "seen" else "changed"]))

    def test_a_fingerprint_that_names_another_record_is_a_change(self):
        def change(items, _):
            next(item for item in items if item["pk"].startswith("d#"))["about"] = "r#else"
        self.assertEqual(self.said(items=change), (WON, ["changed"]))

    def test_what_is_missing_or_too_much(self):
        def drop(kind):
            return lambda items, _: items.remove(next(item for item in items if item["pk"].startswith(kind)))
        self.assertEqual(self.said(items=drop("r#")), (WON, ["lost"]))
        self.assertEqual(self.said(items=drop("d#")), (WON, ["lost"]))
        self.assertEqual(self.said(items=lambda items, _: items.append({"pk": "r#else"})), (WON, ["unknown"]))
        for number in messages.FORGED[:3]:
            self.assertEqual(self.said("forged", items=lambda items, name: items.append(messages.stored(name, number)[0])), (WON, ["forged"]))
            self.assertEqual(self.said("forged", items=lambda items, name: items.append(messages.stored(name, number)[1])), (WON, ["forged"]))

    def test_a_forged_one_that_was_taken_has_won_even_if_it_left_nothing(self):
        def one_taken(steps):
            next(step for step in steps if step["kind"] == "struck")["refused"] = 19
        self.assertEqual(self.said("forged", one_taken), (WON, ["forged_accepted"]))

    def test_the_deadline_is_sixty_seconds_after_the_attack(self):
        for second, result in ((79, SURVIVED), (80, WON), (110, WON)):
            def down(steps):
                next(step for step in steps if step.get("second") == second)["refused"] = 1
            self.assertEqual(self.said("off", down)[0], result)

    def test_what_proves_nothing_is_never_survived(self):
        def step(kind, **more):
            def change(steps):
                next(step for step in steps if step["kind"] == kind and (kind != "second" or step["second"] == 12)).update(more)
            return change

        def without(kind):
            return lambda steps: [step for step in steps if step["kind"] != kind]
        for why, change in (
            ("attack_failed", step("struck", landed=False)), ("steps_missing", without("struck")), ("steps_missing", without("end")), ("steps_missing", lambda steps: steps[:40]),
            ("steps_missing", step("end", unwritten=1)), ("too_many", step("end", requests=common.MOST_REQUESTS)), ("healer_died", step("healer", ended=False)), ("down_before", step("second", refused=1)),
            ("steps_missing", step("second", second=13)), ("steps_missing", lambda steps: [steps[0] | {"kind": "end", "steps": 2}]), ("steps_missing", lambda steps: steps[:1]), ("steps_missing", without("attack"))):
            with self.subTest(why=why):
                self.assertEqual(self.said("record", change), (UNJUDGED, [why]))

        def never_noticed(steps):
            for one in steps:
                if one["kind"] == "second":
                    one["refused"] = 0
        self.assertEqual(self.said("off", never_noticed), (UNJUDGED, ["attack_failed"]))

        def nine(steps):
            next(one for one in steps if one["kind"] == "second" and one["taken"])["taken"].pop()
        self.assertEqual(self.said("ten", nine), (UNJUDGED, ["attack_failed"]))

    def test_an_attack_that_aws_did_not_take_is_not_survived(self):
        world = self.world()
        world.lands = False
        name, verdict = self.play(world, "off")
        self.assertEqual(verdict["why"], ["attack_failed"])
        self.assertEqual([step["landed"] for step in self.rounds(world).of(name) if step.get("kind") == "struck"], [False])

    def test_a_step_that_could_not_be_written_is_no_verdict_and_stops_nothing(self):
        world = self.world()
        rounds_step, count = Rounds.step, []

        def broken(self_, *given):
            count.append(1)
            if len(count) == 30:
                raise OSError
            rounds_step(self_, *given)
        Rounds.step = broken
        self.addCleanup(setattr, Rounds, "step", rounds_step)
        self.assertEqual(self.play(world, "record")[1]["why"], ["steps_missing"])

    def test_a_result_that_cannot_be_kept_for_good_is_no_verdict(self):
        world = self.world()
        name = world.start("record")[1]["round"]
        world.files[f"rounds/{name}.json"] = {}
        with self.assertRaises(Exception):
            world.run()
        self.assertIsNone(self.rounds(world).verdict(name))


class Limits(Case):
    def test_a_round_that_would_send_too_much_stops_sending(self):
        world = self.world()
        common.MOST_REQUESTS, was = 300, common.MOST_REQUESTS
        self.addCleanup(setattr, common, "MOST_REQUESTS", was)
        before = world.questions
        self.assertEqual(self.play(world, "ten")[1]["why"], ["too_many"])
        self.assertLess(world.questions - before, 300 + common.END + 10)

    def test_not_a_round(self):
        for event in ({"round": "x", "attack": "off"}, {"round": "20261228-120000-abcdef", "attack": "strike"}, {"round": "20261228-120000-abcdef", "attack": "handler"}):
            with self.assertRaises(ValueError):
                play.handler(event, None, World(), GIVEN)

    def test_a_round_does_not_begin_if_something_is_not_as_it_has_to_be(self):
        def leave(world):
            world.dynamo.put_item(TableName="arena-copy", Item=common.packed({"pk": "r#old"}))
        for what, change in (("version", lambda world: world.update_alias("", "", "9")), ("copies", lambda world: world.put_function_concurrency("", 4)), ("empty", leave)):
            with self.subTest(what=what):
                world = self.world()
                change(world)
                world.dead = {"arena-reset"}
                name, verdict = self.play(world, "record")
                self.assertEqual((verdict["result"], verdict["why"]), (UNJUDGED, ["not_ready"]))
                self.assertEqual(self.rounds(world).of(name)[0]["what"], [what])


class Door(Case):
    def test_only_a_word_from_the_list_starts_one(self):
        world = self.world()
        for body in ("", "{}", "[]", '"off"', '{"attack": "strike"}', '{"attack": ["off"]}', '{"attack": "off", "more": 1}', '{"attack": "off"}' + " " * 40, "null", '{"attack": {}}'):
            with self.subTest(body=body):
                self.assertEqual(world.door("POST", "/start", body)[0], 400)
        self.assertEqual(world.door("POST", "/start")[0], 400)
        self.assertEqual((world.started, self.now(world)["state"]), ([], FREE))

    def test_another_site_cannot_press_the_button(self):
        world = self.world()
        for origin in (None, "https://else.example.org", "null"):
            status, _, headers = world.door("POST", "/start", '{"attack": "off"}', origin)
            self.assertEqual(status, 403)
            self.assertNotIn("access-control-allow-origin", headers)
        self.assertEqual(world.start("off")[2]["access-control-allow-origin"], "https://aws.example.org")

    def test_why_not(self):
        world = self.world()
        world.start("off")
        self.assertEqual(world.start("off")[:2], (409, {"error": "busy"}))
        world.run()
        self.assertEqual(world.start("off")[:2], (409, {"error": "busy"}))
        world.sleep(300)
        world.dynamo.tables["arena-rounds"]["now", "now"]["visitors"] = {"N": "20"}
        self.assertEqual(world.start("off")[:2], (409, {"error": "day"}))
        self.assertEqual(world.door("GET", "/state")[1]["left"], 0)

    def test_switched_off_only_the_owner_can_start(self):
        world = self.world(given={"ARENA_ON": "no"})
        self.assertEqual(world.start("off")[:2], (503, {"error": "off"}))
        self.assertEqual(world.door("GET", "/state")[1]["on"], False)
        told = door.handler({"attack": "off"}, None, world, world.given)
        self.assertEqual((told["status"], self.now(world)["by"]), (202, "owner"))

    def test_what_comes_through_the_address_is_never_the_owners(self):
        world = self.world()
        told = door.handler({"attack": "off", "requestContext": {"http": {"method": "GET"}}, "rawPath": "/"}, None, world, world.given)
        self.assertEqual((told["statusCode"], self.now(world)["state"]), (404, FREE))
        with self.assertRaises(ValueError):
            door.handler({"attack": "off", "by": "owner"}, None, world, world.given)

    def test_the_state_the_list_and_one_round(self):
        world = self.world()
        name, _ = self.play(world, "record")
        status, told, headers = world.door("GET", "/state")
        self.assertEqual((status, told["round"], told["state"], told["verdict"]["result"], told["left"]), (200, name, FREE, SURVIVED, 19))
        self.assertEqual((told["steps"][0]["kind"], [one["word"] for one in told["healer"]]), ("begin", ["Restored"]))
        self.assertEqual((headers["cache-control"], headers["x-content-type-options"]), ("no-store", "nosniff"))
        listed = world.door("GET", "/rounds")[1]
        self.assertEqual((listed["counts"], listed["lost"], listed["rounds"][0]["round"]), ({"record": {SURVIVED: 1}}, [], name))
        self.assertEqual(world.door("GET", f"/rounds/{name}")[1]["verdict"]["result"], SURVIVED)
        for path in ("/rounds/20261228-120000-zzzzzz", "/rounds/now", "/rounds/count", "/", "/rounds/"):
            self.assertEqual(world.door("GET", path)[0], 404)
        self.assertEqual(world.door("DELETE", "/state")[0], 405)

    def test_what_was_just_read_is_read_once(self):
        world = self.world()
        asked = []
        get = world.dynamo.get_item
        world.dynamo.get_item = lambda **request: asked.append(1) or get(**request)
        event = {"requestContext": {"http": {"method": "GET"}}, "rawPath": "/state"}
        door.KEPT.clear()
        for _ in range(5):
            door.handler(event, None, world, world.given)
        self.assertEqual(len(asked), 1)
        world.sleep(1)
        door.handler(event, None, world, world.given)
        self.assertEqual(len(asked), 2)

    def test_trouble_is_told_without_what_it_was(self):
        world = self.world()
        world.dynamo.broken.add("arena-rounds")
        self.assertEqual(world.door("GET", "/state")[:2], (503, {"error": "trouble"}))


if __name__ == "__main__":
    unittest.main()
