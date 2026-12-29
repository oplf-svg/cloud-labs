"""What arena/infra declares, read as text, against what the parts and deploy.py expect. Terraform's own tests are in infra/tests."""

import pathlib
import re
import sys
import unittest

import deploy

INFRA = deploy.ARENA / "infra"
sys.path.append(str(deploy.ARENA / "parts"))
import common
import door
import judge
import play
import reset

MAIN = (INFRA / "main.tf").read_text(encoding="utf-8")
STOP = (INFRA / "stop.tf").read_text(encoding="utf-8")


def numbers(name):
    """memory, timeout and copies of a function as main.tf's locals say them."""
    found = re.search(rf"^ +{name} += \{{ (.*?memory.*?)\}}", MAIN, re.M)
    return {key: int(value) for key, value in re.findall(r"(memory|timeout|copies) = ([0-9]+)", found.group(1))}


def block(text, opening):
    """The lines of a block, from its opening line to the first line that closes at the same depth."""
    lines = text.split("\n")
    start = next(number for number, line in enumerate(lines) if line.strip().startswith(opening))
    indent = len(lines[start]) - len(lines[start].lstrip())
    end = next(number for number in range(start + 1, len(lines)) if lines[number].startswith(" " * indent + "}"))
    return "\n".join(lines[start + 1:end])


def waited():
    """The seconds that the runbook waits."""
    minutes, seconds = re.search(r'Duration = "PT([0-9]+)M(?:([0-9]+)S)?"', STOP).groups()
    return 60 * int(minutes) + int(seconds or 0)


