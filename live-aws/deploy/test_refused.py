"""The mails about refused calls below the stop (infra/stop.tf). Terraform's own tests need Terraform and a cloud alone runs
the rules, so this reads the rules' numbers from stop.tf and runs a small model of each over made-up traffic, a minute a step."""

import pathlib
import random
import re
import unittest

import deploy

STOP = (pathlib.Path(__file__).resolve().parent.parent / "infra" / "stop.tf").read_text()
ALARM = 'resource "aws_cloudwatch_metric_alarm" '
HOUR = 60
DAY = 24 * HOUR
WEEK = 7 * DAY


def block(text, opening):
    """The lines of a block, from its opening line to the first line that closes at the same depth."""
    lines = text.split("\n")
    start = next(number for number, line in enumerate(lines) if line.strip().startswith(opening))
    indent = len(lines[start]) - len(lines[start].lstrip())
    end = next(number for number in range(start + 1, len(lines)) if lines[number].startswith(" " * indent + "}"))
    return "\n".join(lines[start + 1:end])


def value(body, name):
    return re.search(rf'(?m)^ +{name} += "?(.*?)"?$', body).group(1)


class Traffic:
    """What reaches the receiver, a minute a step: deliveries stored, 401s, other 4xx, and 429s of a receiver that is off."""

    def __init__(self, days=9):
        self.stored, self.wrong, self.other, self.throttled = ([0] * (days * DAY) for _ in range(4))

    def runs(self, start=0, end=None, every=4 * HOUR, secret=True, on=True):
        """The scheduled runs: GitHub sends three deliveries for each."""
        for minute in range(start, len(self.stored) if end is None else end, every):
            (self.throttled if not on else self.stored if secret else self.wrong)[minute] += 3
        return self

    def deploys(self, at):
        """Each asks as a stranger: one delivery with a wrong signature, one without; its run is three events."""
        for minute in at:
            self.wrong[minute] += 1
            self.other[minute] += 1
            self.stored[minute] += 3
        return self


def window(series, minutes):
    """For each minute, the sum of the last so many minutes."""
    total, sums = 0, []
    for number, amount in enumerate(series):
        total += amount - (series[number - minutes] if number >= minutes else 0)
        sums.append(total)
    return sums


def held(flags, minutes):
    """True while one of the flags of the last so many minutes was."""
    return [count > 0 for count in window([int(flag) for flag in flags], minutes)]


def openings(flags):
    return [number for number, flag in enumerate(flags) if flag and not (number and flags[number - 1])]


def worst(flags):
    """The most openings in any seven days."""
    found = openings(flags)
    return max((sum(start <= other < start + WEEK for other in found) for start in found), default=0)


def attacks():
    """Made-up attackers, each a series of calls per minute: floods, hovering, bursts, and chance."""
    length = 9 * DAY
    for every, many in ((1, 1000), (HOUR, 600), (6 * HOUR, 3), (2 * HOUR, 1), (4 * HOUR, 1), (12 * HOUR, 4), (DAY, 30), (25 * HOUR, 600), (37, 11)):
        yield [many if minute % every == 0 else 0 for minute in range(length)]
    chance = random.Random(20261231)
    for share in (0.0005, 0.002, 0.01, 0.1):
        yield [chance.choice((1, 2, 3, 11, 30, 600)) if chance.random() < share else 0 for _ in range(length)]


class Alarm:
    """One alarm: ALARM while enough of its last periods break the threshold; only the turn to ALARM mails."""

    def __init__(self, name):
        self.body = block(STOP, ALARM + f'"{name}"')
        self.periods = {int(period) for period in re.findall(r"(?m)^ +period += (\d+)$", self.body)}
        assert len(self.periods) == 1
        self.period = self.periods.pop() // 60
        self.count = int(value(self.body, "evaluation_periods"))
        self.needed = int(value(self.body, "datapoints_to_alarm"))


def urgent(traffic):
    alarm = Alarm("refused_all")
    most = int(re.search(r"SUM\(\[refused, throttled \* -1\]\) > (\d+) AND SUM\(\[stored, refused \* 0\]\) < 1", alarm.body).group(1))
    fours = [w + o + t for w, o, t in zip(traffic.wrong, traffic.other, traffic.throttled)]
    refused, throttled, stored = (window(series, alarm.period) for series in (fours, traffic.throttled, traffic.stored))
    breaks = [r - t > most and s < 1 for r, t, s in zip(refused, throttled, stored)]
    return [sum(breaks[now - back * alarm.period] for back in range(alarm.count) if now >= back * alarm.period) >= alarm.needed
            for now in range(len(breaks))]


def alone(times, days=9):
    """No real event at all, only an attacker's calls, one at each of these minutes."""
    traffic = Traffic(days)
    for minute in times:
        if minute < len(traffic.wrong):
            traffic.wrong[minute] += 1
    return traffic


def repeated(base, every, days=9):
    return [start + minute for start in range(0, days * DAY, every) for minute in base]


