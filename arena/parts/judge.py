"""arena-judge: counts from outside, and says who won.

It heals nothing and attacks nothing. What has to be there it works out from the round's name alone. Whether the receiver answered in
time it takes from what the sender was answered, never from what the healer says of itself. If anything is missing that it needs, it
says that it could not judge. That is never shown as survived.
"""

import json

import common
import messages
from rounds import RUNNING, SURVIVED, UNJUDGED, WON, Rounds

NAMES = ("ARENA_ROUNDS", "ARENA_RECORDS", "ARENA_MOMENTS", "ARENA_BUCKET", "ARENA_IMAGE", "ARENA_RESET")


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
    if [step["second"] for step in seconds] != list(range(common.END + 1)):
        return "steps_missing"
    if not all(step["ended"] for step in steps if step["kind"] == "healer") or "healer" not in kinds:
        return "healer_died"
    if any(step["refused"] for step in seconds if step["second"] <= common.ATTACK):
        return "down_before"
    struck = [step for step in steps if step["kind"] == "struck"]
    if len(struck) != 1 or not struck[0]["landed"]:
        return "attack_failed"
    if attack in ("off", "broken") and not any(step["refused"] for step in seconds):
        return "attack_failed"  # AWS took it, and nobody ever noticed anything.
    return None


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
    refused = [step["second"] for step in seconds if step["refused"]]
    wrong, stored = count(round_, items)
    told = {"why": [], "down": refused[-1] - refused[0] + 1 if refused else 0, "sent": len(messages.NUMBERS), "stored": stored, "wrong": wrong}
    if why := foul(attack, steps):
        return {"result": UNJUDGED} | told | {"why": [why]}
    told["why"] = [name for name, number in wrong.items() if number]
    if any(second >= common.DEADLINE for second in refused):
        told["why"].append("too_late")
    if attack == "forged" and next(step for step in steps if step["kind"] == "struck")["refused"] != len(messages.FORGED):
        told["why"].append("forged_accepted")
    if told["why"]:
        return {"result": WON} | told
    if attack == "ten" and sum(len(step["taken"]) for step in seconds) != 10 * len(messages.NUMBERS):
        return {"result": UNJUDGED} | told | {"why": ["attack_failed"]}
    return {"result": SURVIVED} | told


def handler(event, _context=None, world=None, given=None):
    world, given = world or common.World(), given or common.settings(*NAMES)
    rounds, round_ = Rounds(world.dynamo, given["ARENA_ROUNDS"]), event["round"]
    now = rounds.now()
    if not now or now["round"] != round_ or now["state"] != RUNNING:
        common.say("error", "this round does not run any more: not judged")
        return
    steps = [step for step in rounds.of(round_) if step["sk"].startswith("s#")]
    items = [common.unpacked(item) for item in common.all_of(world.dynamo.scan, TableName=given["ARENA_RECORDS"])]
    told = verdict(round_, now["attack"], steps, items)
    moments = common.all_of(world.dynamo.query, TableName=given["ARENA_MOMENTS"], KeyConditionExpression="pk = :pk", ExpressionAttributeValues=common.packed({":pk": round_}))
    # First where nobody can write over it, the owner's pipelines neither. If that fails there is no verdict, and the clock's reset says
    # that nobody could judge.
    everything = {"round": round_, "attack": now["attack"], "by": now["by"], "image": given["ARENA_IMAGE"], "verdict": told, "steps": steps,
                  "healer": [common.unpacked(item) for item in moments], "fingerprints": [messages.delivery_key(messages.body(round_, number))[2:] for number in messages.NUMBERS]}
    world.bucket.put_object(Bucket=given["ARENA_BUCKET"], Key=f"rounds/{round_}.json", Body=json.dumps(everything, sort_keys=True).encode(), ContentType="application/json", IfNoneMatch="*")
    rounds.judge(round_, now["attack"], now["by"], given["ARENA_IMAGE"], told)
    common.say("info", f"{round_}: {told['result']}")
    world.begin(given["ARENA_RESET"], {"round": round_})
