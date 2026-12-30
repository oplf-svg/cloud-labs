"""As parts/wrong.py, for deploy.py and the stop: makes one mistake after the other in a copy, and the tests have to notice each."""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ARENA = pathlib.Path(__file__).resolve().parents[1]
WRONG = {
    "the broken version's plan is not in the fingerprint": ("deploy/deploy.py", "for plan in (self.good, self.broken) if plan is not None", "for plan in (self.good,)"),
    "the second plan is not compared": ("deploy/deploy.py", "            as_looked_at(self.good, second)\n", ""),
    "other copies than were looked at pass": ("deploy/deploy.py", "            if stands != wanted:\n", "            if False:\n"),
    "a deploy does not count the calls": ("deploy/deploy.py", "            quiet_enough(aws, settings, clock())\n        applying = True", "            pass\n        applying = True"),
    "a start does not count the calls": ("deploy/deploy.py", "        quiet_enough(aws, settings, clock())\n    for function in STARTED:", "        pass\n    for function in STARTED:"),
    "a deploy does not arm the stop": ("deploy/deploy.py", "            rearm(aws)\n            if off:", "            pass\n            if off:"),
    "a start does not arm the stop": ("deploy/deploy.py", "    rearm(aws)\n    watch_for_a_stop", "    watch_for_a_stop"),
    "a deploy does not wait for the arena to be tried": ("deploy/deploy.py", "        wait_until_tried(aws, sleep)\n", "        pass\n"),
    "a pointer that lags is not seen": ("deploy/deploy.py", "if self.zipped and behind(self.aws):", "if False:"),
    "a look does not wait for a round": ("deploy/deploy.py", "                wait_for_no_round(aws, sleep, clock)\n", "                pass\n"),
    "nobody has to hear the mails": ("deploy/deploy.py", "                someone_hears_the_mails(aws, env[\"AWS_ACCOUNT_ID\"])\n", "                pass\n"),
    "a stop that failed is green": ("deploy/deploy.py", "    if failed:\n        raise Stop(f\"NOT off", "    if False:\n        raise Stop(f\"NOT off"),
    "a switch-off is tried once": ("deploy/deploy.py", "TRIES, BETWEEN = 3, 5", "TRIES, BETWEEN = 1, 5"),
    "another kind of failure ends the stop": ("deploy/deploy.py", "    except Exception as problem:\n        # Whatever it is", "    except Stop as problem:\n        # Whatever it is"),
    "a stop before the last apply is not seen": ("deploy/deploy.py", "            refuse_if_stopped(self.aws, off - {TARGET})\n", ""),
    "a stop before the only apply is not seen": ("deploy/deploy.py", "        refuse_if_stopped(self.aws, off)\n        if not self.need:", "        if not self.need:"),
    "a stop after the last apply is armed again": ("deploy/deploy.py", "            refuse_if_stopped(aws, set())\n", ""),
    "a deploy that fails half way leaves the reset on": ("deploy/deploy.py", "            if half_off(copies) or any(", "            if any("),
    "a deploy that is cancelled leaves the reset on": ("deploy/deploy.py", "    except BaseException as problem:  # Also", "    except Exception as problem:  # Also"),
    "the arena is given back while the reset is on": ("deploy/deploy.py", "        if kept:\n            print", "        if False:\n            print"),
    "copies that nobody could look up are on": ("deploy/deploy.py", "return copies is None or 0 in", "return copies is not None and 0 in"),
    "an arena that was off stays on after a failure": ("deploy/deploy.py", "(applying and off or not only_as_said(aws))", "(not only_as_said(aws))"),
    "what an apply opened is not read again": ("deploy/deploy.py", "        if zipped:\n            # The deploy's role can give more than main.tf asks for (bootstrap/aws/arena.tf), so what it gave is read again.\n            nothing_else_reaches_it(aws)\n", "        if zipped:\n"),
    "an arena that anybody can call stays on after a failure": ("deploy/deploy.py", "(applying and off or not only_as_said(aws))", "(applying and off)"),
    "one that was open before a deploy stays on": ("deploy/deploy.py", "(applying and off or not only_as_said(aws))", "applying and (off or not only_as_said(aws))"),
    "start brings back an arena that anybody can call": ("deploy/deploy.py", "        nothing_else_reaches_it(aws)\n        quiet_enough", "        quiet_enough"),
    "one failed lookup holds the arena": ("deploy/deploy.py", "    for attempt in range(TRIES):\n        if attempt:\n            sleep(BETWEEN)\n        try:", "    for attempt in range(1):\n        if attempt:\n            sleep(BETWEEN)\n        try:"),
    "an arena whose reset is off stays held": ("deploy/deploy.py", ' and (copies is None or copies.get("arena-reset") != 0)', ""),
    "a deploy that kept the arena goes on": ("deploy/deploy.py", "    if kept:\n        raise", "    if False:\n        raise"),
    "why it failed is not said": ("deploy/deploy.py", "        print(f\"This deploy did not end well", "        str(f\"This deploy did not end well"),
    "a stop that the apply wrote over is not seen": ("deploy/deploy.py", "                watch_for_a_stop(aws, sleep, \"the deploy\")\n", "                pass\n"),
    "start does not watch": ("deploy/deploy.py", "for _ in range(WAIT_FOR_THE_RUNNING // 10 + 3):", "for _ in range(0):"),
    "start watches for less than a stop takes": ("deploy/deploy.py", "for _ in range(WAIT_FOR_THE_RUNNING // 10 + 3):", "for _ in range(9):"),
    "start leaves on what a stop had taken": ("deploy/deploy.py", "    switch_off(aws, sleep)\n    raise Stop(f\"The arena was stopped while", "    raise Stop(f\"The arena was stopped while"),
    "the account's room is not looked at": ("deploy/deploy.py", "    room_for_the_copies(aws, looked.good)\n", ""),
    "a deploy takes a judge's round at once": ("deploy/deploy.py", "found[0] == \"judging\" and", "False and"),
    "the runbook sets five copies": ("infra/stop.tf", "FunctionName = \"arena-${name}\", ReservedConcurrentExecutions = 0", "FunctionName = \"arena-${name}\", ReservedConcurrentExecutions = 5"),
    "the runbook's last step sets five copies": ("infra/stop.tf", "FunctionName = \"arena-target\", ReservedConcurrentExecutions = 0", "FunctionName = \"arena-target\", ReservedConcurrentExecutions = 5"),
    "the runbook tries once": ("infra/stop.tf", "    maxAttempts = 3\n    onFailure", "    maxAttempts = 1\n    onFailure"),
    "the rule listens for OK": ("infra/stop.tf", "state = { value = [\"ALARM\"] }", "state = { value = [\"OK\"] }"),
    "a stuck arena mails at the third error": ("infra/stop.tf", "threshold           = 1\n", "threshold           = 2\n"),
    "a stuck arena is lost from sight": ("infra/stop.tf", "period              = 1800", "period              = 900"),
    "a stuck arena mails nobody": ("infra/stop.tf", "threshold           = 1\n  comparison_operator = \"GreaterThanThreshold\"\n  treat_missing_data  = \"notBreaching\"\n  alarm_actions       = [local.mail]", "threshold           = 1\n  comparison_operator = \"GreaterThanThreshold\"\n  treat_missing_data  = \"notBreaching\"\n  alarm_actions       = []"),
    "the alarms count errors": ("infra/stop.tf", "metric_name         = \"Invocations\"", "metric_name         = \"Errors\""),
}


def noticed(what):
    with tempfile.TemporaryDirectory() as folder:
        copy = pathlib.Path(folder) / "arena"
        shutil.copytree(ARENA, copy, ignore=shutil.ignore_patterns("__pycache__", ".terraform"))
        # What deploy.py imports from beside the arena. Nothing is written there.
        for name in ("live-aws", "bootstrap"):
            (copy.parent / name).symlink_to(ARENA.parent / name)
        if what:
            file, old, new = WRONG[what]
            text = (copy / file).read_text()
            if text.count(old) != 1:
                return f"{what}: the place is there {text.count(old)} times"
            (copy / file).write_text(text.replace(old, new))
        # Without docker, as in parts/wrong.py.
        env = {name: value for name, value in os.environ.items() if name not in ("CI", "ARENA_TEST_DYNAMODB")}
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "--failfast", "--start-directory", "deploy"], cwd=copy, env=env,
                             capture_output=True, text=True, timeout=300)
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
