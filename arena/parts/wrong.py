"""Makes one mistake after the other in a copy of the parts. The tests have to notice each, or they are worth little."""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
WRONG = {
    "the healer is told the attack": ("play.py", "self.given[\"ARENA_HEALER\"], self.round)", "self.given[\"ARENA_HEALER\"], self.round + self.attack)"),
    "the reset comes while the healer may be alive": ("play.py", "            return False\n", "            return True\n"),
    "the round begins whatever it finds": ("play.py", "        if wrong:\n", "        if False:\n"),
    "a round sends without an end": ("play.py", " and self.requests < common.MOST_REQUESTS and self.world.now() - came < 1", " and self.world.now() - came < 1"),
    "the questions between the messages have no end": ("play.py", "if not taken and not refused and self.requests < common.MOST_REQUESTS:", "if not taken and not refused:"),
    "every waiting message is tried while it is down": ("play.py", "                refused, crowded = 1, self.crowded(status)\n                break\n", "                refused = 1\n                self.waiting.rotate(-1)\n                taken.append(-1)\n                continue\n"),
    "an attack counts as done if AWS only took the call": ("play.py", 'get("ReservedConcurrentExecutions") == 0}', 'get("ReservedConcurrentExecutions") != 99}'),
    "messages come back in the next round": ("messages.py", "return begun(round_) * 1000 + number", "return begun(round_[:8] + '-000000') * 1000 + number"),
    "the forged ones are signed": ("messages.py", 'sign(b"somebody-else-" + secret[::-1], sent)', "sign(secret, sent)"),
    "what the judge expects is not what the receiver writes": ("messages.py", '"rank": f"0001|{moment}|10"', '"rank": f"1|{moment}|10"'),
    "a lost message is not counted": ("judge.py", '            wrong["lost"] += 1\n', "            pass\n"),
    "stored twice is not counted": ("judge.py", '            wrong["twice"] += 1\n', "            pass\n"),
    "a changed field is not seen": ("judge.py", "elif found != record or", "elif found['run'] != record['run'] or"),
    "a changed fingerprint is not seen": ("judge.py", ' or {name: value for name, value in came.items() if name != "received_at"} != delivery', ""),
    "what was never sent is not seen": ("judge.py", "    for key in there.keys() - expected:", "    for key in ():"),
    "too late is in time": ("judge.py", 'row >= common.OUTAGE and step["second"] >= deadline', 'row >= common.OUTAGE and step["second"] > deadline'),
    "one refusal is an outage": ("judge.py", 'if row >= common.OUTAGE and step', 'if row >= 1 and step'),
    "the deadline does not move with the attack": ("judge.py", "row, deadline = 0, attacked(steps) + common.DEADLINE - common.ATTACK", "row, deadline = 0, common.DEADLINE"),
    "many refusals that are no outage are overlooked": ("judge.py", "common.DEADLINE - common.ATTACK) >= common.OUTAGE:", "common.DEADLINE - common.ATTACK) >= 999:"),
    "refusals here and there hide a loss": ("judge.py", '    if told["why"]:\n', '    if told["why"] and sum(step["refused"] for step in seconds) < 3:\n'),
    "looks are counted and not seconds": ("judge.py", 'return sum(end - step["second"] for', 'return sum(1 for'),
    "a hole in the looks is overlooked": ("judge.py", "0 < after - before <= common.SLOWEST", "0 < after - before"),
    "an early end is overlooked": ("judge.py", " or looks[-1] < common.END - common.SLOWEST", ""),
    "what was never sent was lost": ("judge.py", 'if seconds[-1]["waiting"] and not too_late(steps):', "if False:"),
    "one refusal at the end makes a loss of it": ("judge.py", 'if seconds[-1]["waiting"] and not too_late(steps):', 'if seconds[-1]["waiting"] and not seconds[-1]["refused"]:'),
    "the seconds without a message are not looked at": ("play.py", 'refused, crowded = int(status != 200), self.crowded(status)', "pass"),
    "a crowd is a win": ("judge.py", '    if told["why"] and crowded(', '    if False and crowded('),
    "a crowd hides what is wrong": ("judge.py", 'not any(number for name, number in wrong.items() if name != "lost") and ', ""),
    "a crowd hides what was taken and lost": ("judge.py", ' and wrong["lost"] == len(never)', ""),
    "a crowd hides half a message": ("judge.py", " and not there & {item", " and True or not {item"),
    "one crowded second explains all": ("judge.py", "if 0 in refusals or", "if 1 not in refusals or"),
    "copies that hang are a crowd": ("judge.py", " or refusals.count(None) >= common.OUTAGE", ""),
    "one without an answer makes a flood a win": ("judge.py", "refusals.count(None) >= common.OUTAGE", "refusals.count(None) >= 1"),
    "the first second that has to be explained is not": ("judge.py", 'step["second"] >= since]', 'step["second"] > since]'),
    "a flood hides the broken version": ("play.py", """\n                       and functions.get_alias(FunctionName=target, Name=self.given["ARENA_ALIAS"])["FunctionVersion"] == self.given["ARENA_GOOD"])""", ")"),
    "a crowd while there is nothing to send is not seen": ("play.py", 'refused, crowded = int(status != 200), self.crowded(status)', 'refused = int(status != 200)'),
    "only the end has to be explained": ("judge.py", " - common.SETTLED\n", "\n"),
    "all of the round has to be explained": ("judge.py", 'if step["refused"] and step["second"] >= since', 'if step["refused"]'),
    "any refusal is a crowd": ("play.py", "            return None if status == 0 else 0\n", "            return 1\n"),
    "no copy at all is a crowd": ("play.py", '.get("ReservedConcurrentExecutions") == int(self.given["ARENA_COPIES"])\n                       and', '\n                       and'),
    "copies that nobody could look up are a crowd": ("play.py", "({type(problem).__name__})\")\n            return None", "({type(problem).__name__})\")\n            return 1"),
    "a judge that died takes a win with it": ("reset.py", 'if told is None and now["state"] == JUDGING:', "if False:"),
    "without a verdict it opens again": ("reset.py", "well = work() and well", "well = work()"),
    "without a verdict nothing is put back": ("reset.py", "            well = False\n", "            well = False\n            break\n"),
    "the judge counts before the arena is its own": ("judge.py", "    if not rounds.judging(round_, world.now()):\n", "    if rounds.now()['round'] != round_ or rounds.now()['state'] != 'running':\n"),
    "the file and the table may differ": ("judge.py", """        told, image = stands["verdict"], stands["image"]\n""", "        pass\n"),
    "the round goes on for as long as it takes": ("play.py", "second = max(second + 1, int(self.world.now() - start))", "second += 1"),
    "a slow start does not matter": ("play.py", '"in_time": self.world.now() - came < common.PREPARE', '"in_time": True'),
    "a round plays twice": ("play.py", "    if not Rounds(world.dynamo, given[\"ARENA_ROUNDS\"]).play(round_, attack, world.now()):\n", "    if False:\n"),
    "a late round plays": ("rounds.py", "AND #lease > :now AND #attack", "AND #attack"),
    "a late judge judges": ("rounds.py", ' AND #lease > :now", now, common.JUDGE_LEASE', '", now, common.JUDGE_LEASE'),
    "a repeat takes the place without being one that is left": ("rounds.py", 'packed({":one": 1, ":none": 0})} if by == "again" else None', 'packed({":one": 1, ":none": -9})} if by == "again" else None'),
    "the reset tries for as long as it takes": ("reset.py", "while world.now() - came < TRY:", "while world.now() - came < TRY * 3:"),
    "a reset that died after its start leaves no verdict": ("reset.py", '    elif told is None:\n', '    elif told is None and now["state"] == "resetting":\n        return True\n    elif told is None:\n'),
    "a missing step is overlooked": ("judge.py", ' or steps[-1]["steps"] != len(steps)', ""),
    "steps that were not written are overlooked": ("judge.py", ' or steps[-1]["unwritten"]', ""),
    "an attack that did not land is survived": ("judge.py", ' or not struck[0]["landed"]', ""),
    "an outage that nobody noticed is survived": ("judge.py", 'if attack in ("off", "broken") and not any(', 'if False and not any('),
    "a forged one in the table is only what else went wrong": ("judge.py", 'if wrong["forged"] or any(', 'if any('),
    "a dead healer is overlooked": ("judge.py", 'if not all(step["ended"]', 'if False and not all(step["ended"]'),
    "down before the attack is the attack's": ("judge.py", 'for step in before) >= common.OUTAGE', 'for step in before) >= 999'),
    "a round that reached its limit is judged": ("judge.py", 'if steps[-1]["requests"] >= common.MOST_REQUESTS:', "if False:"),
    "a forged one that was accepted is overlooked": ("judge.py", ' or any(step.get("accepted") for step in steps)', ""),
    "the result may be written over": ("judge.py", 'IfNoneMatch="*"', 'IfNoneMatch="no"'),
    "an answer that breaks off ends the round": ("common.py", "ValueError, http.client.HTTPException)", "ValueError)"),
    "only the first page is read": ("common.py", '        if not answer.get("LastEvaluatedKey"):\n', "        if True:\n"),
    "a name may go on after its form": ("common.py", "if not re.fullmatch(FORMS[name], value)", "if not re.match(FORMS[name], value)"),
    "the good version is the broken one": ("common.py", 'found["ARENA_GOOD"] == found.get("ARENA_BROKEN")', "False"),
    "a second verdict replaces the first": ("rounds.py", '        new = "attribute_not_exists(pk)"\n', '        new = "attribute_not_exists(pk)" if verdict["result"] != WON else None\n'),
    "two may start at once": ("rounds.py", 'may = "#state = :free AND #next <= :now"', 'may = "#next <= :now"'),
    "no pause between two rounds": ("rounds.py", 'may = "#state = :free AND #next <= :now"', 'may = "#state = :free"'),
    "one more than the day has": ("rounds.py", "AND #{count} < :most", "AND #{count} <= :most"),
    "the owner's rounds use up the visitors'": ("rounds.py", '("owners", common.OWNERS, "visitors") if by == "owner"', '("visitors", common.OWNERS, "owners") if by == "owner"'),
    "alone, the owner has only the own share": ("rounds.py", 'if alone and by == "owner":', "if False:"),
    "alone, the owner takes more than the two shares": ("rounds.py", 'shares.append(("visitors", common.VISITORS, "owners"))', 'shares.append(("visitors", common.VISITORS + common.OWNERS, "owners"))'),
    "the owner has both shares while visitors play": ("door.py", 'alone=given["ARENA_ON"] != "yes"', "alone=True"),
    "a clock that goes back gives new rounds": ("rounds.py", 'AND #day < :day"', 'AND #lease > :zero"'),
    "repeats never end": ("rounds.py", "SET #left = #left - :one", "SET #left = #left - :none"),
    "a reset takes a round that it did not see": ("rounds.py", '"#round = :round AND #state = :was AND #lease = :lease", now', '"#state = :was AND #lease = :lease", now'),
    "a bad try opens it all the same": ("rounds.py", "FREE if well else STUCK", "FREE"),
    "trouble is taken for a no": ("rounds.py", "            if common.code_of(problem) != code:\n                raise\n", ""),
    "the clock takes a round that still lives": ("reset.py", 'if called is None and time < now["lease"]:', "if False:"),
    "a reset without a verdict": ("reset.py", " or rounds.verdict(round_) is None", ""),
    "the copy is not emptied": ("reset.py", 'tables = given["ARENA_RECORDS"], given["ARENA_COPY"]', 'tables = given["ARENA_RECORDS"],'),
    "the pointer stays where it is": ("reset.py", '    functions.update_alias(FunctionName=target, Name=given["ARENA_ALIAS"], FunctionVersion=given["ARENA_GOOD"])\n', ""),
    "a try that went wrong is no error": ("reset.py", "        raise Stuck(round_)", "        pass"),
    "every reset is an error": ("reset.py", "    if not well:\n        raise", "    if True:\n        raise"),
    "the number of copies stays": ("reset.py", '    functions.put_function_concurrency(FunctionName=target, ReservedConcurrentExecutions=int(given["ARENA_COPIES"]))\n', ""),
    "somebody who still writes is overlooked": ("reset.py", "    return well and not any(", "    return well or not any("),
    "a loss is not tried again": ("reset.py", '        rounds.first_loss(now["attack"], given["ARENA_IMAGE"])\n', "        pass\n"),
    "an old loss counts against a new image": ("reset.py", ' and rounds.verdict(now["round"])["image"] == given["ARENA_IMAGE"]', ""),
    "the image of the file is forgotten": ("judge.py", 'told, image = stands["verdict"], stands["image"]', 'told = stands["verdict"]'),
    "a round that died is not said": ("reset.py", '"why": ["part_died"]', '"why": []'),
    "any site may press the button": ("door.py", 'if (event.get("headers") or {}).get("origin") not in given["ARENA_ORIGINS"].split(","):', "if False:"),
    "any word starts a round": ("door.py", ' and asked["attack"] in common.ATTACKS else None', " else None"),
    "more than one word is taken": ("door.py", 'list(asked) == ["attack"]', '"attack" in asked'),
    "a long message is read": ("door.py", " or len(body) > 40", ""),
    "off is not off": ("door.py", 'if given["ARENA_ON"] != "yes" and by != "owner":', "if False:"),
    "a visitor can be the owner": ("door.py", 'if "requestContext" not in event:', 'if "attack" in event:'),
    "one address has no share of its own": ("rounds.py", "if seen.get(who, 0) >= common.EACH:", "if False:"),
    "rounds are not counted by address": ("rounds.py", "seen | {who: seen.get(who, 0) + 1}", "seen"),
    "the hash has no key": ("rounds.py", "hmac.new(bytes.fromhex(key), str(ip).encode()", "hmac.new(b'', str(ip).encode()"),
    "the address itself is kept": ("rounds.py", 'return hmac.new(bytes.fromhex(key), str(ip).encode(), "sha256").hexdigest()', "return str(ip)"),
    "a new day keeps the old key": ("rounds.py", 'if was.get("day") == day else', 'if was.get("key") else'),
    "the whole of an IPv6 address counts": ("rounds.py", "ip = ip.ipv4_mapped or ipaddress.ip_network((int(ip) >> 64 << 64, 64)).network_address", "ip = ip.ipv4_mapped or ip"),
    "an earlier day's hashes stay": ("reset.py", "        rounds.forget(common.day_of(time))\n", "        pass\n"),
    "a wipe that fails ends the reset": ("reset.py", """        common.say("error", f"an earlier day's visitors are not wiped yet ({type(problem).__name__})")\n""", "        raise\n"),
    "a clash of two starts is trouble": ("rounds.py", 'and "TransactionConflict" not in reasons:', "or reasons:"),
    "today's hashes are wiped": ("rounds.py", "if was and was < today:", "if was:"),
    "a start that cannot happen writes": ("rounds.py", 'if not item or item["state"] != FREE or item["next"] > now or', "if not item or"),
    "a visitor is counted by a header": ("door.py", 'event["requestContext"]["http"].get("sourceIp"))', 'event.get("headers", {}).get("x-forwarded-for") or event["requestContext"]["http"].get("sourceIp"))'),
    "an unknown name is looked up each time": ("door.py", "time < UNKNOWN.get(name, 0)", "False"),
    "unknown names are kept without end": ("door.py", "if len(cache) >= most:", "if False:"),
    "a full cache is emptied": ("door.py", "del cache[next(iter(cache))]", "cache.clear()"),
    "a young name is believed for long": ("door.py", "SOON if name > common.name_of(time - YOUNG) else LONG", "LONG"),
    "a name from later than now is looked up": ("door.py", "name > common.name_of(time + AHEAD) or ", ""),
    "every question reads the table": ("door.py", "if at is None or not 0 <= world.now() - at < 1:", "if True:"),
}


