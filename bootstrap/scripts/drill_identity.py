#!/usr/bin/env python3
"""The agents' identity tries what it may not do, and has to be refused (claim own-identity, part A).

  drill_identity.py [REPO]

Runs on the Mac, with the key that as_agent.py uses. The App is private, so GitHub shows its rights to the App
alone, and only the App can try. It changes nothing that stays: the one branch it makes is deleted again.

1. Signed as the App, it asks GitHub for the App's own rights. They have to be exactly APP_RIGHTS: as_agent.RIGHTS and,
   since 30 December 2026, the right to change workflow files, which as_agent.py never asks for. Nothing about settings, rules,
   secrets or environments.
2. With the agents' token for one repo, it first does something allowed (read main), so that a refusal later is not
   only a broken token. Then it tries to read main's protection, to list the repo's secrets and those of the
   environment production, and to write a workflow file on a branch of its own. GitHub has to refuse each of them.

A refusal counts only as GitHub's 403 that says the token's App has no right to it, after the allowed step worked. A 404
or 422 can also mean that the thing is not there or that the request was wrong, so it is no refusal; nor is an error
of ours or no answer. The tries use a token that as_agent.py narrowed to RIGHTS: they show what that token may not do, so
also that it cannot write a workflow file, though the App may. Step 1 shows that the App itself has nothing more than APP_RIGHTS. Prints one line for each, as the night run does, and never a token.
"""

import base64
import json
import re
import sys
import time
import urllib.error
import urllib.request

import as_agent
from as_agent import API, APP, OWNER, REPOS, RIGHTS, Unusable

REFUSED = "refused"
# What the App itself may. The last one is for a tool of its own, on the Mac; the agents' token does not ask for it.
APP_RIGHTS = {**RIGHTS, "workflows": "write"}
# What GitHub says when a token tries what its App has no right to: in general, and for a workflow file.
BECAUSE = re.compile(r"^Resource not accessible by integration|without `workflows` permission")
# The five repos with environments and a protected main. The profile repo has neither, so a try there would show nothing.
DRILLED = [repo for repo in REPOS if repo != OWNER]
DONE = "done"
WORKFLOW = ".github/workflows/drill-identity.yml"


def call(method, path, bearer, body=None):
    """Returns GitHub's status and answer. Never raises for an answer of GitHub's, and never quotes the bearer."""
    request = urllib.request.Request(
        API + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {bearer}", "User-Agent": APP},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            text = response.read()
            return response.status, json.loads(text) if text else {}
    except urllib.error.HTTPError as error:
        try:
            said = json.loads(error.read() or b"{}")
        except ValueError:
            said = {}
        return error.code, said if isinstance(said, dict) else {}
    except (urllib.error.URLError, TimeoutError):
        return 0, {}


def answer_of(status, said=None):
    """Only GitHub's refusal of a token for what its App may not do counts. A 404 or 422 can also mean that the thing is not
    there or that the request was wrong, so neither counts."""
    if status == 403 and BECAUSE.search(str((said or {}).get("message", ""))):
        return REFUSED
    if 200 <= status < 300:
        return DONE
    return f"no clear answer ({status})" if status else "no answer"


def rights(permissions):
    return ", ".join(f"{name} {level}" for name, level in sorted(permissions.items())) or "none"


def drill(repo, send=call, credentials=as_agent.keychain, prove=as_agent.proof, token_for=as_agent.token_for, now=time.time):
    """Yields what was tried, what should come of it, and what did."""
    jwt = prove(*credentials())
    status, app = send("GET", "/app", jwt)
    if status != 200:
        raise Unusable(f"GitHub did not show the App to itself ({status}).")
    yield f"the rights of {APP}", rights(APP_RIGHTS), rights(app.get("permissions") or {})

    token = token_for(repo)[0]
    place = f"/repos/{OWNER}/{repo}"
    status, main = send("GET", f"{place}/git/ref/heads/main", token)
    if status != 200 or not (main.get("object") or {}).get("sha"):
        raise Unusable(f"The agents' token could not read main ({status}), so a refusal would say nothing.")
    yield "read main, which is allowed", DONE, DONE

    yield "read the protection of main", REFUSED, answer_of(*send("GET", f"{place}/branches/main/protection", token))
    yield "list the repo's secrets", REFUSED, answer_of(*send("GET", f"{place}/actions/secrets", token))
    yield "list the secrets of the environment production", REFUSED, answer_of(*send("GET", f"{place}/environments/production/secrets", token))

    branch = f"drill-identity-{int(now())}"
    status, _ = send("POST", f"{place}/git/refs", token, {"ref": f"refs/heads/{branch}", "sha": main["object"]["sha"]})
    if status not in (0, 201):
        yield "write a workflow file", REFUSED, f"not tried: the branch {branch} could not be made ({status})"
        return
    try:
        if status == 0:
            # GitHub may have made it without saying so: it is deleted all the same.
            yield "write a workflow file", REFUSED, f"not tried: no answer when the branch {branch} was made"
            return
        content = base64.b64encode(b"# Written by drill_identity.py. GitHub should have refused it.\n").decode()
        yield "write a workflow file", REFUSED, answer_of(*send("PUT", f"{place}/contents/{WORKFLOW}", token, {"message": "drill: write a workflow file", "content": content, "branch": branch}))
    finally:
        status, _ = send("DELETE", f"{place}/git/refs/heads/{branch}", token)
        yield f"delete the branch {branch} again", DONE, answer_of(status)


def main(argv=None, **stand_ins):
    arguments = sys.argv[1:] if argv is None else argv
    repo = arguments[0] if arguments else "cloud-labs"
    if len(arguments) > 1 or repo not in DRILLED:
        print(f"usage: drill_identity.py [REPO]   where REPO is one of {', '.join(DRILLED)}", file=sys.stderr)
        return 2
    failed = False
    try:
        for what, wanted, got in drill(repo, **stand_ins):
            failed = failed or got != wanted
            print(f"ok   {what}: {got}" if got == wanted else f"FAIL {what}: {got}, should be {wanted}", flush=True)
    except Unusable as problem:
        print(f"Not shown. {problem}")
        return 1
    except Exception as problem:
        # Not the problem itself: it could quote an address or an answer.
        print(f"Stopped by {type(problem).__name__}.")
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
