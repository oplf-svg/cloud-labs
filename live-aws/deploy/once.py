"""The claim `once`, read from the store as the look's role: for each run, the receiver's count `seen` against the deliveries that
are stored about it.

The table "live" holds a run under "r#<repository>#<number>" with `seen`, the number of new deliveries that were counted in it,
and each delivery under "d#<SHA-256 of its body>", with `about` naming its run. The receiver writes both in one transaction
(webhook-platform, src/Platform.Lambda/Dynamo.cs), so they can differ only if a delivery was worked on twice or lost: then `once`
is broken, and the look is red. A delivery stored twice cannot show as two rows, because the key refuses it; it shows here.

`runs` reads the runs themselves, for bootstrap/scripts/lost.py: which GitHub has and the table does not.

Only three numbers are printed. No key, no run, no delivery and no body: the job log is public.
"""

TABLE = "live"


class Broken(Exception):
    """`once` does not hold. The message holds the three numbers only."""


def counted(items):
    """(runs, runs whose seen is the number of their stored deliveries, mismatches). A mismatch is a run that differs, or a stored
    delivery about a run that is not there."""
    seen, stored = {}, {}
    for item in items:
        key = item.get("pk", {}).get("S", "")
        if key.startswith("r#"):
            seen[key] = int(item.get("seen", {}).get("N", "0"))
        elif key.startswith("d#") and "about" in item:
            about = item["about"].get("S", "")
            stored[about] = stored.get(about, 0) + 1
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
    return None if found is None else counted(found.get("Items", []))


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


def check(aws):
    """Reads the whole table and says the three numbers. A scan is paged, not one moment: a delivery that comes between two pages
    can look like a mismatch. So a mismatch is read once more, and only one that is still there is red."""
    numbers = scanned(aws)
    if numbers is None:
        print("once: there is no table yet, so nothing to check.")
        return
    if numbers[2]:
        print(f"once, first reading: {line(*numbers)}; reading again.", flush=True)
        numbers = scanned(aws) or (0, 0, 0)
    print(f"once: {line(*numbers)}", flush=True)
    if numbers[2]:
        raise Broken(f"once does not hold: {line(*numbers)}.")
