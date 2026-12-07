"""The domain's daily look, as any visitor's resolver and browser see it, and of Cloudflare's only when a record was made. Red
unless all three hold, each by two resolvers of two companies:

- DNSSEC: the registry holds a DS record for the domain, and the domain's own answers are validated (the flag AD).
- CAA: exactly the records that the stack makes, so only the clouds' CAs may issue and none a wildcard. One more or one fewer is
  red, a CA that Cloudflare adds by itself as well.
- HSTS: every copy's name answers https://NAME/ with Strict-Transport-Security for at least a year (names.json). With no copy
  named yet this is red too: a look that checked nothing does not say green.

A copy that is still proving (names.py says what that is) and does not answer yet is said, not red. Only Cloudflare knows when its
record was made, so that needs the token that reads the zone; without CLOUDFLARE_API_TOKEN no copy is proving.

    DNS_COPIES='{"aws": "d….cloudfront.net"}'  python3 daily.py
"""

import datetime
import json
import os
import re
import sys

from zone import NAMES, Red, caa, fetch, proving, resolve, wanted_caa, when


def dnssec(domain, get):
    problems = []
    for who, (status, _, answers) in resolve(domain, "DS", get).items():
        if status != 0 or not answers:
            problems.append(f"DNSSEC: the resolver of {who} finds no DS record at the registry.")
    for who, (status, authenticated, answers) in resolve(domain, "SOA", get).items():
        if status != 0 or not answers or not authenticated:
            problems.append(f"DNSSEC: the resolver of {who} does not validate the domain's answers.")
    return problems


def caa_records(domain, get):
    problems = []
    for who, (status, _, answers) in resolve(domain, "CAA", get).items():
        got = {caa(one) for one in answers}
        if status != 0 or got != wanted_caa():
            more, fewer = len(got - wanted_caa()), len(wanted_caa() - got)
            problems.append(f"CAA: the resolver of {who} finds {more} record(s) more and {fewer} fewer than the stack makes.")
    return problems


def hsts(domain, copies, get, waiting=None):
    if not copies:
        return ["HSTS: no copy has a name yet, so nothing was checked."]
    problems = []
    for cloud in sorted(copies):
        if cloud not in NAMES["copies"]:
            raise Red(f"DNS_COPIES names a cloud that names.json does not: {cloud}.")
        name = NAMES["copies"][cloud]["name"]
        status, headers, _ = get(f"https://{name}.{domain}/")
        header = headers.get("strict-transport-security", "")
        age = re.search(r"(?:^|;)\s*max-age\s*=\s*\"?(\d+)\"?\s*(?:;|$)", header, re.IGNORECASE)
        if (status is None or status >= 400) and cloud in (waiting or {}):
            print(f"daily: HSTS: {name}. is proving and answers {status if status is not None else 'nothing'} yet; red from {when(waiting[cloud])} unless it answers by then.")
        elif status is None or not 200 <= status < 400:
            problems.append(f"HSTS: {name}. answers {status if status is not None else 'nothing'}.")
        elif not age or int(age.group(1)) < NAMES["hsts_min_age"]:
            problems.append(f"HSTS: {name}. does not ask browsers to keep to HTTPS for at least a year.")
    return problems


def main(env=os.environ, get=fetch, now=None):
    try:
        domain = (env.get("DNS_DOMAIN") or NAMES["domain"]).strip().lower().rstrip(".")
        try:
            copies = json.loads(env.get("DNS_COPIES") or "{}")
        except ValueError:
            raise Red("DNS_COPIES is not JSON.") from None
        if not isinstance(copies, dict):
            raise Red("DNS_COPIES must map a cloud to a host.")
        if not all(isinstance(target, str) for target in copies.values()):
            raise Red("DNS_COPIES must map a cloud to a host.")
        waiting = proving(domain, env.get("CLOUDFLARE_API_TOKEN", ""), copies, now or datetime.datetime.now(datetime.timezone.utc), get)
        problems = dnssec(domain, get) + caa_records(domain, get) + hsts(domain, copies, get, waiting)
    except Red as red:
        print(f"daily: not checked. {red}")
        return 1
    for problem in problems:
        print(f"daily: {problem}")
    print(f"daily: DNSSEC, CAA and HSTS {'hold' if not problems else 'do not all hold'}.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
