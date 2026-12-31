"""Says where a deploy's plan differs from the one that was looked at, without a value.

The look hands the deploy, behind its fingerprint, a short keyed hash for every path of every change. The deploy names the
paths from its own plan. Only the fingerprint decides whether it goes on: all of this is for the log, after it has stopped.
Job logs are public, so nothing here holds a value, and what is handed over holds no path either: a path may hold the
subscription's id, and GitHub drops an output that holds a secret. Whoever reads the hashes can test guesses of the key
against the values that everybody knows, so this is only for a stack whose key cannot be guessed. Azure's holds the
subscription's id."""

import hmac
import json
import re

# The hashes travel in one environment variable of the deploy, and Linux takes none over 128 KiB.
MOST = 30000
SHOWN = 30
NOTHING = "The look handed over nothing to compare with, so what differs cannot be named."
NOWHERE = "The fingerprints differ, but no single path does."
ADDRESS = re.compile(r'[A-Za-z0-9 _./\-\[\]"]{1,200}')


def flat(value, path):
    """Every end of a path and its value. An empty map or list is an end too."""
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from flat(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list) and value:
        for number, item in enumerate(value):
            yield from flat(item, f"{path}[{number}]")
    else:
        yield path, value


def groups(moves, settings, env, secret):
    """{what: {hash of a path: (hash of its value, path)}} for the run, the settings and each changed resource."""
    def short(*parts):
        return hmac.new(secret.encode(), json.dumps([env["GITHUB_RUN_ID"], *parts], sort_keys=True).encode(), "sha256").hexdigest()[:8]

    def hashed(what, value):
        return {short(what, path): (short(what, path, end), path) for path, end in flat(value, "")}

    found = {
        "the run": hashed("the run", {name: env[name] for name in ("GITHUB_SHA", "GITHUB_RUN_ATTEMPT")}),
        "the settings file": hashed("the settings file", settings),
    }
    for address, change in moves:
        found[address] = hashed(address, {part: change.get(part) for part in ("actions", "before", "after", "after_unknown")})
    return found


def handed(moves, settings, env, secret):
    """One line for the deploy to compare with, or nothing if it would be too long."""
    found = groups(moves, settings, env, secret)
    text = json.dumps({what: "".join(path + value for path, (value, _) in paths.items()) for what, paths in found.items()}, separators=(",", ":"))
    return text if len(text) <= MOST else ""


def read(text):
    try:
        said = json.loads(text) if len(text) <= MOST else None
        if not said or not all(ADDRESS.fullmatch(what) and re.fullmatch("(?:[0-9a-f]{16})*", entries) for what, entries in said.items()):
            return None
        return {what: {entries[at : at + 8]: entries[at + 8 : at + 16] for at in range(0, len(entries), 16)} for what, entries in said.items()}
    except (ValueError, TypeError, AttributeError, RecursionError):
        return None


def differences(text, moves, settings, env, secret):
    """In words, for each resource whose change is not the looked-at one: at which paths."""
    then = read(text)
    if then is None:
        return [NOTHING]
    now = groups(moves, settings, env, secret)
    lines = []
    for what in sorted({*then, *now}):
        if what not in now:
            lines.append(f"{what}: only the looked-at plan changes it")
        elif what not in then:
            lines.append(f"{what}: only this plan changes it")
        else:
            paths = [re.sub(r"[^ -~]", "?", path) for key, (value, path) in now[what].items() if then[what].get(key) != value]
            if len(paths) > SHOWN:
                paths = paths[:SHOWN] + [f"and {len(paths) - SHOWN} more"]
            gone = len(set(then[what]) - set(now[what]))
            if gone:
                paths.append(f"{gone} path(s) that only the looked-at plan has")
            if paths:
                lines.append(f"{what}: differs at {', '.join(paths)}")
    return lines or [NOWHERE]
