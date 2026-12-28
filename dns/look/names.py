"""The claim `no-dangling-names`: no name of the domain points at something that does not exist or does not answer as ours.

A name left pointing at a CloudFront distribution, a static web app or an address that has gone can be taken over by whoever
makes one under the same host next, and then serves their page under the owner's domain. Nothing breaks and nobody is told: a
silent failure. So this look reads every record in the zone from Cloudflare and is red if:

- a record is there that the stack (dns/infra) does not make, because then nothing in the repo vouches for where it points. A
  cloud's proof that the name is the owner's (ACM's CNAME, Firebase's TXT) counts when the stack makes it (DNS_PROOFS, the stack's
  variable `proofs`);
- a record that the stack makes is missing, or differs from what the stack says;
- a copy's name is proxied, so that the clouds' own certificates are no longer what visitors get;
- a copy's CNAME points at a host that neither of two resolvers finds;
- a copy's name does not answer as ours: https://NAME/files.txt must be there and be byte for byte what the same copy serves at
  its cloud's own address (`/files.txt` lists every file of the build with its SHA-256);
- a cloud's proof stands at a copy's own name, where only the copy's record may be;
- the front door (DNS_FRONT, the stack's variable `front`) is not a proxied CNAME at the apex to the own host of the copy that
  answers for the apex (names.json's front.apex); or the apex does not serve the front copy's /files.txt through Cloudflare;
  or that answer does not say, in the header every copy sends (front.copy_header), that the front copy gave it (with the
  balancer too: another copy answering means the front copy is being passed over). A challenge of Bot Fight Mode is red too: it means the look could not see, never that the apex holds.
  With no front door, any record at the apex is one the stack does not make;
- with a front door, www is not the stack's proxied record (names.json's www), or does not answer with a permanent redirect to
  the same path and query on the apex. Without a front door, any record at www is one the stack does not make;
- the zone's Worker routes are not exactly the stack's: the apex to that copy's Worker (front-door-azure, front-door-gcp) while
  DNS_FRONT names a copy that does not answer for the apex, without the balancer, and none otherwise;
- once names.json takes the balancer, the zone's load balancers are not exactly the stack's: with a front door one, at the
  apex, on and proxied, its pools on and in DNS_FRONT's order and the fallback the apex copy's; without, none. A balancer that
  is gone or off leaves the apex answering from its record, so nothing else would say that failover is gone.

One exception, and it is said on every run: a copy whose record is also its cloud's proof that the name is the owner's
(Google's: Firebase gives the name a certificate only once the CNAME at the site's web.app host is there) may not answer yet,
while it points at that home (names.json) and for at most proving_hours after Cloudflare made the record. Its target must still
be found by both resolvers, and the copy must answer at its home; a name that answers with something else is red at once. After
the window it is red like any other.

It needs a token that may only read the zone (Zone Read, DNS Read and Workers Routes Read for this zone alone; with the
balancer, Load Balancers Read, and Load Balancing: Monitors and Pools Read on the account), never the one that changes it.

    CLOUDFLARE_API_TOKEN=…  DNS_COPIES='{"aws": "d….cloudfront.net", "gcp": "….web.app"}'  python3 names.py

The domain is names.json's, unless DNS_DOMAIN says another (the tests use example.com). DNS_COPIES is the stack's variable
`copies`, DNS_FRONT its variable `front`. DNS_HOMES names, for a copy whose record is an address, the host where that copy
answers under its cloud's own name; a CNAME's home is its target. No copy has an address today, so DNS_HOMES is not needed.
"""

import datetime
import json
import os
import sys

from zone import NAMES, Red, apex_cloud, caa, challenged, cloudflare, fetch, front_of, proving_until, resolve, served_by, short, wanted_caa, when, worker, www_redirect, zone, zone_id


def plain(kind, content):
    """What a record holds, as compared: a host without its last dot and in lower case; a TXT without the quotes Cloudflare adds."""
    content = str(content).strip()
    if kind == "TXT":
        return content[1:-1] if len(content) > 1 and content[0] == content[-1] == '"' else content
    return content.lower().rstrip(".")


