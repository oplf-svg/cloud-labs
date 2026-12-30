"""What every part of the arena needs: its settings, AWS, the time, and how a value stands in DynamoDB.

Nothing here is imported from AWS before it is used, so the tests run without it.
"""

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request

ATTACKS = ("off", "broken", "record", "forged", "ten")
ROUND = re.compile(r"[0-9]{8}-[0-9]{6}-[a-z0-9]{6}")

# The seconds of a round. The healer looks for as long as the round lasts.
ATTACK, DEADLINE, LAST_MESSAGE, END, APART = 20, 80, 100, 110, 300
VISITORS, OWNERS, AGAIN = 20, 5, 3
EACH = 3  # So many of the visitors' rounds of a day may come from one address.
OUTAGE = 3  # So many refusals in a row are an outage. The healer does nothing before that either.
SETTLED = 10  # AWS needs a few seconds until copies that were given back answer. Refusals from so long before the deadline on have to be explained.
SLOWEST = 6  # If two looks lie further apart than this, nobody can say what was between them.

# How long each part has the arena for itself. AWS ends each ten seconds before that, so when a lease is over nothing of it is alive. The
# healer too: it starts within PREPARE seconds of the round's lease, and is ended after 140.
START_LEASE, ROUND_LEASE, JUDGE_LEASE, RESET_LEASE = 60, 210, 60, 180
PREPARE = 30
MOST_REQUESTS = 1500  # With the healer's and the reset's, a round stays under 2,000.

# Every name that a part may use on AWS. A setting that points elsewhere ends the start; the rights say the same.
FORMS = {
    "ARENA_ROUNDS": r"arena-[a-z0-9-]{1,50}",
    "ARENA_RECORDS": r"arena-[a-z0-9-]{1,50}",
    "ARENA_COPY": r"arena-[a-z0-9-]{1,50}",
    "ARENA_MOMENTS": r"arena-[a-z0-9-]{1,50}",
    "ARENA_BUCKET": r"arena-[a-z0-9-]{1,50}",
    "ARENA_TARGET": r"arena-[a-z0-9-]{1,50}",
    "ARENA_PLAY": r"arena-[a-z0-9-]{1,50}",
    "ARENA_HEALER": r"arena-[a-z0-9-]{1,50}",
    "ARENA_JUDGE": r"arena-[a-z0-9-]{1,50}",
    "ARENA_RESET": r"arena-[a-z0-9-]{1,50}",
    "ARENA_ALIAS": r"[a-z]{1,20}",
    "ARENA_ADDRESS": r"https://[a-z0-9]{10,64}\.lambda-url\.eu-west-2\.on\.aws",
    "ARENA_SECRET": r"/arena/[a-z-]{1,40}",
    "ARENA_GOOD": r"[1-9][0-9]{0,8}",
    "ARENA_BROKEN": r"[1-9][0-9]{0,8}",
    "ARENA_COPIES": r"[1-9]|10",
    "ARENA_IMAGE": r"[0-9a-f]{40}",
    "ARENA_ON": r"yes|no",
    "ARENA_ORIGINS": r"https://[a-z0-9.-]{4,80}(,https://[a-z0-9.-]{4,80}){0,4}",
}


def settings(*names, read=os.environ.get):
    """The settings that a part asks for, by their names, each in its fixed form."""
    found = {}
    for name in names:
        value = read(name) or ""
        if not re.fullmatch(FORMS[name], value):
            raise ValueError(f"{name} is missing or has a wrong form")
        found[name] = value
    if "ARENA_GOOD" in found and found["ARENA_GOOD"] == found.get("ARENA_BROKEN"):
        raise ValueError("ARENA_GOOD and ARENA_BROKEN are the same version")
    return found


def code_of(problem):
    """AWS's name for what went wrong, or nothing if it was not AWS that said it."""
    return (getattr(problem, "response", None) or {}).get("Error", {}).get("Code", "")


