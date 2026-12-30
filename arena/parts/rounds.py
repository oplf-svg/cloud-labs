"""The table of rounds: which one runs, how many there were today, and what came of each. The healer may not read it.

pk        sk         what
now       now        the one round that runs, or when the next may start; the day's counts
<round>   s#0001     one step that the round wrote down
<round>   verdict    what came of it, once and for good
rounds    <round>    the same in short, for the list
lost      <round>    the ones that the attack won
count     <attack>   how often it was survived, how often it won, how often nobody could tell
visitors  visitors   today's key, and how many rounds each keyed hash of an address has started today
again#<image>  <attack>  how often this attack, which won, is still to be tried again

A round is starting, then running, then judging, then resetting. Each part takes it from the one before, and only once: AWS may start a
part twice, or late, and then that one gets a no and does nothing.

Who may start, end or judge a round is one conditional write each. So of two that come at once, one gets a no.
"""

import hmac
import ipaddress
import random
import re
import secrets
import string

import common
from common import pack, packed, unpacked

FREE, STARTING, RUNNING, JUDGING, RESETTING, STUCK = "free", "starting", "running", "judging", "resetting", "stuck"
NOW = packed({"pk": "now", "sk": "now"})
WHO = packed({"pk": "visitors", "sk": "visitors"})
SURVIVED, WON, UNJUDGED = "survived", "won", "unjudged"
REFUSED = "ConditionalCheckFailedException"
CANCELLED = "TransactionCanceledException"


def mark(key, address):
    """A visitor as the table knows them: a keyed hash of the address. Of IPv6 the first 64 bits, which one line usually has to itself.
    What is no address raises."""
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        ip = ip.ipv4_mapped or ipaddress.ip_network((int(ip) >> 64 << 64, 64)).network_address
    return hmac.new(bytes.fromhex(key), str(ip).encode(), "sha256").hexdigest()


def shares_of(by, alone):
    """What a start may take of the day: (its count, the most, the other count)."""
    shares = [("owners", common.OWNERS, "visitors") if by == "owner" else ("visitors", common.VISITORS, "owners")]
    if alone and by == "owner":
        # Each share keeps its own count, so the day's total stays the same, also if visitors are let in or shut out during a day.
        shares.append(("visitors", common.VISITORS, "owners"))
    return shares


def used_up(item, by, alone, now):
    return item["day"] == common.day_of(now) and all(item[count] >= most for count, most, _ in shares_of(by, alone))