def noticed(what):
    file, old, new = WRONG[what] if what else ("common.py", "", "")
    with tempfile.TemporaryDirectory() as folder:
        copy = pathlib.Path(folder) / "parts"
        shutil.copytree(HERE, copy, ignore=shutil.ignore_patterns("__pycache__"))
        # What test_arena.py reads from beside the parts.
        (copy.parent / "infra").mkdir()
        shutil.copy(HERE.parent / "infra" / "stop.tf", copy.parent / "infra")
        text = (copy / file).read_text()
        if what:
            if text.count(old) != 1:
                return f"{what}: the place is there {text.count(old)} times"
            (copy / file).write_text(text.replace(old, new))
        # Without docker: the stand-in keeps the same rules, and each of the copies would start a table of its own.
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", "--failfast", "test_messages", "test_rounds.AgainstTheStandIn", "test_arena"], cwd=copy, capture_output=True, text=True, timeout=300)
    if what is None:
        return None if run.returncode == 0 else f"the tests are red without any mistake:\n{run.stderr[-3000:]}"
    return f"{what}: nobody noticed" if run.returncode == 0 else None


def main():
    if bad := noticed(None):
        sys.exit(bad)
    with concurrent.futures.ThreadPoolExecutor(max(4, (os.cpu_count() or 4) - 3)) as pool:
        bad = [one for one in pool.map(noticed, WRONG) if one]
    print(f"{len(WRONG)} mistakes, {len(WRONG) - len(bad)} noticed")
    if bad:
        sys.exit("\n".join(bad))


if __name__ == "__main__":
    main()
