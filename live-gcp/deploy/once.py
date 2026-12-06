"""The claim `once`, read from the store as the look's account: for each run, the receiver's count `seen` against the deliveries
that are stored about it.

Firestore's default database holds a run in "runs", named by the SHA-256 of "<repository>#<number>", with `seen`, the number of
new deliveries that were counted in it, and each delivery in "deliveries", named by the SHA-256 of its body, with `about`
"<repository>#<number>". The receiver writes both in one commit (webhook-platform, src/Platform.Google/Firestore.cs), so they can
differ only if a delivery was worked on twice or lost: then `once` is broken, and the look is red. A delivery stored twice cannot
show as two documents, because a delivery is made only where none is; it shows here.

Only three numbers are printed. No document, no run, no delivery and no body: the job log is public. The account reads only the
two fields it needs (a mask), page by page.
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


def documents(google, project, collection, field, moment):
    """Every document of the collection as it was at that moment, with that one field. None if there is no database yet."""
    base = f"https://firestore.googleapis.com/v1/projects/{project}/databases/{DATABASE}/documents/{collection}"
    token, found = None, []
    while True:
        query = [("pageSize", str(PAGE)), ("mask.fieldPaths", field), ("readTime", moment)] + ([("pageToken", token)] if token else [])
        answered = google("GET", f"{base}?{urllib.parse.urlencode(query)}", missing=True)
        if answered is None:
            return None
        found += answered.get("documents", [])
        token = answered.get("nextPageToken")
        if not token:
            return found


def check(google, project, now=None):
    """Reads both collections, as they were at one moment, and says the three numbers. Red on any mismatch. The moment is a whole
    second just past, because Firestore reads the past only within the last hour, and a delivery written between the two
    collections or two pages must not look like a mismatch."""
    moment = ((now or datetime.datetime.now(datetime.timezone.utc)) - datetime.timedelta(seconds=2)).replace(microsecond=0)
    moment = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = documents(google, project, "runs", "seen", moment)
    deliveries = None if runs is None else documents(google, project, "deliveries", "about", moment)
    if runs is None or deliveries is None:
        print("once: there is no database yet, so nothing to check.")
        return
    numbers = counted(
        ((document["name"].rsplit("/", 1)[-1], int(document.get("fields", {}).get("seen", {}).get("integerValue", "0"))) for document in runs),
        (document.get("fields", {}).get("about", {}).get("stringValue") for document in deliveries),
    )
    print(f"once: {line(*numbers)}", flush=True)
    if numbers[2]:
        raise Broken(f"once does not hold: {line(*numbers)}.")