class Stack(unittest.TestCase):
    def test_the_stop_waits_longer_than_any_part_that_may_change_the_receiver_runs(self):
        longest = max(numbers(name)["timeout"] for name in ("round", "reset", "healer"))
        self.assertGreater(waited(), longest)
        self.assertGreater(deploy.WAIT_FOR_THE_RUNNING, longest)

    def test_the_runbook_sets_no_copy_and_tries_each_step_three_times(self):
        self.assertEqual(re.findall(r"ReservedConcurrentExecutions = ([0-9]+)", STOP), ["0", "0"])
        last = STOP[STOP.index('"off_target_again"'):].split("\n      }")[0]
        for step in (block(STOP, "off = [for name in local.stopped"), last):
            self.assertRegex(step, r"(?m)^ +maxAttempts += 3$")
        self.assertRegex(block(STOP, "off = [for name in local.stopped"), r'(?m)^ +onFailure += "Continue"$')

    def test_the_stop_starts_when_calls_are_too_many(self):
        requests = block(STOP, 'resource "aws_cloudwatch_metric_alarm" "requests"')
        self.assertRegex(requests, r'namespace += "AWS/Lambda"\n +metric_name += "Invocations"')
        self.assertRegex(requests, r'alarm_actions += \[local.mail\]')
        rule = block(STOP, 'resource "aws_cloudwatch_event_rule" "stop"')
        self.assertIn('detail        = { state = { value = ["ALARM"] } }', rule)
        target = block(STOP, 'resource "aws_cloudwatch_event_target" "stop"')
        self.assertIn('role_arn = "${local.role}start-stop"', target)
        self.assertIn('input    = jsonencode({ AutomationAssumeRole = ["${local.role}stop"] })', target)

    def test_a_stuck_arena_mails_and_stops_nothing(self):
        stuck = block(STOP, 'resource "aws_cloudwatch_metric_alarm" "stuck"')
        for line in (r'metric_name += "Errors"', r'dimensions += \{ FunctionName = "arena-reset" \}', r'statistic += "Sum"', r"period += 1800", r"evaluation_periods += 1", r"threshold += 1",
                     r'comparison_operator += "GreaterThanThreshold"', r'treat_missing_data += "notBreaching"', r"alarm_actions += \[local.mail\]"):
            self.assertRegex(stuck, rf"(?m)^ +{line}$")
        # The rule that starts the stop listens to the alarms of too many calls only.
        self.assertIn("[for alarm in aws_cloudwatch_metric_alarm.requests : alarm.arn]", block(STOP, 'resource "aws_cloudwatch_event_rule" "stop"'))

    def test_each_timeout_is_its_lease_minus_ten_seconds(self):
        leases = {"round": common.ROUND_LEASE, "judge": common.JUDGE_LEASE, "reset": common.RESET_LEASE}
        self.assertEqual({name: numbers(name)["timeout"] for name in leases}, {name: lease - 10 for name, lease in leases.items()})
        # The healer looks for a whole round and needs 30 seconds more; it starts within PREPARE of the round's lease.
        self.assertEqual(numbers("healer")["timeout"], 140)
        self.assertIn(f'ARENA_SECONDS  = "{common.END}"', MAIN)
        self.assertGreaterEqual(numbers("healer")["timeout"], common.END + 30)
        self.assertLess(common.PREPARE + numbers("healer")["timeout"], common.ROUND_LEASE)
        self.assertIn("maximum_event_age_in_seconds = 60\n", MAIN)
        self.assertLessEqual(60, common.START_LEASE)

    def test_each_part_gets_exactly_the_settings_that_it_asks_for(self):
        settings = block(MAIN, "settings = {")
        for name, module in (("door", door), ("round", play), ("judge", judge), ("reset", reset)):
            given = re.findall(r"^      (ARENA_[A-Z]+) +=", block(settings, f"{name} = {{"), re.M)
            self.assertEqual(sorted(given), sorted(module.NAMES), name)

    def test_the_healer_is_told_nothing_of_the_rounds(self):
        healer = block(MAIN, 'resource "aws_lambda_function" "healer"')
        self.assertNotIn("rounds", healer)
        self.assertNotIn("ARENA_ROUNDS", healer)

    def test_every_name_fits_the_form_that_the_parts_accept(self):
        for setting, value in re.findall(r'^ +(ARENA_[A-Z]+) += "([^"$]+)"$', MAIN, re.M):
            if setting in common.FORMS:
                self.assertRegex(value, rf"\A(?:{common.FORMS[setting]})\Z", setting)
        # The bootstrap gives its two buckets the same digits; deploy.py says the name (test_deploy.py), and the parts have to take it.
        bootstrap = "".join((INFRA.parents[1] / "bootstrap" / "aws" / name).read_text(encoding="utf-8") for name in ("arena.tf", "state.tf"))
        names = re.findall(r'^  bucket +=\s+"([a-z-]+)\$\{random_id\.suffix\.hex\}"$', bootstrap, re.M)
        self.assertEqual(sorted(names), ["arena-results-", "tfstate-"])
        self.assertRegex("arena-results-0a1b2c3d", rf"\A(?:{common.FORMS['ARENA_BUCKET']})\Z")
        self.assertIn('secret = "/arena/signing"', MAIN)

    def test_the_copies_are_the_same_everywhere(self):
        self.assertEqual({f"arena-{name}": numbers(name)["copies"] for name in ("door", "round", "judge", "reset", "target", "healer")}, deploy.COPIES)

    def test_the_stop_is_the_same_as_deploys(self):
        stopped = re.findall(r'"(\w+)"', re.search(r"stopped = \[(.*)\]", STOP).group(1))
        self.assertEqual(tuple(f"arena-{name}" for name in stopped), deploy.STOPPED)
        self.assertEqual(waited(), deploy.WAIT_FOR_THE_RUNNING)
        self.assertEqual(set(deploy.STARTED), set(deploy.COPIES))

    def test_deploy_knows_every_resource(self):
        declared = set(re.findall(r'^resource "(\w+)" "(\w+)"', MAIN + STOP, re.M))
        self.assertEqual(declared, {tuple(address.split("[")[0].split(".")) for address in deploy.STACK})

    def test_no_address_is_an_output(self):
        for file in INFRA.glob("*.tf"):
            self.assertNotRegex(file.read_text(encoding="utf-8"), r'(?m)^output ')

    def test_the_parts_zip_holds_what_the_parts_import(self):
        for name in deploy.PARTS:
            text = (deploy.ARENA / "parts" / name).read_text(encoding="utf-8")
            for wanted in re.findall(r"^(?:import|from) (\w+)", text, re.M):
                if (deploy.ARENA / "parts" / f"{wanted}.py").exists():
                    self.assertIn(f"{wanted}.py", deploy.PARTS)


if __name__ == "__main__":
    unittest.main()