def pack(value):
    if value is None:
        return {"NULL": True}
    if isinstance(value, bool):
        return {"BOOL": value}
    if isinstance(value, int):
        return {"N": str(value)}
    if isinstance(value, str):
        return {"S": value}
    if isinstance(value, (list, tuple)):
        return {"L": [pack(one) for one in value]}
    if isinstance(value, dict):
        return {"M": {name: pack(one) for name, one in value.items()}}
    raise TypeError(type(value).__name__)


def unpack(value):
    (kind, inner), = value.items()
    if kind == "NULL":
        return None
    if kind in ("BOOL", "S"):
        return inner
    if kind == "N":
        return int(inner)
    if kind == "L":
        return [unpack(one) for one in inner]
    if kind == "M":
        return {name: unpack(one) for name, one in inner.items()}
    raise TypeError(kind)


def packed(item):
    return {name: pack(value) for name, value in item.items()}


def unpacked(item):
    return {name: unpack(value) for name, value in item.items()}


def all_of(ask, **request):
    """Every item of a Scan or a Query, page after page, as it was written last."""
    items = []
    while True:
        answer = ask(ConsistentRead=True, **request)
        items += answer.get("Items", [])
        if not answer.get("LastEvaluatedKey"):
            return items
        request["ExclusiveStartKey"] = answer["LastEvaluatedKey"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class World:
    """AWS, the internet and the time. The tests have their own."""

    REGION = "eu-west-2"

    def __init__(self):
        self._clients = {}
        self._web = urllib.request.build_opener(NoRedirect)

    def client(self, name, wait=3):
        """A client that tries once: whoever asks decides whether to ask again."""
        if name not in self._clients:
            import boto3
            from botocore.config import Config
            self._clients[name] = boto3.client(name, region_name=self.REGION, config=Config(connect_timeout=2, read_timeout=wait, retries={"total_max_attempts": 1}))
        return self._clients[name]

    @property
    def dynamo(self):
        return self.client("dynamodb")

    @property
    def functions(self):
        return self.client("lambda")

    @property
    def bucket(self):
        return self.client("s3")

    def secret(self, name):
        return self.client("ssm").get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"].encode()

    now = staticmethod(time.time)
    sleep = staticmethod(time.sleep)

    def ask(self, method, address, headers=None, body=None, wait=2):
        """The status and the body of the answer; 0 if there was none in time."""
        try:
            with self._web.open(urllib.request.Request(address, data=body, headers=headers or {}, method=method), timeout=wait) as answer:
                return answer.status, answer.read(1_000_000)
        except urllib.error.HTTPError as answer:
            with answer:
                return answer.code, b""
        except (OSError, ValueError, http.client.HTTPException):
            return 0, b""

    def begin(self, function, message):
        """Starts another part and does not wait for it. AWS repeats none: that is set where the function is defined."""
        self.functions.invoke(FunctionName=function, InvocationType="Event", Payload=json.dumps(message).encode())

    def heal(self, function, round_):
        """Starts the healer beside this part, tells it the round's name and nothing else, and gives back how to wait for its end: what it
        saw and wrote down, or None if it broke. If its end cannot be known, that raises."""
        import concurrent.futures
        import boto3
        from botocore.config import Config
        # One try, and longer than the healer may take: a second healer in the same round would undo the reset.
        client = boto3.client("lambda", region_name=self.REGION, config=Config(connect_timeout=2, read_timeout=145, retries={"total_max_attempts": 1}))
        pool = concurrent.futures.ThreadPoolExecutor(1)

        def run():
            answer = client.invoke(FunctionName=function, InvocationType="RequestResponse", Payload=json.dumps({"round": round_}).encode())
            told = json.loads(answer["Payload"].read())
            return None if answer.get("FunctionError") else (told["seen"], told["written"])

        return pool.submit(run).result


def day_of(moment):
    return time.strftime("%Y-%m-%d", time.gmtime(moment))


def name_of(moment):
    """The first part of a round's name."""
    return time.strftime("%Y%m%d-%H%M%S-", time.gmtime(moment))


def say(level, message):
    print(json.dumps({"level": level, "message": message}), flush=True)
