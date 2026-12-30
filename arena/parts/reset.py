"""arena-reset: puts the arena back to its known state, and tries it once. That is no healing, and is not shown as any.

The judge starts it after each round, and AWS's clock every minute. The clock's one does something only if a round's lease has ended
(a part died), if the last try went wrong, or if an attack that won for the first time is to be tried again.
"""

import json

import common
import judge
import messages
from rounds import FREE, JUDGING, UNJUDGED, WON, Rounds

NAMES = ("ARENA_ROUNDS", "ARENA_RECORDS", "ARENA_COPY", "ARENA_TARGET", "ARENA_ALIAS", "ARENA_ADDRESS", "ARENA_SECRET", "ARENA_GOOD", "ARENA_COPIES", "ARENA_IMAGE", "ARENA_ON", "ARENA_PLAY",
         "ARENA_MOMENTS", "ARENA_BUCKET")
TRY = 90  # Seconds, from the start of the reset. AWS takes a few to follow.


class Stuck(Exception):
    """Nobody can start a round until a later try goes well. AWS counts it as an error of this function, and two in half an hour mail (stop.tf)."""


def empty(world, table):
    for item in common.all_of(world.dynamo.scan, TableName=table):
        world.dynamo.delete_item(TableName=table, Key={"pk": item["pk"]})


def put_back(world, given, round_):
    """The known state comes from the settings, not from what was found. True if the receiver then takes a message and keeps it."""
    functions, target, came = world.functions, given["ARENA_TARGET"], world.now()
    functions.update_alias(FunctionName=target, Name=given["ARENA_ALIAS"], FunctionVersion=given["ARENA_GOOD"])
    functions.put_function_concurrency(FunctionName=target, ReservedConcurrentExecutions=int(given["ARENA_COPIES"]))
    # The copy too: what is left in it would be "restored" into the next round.
    tables = given["ARENA_RECORDS"], given["ARENA_COPY"]
    for table in tables:
        empty(world, table)
    # A name of its own for each try, so that the receiver cannot know the message already.
    name = common.name_of(world.now()) + round_[-6:]
    sent = messages.body(name, messages.TRIAL)
    signature = messages.sign(world.secret(given["ARENA_SECRET"]), sent)
    well = False
    while world.now() - came < TRY:
        status, _body = world.ask("POST", f"{given['ARENA_ADDRESS']}/hooks/{messages.FEED}", messages.headers(name, messages.TRIAL, signature), sent, wait=5)
        if status in (200, 202) and world.ask("GET", f"{given['ARENA_ADDRESS']}/live.json", wait=5)[0] == 200:
            well = True
            break
        world.sleep(1)
    kept = world.dynamo.get_item(TableName=tables[0], Key=common.packed({"pk": messages.record_key(name, messages.TRIAL)}), ConsistentRead=True).get("Item")
    well = well and kept is not None and common.unpacked(kept) == messages.stored(name, messages.TRIAL)[0]
    for table in tables:
        empty(world, table)
    # Looked at once more, a little later: nobody may be writing here any more.
    world.sleep(3)
    return well and not any(common.all_of(world.dynamo.scan, TableName=table) for table in tables)


def settle(world, given, rounds, now):
    """Whoever died, and whenever: a round that was started has a verdict in the end, and one that was lost is tried again."""
    if now["round"] == "none":
        return True
    told = rounds.verdict(now["round"])
    if told is None and now["state"] == JUDGING:
        # Only the judge died, and it changes nothing. So everything is still there to be counted.
        told = judge.decide(world, given, rounds, now)
    elif told is None:
        told = judge.publish(world, given, now, {"result": UNJUDGED, "why": ["part_died"], "down": 0, "sent": 0, "stored": 0}, judge.steps_of(rounds, now["round"]))
    # The table says which image lost: after a deploy the last round stands here again, and a new image has not lost anything yet.
    if told["result"] == WON and rounds.verdict(now["round"])["image"] == given["ARENA_IMAGE"]:
        rounds.first_loss(now["attack"], given["ARENA_IMAGE"])
    return True


def handler(event, _context=None, world=None, given=None):
    world, given = world or common.World(), given or common.settings(*NAMES)
    rounds = Rounds(world.dynamo, given["ARENA_ROUNDS"])
    now, time = rounds.now(), world.now()
    if now is None:
        rounds.first()
        now = rounds.now()
    try:
        rounds.forget(common.day_of(time))
    except Exception as problem:
        # It does not stop the reset. The clock's next one tries again.
        common.say("error", f"an earlier day's visitors are not wiped yet ({type(problem).__name__})")
    round_, state = now["round"], now["state"]
    called = event.get("round")
    if called is not None and (called != round_ or state != JUDGING or rounds.verdict(round_) is None):
        return  # Not the round that runs, or nobody has judged it: then it may still be alive.
    if state == FREE:
        if now["next"] <= time and given["ARENA_ON"] == "yes":
            for one in rounds.of(f"again#{given['ARENA_IMAGE']}"):
                if one["left"] > 0:
                    if name := rounds.start(one["sk"], "again", time, given["ARENA_IMAGE"]):
                        world.begin(given["ARENA_PLAY"], {"round": name, "attack": one["sk"]})
                    return
        return
    if called is None and time < now["lease"]:
        return  # Somebody is at it.
    if not rounds.take_for_reset(round_, state, now["lease"], time):
        return
    lease = int(time) + common.RESET_LEASE
    well = True
    # The one does not wait for the other: without a verdict the arena is put back all the same, but stays closed.
    for work in (lambda: settle(world, given, rounds, now), lambda: put_back(world, given, round_)):
        try:
            well = work() and well
        except Exception as problem:
            common.say("error", f"the reset failed ({type(problem).__name__})")
            well = False
    rounds.finish(round_, lease, well, world.now())
    common.say("info" if well else "error", json.dumps({"round": round_, "well": well}))
    if not well:
        raise Stuck(round_)  # Last: everything is written down by now, and AWS does not repeat a call of this one.
