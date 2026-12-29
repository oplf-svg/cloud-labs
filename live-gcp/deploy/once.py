"""The claim `once`, read from the store as the look's account: for each run, the receiver's count `seen` against the deliveries
that are stored about it.

Firestore's default database holds a run in "runs", named by the SHA-256 of "<repository>#<number>", with `seen`, the number of
new deliveries that were counted in it, and each delivery in "deliveries", named by the SHA-256 of its body, with `about`
"<repository>#<number>". The receiver writes both in one commit (webhook-platform, src/Platform.Google/Firestore.cs), so they can
differ only if a delivery was worked on twice or lost: then `once` is broken, and the look is red. A delivery stored twice cannot
show as two documents, because a delivery is made only where none is; it shows here.

A check that checked nothing says so in plain words, never with the three numbers. It is red only where the caller expects runs:
in the morning's look of a receiver that is on. The look before a deploy stays green, so that a first deploy and a rebuild can
happen.

`runs` reads the runs themselves, for bootstrap/scripts/lost.py: which GitHub has and the database does not.

Only three numbers are printed. No document, no run, no delivery and no body: the job log is public. The account reads only the
fields it needs (a mask), page by page.
"""

import datetime
import hashlib
import urllib.parse

DATABASE = "(default)"
PAGE = 300


class Broken(Exception):
    """`once` does not hold. The message holds the three numbers only."""


def counted(runs, deliveries):
    """runs: (document id, seen); deliveries: their `about`, or None. Returns (runs, runs whose seen is the number of their stored
    deliveries, mismatches). A mismatch is a run that differs, or a stored delivery about a run that is not there."""
    seen = dict(runs)
    stored = {}
    for about in deliveries:
        if about is not None:
            name = hashlib.sha256(about.encode()).hexdigest()
            stored[name] = stored.get(name, 0) + 1
    equal = sum(1 for name, number in seen.items() if stored.get(name, 0) == number)
    orphans = sum(1 for name in stored if name not in seen)
    return len(seen), equal, len(seen) - equal + orphans


def line(runs, equal, mismatches):
    return f"runs checked {runs}, seen==stored {equal}, mismatches {mismatches}"


def documents(google, project, collection, fields, moment):
    """Every document of the collection as it was at that moment, with those fields only. None if there is no database yet."""
    base = f"https://firestore.googleapis.com/v1/projects/{project}/databases/{DATABASE}/documents/{collection}"
    token, found = None, []
    while True:
        query = [("pageSize", str(PAGE)), *(("mask.fieldPaths", field) for field in fields), ("readTime", moment)] + ([("pageToken", token)] if token else [])
        answered = google("GET", f"{base}?{urllib.parse.urlencode(query)}", missing=True)
        if answered is None:
            return None
        found += answered.get("documents", [])
        token = answered.get("nextPageToken")
        if not token:
            return found


def just_past(now=None):
    moment = ((now or datetime.datetime.now(datetime.timezone.utc)) - datetime.timedelta(seconds=2)).replace(microsecond=0)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def runs(google, project, repository, now=None):
    """{number: (attempt, status)} of every run of the repository in the database. None if there is no database."""
    found = documents(google, project, "runs", ("repository", "run", "attempt", "status"), just_past(now))
    if found is None:
        return None
    those = [document.get("fields", {}) for document in found]
    return {int(one["run"]["integerValue"]): (int(one.get("attempt", {}).get("integerValue", "0")), one.get("status", {}).get("stringValue", ""))
            for one in those if one.get("repository", {}).get("stringValue") == repository}


def check(google, project, now=None, expected=False):
    """Reads both collections, as they were at one moment, and says the three numbers. Red on any mismatch. The moment is a whole
    second just past, because Firestore reads the past only within the last hour, and a delivery written between the two
    collections or two pages must not look like a mismatch. expected: the database has to hold runs, so nothing to check is red."""
    moment = just_past(now)
    runs = documents(google, project, "runs", ("seen",), moment)
    deliveries = None if runs is None else documents(google, project, "deliveries", ("about",), moment)
    numbers = None if runs is None or deliveries is None else counted(
        ((document["name"].rsplit("/", 1)[-1], int(document.get("fields", {}).get("seen", {}).get("integerValue", "0"))) for document in runs),
        (document.get("fields", {}).get("about", {}).get("stringValue") for document in deliveries),
    )
    if numbers is None or not (numbers[0] or numbers[2]):
        why = "there is no database yet" if numbers is None else "the database holds no run"
        if expected:
            raise Broken(f"once was not counted: {why}.")
        print(f"once: nothing was checked: {why}.", flush=True)
        return
    print(f"once: {line(*numbers)}", flush=True)
    if numbers[2]:
        raise Broken(f"once does not hold: {line(*numbers)}.")
