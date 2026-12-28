"""The domain's daily look, as any visitor's resolver and browser see it, and of Cloudflare's only when a record was made. Red
unless all of these hold, each by two resolvers of two companies:

- DNSSEC: the registry holds a DS record for the domain, and the domain's own answers are validated (the flag AD).
- CAA: exactly the records that the stack makes, and, while there is a front door, those that Cloudflare adds for its edge
  certificate's CAs (names.json's caa_cloudflare, which its API does not show; its form replaces ours for a CA on both). One more or one fewer is red.
- www (with a front door): it answers with a permanent redirect to the same path and query on the apex.
- HSTS: every copy's name answers https://NAME/ with Strict-Transport-Security for at least a year (names.json). With no copy
  named yet this is red too: a look that checked nothing does not say green.
- The front door (DNS_FRONT): the apex answers its page with 200 through Cloudflare, with HSTS for a year (which copy answered
  is no-dangling-names' to say). Once names.json takes the balancer, and while there is a front door, each pool is healthy in every region Cloudflare's monitor
  checks from, which needs the token's Load Balancing: Monitors and Pools Read on the account. A challenge of Bot Fight Mode is
  red: the look could not see. Without a front door it says so in its last line.

A copy that is still proving (names.py says what that is) and does not answer yet is said, not red. Only Cloudflare knows when its
record was made, so that needs the token that reads the zone; without CLOUDFLARE_API_TOKEN no copy is proving.

    DNS_COPIES='{"aws": "d….cloudfront.net"}'  python3 daily.py
"""

import datetime
import json
import os
import re
import sys

from zone import NAMES, Red, caa, challenged, cloudflare, cloudflare_one, fetch, front_of, proving, resolve, served_caa, when, www_redirect, zone


def dnssec(domain, get):
    problems = []
    for who, (status, _, answers) in resolve(domain, "DS", get).items():
        if status != 0 or not answers:
            problems.append(f"DNSSEC: the resolver of {who} finds no DS record at the registry.")
    for who, (status, authenticated, answers) in resolve(domain, "SOA", get).items():
        if status != 0 or not answers or not authenticated:
            problems.append(f"DNSSEC: the resolver of {who} does not validate the domain's answers.")
    return problems


def caa_records(domain, get, front=None):
    problems, wanted = [], served_caa(front)
    for who, (status, _, answers) in resolve(domain, "CAA", get).items():
        got = {caa(one) for one in answers}
        if status != 0 or got != wanted:
            more, fewer = len(got - wanted), len(wanted - got)
            problems.append(f"CAA: the resolver of {who} finds {more} record(s) more and {fewer} fewer than the zone should have.")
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
        if (status is None or status >= 400) and cloud in (waiting or {}):
            print(f"daily: HSTS: {name}. is proving and answers {status if status is not None else 'nothing'} yet; red from {when(waiting[cloud])} unless it answers by then.")
        elif status is None or not 200 <= status < 400:
            problems.append(f"HSTS: {name}. answers {status if status is not None else 'nothing'}.")
        elif max_age(headers) < NAMES["hsts_min_age"]:
            problems.append(f"HSTS: {name}. does not ask browsers to keep to HTTPS for at least a year.")
    return problems


def max_age(headers):
    found = re.search(r"(?:^|;)\s*max-age\s*=\s*\"?(\d+)\"?\s*(?:;|$)", headers.get("strict-transport-security", ""), re.IGNORECASE)
    return int(found.group(1)) if found else 0


def front_door(domain, front, get):
    """The apex as a visitor gets it: the page, through Cloudflare, with HSTS for a year. Which copy answered is no-dangling-names'
    to say."""
    if not front:
        return []
    answer = get(f"https://{domain}/")
    status, headers, _ = answer
    if challenged(answer):
        return ["front door: Cloudflare challenged the look (Bot Fight Mode), so the apex was not checked."]
    if status != 200:
        return [f"front door: @ answers {status if status is not None else 'nothing'}."]
    if max_age(headers) < NAMES["hsts_min_age"]:
        return ["HSTS: @ does not ask browsers to keep to HTTPS for at least a year."]
    return []


def www(domain, front, get):
    """www, which there is only with a front door."""
    why = www_redirect(domain, get) if front else None
    return [f"www: {why}."] if why else []


def pools(domain, front, token, get):
    """Each pool of the balancer, healthy as Cloudflare's monitor sees it in every region it checks from. Without a front door
    there is no balancer, and no pool."""
    if not front or not NAMES["front"]["balancer"]:
        return []
    if not token:
        return ["balancer: without CLOUDFLARE_API_TOKEN the pools' health cannot be read."]
    account = (zone(domain, token, get).get("account") or {}).get("id")
    if not account:
        raise Red("Cloudflare does not say which account the zone is in.")
    found = {pool.get("name"): pool for pool in cloudflare(f"/accounts/{account}/load_balancers/pools", token, get)}
    problems = []
    for cloud in NAMES["front"]["clouds"]:
        pool = found.get(f"front-{cloud}")
        if not pool:
            problems.append(f"balancer: there is no pool front-{cloud}.")
            continue
        regions = cloudflare_one(f"/accounts/{account}/load_balancers/pools/{pool['id']}/health", token, get).get("pop_health") or {}
        if not regions or not all(isinstance(one, dict) and one.get("healthy") is True for one in regions.values()):
            problems.append(f"balancer: the pool front-{cloud} is not healthy everywhere it is checked from.")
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
        front = front_of(env.get("DNS_FRONT"), copies)
        token = env.get("CLOUDFLARE_API_TOKEN", "")
        waiting = proving(domain, token, copies, now or datetime.datetime.now(datetime.timezone.utc), get)
        problems = dnssec(domain, get) + caa_records(domain, get, front) + hsts(domain, copies, get, waiting)
        problems += front_door(domain, front, get) + www(domain, front, get) + pools(domain, front, token, get)
    except Red as red:
        print(f"daily: not checked. {red}")
        return 1
    for problem in problems:
        print(f"daily: {problem}")
    checked = "DNSSEC, CAA, HSTS, the front door and www" if front else "DNSSEC, CAA and HSTS (there is no front door)"
    print(f"daily: {checked} {'hold' if not problems else 'do not all hold'}.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