def searched(steps=250):
    """Looks for the timing that mails most: a repeating pattern of calls, changed a step at a time and kept when not worse."""
    chance = random.Random(20261231)
    best, found = 0, None
    # The first is the worst that was found against two 6 h windows out of four: 175 a week.
    for base, every in (([3, 11, 15, 49, 90, 391, 444, 787, 823, 1138], 1179), ([0], 721), ([0, 1, 2], 363)):
        mails = worst(urgent(alone(repeated(base, every))))
        if mails >= best:
            best, found = mails, (base, every)
    for _ in range(steps):
        base, every = list(found[0]), found[1]
        move = chance.random()
        if move < 0.5:
            number = chance.randrange(len(base))
            base[number] = (base[number] + chance.choice((-60, -7, -1, 1, 7, 60))) % every
        elif move < 0.65:
            base.append(chance.randrange(every))
        elif move < 0.8 and len(base) > 1:
            base.pop(chance.randrange(len(base)))
        else:
            every = max(200, every + chance.choice((-30, -5, -1, 1, 5, 30)))
        mails = worst(urgent(alone(repeated(base, every))))
        if mails >= best:
            best, found = mails, (base, every)
    return best


def many(calls):
    alarm = Alarm("refused_many")
    assert alarm.needed == 1
    most = int(value(alarm.body, "threshold"))
    return held([amount > most for amount in window(calls, alarm.period)], alarm.count * alarm.period)


class Refused(unittest.TestCase):
    def test_healthy_traffic_with_many_deploys_says_nothing(self):
        traffic = Traffic().runs().deploys(range(DAY, 2 * DAY, 10))
        self.assertEqual(openings(urgent(traffic)), [])
        self.assertEqual(openings(many([w + o for w, o in zip(traffic.wrong, traffic.other)])), [])

    def test_a_quiet_night_and_a_stranger_say_nothing_while_events_arrive(self):
        for calls in attacks():
            traffic = Traffic().runs()
            traffic.wrong = calls
            self.assertEqual(openings(urgent(traffic)), [])

    def test_a_receiver_that_is_off_is_not_urgent(self):
        traffic = Traffic().runs(end=DAY).runs(start=DAY, on=False)
        traffic.throttled = [amount + 100 for amount in traffic.throttled]
        self.assertEqual(openings(urgent(traffic)), [])

    def test_a_flood_and_then_the_cost_stop_are_urgent_once_at_most(self):
        # The last real event, then up to four hours later a flood of bad calls, and the stop: once that event is twelve hours old,
        # the flood stands alone in the window. The price of an urgent rule that nobody can turn over and over.
        for late in (0, HOUR, 2 * HOUR, 4 * HOUR - 10):
            traffic = Traffic().runs(end=DAY).runs(start=DAY, on=False)
            start = DAY - 4 * HOUR + late
            for minute in range(start, start + 5):
                traffic.wrong[minute] += 1000
            stop = start + 5
            traffic.stored[stop:] = [0] * (len(traffic.stored) - stop)
            traffic.throttled[stop:] = [3 if minute % (4 * HOUR) == 0 else 0 for minute in range(stop, len(traffic.stored))]
            self.assertLessEqual(len(openings(urgent(traffic))), 1, late)

    def test_a_broken_secret_is_urgent_within_twelve_hours_and_mails_once(self):
        traffic = Traffic().runs(end=2 * DAY).runs(start=2 * DAY, secret=False)
        found = openings(urgent(traffic))
        self.assertEqual(len(found), 1)
        self.assertLessEqual(found[0] - 2 * DAY, 12 * HOUR)

    def test_no_attacker_gets_more_than_the_promised_mails(self):
        for calls in attacks():
            quiet = Traffic()
            quiet.wrong = calls
            self.assertLessEqual(worst(urgent(quiet)), 14)
            self.assertLessEqual(worst(many(calls)), 7)

    def test_no_timing_gets_more_than_one_urgent_mail_in_twelve_hours(self):
        # No real event at all, which the scheduled workflows rule out. A call just after the last one has left is the most.
        self.assertEqual(worst(urgent(alone(repeated([0], 12 * HOUR + 1)))), 14)
        self.assertEqual(searched(), 14)

    def test_neither_can_stop_the_receiver_and_neither_mails_when_it_is_over(self):
        for name in ("refused_all", "refused_many"):
            alarm = block(STOP, ALARM + f'"{name}"')
            self.assertRegex(alarm, r"(?m)^ +alarm_actions += \[local.mail\]$")
            self.assertNotRegex(alarm, r"ok_actions|insufficient_data_actions")
        rule = block(STOP, 'resource "aws_cloudwatch_event_rule" "stop"')
        self.assertIn("resources     = [for alarm in aws_cloudwatch_metric_alarm.requests : alarm.arn]", rule)

    def test_throttles_are_a_metric_of_the_function(self):
        alarm = block(STOP, ALARM + '"refused_all"')
        self.assertRegex(alarm, r'(?s)id = "throttled".*?metric_name = "Throttles".*?FunctionName = "live-receiver"')

    def test_a_deploy_may_make_them(self):
        for name in ("refused_all", "refused_many"):
            self.assertIn(f'aws_cloudwatch_metric_alarm.{name}["one"]', deploy.STACK)
            self.assertIn(f"aws_cloudwatch_metric_alarm.{name}", deploy.REMADE)


if __name__ == "__main__":
    unittest.main()
