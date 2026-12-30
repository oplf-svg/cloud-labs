"""The arena without a cloud, for the tests: a table, the receiver, the healer, and a clock that jumps.

The table keeps only the few rules that the parts use. test_rounds.py runs the same tests against DynamoDB's own local version, in CI, so that
this one cannot be kinder than AWS. What the receiver stores is compared with what the real one wrote (samples/stored.json).
"""

import copy
import io
import json
import re
import time

import common
import door
import judge
import messages
import play
import reset

SECRET = b"a-secret-for-the-tests-0123456789"
COPIES, LAG = 5, 3
GIVEN = {
    "ARENA_ROUNDS": "arena-rounds", "ARENA_RECORDS": "arena-records", "ARENA_COPY": "arena-copy", "ARENA_MOMENTS": "arena-moments", "ARENA_BUCKET": "arena-results",
    "ARENA_TARGET": "arena-target", "ARENA_PLAY": "arena-round", "ARENA_HEALER": "arena-healer", "ARENA_JUDGE": "arena-judge", "ARENA_RESET": "arena-reset", "ARENA_ALIAS": "arena",
    "ARENA_ADDRESS": "https://abcdefghij0123456789.lambda-url.eu-west-2.on.aws", "ARENA_SECRET": "/arena/signing", "ARENA_GOOD": "7", "ARENA_BROKEN": "8", "ARENA_COPIES": str(COPIES),
    "ARENA_IMAGE": "0" * 40, "ARENA_ON": "yes", "ARENA_ORIGINS": "https://aws.example.org",
}


class Refused(Exception):
    def __init__(self, code, reasons=None):
        super().__init__(code)
        self.response = {"Error": {"Code": code}} | ({"CancellationReasons": reasons} if reasons else {})


class Table:
    """DynamoDB, as far as the parts use it. Whatever they do not use is an error here."""

    def __init__(self):
        self.tables, self.broken = {}, set()

    def _rows(self, table):
        if table in self.broken:
            raise Refused("ProvisionedThroughputExceededException")
        return self.tables.setdefault(table, {})

    @staticmethod
    def _key(item):
        return item["pk"]["S"], item["sk"]["S"] if "sk" in item else item.get("number", {"N": ""})["N"]

    @staticmethod
    def _plain(value):
        (kind, inner), = value.items()
        return int(inner) if kind == "N" else inner

    def _holds(self, item, condition, names, values):
        # AND binds more than OR, as in DynamoDB. No part writes OR; deploy.py does, to hold the arena.
        return not condition or any(self._all(item, some, names, values) for some in condition.split(" OR "))

    def _all(self, item, condition, names, values):
        for one in condition.split(" AND "):
            if one == "attribute_not_exists(pk)":
                right = item is None
            else:
                name, how, value = re.fullmatch(r"(#?[a-z]+) (=|<=|<|>) (:[a-z]+)", one).groups()
                field = (item or {}).get(names.get(name, name))
                left, against = (self._plain(field) if field else None), self._plain(values[value])
                right = left is not None and type(left) is type(against) and {"=": left == against, "<=": left <= against, "<": left < against, ">": left > against}[how]
            if not right:
                return False
        return True

    def _write(self, kind, request, check_only=False):
        rows, names, values = self._rows(request["TableName"]), request.get("ExpressionAttributeNames", {}), request.get("ExpressionAttributeValues", {})
        key = self._key(request["Item"] if kind == "Put" else request["Key"])
        was = rows.get(key)
        if not self._holds(was, request.get("ConditionExpression"), names, values):
            raise Refused("ConditionalCheckFailedException")
        if check_only:
            return
        if kind == "Put":
            rows[key] = copy.deepcopy(request["Item"])
            return
        item = copy.deepcopy(was or request["Key"])
        how, rest = request["UpdateExpression"].split(" ", 1)
        for one in rest.split(", "):
            if how == "ADD":
                name, value = one.split(" ")
                name = names.get(name, name)
                item[name] = {"N": str(int(item.get(name, {"N": "0"})["N"]) + int(values[value]["N"]))}
                continue
            name, value = one.split(" = ")
            if sum_ := re.fullmatch(r"(#[a-z]+) ([+-]) (:[a-z]+)", value):
                sign = 1 if sum_[2] == "+" else -1
                item[names[name]] = {"N": str(int((was or {})[names[sum_[1]]]["N"]) + sign * int(values[sum_[3]]["N"]))}
            else:
                item[names.get(name, name)] = values[value]
        rows[key] = item

    def put_item(self, **request):
        self._write("Put", request)

    def update_item(self, **request):
        self._write("Update", request)

    def transact_write_items(self, TransactItems):
        reasons = []
        for one in TransactItems:
            (kind, request), = one.items()
            try:
                self._write(kind, request, check_only=True)
                reasons.append({"Code": "None"})
            except Refused:
                reasons.append({"Code": "ConditionalCheckFailed"})
        if any(reason["Code"] != "None" for reason in reasons):
            raise Refused("TransactionCanceledException", reasons)
        for one in TransactItems:
            (kind, request), = one.items()
            self._write(kind, request)

    def get_item(self, TableName, Key, ConsistentRead):
        item = self._rows(TableName).get(self._key(Key))
        return {"Item": copy.deepcopy(item)} if item else {}

    def delete_item(self, TableName, Key):
        self._rows(TableName).pop(self._key(Key), None)

    def scan(self, TableName, ConsistentRead, ExclusiveStartKey=None):
        """Pages of 40, so that whoever reads only the first is noticed."""
        rows = sorted(self._rows(TableName).items())
        first = next((place + 1 for place, (key, _) in enumerate(rows) if [*key] == ExclusiveStartKey), 0)
        page = rows[first:first + 40]
        return {"Items": [copy.deepcopy(item) for _, item in page]} | ({"LastEvaluatedKey": [*page[-1][0]]} if first + 40 < len(rows) else {})

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, ConsistentRead=False, ScanIndexForward=True, Limit=None):
        assert KeyConditionExpression == "pk = :pk"
        found = [item for key, item in sorted(self._rows(TableName).items()) if key[0] == ExpressionAttributeValues[":pk"]["S"]]
        return {"Items": copy.deepcopy((found if ScanIndexForward else found[::-1])[:Limit])}


