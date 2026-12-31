"""The edge function of the arena's public address (bootstrap/aws/arena-door.js), run with node as CloudFront would call it, and what the
distribution in front of the door has to be."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CODE = (ROOT / "bootstrap" / "aws" / "arena-door.js").read_text(encoding="utf-8")
ARENA = (ROOT / "bootstrap" / "aws" / "arena.tf").read_text(encoding="utf-8")
PAGE = "https://oplf.dev"


def asked(uri, method="GET", origin=PAGE):
    """What the function answers, or None if the request goes on to the door."""
    headers = {"origin": {"value": origin}} if origin else {}
    event = {"viewer": {"ip": "192.0.2.7"}, "request": {"uri": uri, "method": method, "headers": headers}}
    program = f"{CODE}\nvar event = {json.dumps(event)}; var told = handler(event); console.log(JSON.stringify(told === event.request ? {{reaches: told.uri}} : told));"
    return json.loads(subprocess.run(["node", "-e", program], check=True, capture_output=True, text=True).stdout)


TICKET = "a1b2c3d4e5f6g7h8i9j0k1l2m3"


@unittest.skipUnless(shutil.which("node") or os.environ.get("CI"), "no node")
class ArenaDoor(unittest.TestCase):
    def test_a_start_and_a_follow_from_the_sites_pages_reach_the_door(self):
        for origin in ("https://d1uid3ba1puocj.cloudfront.net", "https://oplf.dev", "https://aws.oplf.dev"):
            for uri in ("/start/off", "/start/broken", "/start/record", "/start/forged", "/start/ten", f"/rounds/{TICKET}"):
                self.assertEqual(asked(uri, origin=origin), {"reaches": uri + ("/192.0.2.7" if uri.startswith("/start/") else "")}, (origin, uri))

    def test_a_ticket_that_is_none_is_answered_here_as_an_unknown_one(self):
        for ticket in ("", "x", TICKET + "a", TICKET[:-1], TICKET[:-1] + "A", "20261231-120000-abcdef", TICKET + "/"):
            told = asked(f"/rounds/{ticket}")
            self.assertEqual((told["statusCode"], told["body"]), (404, '{"error": "round"}'), ticket)
            self.assertEqual(told["headers"]["access-control-allow-origin"], {"value": "*"})

    def test_everything_else_is_turned_away_and_readable(self):
        for uri, method, origin in (("/start", "GET", PAGE), ("/start/all", "GET", PAGE), ("/start/off/", "GET", PAGE), ("/", "GET", PAGE), ("/state", "GET", PAGE),
                                    ("/rounds", "GET", PAGE), ("/start/off", "POST", PAGE), ("/start/off", "PUT", PAGE), ("/start/off", "GET", ""),
                                    ("/start/off", "GET", "https://example.org"), ("/start/off", "GET", PAGE + ".example.org"), (f"/rounds/{TICKET}", "GET", "")):
            told = asked(uri, method, origin)
            self.assertEqual((told["statusCode"], told["headers"]["access-control-allow-origin"]), (403, {"value": "*"}), (uri, method, origin))

    def test_the_origins_and_attacks_are_the_arenas(self):
        main = (ROOT / "arena" / "infra" / "main.tf").read_text(encoding="utf-8")
        origins = re.search(r'^  origins = "([^"]+)"$', main, re.M).group(1).split(",")
        self.assertEqual(json.loads(re.search(r"var ORIGINS = (\[[^\]]+\]);", CODE).group(1)), origins)
        common = (ROOT / "arena" / "parts" / "common.py").read_text(encoding="utf-8")
        self.assertEqual(re.search(r"/start\\/\(([a-z|]+)\)", CODE).group(1).split("|"), re.findall(r'"(\w+)"', re.search(r"^ATTACKS = \((.*)\)$", common, re.M).group(1)))

    def test_only_this_distribution_may_call_the_door_and_it_signs(self):
        distribution = ARENA.split('resource "aws_cloudfront_distribution" "arena"')[1].split("\nresource ")[0]
        self.assertRegex(distribution, r"(?m)^  enabled += false$")
        self.assertRegex(distribution, r"is_ipv6_enabled += false")
        self.assertIn("data.aws_lambda_function_url.arena_door.function_url", distribution)
        self.assertNotIn("aws_wafv2", ARENA.replace("wafv2:", ""))
        self.assertIn("aws_cloudfront_origin_access_control.arena.id", distribution)
        self.assertEqual(distribution.count("cache_behavior {"), 1)
        for name, action in (("arena_door", "lambda:InvokeFunctionUrl"), ("arena_door_through", "lambda:InvokeFunction")):
            permission = ARENA.split(f'resource "aws_lambda_permission" "{name}"')[1].split("\nresource ")[0]
            for line in (rf'action += "{action}"', r'function_name += "arena-door"', r'principal += "cloudfront.amazonaws.com"',
                         r"source_arn += aws_cloudfront_distribution.arena.arn"):
                self.assertRegex(permission, line)

    def test_it_fits_what_cloudfront_takes(self):
        self.assertLessEqual(len(CODE.encode()), 10240)


if __name__ == "__main__":
    unittest.main()
