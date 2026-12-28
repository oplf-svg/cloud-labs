"""Makes one mistake after the other in a copy of the parts. The tests have to notice each, or they are worth little."""

import concurrent.futures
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
    "a round sends without an end": ("play.py", " and self.requests < common.MOST_REQUESTS", ""),
    "every waiting message is tried while it is down": ("play.py", "                refused = 1\n                break\n", "                refused = 1\n                self.waiting.rotate(-1)\n                taken.append(-1)\n                continue\n"),
    "an attack counts as done if AWS only took the call": ("play.py", 'get("ReservedConcurrentExecutions") == 0}', 'get("ReservedConcurrentExecutions") != 99}'),
    "messages come back in the next round": ("messages.py", "return begun(round_) * 1000 + number", "return begun(round_[:8] + '-000000') * 1000 + number"),
    "the forged ones are signed": ("messages.py", 'sign(b"somebody-else-" + secret[::-1], sent)', "sign(secret, sent)"),
    "what the judge expects is not what the receiver writes": ("messages.py", '"rank": f"0001|{moment}|10"', '"rank": f"1|{moment}|10"'),
    "a lost message is not counted": ("judge.py", '            wrong["lost"] += 1\n', "            pass\n"),
    "stored twice is not counted": ("judge.py", '            wrong["twice"] += 1\n', "            pass\n"),
    "a changed field is not seen": ("judge.py", "elif found != record or", "elif found['run'] != record['run'] or"),
    "a changed fingerprint is not seen": ("judge.py", ' or {name: value for name, value in came.items() if name != "received_at"} != delivery', ""),
    "what was never sent is not seen": ("judge.py", "    for key in there.keys() - expected:", "    for key in ():"),
    "too late is in time": ("judge.py", "second >= common.DEADLINE", "second > common.DEADLINE"),
    "a missing step is overlooked": ("judge.py", ' or steps[-1]["steps"] != len(steps)', ""),
    "steps that were not written are overlooked": ("judge.py", ' or steps[-1]["unwritten"]', ""),
    "an attack that did not land is survived": ("judge.py", ' or not struck[0]["landed"]', ""),
    "an outage that nobody noticed is survived": ("judge.py", 'if attack in ("off", "broken") and not any(', 'if False and not any('),
    "a dead healer is overlooked": ("judge.py", 'if not all(step["ended"]', 'if False and not all(step["ended"]'),
    "down before the attack is the attack's": ("judge.py", 'if step["second"] <= common.ATTACK)', 'if step["second"] < 0)'),
    "a round that reached its limit is judged": ("judge.py", 'if steps[-1]["requests"] >= common.MOST_REQUESTS:', "if False:"),
    "a forged one that was accepted is overlooked": ("judge.py", '        told["why"].append("forged_accepted")\n', "        pass\n"),
    "the result may be written over": ("judge.py", 'IfNoneMatch="*"', 'IfNoneMatch="no"'),
    "only the first page is read": ("common.py", '        if not answer.get("LastEvaluatedKey"):\n', "        if True:\n"),
    "a name may go on after its form": ("common.py", "if not re.fullmatch(FORMS[name], value)", "if not re.match(FORMS[name], value)"),
    "the good version is the broken one": ("common.py", 'found["ARENA_GOOD"] == found.get("ARENA_BROKEN")', "False"),
    "a second verdict replaces the first": ("rounds.py", '        new = "attribute_not_exists(pk)"\n', '        new = "attribute_not_exists(pk)" if verdict["result"] != WON else None\n'),
    "two may start at once": ("rounds.py", 'may = "#state = :free AND #next <= :now"', 'may = "#next <= :now"'),
    "no pause between two rounds": ("rounds.py", 'may = "#state = :free AND #next <= :now"', 'may = "#state = :free"'),
    "one more than the day has": ("rounds.py", "AND #{count} < :most", "AND #{count} <= :most"),
    "the owner's rounds use up the visitors'": ("rounds.py", '("owners", common.OWNERS, "visitors") if by == "owner"', '("visitors", common.OWNERS, "owners") if by == "owner"'),
    "a clock that goes back gives new rounds": ("rounds.py", 'AND #day < :day"', 'AND #lease > :zero"'),
    "repeats never end": ("rounds.py", "#left = #left - :one", "#left = #left - :none"),
    "a reset takes a round that it did not see": ("rounds.py", '"#round = :round AND #state = :was AND #lease = :lease",\n                            {', '"#state = :was AND #lease = :lease",\n                            {'),
    "a bad try opens it all the same": ("rounds.py", "FREE if well else STUCK", "FREE"),
    "trouble is taken for a no": ("rounds.py", "            if common.code_of(problem) != code:\n                raise\n", ""),
    "the clock takes a round that still lives": ("reset.py", 'if called is None and time < now["lease"]:', "if False:"),
    "a reset without a verdict": ("reset.py", " or rounds.verdict(round_) is None", ""),
    "the copy is not emptied": ("reset.py", 'tables = given["ARENA_RECORDS"], given["ARENA_COPY"]', 'tables = given["ARENA_RECORDS"],'),
    "the pointer stays where it is": ("reset.py", '    functions.update_alias(FunctionName=target, Name=given["ARENA_ALIAS"], FunctionVersion=given["ARENA_GOOD"])\n', ""),
    "the number of copies stays": ("reset.py", '    functions.put_function_concurrency(FunctionName=target, ReservedConcurrentExecutions=int(given["ARENA_COPIES"]))\n', ""),
    "somebody who still writes is overlooked": ("reset.py", "    return well and not any(", "    return well or not any("),
    "every loss is tried again": ("reset.py", ' and rounds.first_loss(now["attack"], given["ARENA_IMAGE"])', ""),
    "a round that died is not said": ("reset.py", '"why": ["part_died"]', '"why": []'),
    "any site may press the button": ("door.py", 'if (event.get("headers") or {}).get("origin") not in given["ARENA_ORIGINS"].split(","):', "if False:"),
    "any word starts a round": ("door.py", ' and asked["attack"] in common.ATTACKS else None', " else None"),
    "more than one word is taken": ("door.py", 'list(asked) == ["attack"]', '"attack" in asked'),
    "a long message is read": ("door.py", " or len(body) > 40", ""),
    "off is not off": ("door.py", 'if given["ARENA_ON"] != "yes" and by != "owner":', "if False:"),
    "a visitor can be the owner": ("door.py", 'if "requestContext" not in event:', 'if "attack" in event:'),
    "every question reads the table": ("door.py", "if at is None or not 0 <= world.now() - at < 1:", "if True:"),
}


def noticed(what):
    file, old, new = WRONG[what] if what else ("common.py", "", "")
    with tempfile.TemporaryDirectory() as folder:
        copy = pathlib.Path(folder) / "parts"
        shutil.copytree(HERE, copy, ignore=shutil.ignore_patterns("__pycache__"))
        text = (copy / file).read_text()
        if what:
            if text.count(old) != 1:
                return f"{what}: the place is there {text.count(old)} times"
            (copy / file).write_text(text.replace(old, new))
        # Without docker: the stand-in keeps the same rules, and each of the copies would start a table of its own.
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", "test_messages", "test_rounds.AgainstTheStandIn", "test_arena"], cwd=copy, capture_output=True, text=True, timeout=300)
    if what is None:
        return None if run.returncode == 0 else f"the tests are red without any mistake:\n{run.stderr[-3000:]}"
    return f"{what}: nobody noticed" if run.returncode == 0 else None


def main():
    if bad := noticed(None):
        sys.exit(bad)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        bad = [one for one in pool.map(noticed, WRONG) if one]
    print(f"{len(WRONG)} mistakes, {len(WRONG) - len(bad)} noticed")
    if bad:
        sys.exit("\n".join(bad))


if __name__ == "__main__":
    main()
