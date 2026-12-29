"""The claim `once`, read from the store as the look's role: for each run, the receiver's count `seen` against the deliveries that
are stored about it.

The table "live" holds a run under "r#<repository>#<number>" with `seen`, the number of new deliveries that were counted in it,
and each delivery under "d#<SHA-256 of its body>", with `about` naming its run. The receiver writes both in one transaction
(webhook-platform, src/Platform.Lambda/Dynamo.cs), so they can differ only if a delivery was worked on twice or lost: then `once`
is broken, and the look is red. A delivery stored twice cannot show as two rows, because the key refuses it; it shows here.

A check that checked nothing says so in plain words, never with the three numbers. It is red only where the caller expects runs:
in the morning's look of a receiver that is on. The look before a deploy stays green, so that a first deploy and a rebuild can
happen.

A scan is paged, not one moment, so a run that is off is read until it has stood still for two readings. Nothing in the table is
ever deleted and `seen` only grows (Dynamo.cs, no TTL), so a run that two readings in a row find the same was so between them.

`runs` reads the runs themselves, for bootstrap/scripts/lost.py: which GitHub has and the table does not.

Only three numbers are printed. No key, no run, no delivery and no body: the job log is public.
"""

TABLE = "live"
# How often the table is read at most, while a run that was off keeps changing.
READINGS = 6


class Broken(Exception):
    """`once` does not hold. The message holds the three numbers only."""


def tallied(items):
    """({run: seen}, {run: its stored deliveries})."""
    seen, stored = {}, {}
    for item in items:
        key = item.get("pk", {}).get("S", "")
        if key.startswith("r#"):
            seen[key] = int(item.get("seen", {}).get("N", "0"))
        elif key.startswith("d#") and "about" in item:
            about = item["about"].get("S", "")
            stored[about] = stored.get(about, 0) + 1
    return seen, stored


def counted(seen, stored):
    """(runs, runs whose seen is the number of their stored deliveries, mismatches). A mismatch is a run that differs, or a stored
    delivery about a run that is not there."""
    equal = sum(1 for key, number in seen.items() if stored.get(key, 0) == number)
    orphans = sum(1 for key in stored if key not in seen)
    return len(seen), equal, len(seen) - equal + orphans


def line(runs, equal, mismatches):
    return f"runs checked {runs}, seen==stored {equal}, mismatches {mismatches}"


def scanned(aws):
    """The whole table, read consistently (the CLI follows its pages), three fields of each item. None if there is none."""
    found = aws("dynamodb", "scan", "--table-name", TABLE, "--consistent-read", "--projection-expression", "#k, #a, #s",
                "--expression-attribute-names", '{"#k":"pk","#a":"about","#s":"seen"}', "--page-size", "100",
                missing={"ResourceNotFoundException"})
    return None if found is None else tallied(found.get("Items", []))


def runs(aws, repository):
    """{number: (attempt, status)} of every run of the repository in the table. None if there is no table."""
    found = aws("dynamodb", "scan", "--table-name", TABLE, "--consistent-read", "--projection-expression", "#k, #t, #u",
                "--expression-attribute-names", '{"#k":"pk","#t":"attempt","#u":"status"}', "--page-size", "100",
                missing={"ResourceNotFoundException"})
    if found is None:
        return None
    start = f"r#{repository}#"
    return {int(item["pk"]["S"][len(start):]): (int(item.get("attempt", {}).get("N", "0")), item.get("status", {}).get("S", ""))
            for item in found.get("Items", []) if item.get("pk", {}).get("S", "").startswith(start)}


def off(seen, stored):
    """The runs that differ, also those that only deliveries are about."""
    return {key for key in seen.keys() | stored.keys() if seen.get(key) != stored.get(key, 0)}


def shrunk(before, after):
    """Whether something that was there is gone or smaller: then the table is not the one that was read."""
    return any(after_.get(key, -1) < number for before_, after_ in zip(before, after) for key, number in before_.items())


def judged(aws, first):
    """A reading with something off, read again until every run that was ever off has stood still: (numbers, mismatches that
    stood). One that stood off is enough."""
    before, suspects = first, off(*first)
    for _ in range(READINGS - 1):
        now = scanned(aws)
        if now is None or shrunk(before, now):
            raise Broken("once does not hold, or could not be counted: the table lost what it held between two readings.")
        suspects |= off(*now)
        stood = {key for key in suspects if all(one.get(key) == other.get(key) for one, other in zip(before, now))}
        wrong = stood & off(*now)
        if wrong or stood == suspects:
            return counted(*now), len(wrong)
        before = now
    raise Broken("once does not hold, or could not be counted: a run that was off changed at every reading.")


def check(aws, expected=False):
    """Reads the whole table and says the three numbers. A delivery that comes between two pages can look like a mismatch, and can
    hide one in a later reading, so a run that is off is judged only when it stands still. expected: the table has to hold runs, so
    nothing to check is red."""
    found = scanned(aws)
    numbers = None if found is None else counted(*found)
    if numbers is None or not (numbers[0] or numbers[2]):
        why = "there is no table yet" if numbers is None else "the table holds no run"
        if expected:
            raise Broken(f"once was not counted: {why}.")
        print(f"once: nothing was checked: {why}.", flush=True)
        return
    wrong = numbers[2]
    if wrong:
        print(f"once, first reading: {line(*numbers)}; reading again.", flush=True)
        numbers, wrong = judged(aws, found)
    print(f"once: {line(*numbers)}", flush=True)
    if wrong:
        raise Broken(f"once does not hold: {line(*numbers)}.")