class World:
    """One second after the other. What AWS is told takes effect three seconds later, as it does there."""

    def __init__(self, healer=True, given=None):
        self.time = float(messages.begun("20261228-120000"))
        self.dynamo, self.functions, self.bucket = Table(), self, self
        self.given = GIVEN | (given or {})
        self.healer, self.looks = healer, None
        self.copies, self.pointer, self.told = COPIES, "7", []
        self.really = (COPIES, "7")
        self.started, self.files, self.questions, self.warm = [], {}, 0, set()
        self.errors = []  # When each call of the reset began and ended that ended in an error.
        self.dead, self.moments = set(), 0
        self.lands = True
        self.crowd = range(0)  # The seconds in which somebody else keeps every copy busy.
        self.visitors = 0

    # The time.
    def now(self):
        return self.time

    def sleep(self, seconds):
        end = self.time + seconds
        while int(self.time) < int(end):
            self.time = float(int(self.time) + 1)
            self.told.append((self.copies, self.pointer))
            if len(self.told) > LAG:
                self.really = self.told.pop(0)
            if self.looks and self.time < self.looks["end"]:
                self.look()
        self.time = max(self.time, end)

    # The receiver.
    def ask(self, method, address, headers=None, body=None, wait=2):
        self.questions += 1
        copies, pointer = self.really
        assert address.startswith(self.given["ARENA_ADDRESS"])
        if copies == 0 or int(self.time) in self.crowd:
            return 429, b""
        if pointer != "7":
            return 503, b""
        if method == "GET":
            return 200, b'{"runs":[]}'
        signature = headers.get("x-hub-signature-256")
        if signature is None:
            return 400, b""
        if signature != messages.sign(SECRET, body):
            return 401, b""
        key = messages.delivery_key(body)
        if key in self.warm:
            return 200, b""
        self.warm.add(key)
        run = json.loads(body)["workflow_run"]
        record, delivery = messages.stored(run["node_id"], run["id"] % 1000)
        for item in (record, delivery | {"received_at": messages.written(self.time)}):
            self.dynamo.put_item(TableName="arena-records", Item=common.packed(item))
        return 202, b""

    # AWS's functions.
    def get_function_concurrency(self, FunctionName):
        return {"ReservedConcurrentExecutions": self.copies}

    def put_function_concurrency(self, FunctionName, ReservedConcurrentExecutions):
        if self.lands or ReservedConcurrentExecutions:
            self.copies = ReservedConcurrentExecutions

    def get_alias(self, FunctionName, Name):
        return {"FunctionVersion": self.pointer}

    def update_alias(self, FunctionName, Name, FunctionVersion):
        self.pointer = FunctionVersion
        return {"FunctionVersion": FunctionVersion}

    def secret(self, name):
        return SECRET

    def put_object(self, Bucket, Key, Body, ContentType, IfNoneMatch):
        assert IfNoneMatch == "*"
        if Key in self.files:
            raise Refused("PreconditionFailed")
        self.files[Key] = json.loads(Body)

    def get_object(self, Bucket, Key):
        if Key not in self.files:
            raise Refused("AccessDenied")  # AWS says no more to whoever may not list.
        return {"Body": io.BytesIO(json.dumps(self.files[Key]).encode())}

    # The healer: the rules and the words of webhook-platform's own (src/Platform.Healer/Healer.cs), in short. It is told the round's name alone.
    def heal(self, function, round_):
        self.looks = {"end": self.time + common.END, "bad": 0, "known": {}, "round": round_, "wait": 0, "down": False, "puzzled": False}

        def end():
            if "arena-healer" in self.dead:
                raise TimeoutError
            self.sleep(max(0, self.looks["end"] - self.time))
            self.looks = None
            return self.moments, self.moments
        return end

    def look(self):
        if not self.healer:
            return
        looks, status = self.looks, self.ask("GET", self.given["ARENA_ADDRESS"])[0]
        if status == 200:
            if looks["down"]:
                self.note("Answering")
            looks |= {"bad": 0, "wait": 0, "down": False, "puzzled": False}
        else:
            looks["bad"] += 1
            if looks["bad"] >= 3:
                self.repair(looks, status)
        rows = self.dynamo.tables.setdefault("arena-records", {})
        damaged = [key for key, was in looks["known"].items() if rows.get(key) != was]
        if damaged:
            self.note("Damaged", len(damaged))
            for key in damaged:
                rows[key] = copy.deepcopy(looks["known"][key])
            self.note("Restored", len(damaged))
        looks["known"] |= copy.deepcopy({key: item for key, item in rows.items() if key not in looks["known"]})
        # Each record is shared, not copied again every second: a write puts a new one in its place and never changes the one that is there.
        self.dynamo.tables["arena-copy"] = dict(looks["known"])

    def repair(self, looks, status):
        if not looks["down"]:
            self.note("Refused" if status == 429 else "Wrong", looks["bad"])
        looks["down"] = True
        if looks["wait"]:
            looks["wait"] -= 1
        elif self.copies < COPIES:
            self.copies, looks["wait"] = COPIES, 5
            self.note("SwitchedOn")
        elif self.pointer != "7":
            self.pointer, looks["wait"] = "7", 5
            self.note("PutBack")
        elif not looks["puzzled"]:
            looks["puzzled"] = True
            self.note("NoCause")

    def note(self, word, count=1):
        self.moments += 1
        at = time.strftime("%Y-%m-%dT%H:%M:%S.", time.gmtime(self.time)) + f"{int(self.time * 1000) % 1000:03d}Z"
        self.dynamo.put_item(TableName="arena-moments", Item=common.packed({"pk": self.looks["round"], "number": self.moments, "at": at, "word": word, "count": count}))

    # One part starts another.
    def begin(self, function, message):
        self.started.append((function, message))

    def run(self):
        """Runs what was started, one after the other, until nothing is left. A dead part never comes."""
        while self.started:
            function, message = self.started.pop(0)
            if function not in self.dead:
                if function == "arena-reset":
                    self.reset(message)
                else:
                    {"arena-round": play, "arena-judge": judge}[function].handler(message, None, self, self.given)

    def reset(self, message):
        """As AWS does it: an error is counted, at the second when the call began, and nothing else happens."""
        began = self.time
        try:
            reset.handler(message, None, self, self.given)
        except reset.Stuck:
            self.errors.append((began, self.time))

    def clock(self):
        self.reset({})
        self.run()

    def door(self, method, path, body=None, origin="https://aws.example.org", address=None):
        """Without an address, each call comes from somebody new."""
        door.KEPT.clear()
        self.visitors += 1
        told = door.handler({"requestContext": {"http": {"method": method, "sourceIp": address or f"198.51.{self.visitors // 250}.{self.visitors % 250 + 1}"}}, "rawPath": path, "headers": {"origin": origin} if origin else {}} | ({"body": body} if body is not None else {}), None, self, self.given)
        return told["statusCode"], json.loads(told["body"]), told["headers"]

    def start(self, attack, address=None):
        return self.door("POST", "/start", json.dumps({"attack": attack}), address=address)
