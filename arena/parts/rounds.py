"""The table of rounds: which one runs, how many there were today, and what came of each. The healer may not read it.

pk        sk         what
now       now        the one round that runs, or when the next may start; the day's counts
<round>   s#0001     one step that the round wrote down
<round>   verdict    what came of it, once and for good
rounds    <round>    the same in short, for the list
lost      <round>    the ones that the attack won
count     <attack>   how often it was survived, how often it won, how often nobody could tell

Who may start, end or judge a round is one conditional write each. So of two that come at once, one gets a no.
"""

import random
import re
import string

import common
from common import pack, packed, unpacked

FREE, RUNNING, RESETTING, STUCK = "free", "running", "resetting", "stuck"
NOW = packed({"pk": "now", "sk": "now"})
SURVIVED, WON, UNJUDGED = "survived", "won", "unjudged"
REFUSED = "ConditionalCheckFailedException"
CANCELLED = "TransactionCanceledException"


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
            "day": "0000-00-00", "visitors": 0, "owners": 0, "again": "none", "left": 0})))

    def start(self, attack, by, now):
        """Takes the one place for a round. Gives its name, or None if it is not free, if it is too soon, or if the day is used up."""
        day, name = common.day_of(now), common.name_of(now)
        name += "".join(random.SystemRandom().choices(string.ascii_lowercase + string.digits, k=6))
        count, most, other = ("owners", common.OWNERS, "visitors") if by == "owner" else ("visitors", common.VISITORS, "owners")
        values = {":running": RUNNING, ":free": FREE, ":round": name, ":attack": attack, ":by": by, ":now": int(now), ":lease": int(now) + common.LEASE,
                  ":next": int(now) + common.APART, ":day": day, ":one": 1}
        put = "#state = :running, #round = :round, #attack = :attack, #by = :by, #started = :now, #lease = :lease, #next = :next"
        may = "#state = :free AND #next <= :now"
        if by == "again":
            # A repeat that nobody asked for is only there while some are left, for the attack that won.
            put, may, values = f"{put}, #left = #left - :one", f"{may} AND #left > :none AND #again = :attack", values | {":none": 0}
        return name if (
            self._change(f"SET {put}, #{count} = #{count} + :one", f"{may} AND #day = :day AND #{count} < :most", values | {":most": most})
            or self._change(f"SET {put}, #day = :day, #{count} = :one, #{other} = :zero", f"{may} AND #day < :day", values | {":zero": 0})
        ) else None

    def take_for_reset(self, round_, state, lease, now):
        """Only one reset works on it, and only on the round that it was called for, as it was when it looked."""
        return self._change("SET #state = :resetting, #lease = :until", "#round = :round AND #state = :was AND #lease = :lease",
                            {":resetting": RESETTING, ":until": int(now) + common.LEASE, ":round": round_, ":was": state, ":lease": lease})

    def finish(self, round_, lease, well, again=None, now=0):
        """After a reset: free if the try went well. Stuck if not: nobody can start one until a later reset goes well."""
        put, values = "#state = :state", {":state": FREE if well else STUCK, ":round": round_, ":was": RESETTING, ":lease": lease}
        if not well:
            put, values = f"{put}, #lease = :later", values | {":later": int(now) + common.APART}
        if again:
            put, values = f"{put}, #again = :again, #left = :left", values | {":again": again, ":left": common.AGAIN}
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
        """Whether this attack wins against this image for the first time: only then it is tried again by itself."""
        return self._if(lambda: self.dynamo.put_item(TableName=self.table, ConditionExpression="attribute_not_exists(pk)", Item=packed({"pk": f"again#{image}", "sk": attack})))

    def verdict(self, round_):
        item = self.dynamo.get_item(TableName=self.table, Key=packed({"pk": round_, "sk": "verdict"}), ConsistentRead=True).get("Item")
        return unpacked(item) if item else None

    def of(self, key, most=None):
        """Everything under one key in its order, or the newest few of it."""
        request = {"TableName": self.table, "KeyConditionExpression": "pk = :pk", "ExpressionAttributeValues": {":pk": pack(key)}}
        if most:
            return [unpacked(item) for item in self.dynamo.query(**request, ScanIndexForward=False, Limit=most).get("Items", [])]
        return [unpacked(item) for item in common.all_of(self.dynamo.query, **request)]

    def _change(self, update, condition, values):
        names = {f"#{name}": name for name in re.findall(r"#([a-z]+)", update + condition)}
        used = set(re.findall(r":[a-z]+", update + condition))
        return self._if(lambda: self.dynamo.update_item(TableName=self.table, Key=NOW, UpdateExpression=update, ConditionExpression=condition, ExpressionAttributeNames=names,
                                                        ExpressionAttributeValues={name: pack(value) for name, value in values.items() if name in used}))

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
