"""arena-door: the address that the page asks. It tells how the round stands, and starts one.

It takes one word from a fixed list and nothing else, and gives numbers and fixed words. It can do nothing to the receiver.
"""

import json

import common
from rounds import FREE, STUCK, Rounds, used_up

NAMES = ("ARENA_ROUNDS", "ARENA_MOMENTS", "ARENA_PLAY", "ARENA_ON", "ARENA_ORIGINS")
KEPT = {}  # What was read within the last second, for everybody.
DONE = {}  # Rounds with a verdict. They never change, and each costs a hundred reads.
UNKNOWN = {}  # Names that no round has: until when that is believed, without another look.
MOST_KEPT, MOST_DONE, MOST_UNKNOWN = 100, 100, 1000
# A round that has just started has written nothing yet, so a young name is asked about again soon. Seconds.
YOUNG, SOON, LONG = 600, 1, 300
AHEAD = 60  # No name is from later than now; this much is allowed for two clocks.
HIDDEN = {"pk", "sk"}


def keep(cache, name, value, most):
    """Into a cache that never holds more than most: the oldest one goes."""
    cache.pop(name, None)  # One that is written again is the newest.
    if len(cache) >= most:
        del cache[next(iter(cache))]
    cache[name] = value


def shown(item):
    return {name: value for name, value in item.items() if name not in HIDDEN}


def one_round(rounds, world, given, round_):
    if round_ in DONE:
        return DONE[round_]
    items = rounds.of(round_)
    # A name without a step or a verdict is no round: the healer's notes are not looked for.
    moments = common.all_of(world.dynamo.query, TableName=given["ARENA_MOMENTS"], KeyConditionExpression="pk = :pk", ExpressionAttributeValues=common.packed({":pk": round_})) if items else []
    told = {"round": round_, "steps": [shown(item) for item in items if item["sk"].startswith("s#")], "healer": [shown(common.unpacked(item)) for item in moments],
            "verdict": next((shown(item) for item in items if item["sk"] == "verdict"), None)}
    if told["verdict"]:
        keep(DONE, round_, told, MOST_DONE)
    return told


def state(rounds, world, given):
    now, time = rounds.now(), world.now()
    if now is None:
        return {"on": False, "state": STUCK}
    today = common.day_of(time) == now["day"]
    told = {"on": given["ARENA_ON"] == "yes", "state": now["state"], "attack": now["attack"], "by": now["by"], "started": now["started"], "next": now["next"], "time": int(time),
            "left": common.VISITORS - (now["visitors"] if today else 0)}
    return told | (one_round(rounds, world, given, now["round"]) if common.ROUND.fullmatch(now["round"]) else {"round": None})


def history(rounds):
    names = lambda key: [{"round": item["sk"]} | shown(item) for item in rounds.of(key, 30)]
    return {"counts": {item["sk"]: shown(item) for item in rounds.of("count")}, "lost": names("lost"), "rounds": names("rounds")}


def start(rounds, world, given, attack, by, address=None):
    """202 and the round's name, or why not. The place is taken before anything is started."""
    if given["ARENA_ON"] != "yes" and by != "owner":
        return 503, {"error": "off"}
    name = rounds.start(attack, by, world.now(), alone=given["ARENA_ON"] != "yes", address=address)
    if name is False:
        return 429, {"error": "yours"}
    if name is None:
        now, time = rounds.now(), world.now()
        free = now and now["state"] == FREE and now["next"] <= time
        return 409, {"error": "day" if free and used_up(now, by, given["ARENA_ON"] != "yes", time) else "busy"}
    world.begin(given["ARENA_PLAY"], {"round": name, "attack": attack})
    KEPT.clear()
    return 202, {"round": name}


def wanted(event):
    """The attack that was asked for, or None. The message is short, and holds one word from the list and nothing else."""
    body = event.get("body")
    if not isinstance(body, str) or len(body) > 40 or event.get("isBase64Encoded"):
        return None
    try:
        asked = json.loads(body)
    except ValueError:
        return None
    return asked["attack"] if isinstance(asked, dict) and list(asked) == ["attack"] and asked["attack"] in common.ATTACKS else None


def answer(event, world, given):
    rounds = Rounds(world.dynamo, given["ARENA_ROUNDS"])
    method, path = event["requestContext"]["http"]["method"], event.get("rawPath", "")
    if method == "POST" and path == "/start":
        # A browser always says from which page a POST comes. So another site cannot make its visitors press the button.
        if (event.get("headers") or {}).get("origin") not in given["ARENA_ORIGINS"].split(","):
            return 403, {"error": "origin"}
        attack = wanted(event)
        # The address is AWS's own word. No header says it: anybody can write those.
        return start(rounds, world, given, attack, "visitor", event["requestContext"]["http"].get("sourceIp")) if attack else (400, {"error": "attack"})
    if method != "GET":
        return 405, {"error": "method"}
    name = None
    if path == "/state":
        read = lambda: state(rounds, world, given)
    elif path == "/rounds":
        read = lambda: history(rounds)
    elif path.startswith("/rounds/") and common.ROUND.fullmatch(path[8:]):
        name = path[8:]
        read = lambda: one_round(rounds, world, given, name)
    else:
        return 404, {"error": "address"}
    at, told = KEPT.get(path, (None, None))
    if at is None or not 0 <= world.now() - at < 1:
        time = world.now()
        if name and (name > common.name_of(time + AHEAD) or time < UNKNOWN.get(name, 0)):
            return 404, {"error": "round"}
        told = read()
        if name and not told["steps"] and not told["verdict"]:
            keep(UNKNOWN, name, time + (SOON if name > common.name_of(time - YOUNG) else LONG), MOST_UNKNOWN)
            return 404, {"error": "round"}
        keep(KEPT, path, (world.now(), told), MOST_KEPT)
    return 200, told


def handler(event, _context=None, world=None, given=None):
    world, given = world or common.World(), given or common.settings(*NAMES)
    if "requestContext" not in event:
        # Not from the internet: AWS puts that word into everything that comes through the address, and whoever sends it cannot take it
        # out. This is the owner's workflow, which has the right to call the function itself.
        if set(event) != {"attack"} or event["attack"] not in common.ATTACKS:
            raise ValueError("not an attack")
        status, told = start(Rounds(world.dynamo, given["ARENA_ROUNDS"]), world, given, event["attack"], "owner")
        return {"status": status} | told
    try:
        status, told = answer(event, world, given)
    except Exception as problem:
        common.say("error", f"no answer ({type(problem).__name__})")
        status, told = 503, {"error": "trouble"}
    headers = {"content-type": "application/json", "cache-control": "no-store", "x-content-type-options": "nosniff", "vary": "Origin"}
    if (origin := (event.get("headers") or {}).get("origin")) in given["ARENA_ORIGINS"].split(","):
        headers["access-control-allow-origin"] = origin
    return {"statusCode": status, "headers": headers, "body": json.dumps(told)}
