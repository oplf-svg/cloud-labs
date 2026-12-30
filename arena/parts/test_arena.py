"""Whole rounds without a cloud, from the button to the next free place. Each attack that takes the platform down has to win without the
healer, or the healer proves nothing."""

import json
import pathlib
import re
import unittest

import common
import door
import judge
import messages
import play
import reset
import rounds as rounds_
from rounds import FREE, JUDGING, RESETTING, RUNNING, STARTING, STUCK, SURVIVED, UNJUDGED, WON, Rounds
from stand_in import GIVEN, Refused, World

STOP = (pathlib.Path(__file__).resolve().parent.parent / "infra" / "stop.tf").read_text()


class Case(unittest.TestCase):
    def world(self, **more):
        door.KEPT.clear()
        door.DONE.clear()
        door.UNKNOWN.clear()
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

    def left(self, world):
        return {item["sk"]: item["left"] for item in self.rounds(world).of("again#" + GIVEN["ARENA_IMAGE"])}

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
                self.assertEqual((now["state"], self.left(world)), (FREE, {}))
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
                self.assertEqual((now["state"], self.left(world)), (FREE, {attack: 3}))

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


class ANewImage(Case):
    """It has not lost anything yet: an older one's losses stay the older one's."""

    NEW = "1" * 40

    def deployed_again(self, world):
        world.given = world.given | {"ARENA_IMAGE": self.NEW}
        now = world.dynamo.tables["arena-rounds"]["now", "now"]
        now.update(common.packed({"state": STUCK, "lease": 0}))
        world.sleep(60)
        world.clock()
        self.assertEqual(self.now(world)["state"], FREE)

    def test_the_last_rounds_loss_is_not_the_new_ones(self):
        world = self.world(healer=False)
        name, _ = self.play(world, "record")
        self.deployed_again(world)
        self.assertEqual(self.rounds(world).of(f"again#{self.NEW}"), [])
        self.assertEqual(self.rounds(world).verdict(name)["image"], GIVEN["ARENA_IMAGE"])

    def test_nor_is_one_that_only_the_file_holds(self):
        world = self.world(healer=False)
        write = world.dynamo.transact_write_items
        name = world.start("record")[1]["round"]
        world.dynamo.transact_write_items = lambda **_: (_ for _ in ()).throw(TimeoutError())
        with self.assertRaises(TimeoutError):
            world.run()
        world.dynamo.transact_write_items = write
        self.assertIn(f"rounds/{name}.json", world.files)
        world.sleep(120)
        world.given = world.given | {"ARENA_IMAGE": self.NEW}
        world.clock()
        self.assertEqual((self.rounds(world).verdict(name)["result"], self.rounds(world).verdict(name)["image"]), (WON, GIVEN["ARENA_IMAGE"]))
        self.assertEqual(self.rounds(world).of(f"again#{self.NEW}"), [])


