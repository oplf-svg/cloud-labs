"""What both looks of the domain share: Cloudflare's API, two public resolvers over HTTPS, and one request as a visitor.

Every call goes through `fetch(url, headers)`, which returns (status, headers with lower-case names, body), or (None, {}, reason)
when no answer came. The tests give a stand-in; nothing here reaches the network by itself.

Names are printed without the domain (aws. and @), so that a log is short and the same for any domain.
"""

import datetime
import json
import pathlib
import re
import urllib.error
import urllib.parse
import urllib.request

NAMES = json.loads((pathlib.Path(__file__).resolve().parent.parent / "names.json").read_text(encoding="utf-8"))
API = "https://api.cloudflare.com/client/v4"
# Two resolvers of two companies, both of which check DNSSEC. Each must say the same, so that one resolver's cache or fault
# cannot make a look green.
RESOLVERS = {
    "google": "https://dns.google/resolve",
    "cloudflare": "https://cloudflare-dns.com/dns-query",
}
TYPES = {"A": 1, "CNAME": 5, "SOA": 6, "TXT": 16, "AAAA": 28, "DS": 43, "CAA": 257}
LIMIT = 1_000_000


class Red(Exception):
    """The look cannot say it holds. The message says why, without a secret."""


def short(name, domain):
    """aws.example.com as aws., the domain itself as @."""
    name = name.rstrip(".").lower()
    if name == domain:
        return "@"
    if name.endswith("." + domain):
        return name[: -len(domain)]
    return "a name outside the domain"


def fetch(url, headers=None):
    """One GET, without following a redirect: a look reads what this address itself answers."""

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    request = urllib.request.Request(url, headers={"User-Agent": "cloud-labs-dns-look", **(headers or {})})
    try:
        with urllib.request.build_opener(Stay).open(request, timeout=20) as answer:
            return answer.status, {k.lower(): v for k, v in answer.headers.items()}, answer.read(LIMIT)
    except urllib.error.HTTPError as answer:
        return answer.code, {k.lower(): v for k, v in answer.headers.items()}, answer.read(LIMIT)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return None, {}, f"no answer ({type(error).__name__})"


def cloudflare(path, token, get=fetch):
    """Every result of one listing of Cloudflare's API, page by page. Red unless every page says success."""
    results, page = [], 1
    while True:
        joiner = "&" if "?" in path else "?"
        status, _, body = get(f"{API}{path}{joiner}per_page=100&page={page}", {"Authorization": f"Bearer {token}"})
        if status != 200:
            raise Red(f"Cloudflare's API answered {status if status is not None else 'nothing'}.")
        try:
            data = json.loads(body)
        except (TypeError, ValueError):
            raise Red("Cloudflare's API answered something that is not JSON.") from None
        if data.get("success") is not True or not isinstance(data.get("result"), list):
            raise Red("Cloudflare's API did not say success.")
        results += data["result"]
        info = data.get("result_info") or {}
        if page >= int(info.get("total_pages") or 1):
            return results
        page += 1


def zone_id(domain, token, get=fetch):
    zones = [zone for zone in cloudflare(f"/zones?name={urllib.parse.quote(domain)}", token, get) if zone.get("name") == domain]
    if len(zones) != 1:
        raise Red(f"Cloudflare has {len(zones)} zones of the domain, not one.")
    if zones[0].get("status") != "active":
        raise Red("The zone is not active on Cloudflare.")
    return zones[0]["id"]


def resolve(name, kind, get=fetch):
    """What each resolver says: {resolver: (status, authenticated, [data of each answer of that type])}. Red if one says nothing."""
    said = {}
    for who, url in RESOLVERS.items():
        query = urllib.parse.urlencode({"name": name, "type": kind, "do": "1"})
        status, _, body = get(f"{url}?{query}", {"Accept": "application/dns-json"})
        try:
            data = json.loads(body) if status == 200 else None
        except (TypeError, ValueError):
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("Status"), int):
            raise Red(f"The resolver of {who} gave no answer about {kind}.")
        answers = [one.get("data", "") for one in data.get("Answer") or [] if one.get("type") == TYPES[kind]]
        said[who] = (data["Status"], data.get("AD") is True, answers)
    return said


def caa(data):
    """One CAA answer as (flags, tag, value), from the text form or RFC 3597's \\# form, which some resolvers give."""
    data = data.strip()
    generic = re.fullmatch(r"\\#\s+(\d+)\s+([0-9a-fA-F\s]+)", data)
    if generic:
        raw = bytes.fromhex("".join(generic.group(2).split()))
        if len(raw) != int(generic.group(1)) or len(raw) < 2 or len(raw) < 2 + raw[1]:
            return None
        return raw[0], raw[2 : 2 + raw[1]].decode("ascii", "replace").lower(), raw[2 + raw[1] :].decode("ascii", "replace")
    text = re.fullmatch(r'(\d+)\s+([A-Za-z0-9]+)\s+"?(.*?)"?', data)
    return (int(text.group(1)), text.group(2).lower(), text.group(3)) if text else None


def wanted_caa():
    """The CAA records that the stack makes: one issue per CA of the clouds, and no wildcard."""
    return {(0, "issue", ca) for cas in NAMES["caa"].values() for ca in cas} | {(0, "issuewild", ";")}


# A clock a little ahead of Cloudflare's is not a record made in the future.
SKEW = datetime.timedelta(minutes=10)


def made(record):
    """When Cloudflare made a record (its created_on), or None if it does not say in a form that can be read."""
    text = str(record.get("created_on") or "")
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z", text):
        return None
    try:
        return datetime.datetime.fromisoformat(text[:19]).replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


ENDS = made({"created_on": NAMES["proving_ends"]})


def proving_until(cloud, record, now):
    """Until when a copy's name may stand without answering as ours yet, or None if it may not.

    Only a copy whose record is also its cloud's proof (names.json gives it a home), only while that record points at the home
    and nowhere else, not proxied, and only for proving_hours after Cloudflare made the record, and never after proving_ends:
    making the record again starts no new window past that. A record that does not say when it was made, or says a time to
    come, is never proving."""
    home = NAMES["copies"].get(cloud, {}).get("home")
    when = made(record)
    if not home or record.get("type") != "CNAME" or str(record.get("content", "")).lower().rstrip(".") != home or when is None:
        return None
    if record.get("proxied") is not False:
        return None
    if when > now + SKEW:
        return None
    until = min(when + datetime.timedelta(hours=NAMES["proving_hours"]), ENDS)
    return until if now < until else None


def proving(domain, token, copies, now, get=fetch):
    """{cloud: until} for each declared copy that is proving now, read from Cloudflare. Without a token, none is."""
    if not token:
        return {}
    records = cloudflare(f"/zones/{zone_id(domain, token, get)}/dns_records", token, get)
    found = {}
    for cloud in copies:
        entry = NAMES["copies"].get(cloud)
        if not entry or str(copies[cloud]).lower().rstrip(".") != entry.get("home"):
            continue
        name = f"{entry['name']}.{domain}"
        mine = [record for record in records if str(record.get("name", "")).lower().rstrip(".") == name]
        until = proving_until(cloud, mine[0], now) if len(mine) == 1 else None
        if until:
            found[cloud] = until
    return found


def when(moment):
    """A time as the logs say it, in UTC to the minute."""
    return moment.strftime("%Y-%m-%d %H:%M UTC")
