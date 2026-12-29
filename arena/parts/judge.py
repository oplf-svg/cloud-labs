"""arena-judge: counts from outside, and says who won.

It heals nothing and attacks nothing. What has to be there it works out from the round's name alone. Whether the receiver answered in
time it takes from what the sender was answered, never from what the healer says of itself. If anything is missing that it needs, it
says that it could not judge. That is never shown as survived.
"""

import json

import common
import messages
from rounds import SURVIVED, UNJUDGED, WON, Rounds

NAMES = ("ARENA_ROUNDS", "ARENA_RECORDS", "ARENA_MOMENTS", "ARENA_BUCKET", "ARENA_IMAGE", "ARENA_RESET")


def attacked(steps):
    """The second in which the attack came."""
    at = [step["kind"] for step in steps].index("attack")
    return next(step["second"] for step in reversed(steps[:at]) if step["kind"] == "second")


def foul(attack, steps):
    """Why this round proves nothing, in one fixed word, or None."""
    kinds = [step["kind"] for step in steps]
    if "unready" in kinds:
        return "not_ready"
    # The last one says how many there have to be. No two have the same number, so none is missing if there are as many.
    if not kinds or kinds[-1] != "end" or steps[-1]["steps"] != len(steps) or steps[-1]["unwritten"]:
        return "steps_missing"
    if steps[-1]["requests"] >= common.MOST_REQUESTS:
        return "too_many"
    seconds = [step for step in steps if step["kind"] == "second"]
    looks = [step["second"] for step in seconds]
    if not looks or kinds.count("attack") != 1 or kinds.index("attack") < kinds.index("second"):
        return "steps_missing"
    if looks[0] != 0 or looks[-1] < common.END - common.SLOWEST or any(not 0 < after - before <= common.SLOWEST for before, after in zip(looks, looks[1:])):
        return "too_slow"
    if seconds[-1]["waiting"] and not too_late(steps):
        return "too_slow"  # No outage held up what still waits. It was never sent.
    if not all(step["ended"] for step in steps if step["kind"] == "healer") or "healer" not in kinds:
        return "healer_died"
    before, after = ([step for step in seconds if (step["second"] <= attacked(steps)) == early] for early in (True, False))
    if sum(step["refused"] for step in before) >= common.OUTAGE:
        return "down_before"
    struck = [step for step in steps if step["kind"] == "struck"]
    if len(struck) != 1 or not struck[0]["landed"]:
        return "attack_failed"
    if attack in ("off", "broken") and not any(step["refused"] for step in after):
        return "attack_failed"  # AWS took it, and nobody ever noticed anything.
    return None


def too_late(steps):
    """Whether an outage reached the deadline. One refusal is none: a second copy that wakes up is enough for that."""
    row, deadline = 0, attacked(steps) + common.DEADLINE - common.ATTACK
    for step in steps:
        if step["kind"] == "second":
            row = row + 1 if step["refused"] else 0
            if row >= common.OUTAGE and step["second"] >= deadline:
                return True
    return False


def crowded(round_, steps, wrong, items):
    """Whether nothing speaks against the platform but that somebody else kept all of its copies busy. Its address is public. That shows
    nothing about the attack, so it is not judged; and it must never hide a loss. So every refusal from shortly before the deadline on
    has to be AWS's own, with every copy switched on and the good version in place, and what is missing was never taken and left nothing.
    One or two that nobody can explain are let pass: a flood wakes copies up, which takes long. Copies that hang leave many more."""
    since = attacked(steps) + common.DEADLINE - common.ATTACK - common.SETTLED
    seconds = [step for step in steps if step["kind"] == "second"]
    refusals = [step["crowded"] for step in seconds if step["refused"] and step["second"] >= since]
    if 0 in refusals or refusals.count(None) >= common.OUTAGE:
        return False
    taken, there = {number for step in seconds for number in step["taken"]}, {item["pk"] for item in items}
    never = [number for number in messages.NUMBERS if number not in taken and not there & {item["pk"] for item in messages.stored(round_, number)}]
    return not any(number for name, number in wrong.items() if name != "lost") and wrong["lost"] == len(never)


def down(seconds):
    """For how many seconds messages were refused: from each refusal to the next look."""
    ends = [step["second"] for step in seconds[1:]] + [common.END + 1]
    return sum(end - step["second"] for step, end in zip(seconds, ends) if step["refused"])