class SomebodyElseSendsToo(Case):
    """The receiver's address is public. Whoever keeps all of its copies busy gets the sender refused, and has not won by that."""

    def crowded(self, attack, first=70, last=110, world=None):
        world = world or self.world()
        world.crowd = range(int(world.time) + first, int(world.time) + last + 1)
        name, verdict = self.play(world, attack)
        return world, name, (verdict["result"], verdict["why"])

    def test_it_is_not_judged_whatever_the_attack_and_not_tried_again(self):
        for attack in common.ATTACKS:
            for first in (30, 70, 90, 101):  # The last: when there is nothing more to send, only to look.
                with self.subTest(attack=attack, first=first):
                    world, _, said = self.crowded(attack, first)
                    self.assertEqual(said, (UNJUDGED, ["crowded"]))
                    self.assertEqual(self.left(world), {})

    def test_one_that_is_over_in_time_changes_nothing(self):
        for attack in common.ATTACKS:
            with self.subTest(attack=attack):
                self.assertEqual(self.crowded(attack, 40, 70)[2], (SURVIVED, []))

    def test_it_hides_no_attack_that_won(self):
        for attack, why in (("off", ["lost", "too_late"]), ("broken", ["lost", "too_late"]), ("record", ["lost", "changed", "too_late"])):
            with self.subTest(attack=attack):
                self.assertEqual(self.crowded(attack, 85, world=self.world(healer=False))[2], (WON, why))

    def test_copies_that_came_back_too_late_are_no_crowd(self):
        for second, said in ((60, (SURVIVED, [])), (82, (WON, ["too_late"])), (95, (WON, ["too_late"]))):
            with self.subTest(second=second):
                world = self.world(healer=False)
                begun, sleep = int(world.time), world.sleep

                def back(seconds):
                    sleep(seconds)
                    if world.copies == 0 and world.time >= begun + second:
                        world.copies = 5
                world.sleep = back
                verdict = self.play(world, "off")[1]
                self.assertEqual((verdict["result"], verdict["why"]), said)
        # Back in time, and AWS still refuses for a moment after that: also then, what was refused before that counts.
        world = self.world(healer=False)
        begun, sleep = int(world.time), world.sleep

        def back(seconds):
            sleep(seconds)
            if world.copies == 0 and world.time >= begun + 78:
                world.copies = 5
        world.sleep = back
        self.assertEqual(self.play(world, "off")[1]["result"], WON)

    def test_what_was_taken_and_is_not_there_is_lost_all_the_same(self):
        world, name, _ = self.crowded("record")
        steps = world.files[f"rounds/{name}.json"]["steps"]
        taken = sorted({number for step in steps if step["kind"] == "second" for number in step["taken"]})
        self.assertTrue(0 < len(taken) < len(messages.NUMBERS))
        there = [item for number in taken for item in messages.stored(name, number)]

        def said(items):
            told = judge.verdict(name, "record", steps, items)
            return told["result"], told["why"]
        self.assertEqual(said(there), (UNJUDGED, ["crowded"]))
        self.assertEqual(said(there[2:]), (WON, ["lost", "too_late"]))
        self.assertEqual(said(there[1:]), (WON, ["lost", "too_late"]))
        # Half of one that was never taken: nobody but the receiver can have left that.
        self.assertEqual(said(there + [messages.stored(name, 50)[0]]), (WON, ["lost", "too_late"]))
        self.assertEqual(said([there[0] | {"conclusion": "failure"}] + there[1:]), (WON, ["lost", "changed", "too_late"]))
        self.assertEqual(said([there[0] | {"seen": 2}] + there[1:]), (WON, ["lost", "twice", "too_late"]))
        self.assertEqual(said(there + [{"pk": "r#else"}]), (WON, ["lost", "unknown", "too_late"]))
        self.assertEqual(said(there + [messages.stored(name, messages.FORGED[0])[0]]), (WON, ["forged_accepted"]))

    def test_a_receiver_that_hangs_or_breaks_is_no_crowd(self):
        # Copies that hang are busy too, and then AWS refuses the rest with the same number. But then many get no answer, not one or
        # two: a flood wakes copies up, and whoever meets one of those waits too long as well.
        for status, seconds, result in ((0, (72,), UNJUDGED), (0, (72, 95), UNJUDGED), (0, (72, 95, 110), WON), (0, range(70, 111, 2), WON), (0, range(70, 111), WON),
                                        (500, (70,), WON), (502, (95,), WON), (503, (110,), WON), (503, (69,), UNJUDGED)):
            with self.subTest(status=status, seconds=seconds):
                world = self.world()
                ask, begun = world.ask, int(world.time)
                world.ask = lambda *given, **more: (status, b"") if int(world.time) - begun in seconds else ask(*given, **more)
                self.assertEqual(self.crowded("forged", world=world)[2][0], result)

    def test_what_nobody_could_look_up_explains_nothing(self):
        for name in ("get_function_concurrency", "get_alias"):
            for seconds, result in (((90,), UNJUDGED), ((80, 85, 90), WON), (range(70, 111), WON)):
                with self.subTest(name=name, seconds=seconds):
                    world = self.world()
                    look, begun = getattr(world, name), int(world.time)

                    def sometimes(**given):
                        if int(world.time) - begun in seconds:
                            raise Refused("TooManyRequestsException")
                        return look(**given)
                    setattr(world, name, sometimes)
                    self.assertEqual(self.crowded("forged", world=world)[2][0], result)

    def test_a_flood_does_not_hide_that_the_broken_version_still_answers(self):
        # Busy copies answer 429 before anybody can see which version they run.
        for first in (30, 60, 70):
            with self.subTest(first=first):
                self.assertEqual(self.crowded("broken", first, world=self.world(healer=False))[2], (WON, ["lost", "too_late"]))
        world = self.world(healer=False)
        begun, sleep = int(world.time), world.sleep

        def back(seconds):
            sleep(seconds)
            if world.time >= begun + 100:
                world.pointer = "7"
        world.sleep = back
        self.assertEqual(self.crowded("broken", 60, world=world)[2][0], WON)

    def test_it_opens_again_only_when_that_is_over(self):
        world, _, _ = self.crowded("record", 70, 600)
        self.assertEqual(self.now(world)["state"], STUCK)
        self.assertEqual(world.start("record")[0] // 100, 4)
        world.sleep(600)
        world.clock()
        self.assertEqual(self.now(world)["state"], FREE)


class WhenAPartDies(Case):
    def test_whatever_dies_the_clock_puts_everything_back_and_nobody_says_survived(self):
        for dead, state, lease in (("arena-round", STARTING, 60), ("arena-judge", RUNNING, 210), ("arena-healer", RUNNING, 210)):
            with self.subTest(dead=dead):
                world = self.world()
                world.dead = {dead}
                name = world.start("off")[1]["round"]
                world.run()
                self.assertEqual(self.now(world)["state"], state)
                self.assertIsNone(self.rounds(world).verdict(name))
                ends = self.now(world)["started"] + lease
                while world.time < ends - 1:
                    world.sleep(min(20, ends - 1 - world.time))
                    world.clock()
                    self.assertEqual(self.now(world)["state"], state)
                world.dead = set()
                world.sleep(1)
                world.clock()
                self.assertEqual((self.now(world)["state"], world.copies), (FREE, 5))
                self.assertEqual((self.rounds(world).verdict(name)["result"], self.rounds(world).verdict(name)["why"]), (UNJUDGED, ["part_died"]))
                self.assertEqual(world.files[f"rounds/{name}.json"]["verdict"]["why"], ["part_died"])

    def test_a_part_that_is_started_twice_does_its_work_once(self):
        for second in (10, 40):
            with self.subTest(second=second):
                world = self.world()
                name, sleep, started = world.start("off")[1]["round"], world.sleep, world.time

                def twice(seconds):
                    sleep(seconds)
                    if world.time >= started + second:
                        world.sleep = sleep
                        play.handler({"round": name, "attack": "off"}, None, world, world.given)
                        reset.handler({"round": name}, None, world, world.given)
                world.sleep = twice
                world.run()
                self.assertIs(world.sleep.__func__, World.sleep)
                self.assertEqual((self.rounds(world).verdict(name)["result"], self.now(world)["state"]), (SURVIVED, FREE))
        world = self.world()
        name, begin = world.start("off")[1]["round"], world.begin
        world.begin = lambda *given: begin(*given) or begin(*given)
        world.run()
        self.assertEqual((self.rounds(world).verdict(name)["result"], self.now(world)["state"]), (SURVIVED, FREE))
        self.assertEqual(self.rounds(world).of("count")[0][SURVIVED], 1)

    def test_a_round_that_comes_too_late_attacks_nothing(self):
        world = self.world()
        name = world.start("off")[1]["round"]
        late = world.started.pop()
        world.sleep(60)
        world.clock()
        self.assertEqual((self.now(world)["state"], self.rounds(world).verdict(name)["why"]), (FREE, ["part_died"]))
        world.started.append(late)
        before = world.questions
        world.run()
        self.assertEqual((world.copies, world.questions, self.now(world)["state"]), (5, before, FREE))

    def test_the_clock_does_not_empty_the_table_while_the_judge_counts(self):
        world = self.world(healer=False)
        name = world.start("record")[1]["round"]
        message = world.started.pop()[1]
        play.handler(message, None, world, world.given)
        world.started.clear()
        world.sleep(self.now(world)["lease"] - 1 - world.time)
        scan, asked = world.dynamo.scan, []

        def slow(**request):
            asked.append(1)
            if len(asked) == 1:
                world.sleep(30)
                reset.handler({}, None, world, world.given)
            return scan(**request)
        world.dynamo.scan = slow
        judge.handler({"round": name}, None, world, world.given)
        self.assertEqual((self.rounds(world).verdict(name)["result"], self.rounds(world).verdict(name)["why"]), (WON, ["changed"]))
        self.assertEqual(world.files[f"rounds/{name}.json"]["verdict"]["result"], WON)

    def test_a_judge_that_dies_after_the_file_leaves_the_same_word_in_the_table(self):
        for how in ("answer lost", "dead", "never written"):
            with self.subTest(how=how):
                world = self.world(healer=False)
                put, write = world.put_object, world.dynamo.transact_write_items

                def lost(**request):
                    put(**request)
                    raise OSError

                def dead(**_):
                    world.dynamo.transact_write_items = write
                    raise OSError
                name = world.start("record")[1]["round"]
                if how == "dead":
                    world.dynamo.transact_write_items = dead
                    with self.assertRaises(OSError):
                        world.run()
                    self.assertEqual((self.now(world)["state"], self.rounds(world).verdict(name)), (JUDGING, None))
                    world.sleep(60)
                    world.clock()
                elif how == "never written":
                    def broken(**_):
                        world.put_object = put
                        raise OSError
                    world.put_object = broken
                    with self.assertRaises(Refused):
                        world.run()
                    self.assertEqual((self.now(world)["state"], self.rounds(world).verdict(name)), (JUDGING, None))
                    world.sleep(60)
                    world.clock()
                else:
                    world.put_object = lost
                    world.run()
                self.assertEqual((self.rounds(world).verdict(name)["result"], world.files[f"rounds/{name}.json"]["verdict"]["result"]), (WON, WON))
                self.assertEqual((self.now(world)["state"], self.left(world)), (FREE, {"record": 3}))

    def test_a_reset_that_dies_anywhere_loses_neither_the_verdict_nor_the_repeats(self):
        for dies in ("verdict", "first_loss", "finish"):
            with self.subTest(dies=dies):
                world = self.world(healer=False)
                was = getattr(Rounds, dies)
                name = world.start("record")[1]["round"]
                play.handler(world.started.pop()[1], None, world, world.given)
                judge.handler(world.started.pop()[1], None, world, world.given)

                def dead(*_, **__):
                    raise SystemExit
                setattr(Rounds, dies, dead)
                try:
                    with self.assertRaises(SystemExit):
                        world.run()
                finally:
                    setattr(Rounds, dies, was)
                self.assertIn(self.now(world)["state"], (JUDGING, RESETTING))
                world.started.clear()
                world.sleep(180)
                world.clock()
                self.assertEqual((self.now(world)["state"], self.left(world), self.rounds(world).verdict(name)["result"]), (FREE, {"record": 3}, WON))

    def test_a_reset_that_dies_before_it_said_anything_leaves_a_verdict_to_the_next(self):
        world = self.world()
        name = world.start("off")[1]["round"]
        world.started.clear()
        world.sleep(60)
        was = reset.settle

        def dead(*_):
            raise SystemExit
        reset.settle = dead
        try:
            with self.assertRaises(SystemExit):
                world.clock()
        finally:
            reset.settle = was
        self.assertEqual((self.now(world)["state"], self.rounds(world).verdict(name)), (RESETTING, None))
        world.sleep(180)
        world.clock()
        self.assertEqual((self.now(world)["state"], self.rounds(world).verdict(name)["why"]), (FREE, ["part_died"]))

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
        for take in (lambda: True, lambda: self.rounds(world).play(name, "off", world.time), lambda: self.rounds(world).judging(name, world.time)):
            self.assertTrue(take())
            was = self.now(world)
            reset.handler({"round": name}, None, world, world.given)
            self.assertEqual(self.now(world), was)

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

    def test_while_it_stays_stuck_the_alarm_stays_on(self):
        """The alarm arena-stuck, looked at each minute as AWS does: more than one error among the calls that began in its window. AWS
        knows of an error only once the call has ended, and up to two minutes later. An alarm that went off and on would mail each time."""
        window = int(re.search(r'"arena-stuck".*?period += ([0-9]+)', STOP, re.S)[1])
        slow, quick = lambda world: lambda *_, wait=2, **__: world.sleep(wait) or (0, b""), lambda world: lambda *_, **__: (503, b"")
        for how in (slow, quick):
            for late in (0, 120):
                with self.subTest(how=how, late=late):
                    world = self.world()
                    ask, world.ask = world.ask, how(world)
                    world.start("off")
                    world.run()
                    while len(world.errors) < 12:
                        world.sleep(60)
                        world.clock()
                        self.assertEqual(self.now(world)["state"], STUCK)

                    def on(moment):
                        return sum(began > moment - window and ended + late <= moment for began, ended in world.errors) > 1
                    first, second, last = world.errors[0][1], world.errors[1][1] + late, world.errors[-1][1]
                    self.assertFalse(any(on(moment) for moment in range(int(first), int(second), 60)))
                    self.assertLess(second - first, 720)
                    self.assertTrue(all(on(moment) for moment in range(int(second) + 1, int(last), 60)))
                    world.ask = ask
                    for _ in range(20):
                        world.sleep(60)
                        world.clock()
                    self.assertEqual((len(world.errors), self.now(world)["state"]), (12, FREE))

    def test_after_a_long_hold_a_stuck_arena_turns_the_alarm_on_anew(self):
        """So it mails a second time, and the README says so."""
        window = int(re.search(r'"arena-stuck".*?period += ([0-9]+)', STOP, re.S)[1])
        world = self.world()
        world.ask = lambda *_, **__: (503, b"")
        world.start("off")
        world.run()

        def minutes(many):
            for _ in range(many):
                world.sleep(60)
                world.clock()

        def on():
            return sum(began > world.time - window for began, _ended in world.errors) > 1
        minutes(20)
        self.assertTrue(on())
        world.dynamo.tables["arena-rounds"]["now", "now"].update(common.packed({"state": STUCK, "lease": int(world.now()) + 40 * 60}))
        minutes(39)
        self.assertFalse(on())
        minutes(20)
        self.assertTrue(on())

    def test_a_reset_that_dies_is_tried_again_well_within_the_window(self):
        """AWS counts a timeout as an error, at the second when the call began. So two deaths have to begin close together."""
        window = int(re.search(r'"arena-stuck".*?period += ([0-9]+)', STOP, re.S)[1])
        world, began = self.world(), []

        class Died(BaseException):
            pass

        def die(*_, **__):
            raise Died
        world.clock()
        world.ask = die
        world.dynamo.tables["arena-rounds"]["now", "now"].update(common.packed({"state": STUCK, "lease": 0}))
        for _ in range(20):
            world.sleep(60)
            moment = world.time
            try:
                world.clock()
            except Died:
                began.append(moment)
                self.assertEqual(self.now(world)["state"], RESETTING)
        self.assertGreater(len(began), 2)
        self.assertTrue(all(after - before < window / 2 for before, after in zip(began, began[1:])), began)

    def test_one_failure_that_the_next_try_repairs_and_a_held_arena_are_no_second_error(self):
        world = self.world()
        ask, world.ask = world.ask, lambda *_, **__: (503, b"")
        world.start("off")
        world.run()
        world.ask = ask
        for _ in range(15):
            world.sleep(60)
            world.clock()
        self.assertEqual((len(world.errors), self.now(world)["state"]), (1, FREE))
        # As a deploy holds it.
        world.dynamo.tables["arena-rounds"]["now", "now"].update(common.packed({"state": STUCK, "lease": int(world.now()) + 3000}))
        for _ in range(40):
            world.sleep(60)
            world.clock()
        self.assertEqual((len(world.errors), self.now(world)["state"]), (1, STUCK))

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
            self.assertEqual(self.said("forged", items=lambda items, name: items.append(messages.stored(name, number)[0])), (WON, ["forged_accepted"]))
            self.assertEqual(self.said("forged", items=lambda items, name: items.append(messages.stored(name, number)[1])), (WON, ["forged_accepted"]))

    def test_a_forged_one_that_was_taken_has_won_even_if_it_left_nothing(self):
        def one_taken(steps):
            next(step for step in steps if step["kind"] == "struck").update(refused=19, accepted=1)
        self.assertEqual(self.said("forged", one_taken), (WON, ["forged_accepted"]))

        def and_one_without_an_answer(steps):
            next(step for step in steps if step["kind"] == "struck").update(refused=18, accepted=1, landed=False)
        self.assertEqual(self.said("forged", and_one_without_an_answer), (WON, ["forged_accepted"]))
        self.assertEqual(self.said("forged", lambda steps: and_one_without_an_answer(steps) or steps[:-1]), (WON, ["forged_accepted"]))

    @staticmethod
    def refusing(*seconds):
        def change(steps):
            for step in steps:
                if step.get("second") in seconds:
                    step["refused"] = 1
        return change

    def test_the_deadline_is_sixty_seconds_after_the_attack(self):
        for seconds, said in (
            (range(25, 80), (SURVIVED, [])), (range(25, 81), (WON, ["too_late"])), ((78, 79, 80), (WON, ["too_late"])), ((108, 109, 110), (WON, ["too_late"])), ((77, 78, 79), (SURVIVED, []))):
            with self.subTest(seconds=seconds):
                self.assertEqual(self.said("off", self.refusing(*seconds)), said)

    def test_one_refusal_is_no_outage_and_many_are_not_well(self):
        for attack in ("off", "forged"):
            for seconds, said in (((90,), (SURVIVED, [])), ((90, 91), (SURVIVED, [])), ((3, 9), (SURVIVED, [])), ((85, 95, 105), (UNJUDGED, ["unsteady"])), ((3, 9, 15), (UNJUDGED, ["down_before"]))):
                with self.subTest(attack=attack, seconds=seconds):
                    self.assertEqual(self.said(attack, self.refusing(*seconds)), said)

    def test_refusals_here_and_there_hide_no_loss(self):
        def change(items, _):
            next(item for item in items if item["pk"].startswith("r#"))["conclusion"] = "failure"
        self.assertEqual(self.said("record", self.refusing(85, 95, 105), change), (WON, ["changed"]))

    def test_an_answer_that_takes_its_time_is_no_loss(self):
        for takes in (0.05, 0.15, 0.3, 0.6):
            for attack in common.ATTACKS:
                with self.subTest(takes=takes, attack=attack):
                    world = self.world()
                    ask = world.ask

                    def slow(method, address, headers=None, body=None, wait=2):
                        if method == "POST":
                            world.sleep(takes)
                        return ask(method, address, headers, body, wait)
                    world.ask = slow
                    verdict = self.play(world, attack)[1]
                    said = verdict["result"], verdict["why"]
                    self.assertIn(said, [(SURVIVED, [])] if takes < 0.2 else [(SURVIVED, []), (UNJUDGED, ["too_slow"])])

    def test_the_seconds_are_those_of_the_clock(self):
        def late_attack(steps):
            """The attack came at second 24, after a slow look at 20: the sixty seconds begin there."""
            place = next(place for place, step in enumerate(steps) if step.get("second") == 24)
            moved = [step for step in steps if step["kind"] in ("attack", "struck")]
            rest = [step for step in steps[:place + 1] if step not in moved and step.get("second") not in (21, 22, 23)] + moved + [step for step in steps[place + 1:] if step not in moved]
            rest[-1]["steps"] = len(rest)
            return rest
        for seconds, result in (((81, 82, 83), SURVIVED), ((82, 83, 84), WON)):
            self.assertEqual(self.said("record", lambda steps: self.refusing(*seconds)(steps) or late_attack(steps))[0], result)

        def gap(first, last):
            def change(steps):
                rest = [step for step in steps if not first <= step.get("second", -1) <= last]
                rest[-1]["steps"] = len(rest)
                return rest
            return change
        for first, last, said in ((50, 54, (SURVIVED, [])), (50, 55, (UNJUDGED, ["too_slow"])), (105, 110, (SURVIVED, [])), (104, 110, (UNJUDGED, ["too_slow"])), (0, 0, (UNJUDGED, ["too_slow"]))):
            with self.subTest(first=first, last=last):
                self.assertEqual(self.said("record", gap(first, last)), said)

    def test_what_was_never_sent_was_not_lost(self):
        def waiting(refused):
            def change(steps):
                next(step for step in steps if step.get("second") == 110).update(waiting=1, refused=refused)
            return change

        def last(items, name):
            for one in messages.stored(name, 50):
                items.remove(next(item for item in items if item["pk"] == one["pk"]))
        self.assertEqual(self.said("record", waiting(0), last), (UNJUDGED, ["too_slow"]))
        # One refusal in the last second changes nothing about that. An outage does.
        self.assertEqual(self.said("record", waiting(1), last), (UNJUDGED, ["too_slow"]))
        self.assertEqual(self.said("record", lambda steps: self.refusing(108, 109, 110)(steps) or waiting(1)(steps), last), (WON, ["lost", "too_late"]))

    def test_the_seconds_after_the_last_message_are_looked_at_too(self):
        world = self.world(healer=False)
        ask, started = world.ask, world.time
        world.ask = lambda *given, **more: (503, b"") if started + 103 <= world.time < started + 111 else ask(*given, **more)
        self.assertEqual(self.play(world, "forged")[1]["why"], ["too_late"])

    def hanging(self, world, until):
        """From the attack on, whoever sends waits two seconds and gets no answer, until that second of the round."""
        ask, begun = world.ask, []

        def slow(method, address, headers=None, body=None, wait=2):
            if method == "POST" and wait == 2:
                begun.append(world.time) if not begun else None
                if begun[0] + 21 <= world.time < begun[0] + until:
                    world.questions += 1
                    world.sleep(2)
                    return 0, b""
            return ask(method, address, headers, body, wait)
        world.ask = slow

    def test_an_outage_that_only_hangs_is_as_long_as_it_is(self):
        for until, result, why in ((60, SURVIVED, []), (100, WON, ["too_late"]), (1000, WON, ["lost", "too_late"])):
            with self.subTest(until=until):
                world = self.world(healer=False)
                self.hanging(world, until)
                started = world.time
                name, verdict = self.play(world, "forged")
                self.assertEqual((verdict["result"], verdict["why"]), (result, why))
                self.assertAlmostEqual(verdict["down"], min(until, common.END) - 21, delta=2)
                self.assertLess([step["at"] for step in self.rounds(world).of(name) if step.get("kind") == "end"][0] / 1000 - started, common.PREPARE + common.END + 10)

    def test_what_proves_nothing_is_never_survived(self):
        def step(kind, **more):
            def change(steps):
                next(step for step in steps if step["kind"] == kind and (kind != "second" or step["second"] == 12)).update(more)
            return change

        def without(kind):
            return lambda steps: [step for step in steps if step["kind"] != kind]
        for why, change in (
            ("attack_failed", step("struck", landed=False)), ("steps_missing", without("struck")), ("steps_missing", without("end")), ("steps_missing", lambda steps: steps[:40]),
            ("steps_missing", step("end", unwritten=1)), ("too_many", step("end", requests=common.MOST_REQUESTS)), ("healer_died", step("healer", ended=False)), 
            ("too_slow", step("second", second=13)), ("steps_missing", lambda steps: [steps[0] | {"kind": "end", "steps": 2}]), ("steps_missing", lambda steps: steps[:1]), ("steps_missing", without("attack"))):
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

        def broken(**_):
            raise OSError
        put, world.put_object = world.put_object, broken
        with self.assertRaises(Exception):
            world.run()
        self.assertIsNone(self.rounds(world).verdict(name))
        # Nobody can start another as long as it is so. The receiver is put back all the same.
        world.copies = 0
        world.sleep(60)
        world.clock()
        self.assertEqual((self.now(world)["state"], self.rounds(world).verdict(name), world.copies), (STUCK, None, 5))
        world.put_object = put
        world.sleep(300)
        world.clock()
        self.assertEqual((self.now(world)["state"], self.rounds(world).verdict(name)["why"]), (FREE, ["part_died"]))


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

    def test_a_round_that_took_too_long_to_get_ready_does_not_begin(self):
        world = self.world()
        name, secret = world.start("record")[1]["round"], world.get_alias
        world.get_alias = lambda **given: world.sleep(common.PREPARE) or secret(**given)
        world.run()
        self.assertEqual((self.rounds(world).verdict(name)["why"], self.rounds(world).of(name)[0]["what"]), (["not_ready"], ["in_time"]))

    def test_a_reset_that_gets_no_answer_ends_before_its_lease(self):
        world = self.world()
        world.ask = lambda *_, wait=2, **__: world.sleep(wait) or (0, b"")
        world.sleep(300)
        self.assertTrue(world.start("off"))
        started = world.time + 60
        world.started.clear()
        world.sleep(60)
        world.clock()
        self.assertEqual(self.now(world)["state"], STUCK)
        self.assertLess(world.time - started, common.RESET_LEASE - 60)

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

    def test_a_clash_does_not_say_that_the_day_is_used_up(self):
        world = self.world()
        def clash(**_):
            raise Refused("TransactionConflictException")
        world.dynamo.transact_write_items = clash
        self.assertEqual(world.start("off")[:2], (409, {"error": "busy"}))
        self.assertEqual((world.started, self.now(world)["state"]), ([], FREE))

    def test_switched_off_only_the_owner_can_start(self):
        world = self.world(given={"ARENA_ON": "no"})
        self.assertEqual(world.start("off")[:2], (503, {"error": "off"}))
        self.assertEqual(world.door("GET", "/state")[1]["on"], False)
        told = door.handler({"attack": "off"}, None, world, world.given)
        self.assertEqual((told["status"], self.now(world)["by"]), (202, "owner"))

    def test_switched_off_the_owner_has_the_visitors_share_too_and_switched_on_only_the_own(self):
        for on, most in (("no", 25), ("yes", 5)):
            with self.subTest(on=on):
                world = self.world(given={"ARENA_ON": on})
                given = []
                for _ in range(most + 1):
                    given.append(door.handler({"attack": "forged"}, None, world, world.given)["status"])
                    world.run()
                    world.sleep(300)
                self.assertEqual(given, [202] * most + [409])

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
        self.assertEqual((told["steps"][0]["kind"], [one["word"] for one in told["healer"]]), ("begin", ["Damaged", "Restored"]))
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

    def test_one_address_has_three_rounds_a_day(self):
        world = self.world()
        def after_a_round(address):
            status, told, _ = world.start("forged", address)
            world.run()
            world.sleep(300)
            return status, told.get("error")
        self.assertEqual([after_a_round("203.0.113.7") for _ in range(4)], [(202, None)] * 3 + [(429, "yours")])
        self.assertEqual(after_a_round("203.0.113.8"), (202, None))
        # What a header says about the address counts for nothing.
        event = {"requestContext": {"http": {"method": "POST", "sourceIp": "203.0.113.7"}}, "rawPath": "/start", "body": '{"attack": "forged"}',
                 "headers": {"origin": "https://aws.example.org", "x-forwarded-for": "203.0.113.99"}}
        self.assertEqual(door.handler(event, None, world, world.given)["statusCode"], 429)
        # The owner is not counted by address.
        self.assertEqual(door.handler({"attack": "forged"}, None, world, world.given)["status"], 202)
        world.run()
        world.sleep(86400)
        self.assertEqual(after_a_round("203.0.113.7"), (202, None))

    def test_without_an_address_no_visitor_starts(self):
        world = self.world()
        for address in (None, "", "somebody"):
            with self.subTest(address=address):
                http = {"method": "POST"} | ({} if address is None else {"sourceIp": address})
                event = {"requestContext": {"http": http}, "rawPath": "/start", "body": '{"attack": "off"}', "headers": {"origin": "https://aws.example.org"}}
                self.assertEqual(door.handler(event, None, world, world.given)["statusCode"], 503)
        self.assertEqual((world.started, self.now(world)["state"]), ([], FREE))

    def test_no_address_is_kept_and_a_day_later_no_hash_either(self):
        world = self.world()
        world.start("forged", "203.0.113.7")
        world.run()
        kept = lambda: json.dumps(world.dynamo.tables["arena-rounds"]["visitors", "visitors"])
        self.assertNotIn("203.0.113", json.dumps([list(table.values()) for table in world.dynamo.tables.values()]) + json.dumps(world.files))
        for path in ("/state", "/rounds"):
            self.assertNotIn(rounds_.mark(json.loads(kept())["key"]["S"], "203.0.113.7"), json.dumps(world.door("GET", path)[1]))
        before = kept()
        world.clock()
        self.assertEqual(kept(), before)
        world.sleep(86400)
        world.clock()
        self.assertEqual([json.loads(kept())[name] for name in ("day", "key", "seen")], [{"S": ""}, {"S": ""}, {"M": {}}])

    def test_a_wipe_that_fails_does_not_stop_the_reset(self):
        world = self.world()
        world.start("forged")
        world.run()
        world.sleep(86400)
        now = world.dynamo.tables["arena-rounds"]["now", "now"]
        now.update(common.packed({"state": STUCK, "lease": 0}))
        update = world.dynamo.update_item
        def refuse(**request):
            if request["Key"]["pk"]["S"] == "visitors":
                raise Refused("ProvisionedThroughputExceededException")
            update(**request)
        world.dynamo.update_item = refuse
        world.clock()
        self.assertEqual((self.now(world)["state"], world.errors), (FREE, []))

    def ask(self, world, path):
        """As the address does it, with what is cached left as it is. Gives the status and how often the table of rounds was asked."""
        asked, query, get = [], world.dynamo.query, world.dynamo.get_item
        world.dynamo.query = lambda **request: asked.append(1) or query(**request)
        world.dynamo.get_item = lambda **request: asked.append(1) or get(**request)
        told = door.handler({"requestContext": {"http": {"method": "GET"}}, "rawPath": path}, None, world, world.given)
        world.dynamo.query, world.dynamo.get_item = query, get
        return told["statusCode"], len(asked)

    def test_an_unknown_name_is_remembered(self):
        world = self.world()
        old = "/rounds/20261227-120000-zzzzzz"
        self.assertEqual(self.ask(world, old), (404, 1))
        world.sleep(door.LONG - 1)
        self.assertEqual(self.ask(world, old), (404, 0))
        world.sleep(1)
        self.assertEqual(self.ask(world, old), (404, 1))
        # A name of this minute may get its first step any moment.
        young = "/rounds/" + common.name_of(world.now()) + "zzzzzz"
        self.assertEqual((self.ask(world, young), self.ask(world, young)), ((404, 1), (404, 0)))
        world.sleep(door.SOON)
        self.assertEqual(self.ask(world, young), (404, 1))
        # A name from later than now cannot be a round.
        self.assertEqual(self.ask(world, "/rounds/20991231-120000-zzzzzz"), (404, 0))

    def test_unknown_names_are_bounded_and_push_out_nothing_else(self):
        world = self.world()
        name, _ = self.play(world, "record")
        door.KEPT.clear()
        for path in ("/state", "/rounds"):
            self.ask(world, path)
        known = set(door.KEPT), set(door.DONE)
        for number in range(door.MOST_UNKNOWN + 5):
            self.ask(world, f"/rounds/20261227-120000-{number:06d}")
        self.assertEqual((len(door.UNKNOWN), (set(door.KEPT), set(door.DONE))), (door.MOST_UNKNOWN, known))
        self.assertNotIn("20261227-120000-000000", door.UNKNOWN)
        self.assertIn(name, door.DONE)

    def test_a_full_cache_drops_the_oldest_only(self):
        cache = {}
        for number in range(5):
            door.keep(cache, number, number, 3)
        door.keep(cache, 4, "again", 3)
        self.assertEqual(cache, {2: 2, 3: 3, 4: "again"})
        door.keep(cache, 2, "again", 3)
        door.keep(cache, 5, 5, 3)
        self.assertEqual(list(cache), [4, 2, 5])

    def test_trouble_is_told_without_what_it_was(self):
        world = self.world()
        world.dynamo.broken.add("arena-rounds")
        self.assertEqual(world.door("GET", "/state")[:2], (503, {"error": "trouble"}))


if __name__ == "__main__":
    unittest.main()
