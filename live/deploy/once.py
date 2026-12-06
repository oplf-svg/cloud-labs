"""The claim `once`, read from the database as the look's identity: for each run, the worker's count `seen` against the deliveries
that are stored and done about it.

The database platform holds each delivery once in `inbox`, keyed by its feed and the SHA-256 of its body, and each run once in
`runs`, with `seen`, the number of deliveries that the worker applied to it (webhook-platform, db/001_inbox.sql, db/003_runs.sql,
db/run.sql). A delivery is applied in the same transaction that marks it done, so for every run `seen` is the number of done
deliveries of GitHub's feeds about it. If not, a delivery was worked on twice or lost: `once` is broken, and the look is red. A
delivery stored twice cannot show as two rows, because the key refuses it; it shows here.

The database does the counting, and gives back three numbers only. No run, no delivery and no body leaves it, and the job log,
which is public, shows the three numbers. The look signs in to the database with an Entra token as the role ROLE, which may only
read the columns that the query names (the job roles makes it). TLS checks the server against the system's certificates.
"""

import re

ROLE = "live-look"
DATABASE = "platform"
# Azure's resource for tokens of its PostgreSQL servers.
RESOURCE = "https://ossrdbms-aad.database.windows.net"

# Waiting and set-aside deliveries have not been applied (yet), so only done ones count. A GitHub delivery without a run (the
# ping) is about no run.
QUERY = """
with stored as (
  select body #>> '{repository,full_name}' as repository, (body #>> '{workflow_run,id}')::bigint as run_id, count(*) as deliveries
    from (select convert_from(body, 'UTF8')::jsonb as body from inbox where feed like 'github-%' and state = 'done') as done
   where body ? 'workflow_run'
   group by 1, 2
)
select count(runs.run_id),
       count(*) filter (where runs.run_id is not null and runs.seen = coalesce(stored.deliveries, 0)),
       count(*) filter (where runs.run_id is null or runs.seen <> coalesce(stored.deliveries, 0))
  from runs full join stored on stored.repository = runs.repository and stored.run_id = runs.run_id
"""


class Broken(Exception):
    """`once` does not hold, or it could not be read. The message holds no value."""


def line(runs, equal, mismatches):
    return f"runs checked {runs}, seen==stored {equal}, mismatches {mismatches}"


def numbers(output):
    """psql's one line, "N|N|N", as three numbers."""
    found = re.fullmatch(r"\s*([0-9]{1,12})\|([0-9]{1,12})\|([0-9]{1,12})\s*", output)
    if not found:
        raise Broken("once could not be read: the database's answer was not three numbers.")
    return tuple(int(group) for group in found.groups())


def check(server, key, env, run, call):
    """Asks the database once and says the three numbers. Red on any mismatch, and when it cannot be asked. server: the
    database's name, or None before there is one; key: an Entra token for RESOURCE."""
    if server is None:
        print("once: there is no database yet, so nothing to check.")
        return
    own = {
        "PATH": env["PATH"],
        "PGPASSWORD": key,
        "PGSSLMODE": "verify-full",
        "PGSSLROOTCERT": "system",
        "PGCONNECT_TIMEOUT": "20",
        "PGAPPNAME": "once",
    }
    command = ["psql", "--no-psqlrc", "--no-align", "--tuples-only", "--set", "ON_ERROR_STOP=1",
               "--host", f"{server}.postgres.database.azure.com", "--port", "5432", "--username", ROLE, "--dbname", DATABASE,
               "--command", QUERY]
    done = call(run, command, own, timeout=120)
    if done.returncode:
        # Not what psql said: it can name the host and the role.
        raise Broken(f"once could not be read: psql stopped with {done.returncode}.")
    runs, equal, mismatches = numbers(done.stdout)
    print(f"once: {line(runs, equal, mismatches)}", flush=True)
    if mismatches:
        raise Broken(f"once does not hold: {line(runs, equal, mismatches)}.")