def www_record(domain):
    """The record of www, as compared: there only while there is a front door."""
    return "AAAA", f"{NAMES['www']['name']}.{domain}", plain("AAAA", NAMES["www"]["content"])


def wanted(domain, copies, proofs=None, front=None):
    """Every record that the stack makes, as (type, name, what it holds), each copy's cloud by its record, and the front
    door's record at the apex (None without one, when there is none of www either): a CNAME, which Cloudflare proxies, to the own host of a copy that answers
    for the apex itself (the front, or with the balancer the first of names.json's front.apex)."""
    records = {("CAA", domain, one) for one in wanted_caa()}
    own = {entry["name"] for entry in NAMES["copies"].values()}
    for name, proof in (proofs or {}).items():
        if not isinstance(proof, dict) or proof.get("type") not in ("CNAME", "TXT") or not isinstance(proof.get("content"), str):
            raise Red("DNS_PROOFS must map a name to a CNAME or a TXT and what it holds.")
        if name.lower() in own:
            raise Red("DNS_PROOFS puts a proof at a copy's own name, where only the copy's record may be.")
        if name.lower() == NAMES["www"]["name"]:
            raise Red("DNS_PROOFS puts a proof at www, where only the record that sends it to the apex may be.")
        records.add((proof["type"], f"{name.lower()}.{domain}", plain(proof["type"], proof["content"])))
    clouds = {}
    for cloud, target in copies.items():
        if cloud not in NAMES["copies"]:
            raise Red(f"DNS_COPIES names a cloud that names.json does not: {cloud}.")
        copy = NAMES["copies"][cloud]
        if copy.get("home") and plain(copy["type"], target) != copy["home"]:
            raise Red(f"DNS_COPIES points the copy of {cloud} elsewhere than its cloud's own host for this site.")
        record = (copy["type"], f"{copy['name']}.{domain}", plain(copy["type"], target))
        records.add(record)
        clouds[record] = cloud
    apex = ("CNAME", domain, plain("CNAME", copies[apex_cloud(front)])) if front else None
    if apex:
        records |= {apex, www_record(domain)}
    return records, clouds, apex


def found(record):
    """A record of Cloudflare's API in the same form, or None for one that this look cannot read."""
    kind, name = record.get("type"), str(record.get("name", "")).lower().rstrip(".")
    if kind == "CAA":
        data = record.get("data")
        if isinstance(data, dict) and {"flags", "tag", "value"} <= set(data):
            return kind, name, (int(data["flags"]), str(data["tag"]).lower(), str(data["value"]))
        parsed = caa(str(record.get("content", "")))
        return (kind, name, parsed) if parsed else None
    return kind, name, plain(kind, record.get("content", ""))


def answers_as_ours(name, home, get):
    """(None, False) if https://NAME/files.txt is what the copy serves at its cloud's own address, else (why not, whether the
    name only does not serve the copy yet). Only that last kind can be a copy that is still proving."""
    there = get(f"https://{name}/files.txt")
    own = get(f"https://{home}/files.txt")
    if own[0] != 200 or not own[2]:
        return "the copy does not answer at its cloud's own address, so nothing can be compared", False
    if there[0] != 200:
        # A redirect sends visitors somewhere: never a name that is only not ready yet.
        not_yet = there[0] is None or there[0] >= 400
        return f"it answers {there[0] if there[0] is not None else 'nothing'} for /files.txt", not_yet
    if there[2] != own[2]:
        return "it serves another /files.txt than the copy does at its cloud's own address", False
    return None, False


