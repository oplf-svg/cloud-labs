"""The mails about refused calls below the stop (infra/stop.tf). Terraform's own tests need Terraform and a cloud alone runs
the rules, so this reads the rules' numbers from stop.tf and runs a small model of each over made-up traffic, a minute a step."""

import pathlib
import random
import re
import unittest

import deploy

STOP = (pathlib.Path(__file__).resolve().parent.parent / "infra" / "stop.tf").read_text()
POLICY = 'resource "google_monitoring_alert_policy" '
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


CALLS = 'sum by (service_name) (increase(run_googleapis_com:request_count{monitored_resource="cloud_run_revision",service_name="live-receiver",response_code%s}[%s]))'


def query(name):
    return value(block(STOP, POLICY + f'"{name}"'), "query").replace('\\"', '"')


def urgent(traffic):
    found = re.fullmatch(r"max_over_time\(\((.*) > (\d+) unless (.*) > 0\)\[(\d+)h:5m\]\) > 0", query("refused_all"))
    refused, most, stored, hold = found.groups()
    span, back = (int(re.search(r"\[(\d+)h\]", part).group(1)) for part in (refused, stored))
    assert refused == CALLS % ('="401"', f"{span}h") and stored == CALLS % ('="202"', f"{back}h")
    # The alert looks every minute, the subquery every five.
    wrong, taken = window(traffic.wrong, span * HOUR), window(traffic.stored, back * HOUR)
    breaks = [w > int(most) and s <= 0 and now % 5 == 0 for now, (w, s) in enumerate(zip(wrong, taken))]
    return held(breaks, int(hold) * HOUR)


def many(calls):
    found = re.fullmatch(r"max_over_time\(\((.*)\)\[(\d+)h:5m\]\) > (\d+)", query("refused_many"))
    inner, hold, most = found.groups()
    assert inner == CALLS % ('_class="4xx"', "1h")
    sums = window(calls, HOUR)
    return held([amount > int(most) and now % 5 == 0 for now, amount in enumerate(sums)], int(hold) * HOUR)


class Refused(unittest.TestCase):
    def test_healthy_traffic_with_many_deploys_says_nothing(self):
        traffic = Traffic().runs().deploys(range(DAY, 2 * DAY, 10))
        self.assertEqual(openings(urgent(traffic)), [])
        self.assertEqual(openings(many([w + o for w, o in zip(traffic.wrong, traffic.other)])), [])

    def test_a_stranger_says_nothing_urgent_while_events_arrive(self):
        for calls in attacks():
            traffic = Traffic().runs()
            traffic.wrong = calls
            self.assertEqual(openings(urgent(traffic)), [])

    def test_off_says_nothing(self):
        self.assertEqual(openings(urgent(Traffic().runs(end=DAY).runs(start=DAY, on=False))), [])

    def test_a_flood_and_then_the_cost_stop_are_not_urgent(self):
        # The last real event, then up to four hours later a flood of bad calls, and the stop: the flood's refusals outlast the event.
        for late in (0, HOUR, 2 * HOUR, 4 * HOUR - 10):
            traffic = Traffic().runs(end=DAY).runs(start=DAY, on=False)
            start = DAY - 4 * HOUR + late
            for minute in range(start, start + 5):
                traffic.wrong[minute] += 1000
            stop = start + 5
            traffic.stored[stop:] = [0] * (len(traffic.stored) - stop)
            traffic.throttled[stop:] = [3 if minute % (4 * HOUR) == 0 else 0 for minute in range(stop, len(traffic.stored))]
            self.assertEqual(openings(urgent(traffic)), [], late)

    def test_a_broken_secret_is_urgent_within_twelve_hours_and_mails_once(self):
        found = openings(urgent(Traffic().runs(end=2 * DAY).runs(start=2 * DAY, secret=False)))
        self.assertEqual(len(found), 1)
        self.assertLessEqual(found[0] - 2 * DAY, 12 * HOUR)

    def test_no_attacker_gets_more_than_the_promised_mails(self):
        for calls in attacks():
            quiet = Traffic()
            quiet.wrong = calls
            self.assertLessEqual(worst(urgent(quiet)), 14)
            self.assertLessEqual(worst(many(calls)), 8)

    def test_calls_that_come_and_go_without_events_stay_one_incident(self):
        # Three calls every eight hours, and no event: the rule breaks for six hours and then not for two. The hold covers the gap.
        traffic = Traffic()
        for minute in range(0, len(traffic.wrong), 8 * HOUR):
            traffic.wrong[minute] += 3
        self.assertEqual(len(openings(urgent(traffic))), 1)

    def test_neither_mails_when_it_closes_or_can_stop_the_receiver(self):
        for name in ("refused_all", "refused_many"):
            policy = block(STOP, POLICY + f'"{name}"')
            self.assertIn('notification_prompts = ["OPENED"]', policy)
            self.assertIn("notification_channels = [data.google_monitoring_notification_channel.mail.id]", policy)
            self.assertNotIn("notification_channel.stop", policy)

    def test_a_deploy_may_make_them(self):
        for name in ("refused_all", "refused_many"):
            self.assertIn(f'google_monitoring_alert_policy.{name}["one"]', deploy.STACK)
            self.assertIn(f"google_monitoring_alert_policy.{name}", deploy.REMADE)


if __name__ == "__main__":
    unittest.main()
