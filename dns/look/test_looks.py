"""names.py and daily.py against a pretended internet: Cloudflare's API, two resolvers and the copies. Nothing real is called.
example.com is a name kept for examples (RFC 2606); 192.0.2.0/24 is kept for documentation (RFC 5737).

The first tests are the ones that must fail the look: a name left dangling is the silent failure that the claim is about.
"""

import io
import json
import unittest
import urllib.parse
from contextlib import redirect_stdout

import daily
import names
from zone import NAMES, RESOLVERS, TYPES

DOMAIN = "example.com"
CF = "d111111abcdef8.cloudfront.net"
SWA = "lively-sea-0a1b2c3d4.azurestaticapps.net"
FIREBASE = "192.0.2.10"
HOME = "example-site.web.app"
FILES = b"0123abcd  index.html\n4567ef01  files.txt\n"


def caa_records():
    return [{"type": "CAA", "name": DOMAIN, "data": {"flags": flags, "tag": tag, "value": value}, "proxied": False}
            for flags, tag, value in sorted(names.wanted_caa())]


def copy(cloud, target, **more):
    entry = NAMES["copies"][cloud]
    return {"type": entry["type"], "name": f"{entry['name']}.{DOMAIN}", "content": target, "proxied": False} | more


class World:
    """The internet as the looks see it. Every URL asked is kept; one that the world does not know answers nothing."""

    def __init__(self, records=None, pages=2):
        self.records = caa_records() if records is None else records
        self.pages, self.asked = pages, []
        self.http = {f"https://{host}/files.txt": (200, {}, FILES) for host in [f"aws.{DOMAIN}", CF, f"azure.{DOMAIN}", SWA, f"gcp.{DOMAIN}", HOME]}
        # (name, type) → (status, AD, [data]). Both resolvers say the same unless a test says otherwise.
        self.dns = {
            (CF, "A"): (0, False, ["192.0.2.1"]),
            (SWA, "A"): (0, False, ["192.0.2.2"]),
            (DOMAIN, "DS"): (0, True, ["2371 13 2 0123456789ABCDEF"]),
            (DOMAIN, "SOA"): (0, True, ["ns.cloudflare.com. dns.cloudflare.com. 1 10000 2400 604800 1800"]),
            (DOMAIN, "CAA"): (0, True, [f'{f} {t} "{v}"' for f, t, v in sorted(names.wanted_caa())]),
        }
        self.only = {}
        self.api_status = 200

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
        code = module.main(env={"DNS_DOMAIN": DOMAIN, "CLOUDFLARE_API_TOKEN": "read-token"} | env, get=world)
    return code, out.getvalue()


ALL = {"aws": CF, "azure": SWA, "gcp": FIREBASE}
HOMES = json.dumps({"gcp": HOME})


class Dangling(unittest.TestCase):
    """What must make no-dangling-names red."""

    def world(self, *more):
        return World(caa_records() + [copy("aws", CF), copy("azure", SWA), copy("gcp", FIREBASE), *more])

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

    def test_an_address_whose_copy_is_gone_is_red(self):
        world = self.world()
        del world.http[f"https://{HOME}/files.txt"]
        code, out = run(names, world, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual(code, 1)
        self.assertIn("gcp. A: the copy does not answer at its cloud's own address", out)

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
        code, out = run(names, World(caa_records() + [copy("gcp", FIREBASE)]), DNS_COPIES=json.dumps({"gcp": FIREBASE}))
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
    PROOFS = {"_0123abcd.aws": {"type": "CNAME", "content": "_4567EF.example.acm-validations.aws."}, "gcp": {"type": "TXT", "content": "hosting-site=Example"}}

    def zone(self):
        return World(caa_records() + [
            {"type": "CNAME", "name": f"_0123abcd.aws.{DOMAIN}", "content": "_4567ef.example.acm-validations.aws", "proxied": False},
            {"type": "TXT", "name": f"gcp.{DOMAIN}", "content": '"hosting-site=Example"', "proxied": False},
        ])

    def test_declared_proofs_hold(self):
        code, out = run(names, self.zone(), DNS_PROOFS=json.dumps(self.PROOFS))
        self.assertEqual(code, 0, out)

    def test_undeclared_proofs_are_red(self):
        code, out = run(names, self.zone())
        self.assertEqual(code, 1)
        self.assertIn("_0123abcd.aws. CNAME: not made by the stack", out)
        self.assertIn("gcp. TXT: not made by the stack", out)

    def test_a_txt_is_compared_as_it_is_written(self):
        proofs = self.PROOFS | {"gcp": {"type": "TXT", "content": "hosting-site=example"}}
        self.assertEqual(run(names, self.zone(), DNS_PROOFS=json.dumps(proofs))[0], 1)

    def test_a_proof_of_another_type_is_not_checked(self):
        code, out = run(names, self.zone(), DNS_PROOFS=json.dumps({"x": {"type": "A", "content": "192.0.2.1"}}))
        self.assertEqual((code, "not checked" in out), (1, True))


class Holds(unittest.TestCase):
    def test_every_name_of_every_page_is_read_and_holds(self):
        world = World(caa_records() + [copy("aws", CF), copy("azure", SWA), copy("gcp", FIREBASE)], pages=3)
        code, out = run(names, world, DNS_COPIES=json.dumps(ALL), DNS_HOMES=HOMES)
        self.assertEqual(code, 0, out)
        self.assertIn("the zone holds 1 A, 8 CAA, 2 CNAME.", out)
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
        world.dns[(DOMAIN, "CAA")] = (status, ad, [*data, '0 issue "ssl.com"'])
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
        for flags, tag, value in sorted(names.wanted_caa()):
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


if __name__ == "__main__":
    unittest.main()
