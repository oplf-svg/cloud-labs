"""names.py and daily.py against a pretended internet: Cloudflare's API, two resolvers and the copies. Nothing real is called.
example.com is a name kept for examples (RFC 2606); 192.0.2.0/24 is kept for documentation (RFC 5737).

The first tests are the ones that must fail the look: a name left dangling is the silent failure that the claim is about.
"""

import datetime
import io
import json
import unittest
import urllib.error
import urllib.parse
from contextlib import redirect_stdout
from unittest import mock

import daily
import drill
import names
import zone
from zone import NAMES, RESOLVERS, TYPES, WWW_ASKED

DOMAIN = "example.com"
CF = "d111111abcdef8.cloudfront.net"
SWA = "lively-sea-0a1b2c3d4.azurestaticapps.net"
HOME = NAMES["copies"]["gcp"]["home"]
NOW = datetime.datetime(2026, 12, 7, 15, 0, tzinfo=datetime.timezone.utc)
LONG_AGO = "2026-01-01T00:00:00Z"


def ago(hours):
    """created_on as Cloudflare writes it, so many hours before NOW."""
    return (NOW - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S.123456Z")
FILES = b"0123abcd  index.html\n4567ef01  files.txt\n"


def caa_records():
    return [{"type": "CAA", "name": DOMAIN, "data": {"flags": flags, "tag": tag, "value": value}, "proxied": False}
            for flags, tag, value in sorted(names.wanted_caa())]


def copy(cloud, target, **more):
    entry = NAMES["copies"][cloud]
    return {"type": entry["type"], "name": f"{entry['name']}.{DOMAIN}", "content": target, "proxied": False, "created_on": LONG_AGO} | more


class World:
    """The internet as the looks see it. Every URL asked is kept; one that the world does not know answers nothing."""

    def __init__(self, records=None, pages=2):
        self.records = caa_records() if records is None else records
        self.pages, self.asked = pages, []
        self.http = {f"https://{host}/files.txt": (200, {}, FILES) for host in [f"aws.{DOMAIN}", CF, f"azure.{DOMAIN}", SWA, f"gcp.{DOMAIN}", HOME]}
        self.http[f"https://www.{DOMAIN}{WWW_ASKED}"] = (301, {"location": f"https://{DOMAIN}{WWW_ASKED}"}, b"")
        # (name, type) → (status, AD, [data]). Both resolvers say the same unless a test says otherwise.
        self.dns = {
            (CF, "A"): (0, False, ["192.0.2.1"]),
            (SWA, "A"): (0, False, ["192.0.2.2"]),
            (HOME, "A"): (0, False, ["192.0.2.3"]),
            (DOMAIN, "DS"): (0, True, ["2371 13 2 0123456789ABCDEF"]),
            (DOMAIN, "SOA"): (0, True, ["ns.cloudflare.com. dns.cloudflare.com. 1 10000 2400 604800 1800"]),
            (DOMAIN, "CAA"): (0, True, [f'{f} {t} "{v}"' for f, t, v in sorted(daily.served_caa())]),
        }
        self.only = {}
        self.api_status = 200
        self.routes = []

    def __call__(self, url, headers=None):
        self.asked.append((url, headers or {}))
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        if url.startswith("https://api.cloudflare.com/client/v4/"):
            assert headers["Authorization"] == "Bearer read-token"
            if self.api_status != 200:
                return self.api_status, {}, b'{"success": false}'
            if parts.path.endswith("/zones"):
                return 200, {}, json.dumps({"success": True, "result": [{"id": "zone-1", "name": query["name"], "status": "active"}], "result_info": {"total_pages": 1}}).encode()
            if parts.path.endswith("/load_balancers"):
                return 200, {}, json.dumps({"success": True, "result": [], "result_info": {"total_pages": 1}}).encode()
            if parts.path.endswith("/workers/routes"):
                return 200, {}, json.dumps({"success": True, "result": self.routes, "result_info": {"total_pages": 1}}).encode()
            page, size = int(query["page"]), -(-len(self.records) // self.pages) or 1
            return 200, {}, json.dumps({"success": True, "result": self.records[(page - 1) * size: page * size], "result_info": {"total_pages": self.pages}}).encode()
        for who, base in RESOLVERS.items():
            if url.startswith(base + "?"):
                key = (query["name"], query["type"])
                status, ad, data = self.only.get((who, *key), self.dns.get(key, (3, False, [])))
                answer = [{"name": key[0], "type": TYPES[key[1]], "data": one} for one in data]
                return 200, {}, json.dumps({"Status": status, "AD": ad, **({"Answer": answer} if answer else {})}).encode()
        return self.http.get(url, (None, {}, "no answer"))


def run(module, world, **env):
    out = io.StringIO()
    with redirect_stdout(out):
        code = module.main(env={"DNS_DOMAIN": DOMAIN, "CLOUDFLARE_API_TOKEN": "read-token"} | env, get=world, now=NOW)
    return code, out.getvalue()


ALL = {"aws": CF, "azure": SWA, "gcp": HOME}
HOMES = "{}"


class Dangling(unittest.TestCase):
    """What must make no-dangling-names red."""

    def world(self, *more):
        return World(caa_records() + [copy("aws", CF), copy("azure", SWA), copy("gcp", HOME), *more])

    def test_a_cname_whose_target_is_gone_is_red(self):
        world = self.world()
        world.dns[(CF, "A")] = (3, False, [])
        code, out = run(names, world, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual(code, 1)
        self.assertIn("aws. CNAME: its target is not found by both resolvers", out)

    def test_one_resolver_alone_is_not_enough(self):
        world = self.world()
        world.only[("cloudflare", CF, "A")] = (3, False, [])
        self.assertEqual(run(names, world, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)[0], 1)

    def test_a_name_that_answers_as_someone_else_is_red(self):
        world = self.world()
        world.http[f"https://azure.{DOMAIN}/files.txt"] = (200, {}, b"their page\n")
        code, out = run(names, world, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual(code, 1)
        self.assertIn("azure. CNAME: it serves another /files.txt", out)

    def test_a_name_that_the_cloud_does_not_serve_is_red(self):
        world = self.world()
        world.http[f"https://aws.{DOMAIN}/files.txt"] = (403, {}, b"Bad request")
        code, out = run(names, world, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual(code, 1)
        self.assertIn("aws. CNAME: it answers 403", out)

    def test_a_name_whose_copy_is_gone_is_red(self):
        world = self.world()
        del world.http[f"https://{HOME}/files.txt"]
        code, out = run(names, world, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual(code, 1)
        self.assertIn("gcp. CNAME: the copy does not answer at its cloud's own address", out)

    def test_a_record_made_by_hand_is_red(self):
        code, out = run(names, self.world({"type": "CNAME", "name": f"old.{DOMAIN}", "content": "gone.example.net", "proxied": False}),
                        DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual(code, 1)
        self.assertIn("old. CNAME: not made by the stack", out)

    def test_a_record_that_differs_from_the_stack_is_red(self):
        world = World(caa_records() + [copy("aws", "d999999abcdef9.cloudfront.net")])
        code, out = run(names, world, DNS_COPIES=json.dumps({"aws": CF}))
        self.assertEqual(code, 1)
        self.assertIn("aws. CNAME: not made by the stack", out)
        self.assertIn("aws. CNAME: the stack makes it, but the zone does not have it.", out)

    def test_a_proxied_copy_is_red(self):
        world = World(caa_records() + [copy("aws", CF, proxied=True)])
        code, out = run(names, world, DNS_COPIES=json.dumps({"aws": CF}))
        self.assertEqual(code, 1)
        self.assertIn("aws. CNAME: proxied", out)

    def test_an_address_without_its_home_is_red(self):
        # No copy is an address today; were one, it would need DNS_HOMES.
        with mock.patch.dict(NAMES["copies"], {"gcp": {"name": "gcp", "type": "A", "ends": ""}}):
            code, out = run(names, World(caa_records() + [copy("gcp", "192.0.2.10")]), DNS_COPIES=json.dumps({"gcp": "192.0.2.10"}))
        self.assertEqual(code, 1)
        self.assertIn("DNS_HOMES does not say where the copy of gcp answers", out)

    def test_nothing_read_is_red_not_green(self):
        world = self.world()
        world.api_status = 403
        code, out = run(names, world, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual((code, out.strip()), (1, "no-dangling-names: not checked. Cloudflare's API answered 403."))
        self.assertEqual(run(names, World(), CLOUDFLARE_API_TOKEN="")[0], 1)
        self.assertEqual(run(names, World(), DNS_COPIES="{not json")[0], 1)
        self.assertEqual(run(names, World(), DNS_COPIES=json.dumps({"oracle": "192.0.2.9"}))[0], 1)

    def test_a_resolver_that_says_nothing_is_red(self):
        world = self.world()
        world.dns[(CF, "A")] = None
        world.only[("google", CF, "A")] = (0, False, ["192.0.2.1"])

        def silent(url, headers=None):
            return (500, {}, b"") if url.startswith(RESOLVERS["cloudflare"]) else world(url, headers)

        code, out = run(names, silent, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual(code, 1)
        self.assertIn("not checked. The resolver of cloudflare gave no answer", out)


class Proofs(unittest.TestCase):
    PROOFS = {"_0123abcd.aws": {"type": "CNAME", "content": "_4567EF.example.acm-validations.aws."},
              "_acme-challenge.gcp": {"type": "TXT", "content": "Challenge-Example"}}

    def zone(self):
        return World(caa_records() + [
            {"type": "CNAME", "name": f"_0123abcd.aws.{DOMAIN}", "content": "_4567ef.example.acm-validations.aws", "proxied": False},
            {"type": "TXT", "name": f"_acme-challenge.gcp.{DOMAIN}", "content": '"Challenge-Example"', "proxied": False},
        ])

    def test_declared_proofs_hold(self):
        code, out = run(names, self.zone(), DNS_PROOFS=json.dumps(self.PROOFS))
        self.assertEqual(code, 0, out)

    def test_undeclared_proofs_are_red(self):
        code, out = run(names, self.zone())
        self.assertEqual(code, 1)
        self.assertIn("_0123abcd.aws. CNAME: not made by the stack", out)
        self.assertIn("_acme-challenge.gcp. TXT: not made by the stack", out)

    def test_a_txt_is_compared_as_it_is_written(self):
        proofs = self.PROOFS | {"_acme-challenge.gcp": {"type": "TXT", "content": "challenge-example"}}
        self.assertEqual(run(names, self.zone(), DNS_PROOFS=json.dumps(proofs))[0], 1)

    def test_a_proof_of_another_type_is_not_checked(self):
        code, out = run(names, self.zone(), DNS_PROOFS=json.dumps({"x": {"type": "A", "content": "192.0.2.1"}}))
        self.assertEqual((code, "not checked" in out), (1, True))

    def test_a_proof_at_a_copys_own_name_is_not_checked(self):
        # Firebase once asked for a TXT at the name itself; beside the copy's CNAME that cannot stand.
        for name in ("gcp", "AWS"):
            with self.subTest(name=name):
                code, out = run(names, self.zone(), DNS_PROOFS=json.dumps({name: {"type": "TXT", "content": "hosting-site=example"}}))
                self.assertEqual(code, 1)
                self.assertIn("not checked. DNS_PROOFS puts a proof at a copy's own name", out)


class Holds(unittest.TestCase):
    def test_every_name_of_every_page_is_read_and_holds(self):
        world = World(caa_records() + [copy("aws", CF), copy("azure", SWA), copy("gcp", HOME)], pages=3)
        code, out = run(names, world, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual(code, 0, out)
        self.assertIn("the zone holds 8 CAA, 3 CNAME.", out)
        self.assertNotIn("proving", out)
        self.assertEqual(sum("/dns_records" in url for url, _ in world.asked), 3)
        self.assertTrue(out.endswith("no-dangling-names: holds.\n"))

    def test_only_the_caa_and_no_name_yet_holds(self):
        self.assertEqual(run(names, World())[0], 0)

    def test_the_log_never_names_the_domain_or_the_token(self):
        world = World(caa_records() + [copy("aws", CF), {"type": "TXT", "name": f"x.{DOMAIN}", "content": "v", "proxied": False}])
        world.dns[(CF, "A")] = (3, False, [])
        out = run(names, world, DNS_COPIES=json.dumps({"aws": CF}))[1] + run(daily, world, DNS_COPIES=json.dumps({"aws": CF}))[1]
        self.assertNotIn(DOMAIN, out)
        self.assertNotIn("read-token", out)


class Proving(unittest.TestCase):
    """The one exception: Google's copy, whose CNAME is Firebase's proof, before Firebase serves the name. Narrow and said."""

    def world(self, hours=2, **more):
        world = World(caa_records() + [copy("gcp", HOME, created_on=ago(hours) if hours is not None else None, **more)])
        del world.http[f"https://gcp.{DOMAIN}/files.txt"]
        return world

    def names(self, world, copies=None):
        return run(names, world, DNS_COPIES=json.dumps(copies or {"gcp": HOME}))

    def test_a_new_name_at_its_own_host_is_proving_and_said(self):
        code, out = self.names(self.world())
        self.assertEqual(code, 0, out)
        self.assertIn("gcp. CNAME: proving, not yet the copy (it answers nothing for /files.txt)", out)
        self.assertIn("red from 2026-12-09 13:00 UTC", out)
        self.assertTrue(out.endswith("no-dangling-names: holds, while gcp. CNAME still proves.\n"), out)

    def test_after_the_window_it_is_red(self):
        code, out = self.names(self.world(hours=NAMES["proving_hours"] + 0.01))
        self.assertEqual(code, 1)
        self.assertIn("gcp. CNAME: it answers nothing for /files.txt.", out)
        self.assertNotIn("proving", out)

    def test_a_record_that_does_not_say_when_it_was_made_is_red(self):
        for created in (None, "", "yesterday", "2026-12-07 13:00:00", "2026-12-07T13:00:00+01:00", "2026-13-07T13:00:00Z"):
            with self.subTest(created=created):
                world = World(caa_records() + [copy("gcp", HOME, created_on=created)])
                del world.http[f"https://gcp.{DOMAIN}/files.txt"]
                self.assertEqual(self.names(world)[0], 1)

    def test_a_record_made_in_the_future_is_red(self):
        self.assertEqual(self.names(self.world(hours=-1))[0], 1)
        # A clock a few minutes behind Cloudflare's is not the future.
        self.assertEqual(self.names(self.world(hours=-0.1))[0], 0)

    def test_making_the_record_again_does_not_pass_the_end(self):
        ends = datetime.datetime.fromisoformat(NAMES["proving_ends"].replace("Z", "+00:00"))
        late = ends + datetime.timedelta(hours=1)
        world = World(caa_records() + [copy("gcp", HOME, created_on=(late - datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))])
        del world.http[f"https://gcp.{DOMAIN}/files.txt"]
        out = io.StringIO()
        with redirect_stdout(out):
            code = names.main(env={"DNS_DOMAIN": DOMAIN, "CLOUDFLARE_API_TOKEN": "read-token", "DNS_COPIES": json.dumps({"gcp": HOME})}, get=world, now=late)
        self.assertEqual(code, 1, out.getvalue())
        # A record made just before the end is cut at the end, not 48 hours later.
        soon = ends - datetime.timedelta(hours=2)
        world = World(caa_records() + [copy("gcp", HOME, created_on=(soon - datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))])
        del world.http[f"https://gcp.{DOMAIN}/files.txt"]
        out = io.StringIO()
        with redirect_stdout(out):
            code = names.main(env={"DNS_DOMAIN": DOMAIN, "CLOUDFLARE_API_TOKEN": "read-token", "DNS_COPIES": json.dumps({"gcp": HOME})}, get=world, now=soon)
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn(f"red from {NAMES['proving_ends'][:10]} 00:00 UTC", out.getvalue())

    def test_a_name_that_redirects_is_red_at_once(self):
        for status in (301, 302, 307, 308):
            with self.subTest(status=status):
                world = self.world()
                world.http[f"https://gcp.{DOMAIN}/files.txt"] = (status, {"location": "https://elsewhere.example/"}, b"")
                code, out = self.names(world)
                self.assertEqual(code, 1)
                self.assertNotIn("proving", out)

    def test_a_name_that_answers_with_something_else_is_red_at_once(self):
        world = self.world()
        world.http[f"https://gcp.{DOMAIN}/files.txt"] = (200, {}, b"their page\n")
        code, out = self.names(world)
        self.assertEqual(code, 1)
        self.assertIn("gcp. CNAME: it serves another /files.txt", out)

    def test_a_home_that_does_not_answer_is_red_at_once(self):
        world = self.world()
        del world.http[f"https://{HOME}/files.txt"]
        self.assertIn("the copy does not answer at its cloud's own address", self.names(world)[1])
        self.assertEqual(self.names(world)[0], 1)

    def test_a_home_that_no_resolver_finds_is_red_at_once(self):
        world = self.world()
        world.dns[(HOME, "A")] = (3, False, [])
        code, out = self.names(world)
        self.assertEqual(code, 1)
        self.assertIn("gcp. CNAME: its target is not found by both resolvers", out)

    def test_a_proxied_name_is_red_at_once(self):
        self.assertEqual(self.names(self.world(proxied=True))[0], 1)

    def test_a_copy_without_a_home_never_proves(self):
        world = World(caa_records() + [copy("aws", CF, created_on=ago(1))])
        del world.http[f"https://aws.{DOMAIN}/files.txt"]
        code, out = self.names(world, {"aws": CF})
        self.assertEqual(code, 1)
        self.assertNotIn("proving", out)

    def test_a_copy_declared_elsewhere_than_its_home_is_not_checked(self):
        world = World(caa_records() + [copy("gcp", "other.web.app", created_on=ago(1))])
        world.dns[("other.web.app", "A")] = (0, False, ["192.0.2.4"])
        code, out = self.names(world, {"gcp": "other.web.app"})
        self.assertEqual(code, 1)
        self.assertIn("not checked. DNS_COPIES points the copy of gcp elsewhere", out)

    def test_daily_never_counts_a_record_that_points_elsewhere(self):
        world = World(caa_records() + [copy("gcp", "other.web.app", created_on=ago(1))])
        code, out = run(daily, world, DNS_COPIES=json.dumps({"gcp": HOME}))
        self.assertEqual(code, 1)
        self.assertIn("HSTS: gcp. answers nothing.", out)

    def test_once_it_answers_as_ours_it_is_the_copy(self):
        world = self.world()
        world.http[f"https://gcp.{DOMAIN}/files.txt"] = (200, {}, FILES)
        code, out = self.names(world)
        self.assertEqual(code, 0, out)
        self.assertNotIn("proving", out)
        self.assertTrue(out.endswith("no-dangling-names: holds.\n"))

    def test_daily_says_it_and_stays_green_only_in_the_window(self):
        def daily_world(hours, hsts=None):
            world = self.world(hours=hours)
            world.http[f"https://aws.{DOMAIN}/"] = (200, {"strict-transport-security": "max-age=63072000"}, b"")
            if hsts is not None:
                world.http[f"https://gcp.{DOMAIN}/"] = (200, {"strict-transport-security": hsts}, b"")
            return world

        copies = json.dumps({"aws": CF, "gcp": HOME})
        code, out = run(daily, daily_world(2), DNS_COPIES=copies)
        self.assertEqual(code, 0, out)
        self.assertIn("HSTS: gcp. is proving and answers nothing yet; red from 2026-12-09 13:00 UTC", out)
        self.assertEqual(run(daily, daily_world(NAMES["proving_hours"] + 1), DNS_COPIES=copies)[0], 1)
        # Without the token that reads the zone, nothing can say since when, so nothing is proving.
        self.assertEqual(run(daily, daily_world(2), DNS_COPIES=copies, CLOUDFLARE_API_TOKEN="")[0], 1)
        # A name that answers is held to HSTS at once.
        self.assertEqual(run(daily, daily_world(2, hsts="max-age=60"), DNS_COPIES=copies)[0], 1)
        # A proxied record is never proving, nor is a redirect.
        proxied = daily_world(2)
        proxied.records[-1]["proxied"] = True
        self.assertEqual(run(daily, proxied, DNS_COPIES=copies)[0], 1)
        moved = daily_world(2)
        moved.http[f"https://gcp.{DOMAIN}/"] = (301, {"location": "https://elsewhere.example/"}, b"")
        self.assertEqual(run(daily, moved, DNS_COPIES=copies)[0], 1)
        # A copy declared somewhere other than its home is not proving, whatever the zone holds.
        self.assertEqual(run(daily, daily_world(2), DNS_COPIES=json.dumps({"aws": CF, "gcp": "other.web.app"}))[0], 1)


class Daily(unittest.TestCase):
    def world(self):
        world = World()
        for host in ("aws", "azure", "gcp"):
            world.http[f"https://{host}.{DOMAIN}/"] = (200, {"strict-transport-security": "max-age=63072000; includeSubDomains"}, b"")
        return world

    def test_it_holds(self):
        code, out = run(daily, self.world(), DNS_COPIES=json.dumps(ALL))
        self.assertEqual(code, 0, out)

    def test_no_ds_at_the_registry_is_red(self):
        world = self.world()
        world.dns[(DOMAIN, "DS")] = (0, False, [])
        code, out = run(daily, world, DNS_COPIES=json.dumps(ALL))
        self.assertEqual(code, 1)
        self.assertIn("DNSSEC: the resolver of google finds no DS record", out)

    def test_answers_that_are_not_validated_are_red(self):
        world = self.world()
        world.only[("cloudflare", DOMAIN, "SOA")] = (0, False, ["ns. dns. 1 1 1 1 1"])
        code, out = run(daily, world, DNS_COPIES=json.dumps(ALL))
        self.assertEqual(code, 1)
        self.assertIn("DNSSEC: the resolver of cloudflare does not validate", out)

    def test_one_ca_more_is_red(self):
        world = self.world()
        status, ad, data = world.dns[(DOMAIN, "CAA")]
        world.dns[(DOMAIN, "CAA")] = (status, ad, [*data, '0 issue "ca.example"'])
        code, out = run(daily, world, DNS_COPIES=json.dumps(ALL))
        self.assertEqual(code, 1)
        self.assertIn("finds 1 record(s) more and 0 fewer", out)

    def test_no_wildcard_rule_missing_is_red(self):
        world = self.world()
        status, ad, data = world.dns[(DOMAIN, "CAA")]
        world.dns[(DOMAIN, "CAA")] = (status, ad, [one for one in data if "issuewild" not in one])
        self.assertEqual(run(daily, world, DNS_COPIES=json.dumps(ALL))[0], 1)

    def test_caa_in_the_generic_form_is_read(self):
        world = self.world()
        # 0 issue "pki.goog" and the rest in RFC 3597's form, as some resolvers give it.
        generic = []
        for flags, tag, value in sorted(daily.served_caa()):
            raw = bytes([flags, len(tag)]) + tag.encode() + value.encode()
            generic.append(f"\\# {len(raw)} {raw.hex()}")
        world.only[("cloudflare", DOMAIN, "CAA")] = (0, True, generic)
        self.assertEqual(run(daily, world, DNS_COPIES=json.dumps(ALL))[0], 0)

    def test_hsts_too_short_or_missing_is_red(self):
        world = self.world()
        world.http[f"https://aws.{DOMAIN}/"] = (200, {"strict-transport-security": "max-age=86400"}, b"")
        world.http[f"https://gcp.{DOMAIN}/"] = (200, {}, b"")
        code, out = run(daily, world, DNS_COPIES=json.dumps(ALL))
        self.assertEqual(code, 1)
        self.assertIn("HSTS: aws. does not ask browsers", out)
        self.assertIn("HSTS: gcp. does not ask browsers", out)

    def test_a_name_that_does_not_answer_is_red(self):
        world = self.world()
        del world.http[f"https://azure.{DOMAIN}/"]
        self.assertIn("HSTS: azure. answers nothing.", run(daily, world, DNS_COPIES=json.dumps(ALL))[1])

    def test_no_copy_yet_is_red_not_green(self):
        code, out = run(daily, self.world())
        self.assertEqual(code, 1)
        self.assertIn("HSTS: no copy has a name yet, so nothing was checked.", out)


def apex(target, proxied=True):
    return {"type": "CNAME", "name": DOMAIN, "content": target, "proxied": proxied, "created_on": LONG_AGO}


def says(cloud, **more):
    return {NAMES["front"]["copy_header"]: cloud} | more


def www(content="100::", proxied=True, kind="AAAA"):
    return {"type": kind, "name": f"www.{DOMAIN}", "content": content, "proxied": proxied, "created_on": LONG_AGO}


BOTH = {"aws": CF, "azure": SWA}
WORKER = [{"id": "route-1", "pattern": f"{DOMAIN}/*", "script": "front-door-azure"}]
HSTS = {"strict-transport-security": "max-age=63072000"}


def balancer(taken):
    return mock.patch.dict(NAMES["front"], {"balancer": taken})


class FrontDoor(unittest.TestCase):
    """The apex, proxied: to AWS by its record, to Azure by the Worker, each said by the copy that answered."""

    def setUp(self):
        patch = balancer(False)
        patch.start()
        self.addCleanup(patch.stop)

    def world(self, *more, served="aws", routes=(), with_www=True):
        world = World(caa_records() + [copy("aws", CF), copy("azure", SWA), *more, *([www()] if with_www else [])])
        world.http[f"https://{DOMAIN}/files.txt"] = (200, says(served, **{"cf-cache-status": "BYPASS"}) if served else {}, FILES)
        world.routes = list(routes)
        return world

    def names(self, world, front="aws", copies=BOTH):
        return run(names, world, DNS_COPIES=json.dumps(copies), DNS_FRONT=front)

    def test_the_front_door_holds(self):
        code, out = self.names(self.world(apex(CF)))
        self.assertEqual(code, 0, out)
        self.assertIn("holds.", out)

    def test_azure_holds_through_the_worker(self):
        code, out = self.names(self.world(apex(CF), served="azure", routes=WORKER), front="azure")
        self.assertEqual(code, 0, out)

    def test_azure_without_its_worker_route_is_red(self):
        code, out = self.names(self.world(apex(CF), served="azure"), front="azure")
        self.assertEqual(code, 1)
        self.assertIn("Worker: the zone has 0 Worker route(s) where the stack makes 1, the apex to the Worker front-door-azure.", out)

    def test_google_holds_through_its_worker_and_not_azures(self):
        world = World(caa_records() + [copy("aws", CF), copy("azure", SWA), copy("gcp", HOME), apex(CF), www()])
        world.http[f"https://{DOMAIN}/files.txt"] = (200, says("gcp"), FILES)
        world.routes = [{"pattern": f"{DOMAIN}/*", "script": "front-door-gcp"}]
        code, out = run(names, world, DNS_COPIES=json.dumps(ALL), DNS_FRONT="gcp")
        self.assertEqual(code, 0, out)
        world.routes = WORKER
        self.assertIn("Worker: the zone has 1 Worker route(s) where the stack makes 1", run(names, world, DNS_COPIES=json.dumps(ALL), DNS_FRONT="gcp")[1])

    def test_a_worker_route_left_behind_or_of_another_script_is_red(self):
        for routes in (WORKER, [{"pattern": f"{DOMAIN}/*", "script": "someone-else"}], [{"pattern": f"aws.{DOMAIN}/*", "script": "front-door-azure"}]):
            with self.subTest(routes=routes):
                code, out = self.names(self.world(apex(CF), routes=routes))
                self.assertEqual(code, 1)
                self.assertIn("Worker: the zone has 1 Worker route(s) where the stack makes 0.", out)
        code, out = self.names(self.world(apex(CF), served="azure", routes=[{"pattern": f"{DOMAIN}/*", "script": "other"}]), front="azure")
        self.assertIn("Worker: the zone has 1 Worker route(s) where the stack makes 1", out)

    def test_an_answer_from_the_other_copy_or_without_saying_is_red(self):
        for served, why in (("azure", "it was answered by the copy on azure, not by the front (aws)"), (None, f"does not say which copy answered ({NAMES['front']['copy_header']})")):
            with self.subTest(served=served):
                code, out = self.names(self.world(apex(CF), served=served))
                self.assertEqual(code, 1)
                self.assertIn(why, out)

    def test_an_answer_from_cloudflares_cache_never_says_which_copy(self):
        world = self.world(apex(CF))
        world.http[f"https://{DOMAIN}/files.txt"] = (200, says("aws", **{"cf-cache-status": "HIT"}), FILES)
        code, out = self.names(world)
        self.assertEqual(code, 1)
        self.assertIn("or came from Cloudflare's cache", out)

    def test_an_apex_that_is_not_proxied_is_red(self):
        code, out = self.names(self.world(apex(CF, proxied=False)))
        self.assertEqual(code, 1)
        self.assertIn("@ CNAME: not proxied", out)

    def test_an_apex_at_azures_own_host_is_red(self):
        code, out = self.names(self.world(apex(SWA), served="azure", routes=WORKER), front="azure")
        self.assertEqual(code, 1)
        self.assertIn("@ CNAME: not made by the stack", out)
        self.assertIn("@ CNAME: the stack makes it, but the zone does not have it.", out)

    def test_an_apex_without_a_front_is_red(self):
        code, out = self.names(self.world(apex(CF), with_www=False), front="")
        self.assertEqual(code, 1)
        self.assertIn("@ CNAME: not made by the stack", out)

    def test_a_front_without_its_record_is_red(self):
        code, out = self.names(self.world())
        self.assertEqual(code, 1)
        self.assertIn("@ CNAME: the stack makes it, but the zone does not have it.", out)

    def test_a_challenge_is_red_never_green(self):
        world = self.world(apex(CF))
        world.http[f"https://{DOMAIN}/files.txt"] = (403, {"cf-mitigated": "challenge"}, b"<html>")
        code, out = self.names(world)
        self.assertEqual(code, 1)
        self.assertIn("Cloudflare challenged the look (Bot Fight Mode)", out)

    def test_an_apex_that_serves_something_else_is_red(self):
        world = self.world(apex(CF))
        world.http[f"https://{DOMAIN}/files.txt"] = (200, says("aws"), b"someone else's files")
        code, out = self.names(world)
        self.assertEqual(code, 1)
        self.assertIn("@ CNAME: it serves another /files.txt than the front copy (aws)", out)

    def test_an_apex_that_does_not_answer_is_red(self):
        world = self.world(apex(CF))
        world.http[f"https://{DOMAIN}/files.txt"] = (525, {}, b"")
        self.assertIn("@ CNAME: it answers 525 for /files.txt.", self.names(world)[1])

    def test_a_cloud_not_ours_or_a_copy_without_a_name_is_never_the_front(self):
        for front, copies in (("gcp", BOTH), ("azure", {"aws": CF}), ("oracle", BOTH), ("azure", {"azure": SWA})):
            with self.subTest(front=front, copies=copies):
                code, out = self.names(self.world(apex(CF)), front=front, copies=copies)
                self.assertEqual(code, 1)
                self.assertIn("not checked. ", out)

    def daily(self, front="aws", caa_front=True):
        world = self.world(apex(CF))
        for host in ("aws", "azure"):
            world.http[f"https://{host}.{DOMAIN}/"] = (200, HSTS, b"")
        world.http[f"https://{DOMAIN}/"] = (200, HSTS, b"")
        world.dns[(DOMAIN, "CAA")] = (0, True, [f'{f} {t} "{v}"' for f, t, v in sorted(daily.served_caa(front if caa_front else None))])
        return world, run(daily, world, DNS_COPIES=json.dumps(BOTH), DNS_FRONT=front)

    def test_daily_holds_with_the_front_door(self):
        _, (code, out) = self.daily()
        self.assertEqual(code, 0, out)
        self.assertIn("the front door and www hold.", out)

    def test_daily_without_a_front_says_there_is_none_and_expects_only_our_caa(self):
        world, (code, out) = self.daily(front="")
        self.assertEqual(code, 0, out)
        self.assertIn("DNSSEC, CAA and HSTS (there is no front door) hold.", out)
        world.dns[(DOMAIN, "CAA")] = (0, True, [f'{f} {t} "{v}"' for f, t, v in sorted(daily.served_caa("aws"))])
        code, out = run(daily, world, DNS_COPIES=json.dumps(BOTH))
        self.assertEqual(code, 1)
        self.assertIn("finds 9 record(s) more and 2 fewer", out)

    def test_daily_is_red_on_one_ca_more_with_a_front_door(self):
        world, (code, out) = self.daily()
        self.assertEqual(code, 0, out)
        status, ad, data = world.dns[(DOMAIN, "CAA")]
        world.dns[(DOMAIN, "CAA")] = (status, ad, [*data, '0 issue "sectigo.com"'])
        code, out = run(daily, world, DNS_COPIES=json.dumps(BOTH), DNS_FRONT="aws")
        self.assertEqual(code, 1)
        self.assertIn("finds 1 record(s) more and 0 fewer", out)

    def test_daily_is_red_when_cloudflares_caa_is_missing(self):
        _, (code, out) = self.daily(caa_front=False)
        self.assertEqual(code, 1)
        self.assertIn("finds 2 record(s) more and 9 fewer", out)

    def test_daily_is_red_on_a_challenge_a_redirect_or_short_hsts(self):
        world, _ = self.daily()
        for answer, why in (((503, {"cf-mitigated": "challenge"}, b""), "front door: Cloudflare challenged the look"),
                            ((301, HSTS | {"location": "https://example.org/"}, b""), "front door: @ answers 301."),
                            ((200, {"strict-transport-security": "max-age=600"}, b""), "HSTS: @ does not ask browsers")):
            with self.subTest(why=why):
                world.http[f"https://{DOMAIN}/"] = answer
                code, out = run(daily, world, DNS_COPIES=json.dumps(BOTH), DNS_FRONT="aws")
                self.assertEqual(code, 1)
                self.assertIn(why, out)


class Www(unittest.TestCase):
    """www sends everyone to the apex, for good, and only while there is a front door."""

    def setUp(self):
        patch = balancer(False)
        patch.start()
        self.addCleanup(patch.stop)

    def world(self, *records, answer=None):
        world = FrontDoor().world(apex(CF), *records, with_www=False)
        for host in ("aws", "azure"):
            world.http[f"https://{host}.{DOMAIN}/"] = (200, HSTS, b"")
        world.http[f"https://{DOMAIN}/"] = (200, HSTS, b"")
        world.dns[(DOMAIN, "CAA")] = (0, True, [f'{f} {t} "{v}"' for f, t, v in sorted(daily.served_caa("aws"))])
        if answer:
            world.http[f"https://www.{DOMAIN}{WWW_ASKED}"] = answer
        return world

    def both(self, world, front="aws"):
        return [run(look, world, DNS_COPIES=json.dumps(BOTH), DNS_FRONT=front) for look in (names, daily)]

    def test_the_redirect_holds_in_both_looks(self):
        for code, out in self.both(self.world(www())):
            self.assertEqual(code, 0, out)

    def test_a_missing_record_is_red(self):
        code, out = run(names, self.world(), DNS_COPIES=json.dumps(BOTH), DNS_FRONT="aws")
        self.assertEqual(code, 1)
        self.assertIn("www. AAAA: the stack makes it, but the zone does not have it.", out)

    def test_a_name_that_does_not_answer_is_red_in_both_looks(self):
        world = self.world(www())
        del world.http[f"https://www.{DOMAIN}{WWW_ASKED}"]
        for code, out in self.both(world):
            self.assertEqual(code, 1, out)
            self.assertIn("it answers nothing, not the permanent redirect (301)", out)

    def test_a_record_that_points_elsewhere_is_red(self):
        for record in (www("2001:db8::1"), www("elsewhere.example.net", kind="CNAME")):
            with self.subTest(record=record["content"]):
                code, out = run(names, self.world(record), DNS_COPIES=json.dumps(BOTH), DNS_FRONT="aws")
                self.assertEqual(code, 1)
                self.assertIn(f"www. {record['type']}: not made by the stack", out)

    def test_a_record_that_is_not_proxied_is_red(self):
        code, out = run(names, self.world(www(proxied=False)), DNS_COPIES=json.dumps(BOTH), DNS_FRONT="aws")
        self.assertEqual(code, 1)
        self.assertIn("www. AAAA: not proxied", out)

    def test_a_redirect_elsewhere_or_not_for_good_is_red_in_both_looks(self):
        good = f"https://{DOMAIN}{WWW_ASKED}"
        wrong = [
            (301, "https://elsewhere.example" + WWW_ASKED),
            (301, f"https://{DOMAIN}.elsewhere.example{WWW_ASKED}"),
            (301, f"http://{DOMAIN}{WWW_ASKED}"),
            (301, f"https://{DOMAIN}/"),
            (301, f"https://{DOMAIN}{WWW_ASKED.split('?')[0]}"),
            (301, None),
            (302, good),
            (200, None),
        ]
        for status, location in wrong:
            with self.subTest(status=status, location=location):
                for code, out in self.both(self.world(www(), answer=(status, {"location": location} if location else {}, b""))):
                    self.assertEqual(code, 1, out)
                    self.assertRegex(out, r"www\.?: it (answers|does not redirect)")
                    self.assertNotIn(DOMAIN, out)

    def test_without_a_front_a_record_at_www_is_red_and_the_redirect_is_not_asked(self):
        world = World(caa_records() + [www()])
        code, out = run(names, world, DNS_COPIES="{}")
        self.assertEqual(code, 1)
        self.assertIn("www. AAAA: not made by the stack", out)
        self.assertFalse(any(url.startswith(f"https://www.{DOMAIN}") for url, _ in world.asked))

    def test_a_proof_at_www_is_not_checked(self):
        code, out = run(names, World(), DNS_PROOFS=json.dumps({"www": {"type": "TXT", "content": "x"}}))
        self.assertEqual(code, 1)
        self.assertIn("not checked. DNS_PROOFS puts a proof at www", out)


class Balancer(unittest.TestCase):
    """The pools' health, once names.json takes the balancer."""

    def world(self, healthy=(True, True, True), pools=("aws", "azure", "gcp")):
        world = World()
        for host in ("aws", "azure", "gcp"):
            world.http[f"https://{host}.{DOMAIN}/"] = (200, HSTS, b"")
        world.http[f"https://{DOMAIN}/"] = (200, HSTS, b"")
        world.dns[(DOMAIN, "CAA")] = (0, True, [f'{f} {t} "{v}"' for f, t, v in sorted(daily.served_caa("aws"))])
        api = "https://api.cloudflare.com/client/v4/accounts/acct-1/load_balancers/pools"
        listing = [{"id": f"pool-{cloud}", "name": f"front-{cloud}"} for cloud in pools]
        world.http[f"{api}?per_page=100&page=1"] = (200, {}, json.dumps({"success": True, "result": listing, "result_info": {"total_pages": 1}}).encode())
        for cloud, ok in zip(("aws", "azure", "gcp"), healthy):
            world.http[f"{api}/pool-{cloud}/health"] = (200, {}, json.dumps({"success": True, "result": {"pop_health": {"WEU": {"healthy": ok}}}}).encode())
        return world

    def daily(self, world, token="read-token"):
        original = World.__call__

        def call(world_self, url, headers=None):
            if url.startswith("https://api.cloudflare.com/client/v4/accounts/"):
                world_self.asked.append((url, headers or {}))
                return world_self.http.get(url, (None, {}, "no answer"))
            status, headers_, body = original(world_self, url, headers)
            if url.startswith("https://api.cloudflare.com/client/v4/zones?"):
                data = json.loads(body)
                data["result"][0]["account"] = {"id": "acct-1"}
                body = json.dumps(data).encode()
            return status, headers_, body

        with mock.patch.dict(NAMES["front"], {"balancer": True}), mock.patch.object(World, "__call__", call):
            return run(daily, world, DNS_COPIES=json.dumps(ALL), DNS_FRONT="aws", CLOUDFLARE_API_TOKEN=token)

    def test_healthy_pools_hold(self):
        code, out = self.daily(self.world())
        self.assertEqual(code, 0, out)

    def test_an_unhealthy_pool_is_red(self):
        code, out = self.daily(self.world(healthy=(True, False, True)))
        self.assertEqual(code, 1)
        self.assertIn("the pool front-azure is not healthy", out)

    def test_a_missing_pool_is_red(self):
        code, out = self.daily(self.world(pools=("aws", "gcp")))
        self.assertEqual(code, 1)
        self.assertIn("there is no pool front-azure.", out)

    def test_without_the_token_the_pools_are_red_not_green(self):
        code, out = self.daily(self.world(), token="")
        self.assertEqual(code, 1)
        self.assertIn("pools' health cannot be read", out)

    def zone_world(self, *found, front="azure", disabled=(), served="azure"):
        """The apex's front door with the balancer, as names.py sees it: the zone's balancers and the account's pools."""
        world = FrontDoor.world(FrontDoor(), apex(CF), copy("gcp", HOME), served=served)
        base = "https://api.cloudflare.com/client/v4"
        listing = [{"id": f"pool-{cloud}", "name": f"front-{cloud}", "enabled": cloud not in disabled} for cloud in ("aws", "azure", "gcp")]
        world.balancers = list(found) if found else [self.made(front)]
        original = world.__class__.__call__

        def call(url, headers=None):
            def said(result):
                return 200, {}, json.dumps({"success": True, "result": result, "result_info": {"total_pages": 1}}).encode()

            if url.startswith(f"{base}/zones?"):
                return said([{"id": "zone-1", "name": DOMAIN, "status": "active", "account": {"id": "acct-1"}}])
            if url.startswith(f"{base}/zones/zone-1/load_balancers?"):
                return said(world.balancers)
            if url.startswith(f"{base}/accounts/acct-1/load_balancers/pools?"):
                return said(listing)
            return original(world, url, headers)

        return world, call

    def made(self, front="azure", **more):
        order = [front] + [cloud for cloud in ("aws", "azure", "gcp") if cloud != front]
        return {"name": DOMAIN, "enabled": True, "proxied": True, "default_pools": [f"pool-{cloud}" for cloud in order], "fallback_pool": "pool-aws"} | more

    def looked(self, call, front="azure", copies=ALL):
        with balancer(True):
            return run(names, call, DNS_COPIES=json.dumps(copies), DNS_FRONT=front)

    def test_a_balancer_that_is_gone_off_or_changed_is_red(self):
        for found, why in (
            ([], "the zone has 0 load balancer(s) where the stack makes 1"),
            ([self.made(), self.made(name=f"flip-test.{DOMAIN}")], "the zone has 2 load balancer(s)"),
            ([self.made(name=f"other.{DOMAIN}")], "is not the apex's"),
            ([self.made(enabled=False)], "off or not proxied"),
            ([self.made(proxied=False)], "off or not proxied"),
            ([self.made("aws")], "not the stack's in order, azure first"),
            ([self.made(default_pools=["pool-azure"])], "not the stack's in order"),
            ([self.made(fallback_pool="pool-azure")], "fallback is not the pool of the copy that answers for the apex"),
        ):
            with self.subTest(why=why):
                world, call = self.zone_world(*(found or [{}]))
                world.balancers = found
                code, out = self.looked(call)
                self.assertEqual(code, 1, out)
                self.assertIn(why, out)
                self.assertNotIn(DOMAIN, out)

    def test_another_copy_answering_is_red_though_the_balancer_is_as_the_stack_makes_it(self):
        _, call = self.zone_world(served="aws")
        code, out = self.looked(call)
        self.assertEqual(code, 1, out)
        self.assertIn("it was answered by the copy on aws, not by the front (azure)", out)

    def test_a_pool_turned_off_is_red(self):
        _, call = self.zone_world(disabled=("aws",))
        self.assertIn("balancer: a pool of the load balancer is off.", self.looked(call)[1])

    def test_without_a_front_a_balancer_left_behind_is_red(self):
        world, call = self.zone_world()
        world.records = caa_records()
        with balancer(True):
            code, out = run(names, call, DNS_COPIES="{}")
        self.assertIn("balancer: the zone has 1 load balancer(s) where the stack makes 0.", out)
        self.assertEqual(code, 1)

    def test_until_names_json_takes_it_no_balancer_is_asked_about(self):
        world = FrontDoor.world(FrontDoor(), apex(CF))
        with balancer(False):
            self.assertEqual(run(names, world, DNS_COPIES=json.dumps(BOTH), DNS_FRONT="aws")[0], 0)
        self.assertFalse(any("load_balancers" in url for url, _ in world.asked))

    def test_daily_without_a_front_asks_for_no_pool(self):
        world = self.world()
        world.dns[(DOMAIN, "CAA")] = (0, True, [f'{f} {t} "{v}"' for f, t, v in sorted(daily.served_caa())])
        with balancer(True):
            code, out = run(daily, world, DNS_COPIES=json.dumps(ALL))
        self.assertEqual(code, 0, out)

    def test_with_the_balancer_the_front_copy_answers_and_no_worker_has_a_route(self):
        world, call = self.zone_world()
        with balancer(True):
            code, out = run(names, call, DNS_COPIES=json.dumps(ALL), DNS_FRONT="azure")
            self.assertEqual(code, 0, out)
            world.routes = WORKER
            self.assertIn("Worker: the zone has 1 Worker route(s) where the stack makes 0.", run(names, call, DNS_COPIES=json.dumps(ALL), DNS_FRONT="azure")[1])
            self.assertIn("every cloud of front.clouds", run(names, call, DNS_COPIES=json.dumps(BOTH), DNS_FRONT="aws")[1])


class Drill(unittest.TestCase):
    """The timed drill of the manual flip."""

    def run_drill(self, answers, target="aws", minutes=1):
        clock = iter(range(0, 10_000, 5))
        out = io.StringIO()
        seq = iter(answers)
        last = [answers[-1]]

        def get(url, headers=None):
            if url == f"https://{DOMAIN}/files.txt":
                last[0] = next(seq, last[0])
                return last[0]
            return (200, {}, FILES) if url == f"https://{target}.{DOMAIN}/files.txt" else (None, {}, "")

        with redirect_stdout(out):
            code = drill.drill(target, DOMAIN, get, clock=lambda: next(clock), sleep=lambda s: None, minutes=minutes)
        return code, out.getvalue()

    def test_it_stops_after_three_answers_in_a_row_from_the_target(self):
        other, ours = (200, says("azure"), FILES), (200, says("aws"), FILES)
        code, out = self.run_drill([other, other, ours, other, ours, ours, ours])
        self.assertEqual(code, 0, out)
        self.assertIn("drill: the apex answers from aws,", out)

    def test_azure_is_timed_too(self):
        code, out = self.run_drill([(200, says("aws"), FILES)] * 3 + [(200, says("azure"), FILES)] * 3, target="azure")
        self.assertEqual(code, 0, out)

    def test_another_files_txt_never_counts(self):
        code, out = self.run_drill([(200, says("aws"), b"other build")])
        self.assertEqual(code, 1)
        self.assertIn("did not answer from aws within 1 minutes", out)

    def test_answers_from_cloudflares_cache_or_without_saying_never_count(self):
        for answer in ((200, says("aws", **{"cf-cache-status": "HIT"}), FILES), (200, {}, FILES)):
            with self.subTest(answer=answer[1]):
                self.assertEqual(self.run_drill([answer])[0], 1)

    def test_two_in_a_row_are_not_enough(self):
        ours, other = (200, says("aws"), FILES), (200, says("azure"), FILES)
        code, out = self.run_drill([ours, ours, other] * 40)
        self.assertEqual(code, 1, out)

    def test_a_cloud_that_is_no_front_is_refused(self):
        code, out = self.run_drill([(200, says("gcp"), FILES)], target="oracle")
        self.assertEqual(code, 1)
        self.assertIn("not one of names.json's front.clouds", out)


class Agreement(unittest.TestCase):
    def test_the_looks_and_the_stack_have_the_same_domain(self):
        with open(names.__file__.rsplit("/", 2)[0] + "/infra/variables.tf", encoding="utf-8") as file:
            self.assertIn(f'  default     = "{NAMES["domain"]}"\n', file.read())

    def test_without_dns_domain_the_look_asks_about_the_owners_domain(self):
        world = World()
        out = io.StringIO()
        with redirect_stdout(out):
            names.main(env={"CLOUDFLARE_API_TOKEN": "read-token"}, get=world)
        self.assertIn(f"/zones?name={NAMES['domain']}&", world.asked[0][0])

    def test_the_looks_expect_what_the_stack_makes(self):
        # The stack reads the same names.json; its test lists the same seven CAs (dns/infra/tests/dns.tftest.hcl).
        test = (names.__file__.rsplit("/", 2)[0] + "/infra/tests/dns.tftest.hcl")
        with open(test, encoding="utf-8") as file:
            text = file.read()
        for ca in {ca for cas in NAMES["caa"].values() for ca in cas}:
            self.assertIn(f'"{ca}"', text)
        self.assertIn(f'gcp   = "{HOME}"', text)

    def test_the_front_door_is_its_three_copies_and_the_rate_is_the_free_plans(self):
        self.assertEqual((NAMES["front"]["rate"]["period"], NAMES["front"]["rate"]["timeout"]), (10, 10))
        self.assertIs(NAMES["front"]["balancer"], True, "The owner subscribed: only a reviewed change gives the balancer back.")
        self.assertEqual(NAMES["front"]["apex"], ["aws"], "Azure cannot keep a certificate for the apex behind Cloudflare.")
        self.assertEqual(NAMES["front"]["own_name"], {"azure": "azure", "gcp": "gcp"})
        self.assertEqual(NAMES["front"]["clouds"], ["aws", "azure", "gcp"])
        self.assertIs(NAMES["front"]["bot_fight_mode"], False, "No Bot Fight Mode on the apex: it sets a cookie.")

    def test_www_is_a_permanent_redirect_at_an_address_that_leads_nowhere(self):
        self.assertEqual(NAMES["www"], {"name": "www", "content": "100::", "status": 301})

    def test_the_daily_look_expects_cloudflares_caa_as_it_serves_them(self):
        # As the domain's own name servers and both resolvers answered on 28 December 2026, all of it.
        issue = {"amazon.com", "amazonaws.com", "amazontrust.com", "awstrust.com"}
        both = {"comodoca.com", "digicert.com; cansignhttpexchanges=yes", "letsencrypt.org", "pki.goog; cansignhttpexchanges=yes", "ssl.com"}
        self.assertEqual(
            daily.served_caa("aws"),
            {(0, "issue", ca) for ca in issue | both} | {(0, "issuewild", ca) for ca in both | {";"}},
        )
        self.assertEqual(daily.served_caa(None), names.wanted_caa(), "Without a front door, Universal SSL is off and only ours stand.")
        self.assertNotIn((0, "issuewild", "ssl.com"), names.wanted_caa(), "The stack makes none of Cloudflare's own.")

    def test_the_proving_window_is_short_and_only_for_a_home(self):
        self.assertTrue(0 < NAMES["proving_hours"] <= 72)
        self.assertRegex(NAMES["proving_ends"], r"^2026-12-\d\dT00:00:00Z$")
        homes = {cloud: copy["home"] for cloud, copy in NAMES["copies"].items() if "home" in copy}
        self.assertEqual(homes, {"gcp": "oplf-cloud-labs.web.app"})
        self.assertTrue(all(copy["type"] == "CNAME" for copy in NAMES["copies"].values()))
        for cloud, home in homes.items():
            self.assertTrue(home.endswith(NAMES["copies"][cloud]["ends"]))


class Patient(unittest.TestCase):
    def get(self, *said):
        said, self.waits, self.asked = list(said), [], 0
        outer = self

        class Opener:
            def open(self, request, timeout):
                outer.asked += 1
                answer = said.pop(0) if len(said) > 1 else said[0]
                if isinstance(answer, int) and answer >= 300:
                    raise urllib.error.HTTPError(request.full_url, answer, "words", {}, io.BytesIO(b""))
                if isinstance(answer, Exception):
                    raise answer
                reply = io.BytesIO(b"words")
                reply.status, reply.headers = answer, {}
                return reply

        with mock.patch.object(zone, "PATIENCE", zone.patient.Patience(sleep=self.waits.append)), mock.patch("urllib.request.build_opener", lambda *a: Opener()):
            return zone.fetch("https://aws.example.com/")[0]

    def test_one_bad_answer_passes(self):
        for bad in (502, 429, TimeoutError()):
            self.assertEqual((self.get(bad, 200), self.asked), (200, 2))

    def test_lasting_ones_come_back_within_the_budget_and_a_refusal_is_asked_once(self):
        for bad, status in ((502, 502), (OSError(), None)):
            self.assertEqual(self.get(bad), status)
            self.assertLessEqual(sum(self.waits), 60)
        for code in (403, 404):
            self.assertEqual((self.get(code), self.asked), (code, 1))


if __name__ == "__main__":
    unittest.main()
