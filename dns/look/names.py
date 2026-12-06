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
  its cloud's own address (`/files.txt` lists every file of the build with its SHA-256).

It needs a token that may only read the zone (Zone Read and DNS Read for this zone alone), never the one that changes it.

    CLOUDFLARE_API_TOKEN=…  DNS_COPIES='{"aws": "d….cloudfront.net"}'  DNS_HOMES='{"gcp": "….web.app"}'  python3 names.py

The domain is names.json's, unless DNS_DOMAIN says another (the tests use example.com). DNS_COPIES is the stack's variable `copies`. DNS_HOMES names, for a copy whose record is an address (Google's), the host where
that copy answers under its cloud's own name; a CNAME's home is its target.
"""

import json
import os
import sys

from zone import NAMES, Red, caa, cloudflare, fetch, resolve, short, wanted_caa, zone_id


def plain(kind, content):
    """What a record holds, as compared: a host without its last dot and in lower case; a TXT without the quotes Cloudflare adds."""
    content = str(content).strip()
    if kind == "TXT":
        return content[1:-1] if len(content) > 1 and content[0] == content[-1] == '"' else content
    return content.lower().rstrip(".")


def wanted(domain, copies, proofs=None):
    """Every record that the stack makes, as (type, name, what it holds), and each copy's cloud by its record."""
    records = {("CAA", domain, one) for one in wanted_caa()}
    for name, proof in (proofs or {}).items():
        if not isinstance(proof, dict) or proof.get("type") not in ("CNAME", "TXT") or not isinstance(proof.get("content"), str):
            raise Red("DNS_PROOFS must map a name to a CNAME or a TXT and what it holds.")
        records.add((proof["type"], f"{name.lower()}.{domain}", plain(proof["type"], proof["content"])))
    clouds = {}
    for cloud, target in copies.items():
        if cloud not in NAMES["copies"]:
            raise Red(f"DNS_COPIES names a cloud that names.json does not: {cloud}.")
        copy = NAMES["copies"][cloud]
        record = (copy["type"], f"{copy['name']}.{domain}", plain(copy["type"], target))
        records.add(record)
        clouds[record] = cloud
    return records, clouds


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
    """None if https://NAME/files.txt is what the copy serves at its cloud's own address, else why not."""
    there = get(f"https://{name}/files.txt")
    own = get(f"https://{home}/files.txt")
    if own[0] != 200 or not own[2]:
        return "the copy does not answer at its cloud's own address, so nothing can be compared"
    if there[0] != 200:
        return f"it answers {there[0] if there[0] is not None else 'nothing'} for /files.txt"
    if there[2] != own[2]:
        return "it serves another /files.txt than the copy does at its cloud's own address"
    return None


def check(domain, token, copies, homes, get=fetch, proofs=None):
    """Every problem, one line each, without a secret and without the domain. Red where nothing could be read."""
    records = cloudflare(f"/zones/{zone_id(domain, token, get)}/dns_records", token, get)
    expected, clouds = wanted(domain, copies, proofs)
    problems, seen = [], set()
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
        if one in clouds and record.get("proxied") is not False:
            problems.append(f"{label}: proxied, so visitors no longer get its cloud's own certificate.")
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
        why = answers_as_ours(name, home, get)
        if why:
            problems.append(f"{label}: {why}.")
    print("no-dangling-names: the zone holds " + (", ".join(f"{n} {k}" for k, n in sorted(kinds.items(), key=str)) or "no record") + ".")
    return problems


def main(env=os.environ, get=fetch):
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
        problems = check(domain, token, copies, homes, get, proofs)
    except Red as red:
        print(f"no-dangling-names: not checked. {red}")
        return 1
    for problem in problems:
        print(f"no-dangling-names: {problem}")
    print(f"no-dangling-names: {'holds' if not problems else 'does not hold'}.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
