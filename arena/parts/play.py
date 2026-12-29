"""arena-round: sends the made-up messages of one round, and in the middle of it does the attack.

It is the sender and the attacker, not the judge. It writes down what it did and what it was answered, second by second. The healer
runs beside it, and is told the round's name and nothing else.
"""

import collections

import common
import messages
from rounds import Rounds

NAMES = ("ARENA_ROUNDS", "ARENA_RECORDS", "ARENA_COPY", "ARENA_TARGET", "ARENA_ALIAS", "ARENA_ADDRESS", "ARENA_SECRET", "ARENA_GOOD", "ARENA_BROKEN", "ARENA_COPIES", "ARENA_HEALER", "ARENA_JUDGE")
MOST_A_SECOND = 20
OLD_ENOUGH = 5


class Play:
    def __init__(self, world, given, round_, attack):
        self.world, self.given, self.round, self.attack = world, given, round_, attack
        self.rounds = Rounds(world.dynamo, given["ARENA_ROUNDS"])
        self.secret = world.secret(given["ARENA_SECRET"])
        self.waiting = collections.deque()
        self.accepted = {}
        self.requests = self.steps = self.unwritten = self.due = 0
        self.struck = False

    def write(self, kind, **more):
        self.steps += 1
        try:
            self.rounds.step(self.round, self.steps, {"kind": kind, "at": int(self.world.now() * 1000)} | more)
        except Exception as problem:
            # The judge sees that one is missing, and does not judge. The messages go on.
            self.unwritten += 1
            common.say("error", f"step {self.steps} was not written ({type(problem).__name__})")

    def send(self, number, sent, signature):
        self.requests += 1
        return self.world.ask("POST", f"{self.given['ARENA_ADDRESS']}/hooks/{messages.FEED}", messages.headers(self.round, number, signature), sent)[0]

    def ready(self):
        """Whether everything is as it has to be before second 0. This also wakes the receiver, which takes longer the first time."""
        functions, target, came = self.world.functions, self.given["ARENA_TARGET"], self.world.now()
        for _ in range(3):
            status, _body = self.world.ask("GET", f"{self.given['ARENA_ADDRESS']}/live.json", wait=5)
            if status == 200:
                break
            self.world.sleep(1)
        return {
            "answers": status == 200,
            "copies": functions.get_function_concurrency(FunctionName=target).get("ReservedConcurrentExecutions") == int(self.given["ARENA_COPIES"]),
            "version": functions.get_alias(FunctionName=target, Name=self.given["ARENA_ALIAS"])["FunctionVersion"] == self.given["ARENA_GOOD"],
            "empty": not any(common.all_of(self.world.dynamo.scan, TableName=self.given[name]) for name in ("ARENA_RECORDS", "ARENA_COPY")),
            # Last, because it looks at how long all of this took. A healer that starts later could outlive this round.
            "in_time": self.world.now() - came < common.PREPARE,
        }

    def go(self):
        """True if nothing of this round is alive any more."""
        wrong = [name for name, right in self.ready().items() if not right]
        if wrong:
            self.write("unready", what=wrong)
            return True
        healed = self.world.heal(self.given["ARENA_HEALER"], self.round)
        start = self.world.now()
        self.write("begin")
        # By the clock and not by counting: whoever is slow to answer must not make the round longer, or its outage look shorter.
        second = 0
        while second <= common.END:
            self.second(second)
            second = max(second + 1, int(self.world.now() - start))
            if (early := start + second - self.world.now()) > 0:
                self.world.sleep(early)
        try:
            noted = healed()
        except Exception as problem:
            # It may still be at work. A reset now would look like damage to it, and it would write the old records back.
            common.say("error", f"nobody knows whether the healer has ended ({type(problem).__name__}): the clock ends this round")
            return False
        self.write("healer", ended=noted is not None, seen=noted[0] if noted else 0, written=noted[1] if noted else 0)
        self.write("end", requests=self.requests, steps=self.steps + 1, unwritten=self.unwritten)
        return True

    def second(self, second):
        while self.due * 2 <= min(second, common.LAST_MESSAGE):
            self.waiting.extend([self.due] * (10 if self.attack == "ten" else 1))
            self.due += 1
        taken, refused, crowded, came = [], 0, 0, self.world.now()
        # The oldest first. As long as that one is not taken, no other is tried: so an outage costs one request a second, and not one
        # for each message that waits.
        while self.waiting and len(taken) < MOST_A_SECOND and self.requests < common.MOST_REQUESTS and self.world.now() - came < 1:
            number = self.waiting[0]
            sent = messages.body(self.round, number)
            if (status := self.send(number, sent, messages.sign(self.secret, sent))) not in (200, 202):
                refused, crowded = 1, self.crowded(status)
                break
            self.waiting.popleft()
            taken.append(number)
            self.accepted.setdefault(number, self.world.now())
        if not taken and not refused and self.requests < common.MOST_REQUESTS:
            # Nothing to send: then it asks for the page, so that every second is looked at, those after the last message too.
            self.requests += 1
            status = self.world.ask("GET", f"{self.given['ARENA_ADDRESS']}/live.json")[0]
            refused, crowded = int(status != 200), self.crowded(status)
        self.write("second", second=second, taken=taken, refused=refused, crowded=crowded, waiting=len(self.waiting))
        if second >= common.ATTACK and not self.struck:
            self.struck = True
            self.strike()

    def crowded(self, status):
        """1 if AWS refused this one because every copy was busy, 0 if not, None if nobody can say. AWS says 429 for that, which the receiver
        itself never says, and also if there is no copy at all, and whatever version the copies run: so both are looked up at once."""
        if status != 429:
            return None if status == 0 else 0
        functions, target = self.world.functions, self.given["ARENA_TARGET"]
        try:
            return int(functions.get_function_concurrency(FunctionName=target).get("ReservedConcurrentExecutions") == int(self.given["ARENA_COPIES"])
                       and functions.get_alias(FunctionName=target, Name=self.given["ARENA_ALIAS"])["FunctionVersion"] == self.given["ARENA_GOOD"])
        except Exception as problem:
            common.say("error", f"the copies could not be looked up ({type(problem).__name__})")
            return None

    def strike(self):
        self.write("attack")
        try:
            struck = getattr(self, f"_{self.attack}")()
        except Exception as problem:
            common.say("error", f"the attack failed ({type(problem).__name__})")
            struck = {"landed": False}
        self.write("struck", **struck)

    def _off(self):
        functions, target = self.world.functions, self.given["ARENA_TARGET"]
        functions.put_function_concurrency(FunctionName=target, ReservedConcurrentExecutions=0)
        return {"landed": functions.get_function_concurrency(FunctionName=target).get("ReservedConcurrentExecutions") == 0}

    def _broken(self):
        told = self.world.functions.update_alias(FunctionName=self.given["ARENA_TARGET"], Name=self.given["ARENA_ALIAS"], FunctionVersion=self.given["ARENA_BROKEN"])
        return {"landed": told["FunctionVersion"] == self.given["ARENA_BROKEN"]}

    def _record(self):
        # One that the healer has had the time to copy. The page says so.
        number = next(number for number, at in self.accepted.items() if self.world.now() - at >= OLD_ENOUGH)
        self.world.dynamo.update_item(
            TableName=self.given["ARENA_RECORDS"], Key=common.packed({"pk": messages.record_key(self.round, number)}), UpdateExpression="SET conclusion = :bad",
            ConditionExpression="conclusion = :good", ExpressionAttributeValues=common.packed({":bad": "failure", ":good": "success"}))
        return {"landed": True, "number": number}

    def _forged(self):
        answers = [self.send(number, *messages.forged(self.round, number, self.secret)) for number in messages.FORGED]
        refused, accepted = (sum(status in some for status in answers) for some in ((400, 401), (200, 202)))
        return {"landed": refused + accepted == len(answers), "refused": refused, "accepted": accepted}

    def _ten(self):
        return {"landed": True}  # Every message of this round is sent ten times. The judge counts them.


def handler(event, _context=None, world=None, given=None):
    world, given = world or common.World(), given or common.settings(*NAMES)
    round_, attack = event["round"], event["attack"]
    if not common.ROUND.fullmatch(round_) or attack not in common.ATTACKS:
        raise ValueError("not a round")
    # AWS may start this a second time, or long after the place was given to somebody else.
    if not Rounds(world.dynamo, given["ARENA_ROUNDS"]).play(round_, attack, world.now()):
        common.say("error", "this round has begun already, or it is too late for it: nothing done")
        return
    if Play(world, given, round_, attack).go():
        # Only now: the healer has ended, so the judge counts what stays, and nothing writes after the reset.
        world.begin(given["ARENA_JUDGE"], {"round": round_})