def front_door(domain, target, cloud, get):
    """Why the apex does not serve the front copy's /files.txt through Cloudflare, said by that copy itself, or None if it does.
    With the balancer too: another copy answering means the front copy is passed over, which failover would otherwise hide."""
    there = get(f"https://{domain}/files.txt")
    own = get(f"https://{target}/files.txt")
    if challenged(there):
        return "Cloudflare challenged the look (Bot Fight Mode), so whether the apex serves our copy was not checked"
    if own[0] != 200 or not own[2]:
        return f"the front copy ({cloud}) does not answer at its cloud's own address, so nothing can be compared"
    if there[0] != 200:
        return f"it answers {there[0] if there[0] is not None else 'nothing'} for /files.txt"
    if there[2] != own[2]:
        return f"it serves another /files.txt than the front copy ({cloud}) does at its cloud's own address"
    said = served_by(there[1])
    header = NAMES["front"]["copy_header"]
    if said is None:
        return f"its /files.txt does not say which copy answered ({header}), or came from Cloudflare's cache"
    if said != cloud:
        return f"it was answered by the copy on {said}, not by the front ({cloud})"
    return None


def routes(domain, zone, token, front, get):
    """Why the zone's Worker routes are not exactly the stack's, or None. There is one only for a front that does not answer
    for the apex, without the balancer: the apex to that copy's Worker. Any other would send visitors somewhere unvouched, a
    route made by hand to flip while AWS is down included, until DNS_FRONT says the same."""
    found = sorted((str(route.get("pattern", "")), str(route.get("script", ""))) for route in cloudflare(f"/zones/{zone}/workers/routes", token, get))
    wanted = [(f"{domain}/*", f"front-door-{front}")] if worker(front) else []
    if found != wanted:
        return f"the zone has {len(found)} Worker route(s) where the stack makes {len(wanted)}" + (f", the apex to the Worker front-door-{front}" if wanted else "")
    return None


def balancers(domain, token, front, get):
    """Why the zone's load balancers are not exactly the stack's, or None. Nothing is asked until names.json takes one."""
    if not NAMES["front"]["balancer"]:
        return None
    mine = zone(domain, token, get)
    found = cloudflare(f"/zones/{mine['id']}/load_balancers", token, get)
    if len(found) != (1 if front else 0):
        return f"the zone has {len(found)} load balancer(s) where the stack makes {1 if front else 0}"
    if not front:
        return None
    one = found[0]
    if str(one.get("name", "")).lower().rstrip(".") != domain:
        return "the load balancer is not the apex's"
    if one.get("enabled") is not True or one.get("proxied") is not True:
        return "the apex's load balancer is off or not proxied, so visitors get the record and nothing fails over"
    account = (mine.get("account") or {}).get("id")
    if not account:
        raise Red("Cloudflare does not say which account the zone is in.")
    pools = {pool.get("id"): pool for pool in cloudflare(f"/accounts/{account}/load_balancers/pools", token, get)}
    order = [front] + [cloud for cloud in NAMES["front"]["clouds"] if cloud != front]
    used = [pools.get(pool) or {} for pool in one.get("default_pools") or []]
    if [pool.get("name") for pool in used] != [f"front-{cloud}" for cloud in order]:
        return f"the load balancer's pools are not the stack's in order, {front} first"
    if (pools.get(one.get("fallback_pool")) or {}).get("name") != f"front-{apex_cloud(front)}":
        return "the load balancer's fallback is not the pool of the copy that answers for the apex"
    if not all(pool.get("enabled") is True for pool in used):
        return "a pool of the load balancer is off"
    return None