class Rounds:
    def __init__(self, dynamo, table):
        self.dynamo, self.table = dynamo, table

    def now(self):
        item = self.dynamo.get_item(TableName=self.table, Key=NOW, ConsistentRead=True).get("Item")
        return unpacked(item) if item else None

    def first(self):
        """The first of all. It is stuck until the first reset has tried everything once."""
        self._if(lambda: self.dynamo.put_item(TableName=self.table, ConditionExpression="attribute_not_exists(pk)", Item=packed({
            "pk": "now", "sk": "now", "state": STUCK, "round": "none", "attack": "none", "by": "none", "started": 0, "lease": 0, "next": 0,
            "day": "0000-00-00", "visitors": 0, "owners": 0})))

    def start(self, attack, by, now, image=None, alone=False, address=None):
        """Takes the one place for a round. Gives its name, or None if it is not free, if it is too soon, or if the day is used up.
        False if this visitor has had their share of the day. alone: visitors cannot start, so the owner may take their share as well
        as the own one. address: a visitor's, and needed for a visitor."""
        day, name = common.day_of(now), common.name_of(now)
        name += "".join(random.SystemRandom().choices(string.ascii_lowercase + string.digits, k=6))
        shares = shares_of(by, alone)
        # Looked at before anything is written; the write's condition still decides.
        item = self.now()
        if not item or item["state"] != FREE or item["next"] > now or used_up(item, by, alone, now):
            return None
        values = {":starting": STARTING, ":free": FREE, ":round": name, ":attack": attack, ":by": by, ":now": int(now), ":lease": int(now) + common.START_LEASE,
                  ":next": int(now) + common.APART, ":day": day, ":one": 1}
        put = "#state = :starting, #round = :round, #attack = :attack, #by = :by, #started = :now, #lease = :lease, #next = :next"
        may = "#state = :free AND #next <= :now"
        # A repeat that nobody asked for takes one of those that are left, together with the place or not at all.
        also = {"TableName": self.table, "Key": packed({"pk": f"again#{image}", "sk": attack}), "UpdateExpression": "SET #left = #left - :one", "ConditionExpression": "#left > :none",
                "ExpressionAttributeNames": {"#left": "left"}, "ExpressionAttributeValues": packed({":one": 1, ":none": 0})} if by == "again" else None
        # A visitor's start is counted together with the place or not at all, so only rounds that began are counted. Nobody else can
        # have counted in between: that takes the place, which is then not free for five minutes.
        if by == "visitor" and not (also := self._counted(day, address)):
            return False
        try:
            for count, most, other in shares:
                if (self._change(f"SET {put}, #{count} = #{count} + :one", f"{may} AND #day = :day AND #{count} < :most", values | {":most": most}, also)
                        or self._change(f"SET {put}, #day = :day, #{count} = :one, #{other} = :zero", f"{may} AND #day < :day", values | {":zero": 0}, also)):
                    return name
        except Exception as problem:
            # Two that start at the same moment: AWS may refuse one for that alone, before it looks at any condition.
            reasons = [one.get("Code") for one in (getattr(problem, "response", None) or {}).get("CancellationReasons", [])]
            if common.code_of(problem) != "TransactionConflictException" and "TransactionConflict" not in reasons:
                raise
        return None

    def _counted(self, day, address):
        """The write that counts one more round for this address today, or None if it has had its share. A new day replaces the key and
        every hash."""
        was = self._visitors()
        key, seen = (was["key"], was["seen"]) if was.get("day") == day else (secrets.token_hex(32), {})
        who = mark(key, address)
        if seen.get(who, 0) >= common.EACH:
            return None
        return self._kept(day, key, seen | {who: seen.get(who, 0) + 1})

    def forget(self, today):
        """Wipes an earlier day's key and hashes, so that nobody can work out from them any more who came."""
        was = self._visitors().get("day")
        if was and was < today:
            wiped = self._kept("", "", {})
            wiped["ExpressionAttributeValues"][":was"] = pack(was)
            self._if(lambda: self.dynamo.update_item(ConditionExpression="#day = :was", **wiped))

    def _visitors(self):
        item = self.dynamo.get_item(TableName=self.table, Key=WHO, ConsistentRead=True).get("Item")
        return unpacked(item) if item else {}

    def _kept(self, day, key, seen):
        return {"TableName": self.table, "Key": WHO, "UpdateExpression": "SET #day = :day, #key = :key, #seen = :seen",
                "ExpressionAttributeNames": {"#day": "day", "#key": "key", "#seen": "seen"}, "ExpressionAttributeValues": packed({":day": day, ":key": key, ":seen": seen})}

    def play(self, round_, attack, now):
        """The round takes the arena. False if it comes a second time, or too late."""
        return self._take(RUNNING, "#round = :round AND #state = :was AND #lease > :now AND #attack = :attack", now, common.ROUND_LEASE,
                          {":round": round_, ":was": STARTING, ":now": int(now), ":attack": attack})

    def judging(self, round_, now):
        """The judge takes it: from here on the clock leaves it alone until the judge's own time is over."""
        return self._take(JUDGING, "#round = :round AND #state = :was AND #lease > :now", now, common.JUDGE_LEASE, {":round": round_, ":was": RUNNING, ":now": int(now)})

    def take_for_reset(self, round_, state, lease, now):
        """Only one reset works on it, and only on the round that it was called for, as it was when it looked."""
        return self._take(RESETTING, "#round = :round AND #state = :was AND #lease = :lease", now, common.RESET_LEASE, {":round": round_, ":was": state, ":lease": lease})

    def _take(self, state, condition, now, lease, values):
        return self._change("SET #state = :state, #lease = :until", condition, values | {":state": state, ":until": int(now) + lease})

    def finish(self, round_, lease, well, now=0):
        """After a reset: free if the try went well. Stuck if not: nobody can start one until a later reset goes well."""
        put, values = "#state = :state", {":state": FREE if well else STUCK, ":round": round_, ":was": RESETTING, ":lease": lease}
        if not well:
            put, values = f"{put}, #lease = :later", values | {":later": int(now) + common.APART}
        return self._change(f"SET {put}", "#round = :round AND #state = :was AND #lease = :lease", values)

    def step(self, round_, number, step):
        self.dynamo.put_item(TableName=self.table, ConditionExpression="attribute_not_exists(pk)", Item=packed({"pk": round_, "sk": f"s#{number:04d}"} | step))

    def judge(self, round_, attack, by, image, verdict):
        """Writes what came of it. False if that stands there already: the first word is the last one."""
        short = {"attack": attack, "by": by, "image": image} | {name: verdict[name] for name in ("result", "why", "down", "sent", "stored")}
        new = "attribute_not_exists(pk)"
        writes = [
            {"Put": {"TableName": self.table, "ConditionExpression": new, "Item": packed({"pk": round_, "sk": "verdict", "attack": attack, "by": by, "image": image} | verdict)}},
            {"Put": {"TableName": self.table, "ConditionExpression": new, "Item": packed({"pk": "rounds", "sk": round_} | short)}},
            {"Update": {"TableName": self.table, "Key": packed({"pk": "count", "sk": attack}), "UpdateExpression": "ADD #result :one",
                        "ExpressionAttributeNames": {"#result": verdict["result"]}, "ExpressionAttributeValues": {":one": pack(1)}}},
        ]
        if verdict["result"] == WON:
            writes.append({"Put": {"TableName": self.table, "ConditionExpression": new, "Item": packed({"pk": "lost", "sk": round_} | short)}})
        return self._if(lambda: self.dynamo.transact_write_items(TransactItems=writes), CANCELLED, "ConditionalCheckFailed")

    def first_loss(self, attack, image):
        """An attack that wins against this image for the first time is tried again by itself. Said twice, it counts once."""
        return self._if(lambda: self.dynamo.put_item(TableName=self.table, ConditionExpression="attribute_not_exists(pk)", Item=packed({"pk": f"again#{image}", "sk": attack, "left": common.AGAIN})))

    def verdict(self, round_):
        item = self.dynamo.get_item(TableName=self.table, Key=packed({"pk": round_, "sk": "verdict"}), ConsistentRead=True).get("Item")
        return unpacked(item) if item else None

    def of(self, key, most=None):
        """Everything under one key in its order, or the newest few of it."""
        request = {"TableName": self.table, "KeyConditionExpression": "pk = :pk", "ExpressionAttributeValues": {":pk": pack(key)}}
        if most:
            return [unpacked(item) for item in self.dynamo.query(**request, ScanIndexForward=False, Limit=most).get("Items", [])]
        return [unpacked(item) for item in common.all_of(self.dynamo.query, **request)]

    def _change(self, update, condition, values, also=None):
        names = {f"#{name}": name for name in re.findall(r"#([a-z]+)", update + condition)}
        used = set(re.findall(r":[a-z]+", update + condition))
        change = {"TableName": self.table, "Key": NOW, "UpdateExpression": update, "ConditionExpression": condition, "ExpressionAttributeNames": names,
                  "ExpressionAttributeValues": {name: pack(value) for name, value in values.items() if name in used}}
        if also:
            return self._if(lambda: self.dynamo.transact_write_items(TransactItems=[{"Update": change}, {"Update": also}]), CANCELLED, "ConditionalCheckFailed")
        return self._if(lambda: self.dynamo.update_item(**change))

    @staticmethod
    def _if(write, code=REFUSED, reason=None):
        """True if it was written, False if its condition did not hold. Anything else is trouble, and is said."""
        try:
            write()
            return True
        except Exception as problem:
            if common.code_of(problem) != code:
                raise
            if reason and reason not in [one.get("Code") for one in problem.response.get("CancellationReasons", [])]:
                raise
            return False
