"""As arena/parts/wrong.py, for what may ask GitHub to send a delivery again: makes one mistake after the other in a copy of
resend.py, and its tests have to notice each."""

import concurrent.futures
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
FILE = "resend.py"
NEEDED = (FILE, "lost.py", "patient.py", "test_resend.py")
WRONG = {
    # The switch, and what starts it.
    "any word for on": ('    if env.get("RESEND") != "on":\n        print', '    if str(env.get("RESEND")).strip().lower() != "on":\n        print'),
    "a later attempt asks": ('if env.get("GITHUB_RUN_ATTEMPT", "1") != "1":', "if False:"),
    "a list that is not one is read": ("if MISSING.fullmatch(text) else []", "if MISSING.match(text) else []"),
    "a line can be added to the output": ('f"{int(run)}:{int(attempt)}"', 'f"{run}:{attempt}"'),
    # The token and the wire.
    "a redirect is followed with the token": ("urllib.request.build_opener(NoRedirect)", "urllib.request.build_opener()"),
    "another method is sent": ("urllib.request.Request(url, method=method, headers=headers)", 'urllib.request.Request(url, method="DELETE", headers=headers)'),
    "the token is printed": ('        ask(cloud, missing, Webhooks(', '        print(env["HOOKS_TOKEN"])\n        ask(cloud, missing, Webhooks('),
    "any answer is a yes": ("        if status != wanted:", "        if status >= 500:"),
    "the cursor is not quoted": ("urllib.parse.quote(cursor, safe='')", "cursor"),
    "a next page without a cursor is the last": ('        if not cursor:\n            raise Unclear("GitHub\'s next page cannot be told.")\n', "        if not cursor:\n            return json.loads(body), None\n"),
    "an unreadable next link is the last": ("""            if 'rel="next"' in link:\n""", "            if False:\n"),
    "only the first page is read": ("        if not cursor or (", "        if True or ("),
    # What passes by itself.
    "a request for a resend is made again": ('if method == "GET" else once()', "if method else once()"),
    "no question is asked again": ('if method == "GET" else once()', "if not method else once()"),
    # The webhook.
    "a host that only holds the cloud's name": (".endswith(HOSTS[cloud])", ".__contains__(HOSTS[cloud])"),
    "a webhook that is off": ('hook["active"] is True and ', ""),
    "another path": (" and address.path == HOOK", ""),
    "no encryption": ('address.scheme == "https" and ', ""),
    "two webhooks are one": ("if len(mine) != 1 or", "if not mine or"),
    "a hundred webhooks may be all": ("len(listed) >= 100", "len(listed) > 100"),
    # What GitHub lists.
    "a time ahead is believed": ('if one["at"] > now + AHEAD:', "if False:"),
    "a receiver that is down is asked": ('if not found or not taken(max(found, key=lambda one: one["at"])):', "if not found:"),
    "a delivery marked as sent again": (' and not group[0]["redelivery"] and', " and"),
    "a GUID that is there twice": ("if len(group) == 1 and not group[0]", "if not group[0]"),
    "a delivery that was taken": (' and not taken(group[0])]', "]"),
    "too old": ('if ends(one) and one["at"] > since)', "if ends(one))"),
    "another GUID in the answer": ('    if said["guid"] != one["guid"]:\n', "    if False:\n"),
    "another repo": (' or payload["repository"]["full_name"] != HOME', ""),
    "another attempt": ('return payload["workflow_run"]["id"], payload["workflow_run"]["run_attempt"]', 'return payload["workflow_run"]["id"], 1'),
    "two failed of the same end": ("        if len(those) == 1:", "        if those:"),
    "a twin that was taken or sent again": ("            if others[other[\"id\"]] == (run, attempt):", "            if False:"),
    "a resent twin is no twin": ('(len(group) > 1 or group[0]["redelivery"] or taken(group[0]))', "taken(group[0])"),
    # How many.
    "green with nothing asked": ("    if not chosen:\n", "    if False:\n"),
    "no cap": ("if len(chosen) == MOST_ASKED:", "if False:"),
    "a cap too small for a day": ("MOST_ASKED = 150", "MOST_ASKED = 30"),
    "too few failed ones can be read": ("MOST_READ = 400", "MOST_READ = 100"),
    "no pause between requests": ("            sleep(APART_ASKED)\n", "            pass\n"),
    "a pause too short for GitHub": ("APART_ASKED = 2", "APART_ASKED = 1"),
    "too many for an hour": ("MOST_ASKED = 150", "MOST_ASKED = 250"),
    "no look at whether it was taken": ("if place % LOOK_EVERY == 0 and place + 1 < len(chosen):", "if False:"),
    "only the first is looked at": ("if place % LOOK_EVERY == 0 and", "if place == 0 and"),
    "one that was not taken is passed over": ("        if any(not taken(one) for one in again):\n            return False\n", ""),
    "it does not wait for the list": ("    for number in range(LOOKS):", "    for number in range(1):"),
    "asking has no end": ("            why = \"the job's time is short.\"\n            break\n", "            pass\n"),
    "what was not stored is not handed on": ("        hand_on(could_not)\n", "        pass\n"),
    "reading has no end": ("        if not in_time():\n            raise Unclear(NO_TIME)\n        told.append", "        told.append"),
    "what may run out of time is not said": (" Some may run out of GitHub's 3 days before they are asked for: a person has to look.", ""),
    "the newest first": ('matched.sort(key=lambda entry: entry[0]["at"])', 'matched.sort(key=lambda entry: entry[0]["at"], reverse=True)'),
    "any number of failed ones is read": ("if len(failed) > MOST_READ:", "if False:"),
    "any number of twins is read": ("if len(others) == MOST_TWINS:", "if False:"),
}


def noticed(what):
    with tempfile.TemporaryDirectory() as folder:
        copy = pathlib.Path(folder)
        for name in NEEDED:
            shutil.copy(HERE / name, copy / name)
        if what:
            old, new = WRONG[what]
            text = (copy / FILE).read_text(encoding="utf-8")
            if text.count(old) != 1:
                return f"{what}: the place is there {text.count(old)} times"
            changed = text.replace(old, new)
            # A copy that cannot be read is red for the wrong reason.
            try:
                compile(changed, FILE, "exec")
            except SyntaxError:
                return f"{what}: the mistake is not Python"
            (copy / FILE).write_text(changed, encoding="utf-8")
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", "--failfast", "test_resend"], cwd=copy, capture_output=True, text=True, timeout=300)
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