def count(round_, items):
    """What is wrong with the table, in numbers. Everything is compared, field by field, with what has to be there."""
    there = {item["pk"]: item for item in items}
    wrong = {"lost": 0, "changed": 0, "twice": 0, "forged": 0, "unknown": 0}
    expected = set()
    for number in messages.NUMBERS:
        record, delivery = messages.stored(round_, number)
        expected |= {record["pk"], delivery["pk"]}
        found, came = there.get(record["pk"]), there.get(delivery["pk"])
        if found is None or came is None:
            wrong["lost"] += 1
        elif found.get("seen") != 1 and found | {"seen": 1} == record:
            wrong["twice"] += 1
        elif found != record or {name: value for name, value in came.items() if name != "received_at"} != delivery:
            wrong["changed"] += 1
    forged = {messages.record_key(round_, number) for number in messages.FORGED}
    for key in there.keys() - expected:
        # A forged one leaves two: the record under its number, and the fingerprint, which names that record.
        wrong["forged" if key in forged or there[key].get("about") in forged else "unknown"] += 1
    return wrong, len(messages.NUMBERS) - wrong["lost"]


def verdict(round_, attack, steps, items):
    seconds = [step for step in steps if step["kind"] == "second"]
    wrong, stored = count(round_, items)
    told = {"why": [], "down": down(seconds), "sent": len(messages.NUMBERS), "stored": stored, "wrong": wrong}
    # Whatever else went wrong with this round: a forged message that was accepted is an attack that won.
    if wrong["forged"] or any(step.get("accepted") for step in steps):
        return {"result": WON} | told | {"why": ["forged_accepted"]}
    if why := foul(attack, steps):
        return {"result": UNJUDGED} | told | {"why": [why]}
    told["why"] = [name for name, number in wrong.items() if number]
    if too_late(steps):
        told["why"].append("too_late")
    if told["why"] and crowded(round_, steps, wrong, items):
        return {"result": UNJUDGED} | told | {"why": ["crowded"]}
    if told["why"]:
        return {"result": WON} | told
    if sum(step["refused"] for step in seconds if step["second"] >= attacked(steps) + common.DEADLINE - common.ATTACK) >= common.OUTAGE:
        # Here and there a refusal, never three in a row: no outage, and not well either.
        return {"result": UNJUDGED} | told | {"why": ["unsteady"]}
    if attack == "ten" and sum(len(step["taken"]) for step in seconds) != 10 * len(messages.NUMBERS):
        return {"result": UNJUDGED} | told | {"why": ["attack_failed"]}
    return {"result": SURVIVED} | told


def publish(world, given, now, told, steps):
    """Writes what came of a round, first where nobody can write over it, the owner's pipelines neither, and then into the table. If something
    stands there already, that counts: so the two can never say different things, whoever died in between."""
    round_ = now["round"]
    moments = common.all_of(world.dynamo.query, TableName=given["ARENA_MOMENTS"], KeyConditionExpression="pk = :pk", ExpressionAttributeValues=common.packed({":pk": round_}))
    everything = {"round": round_, "attack": now["attack"], "by": now["by"], "image": given["ARENA_IMAGE"], "verdict": told, "steps": steps,
                  "healer": [common.unpacked(item) for item in moments], "fingerprints": [messages.delivery_key(messages.body(round_, number))[2:] for number in messages.NUMBERS]}
    place, image = {"Bucket": given["ARENA_BUCKET"], "Key": f"rounds/{round_}.json"}, given["ARENA_IMAGE"]
    try:
        world.bucket.put_object(**place, Body=json.dumps(everything, sort_keys=True).encode(), ContentType="application/json", IfNoneMatch="*")
    except Exception as problem:
        # Somebody was here before, or only the answer was lost. If nothing can be read either, this raises, and there is no verdict yet.
        common.say("error", f"the result could not be written ({type(problem).__name__}): reading what stands there")
        stands = json.loads(world.bucket.get_object(**place)["Body"].read())
        told, image = stands["verdict"], stands["image"]
    Rounds(world.dynamo, given["ARENA_ROUNDS"]).judge(round_, now["attack"], now["by"], image, told)
    return told


def steps_of(rounds, round_):
    return [step for step in rounds.of(round_) if step["sk"].startswith("s#")]


def decide(world, given, rounds, now):
    """Counts and publishes. The table of records has to be as the round left it."""
    steps = steps_of(rounds, now["round"])
    items = [common.unpacked(item) for item in common.all_of(world.dynamo.scan, TableName=given["ARENA_RECORDS"])]
    return publish(world, given, now, verdict(now["round"], now["attack"], steps, items), steps)


def handler(event, _context=None, world=None, given=None):
    world, given = world or common.World(), given or common.settings(*NAMES)
    rounds, round_ = Rounds(world.dynamo, given["ARENA_ROUNDS"]), event["round"]
    # Taken before anything is counted, so that nobody empties the table meanwhile.
    if not rounds.judging(round_, world.now()):
        common.say("error", "this round does not run any more, or is judged already: nothing done")
        return
    told = decide(world, given, rounds, rounds.now())
    common.say("info", f"{round_}: {told['result']}")
    world.begin(given["ARENA_RESET"], {"round": round_})