def check(domain, token, copies, homes, get=fetch, proofs=None, now=None, front=None):
    """Every problem, one line each, without a secret and without the domain. Red where nothing could be read. A copy that
    is proving is printed here, and is not a problem."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    zone_of = zone_id(domain, token, get)
    records = cloudflare(f"/zones/{zone_of}/dns_records", token, get)
    expected, clouds, apex = wanted(domain, copies, proofs, front)
    problems, seen, made, waiting = [], set(), {}, []
    kinds = {}
    for record in records:
        kinds[record.get("type")] = kinds.get(record.get("type"), 0) + 1
        one = found(record)
        label = f"{short(str(record.get('name', '')), domain)} {record.get('type')}"
        if one is None:
            problems.append(f"{label}: a record that this look cannot read.")
            continue
        if one not in expected:
            problems.append(f"{label}: not made by the stack, so nothing in the repo vouches for where it points.")
            continue
        seen.add(one)
        made[one] = record
        if one in clouds and record.get("proxied") is not False:
            problems.append(f"{label}: proxied, so visitors no longer get its cloud's own certificate.")
        if one == apex and record.get("proxied") is not True:
            problems.append(f"{label}: not proxied, so visitors reach the copy without Cloudflare's certificate, rules and limits.")
        if front and one == www_record(domain) and record.get("proxied") is not True:
            problems.append(f"{label}: not proxied, so Cloudflare's redirect never sees the request.")
    for one in sorted(expected - seen, key=str):
        problems.append(f"{short(one[1], domain)} {one[0]}: the stack makes it, but the zone does not have it.")
    for one in sorted(seen & set(clouds), key=str):
        kind, name, target = one
        cloud = clouds[one]
        label = f"{short(name, domain)} {kind}"
        if kind == "CNAME":
            said = resolve(target, "A", get)
            if not all(status == 0 and answers for status, _, answers in said.values()):
                problems.append(f"{label}: its target is not found by both resolvers, so anyone who makes it next would get the name.")
                continue
        home = target if kind == "CNAME" else homes.get(cloud)
        if not home:
            problems.append(f"{label}: DNS_HOMES does not say where the copy of {cloud} answers, so it cannot be compared.")
            continue
        why, not_yet = answers_as_ours(name, home, get)
        until = proving_until(cloud, made[one], now) if not_yet else None
        if why and until:
            waiting.append(label)
            print(f"no-dangling-names: {label}: proving, not yet the copy ({why}). Allowed only while it points at the cloud's own "
                  f"host for this site, and red from {when(until)} unless it answers as ours by then.")
        elif why:
            problems.append(f"{label}: {why}.")
    if apex in seen:
        why = front_door(domain, copies[front], front, get)
        if why:
            problems.append(f"@ CNAME: {why}.")
    if front:
        why = www_redirect(domain, get)
        if why:
            problems.append(f"{NAMES['www']['name']}.: {why}.")
    why = balancers(domain, token, front, get)
    if why:
        problems.append(f"balancer: {why}.")
    why = routes(domain, zone_of, token, front, get)
    if why:
        problems.append(f"Worker: {why}.")
    print("no-dangling-names: the zone holds " + (", ".join(f"{n} {k}" for k, n in sorted(kinds.items(), key=str)) or "no record") + ".")
    return problems, waiting


def main(env=os.environ, get=fetch, now=None):
    try:
        domain = (env.get("DNS_DOMAIN") or NAMES["domain"]).strip().lower().rstrip(".")
        token = env.get("CLOUDFLARE_API_TOKEN", "")
        if not token:
            raise Red("CLOUDFLARE_API_TOKEN must be set.")
        try:
            copies = json.loads(env.get("DNS_COPIES") or "{}")
            homes = json.loads(env.get("DNS_HOMES") or "{}")
            proofs = json.loads(env.get("DNS_PROOFS") or "{}")
        except ValueError:
            raise Red("DNS_COPIES, DNS_HOMES or DNS_PROOFS is not JSON.") from None
        if not isinstance(proofs, dict):
            raise Red("DNS_PROOFS must map a name to a record.")
        if not (isinstance(copies, dict) and isinstance(homes, dict)) or not all(isinstance(v, str) for v in [*copies.values(), *homes.values()]):
            raise Red("DNS_COPIES and DNS_HOMES must each map a cloud to a host.")
        front = front_of(env.get("DNS_FRONT"), copies)
        problems, waiting = check(domain, token, copies, homes, get, proofs, now, front)
    except Red as red:
        print(f"no-dangling-names: not checked. {red}")
        return 1
    for problem in problems:
        print(f"no-dangling-names: {problem}")
    if problems:
        print("no-dangling-names: does not hold.")
    else:
        print("no-dangling-names: holds" + (f", while {' and '.join(waiting)} still proves." if waiting else "."))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
