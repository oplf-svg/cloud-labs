#!/usr/bin/env python3
"""The two steps of a package update that write to the repository, both as the packages App. No workflow runs this yet.

  packages_send.py propose changed/   opens a pull request with the package files that packages_try.py wrote, or names the one that waits
  packages_send.py merge              merges the one commit that packages_judge.py approved in this run

Both are done as the packages App, which has no other work. A proposal that main has moved past is closed and made anew, on a new
branch. Pull requests of anybody else are not looked at. It does nothing unless HANDS_OFF is exactly "on". Neither step runs anything of a package. propose takes only package files of the
site, and nobody has to believe it: the judge fetches what it proposed and asks every rule again. merge gives GitHub the approved
commit, so that a later one is never merged, and stops at whatever it cannot tell.
"""

import datetime
import json
import os
import pathlib
import re
import sys

import import_evidence
from import_evidence import Stop
from package_rules import LOCK, NAME, PACKAGE, PLACE, VERSION, changed_places, name_of, read
from packages_judge import (BASE, BRANCH, JUDGE, LARGEST_FILE, MOST_FILES, OWNER, PAGES, PROPOSER_SLUG, Hub, app_is, changes, ci_of, commit_in,
                            landed, main_is, number_in, output, ours, owner_said_no, pull_of, reviews_of, run, sits_on, text_of, tree)

TITLE = "Package update for security notices"
# What packages_try.py writes on a day without an update that is ready.
QUIET = "quiet"


def quiet(folder):
    """Whether the folder says that there is nothing to propose. A missing folder says nothing, and is an error later."""
    folder = pathlib.Path(folder)
    return not folder.is_symlink() and folder.is_dir() and [path.name for path in folder.iterdir()] == [QUIET] and (folder / QUIET).is_file()


def pulls(hub, state):
    """The proposals in this state, the newest first. Everybody else's pull requests are not counted."""
    found = []
    for page in range(1, PAGES + 1):
        some = hub.get(f"{BASE}/pulls?state={state}&per_page=100&page={page}")
        found += [one for one in some if ours(one)]
        if len(some) < 100:
            return found
    raise Stop("There are more pull requests than are read.")


def said_no(hub, pull):
    return reviews_of(hub.get, pull).get(OWNER, ("",))[0] == "CHANGES_REQUESTED"


def read_changed(folder):
    """{path: text} of the folder that packages_try.py wrote: package files of the site only, plain files, JSON, not too large."""
    folder, found = pathlib.Path(folder), {}
    if folder.is_symlink() or not folder.is_dir():
        raise Stop("There is no folder of changed files.")
    for place, folders, files in os.walk(folder, onerror=refuse):
        for name in [*folders, *files]:
            path = pathlib.Path(place, name)
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise Stop("Something in the folder is neither a file nor a folder.")
        for name in files:
            path = pathlib.Path(place, name)
            inside = path.relative_to(folder).as_posix()
            if not (inside == LOCK or PACKAGE.fullmatch(inside)) or path.stat().st_size > LARGEST_FILE:
                raise Stop("Something in the folder is not a package file of the site.")
            try:
                found[inside] = path.read_bytes().decode("utf-8")
                read(found[inside])
            except (ValueError, RecursionError):
                raise Stop("A file in the folder is not text in JSON.") from None
    if LOCK not in found or len(found) > MOST_FILES:
        raise Stop("The lock is not among the changed files, or they are too many.")
    return found


def refuse(problem):
    raise problem


def moves(before, after):
    """"`name` 1.2.3 to 1.2.4" for each package of the lock that differs. In backticks, so that a name with @ calls nobody."""
    old, new = read(before), read(after)
    found = set()
    for place in changed_places(old, new):
        if PLACE in place and place in old["packages"] and place in new["packages"]:
            name, was, now = name_of(place), str(old["packages"][place].get("version")), str(new["packages"][place].get("version"))
            if NAME.fullmatch(name) and VERSION.fullmatch(was) and VERSION.fullmatch(now):
                found.add(f"`{name}` {was} to {now}")
    return sorted(found)


def propose(env, hub, folder, today=None, say=print):
    """One commit with the files on top of the commit that this run started from, on a branch packages/<date>, and a pull request. If
    one waits already and sits on this main, its number is handed on instead, so that it is judged again, and nothing is written. One
    that main has moved past is closed, once the new one is sure to be made."""
    base = commit_in(env, "GITHUB_SHA")
    app_is(env, PROPOSER_SLUG)
    date = today or datetime.datetime.now(datetime.timezone.utc).date()
    title = f"{TITLE}, {date.isoformat()}"

    def call(method, path, body=None, wanted=200):
        status, answer = hub.send(method, BASE + path, body)
        if status != wanted:
            raise Stop(f"GitHub answered {status or 'nothing'} to {method} {path.split('?')[0]}.")
        return answer

    main_is(hub, base)
    waiting = pulls(hub, "open")
    if len(waiting) > 1:
        raise Stop(f"{len(waiting)} package updates wait to be merged or closed. Nothing was changed.")
    stale = None
    if waiting:
        number = int(waiting[0]["number"])
        parents = [one["sha"] for one in call("GET", f"/git/commits/{waiting[0]['head']['sha']}")["parents"]]
        if parents == [base]:
            say(f"Pull request {number} waits already. It is looked at again, and nothing was written.")
            output(env, pull=number)
            return
        stale = number
    if quiet(folder):
        say("Nothing is ready to be updated. Nothing was written.")
        return
    files = read_changed(folder)
    # The owner's no stays one, also after the pull request is closed. It ends when the owner dismisses it.
    for one in pulls_closed(hub):
        if said_no(hub, one):
            raise Stop(f"The owner asked for changes in pull request {one}. Nothing was changed.")
    if stale:
        if said_no(hub, stale) or call("GET", f"/pulls/{stale}")["commits"] != 1 or len(parents) != 1:
            raise Stop(f"Pull request {stale} is behind main, and is not one that may be closed: it is the owner's. Nothing was changed.")
    for number in range(1, 20):
        branch = f"{BRANCH}{date.isoformat()}" + (f"-{number}" if number > 1 else "")
        status, _ = hub.send("GET", f"{BASE}/git/ref/heads/{branch}")
        if status == 404:
            break
        if status != 200:
            raise Stop(f"GitHub did not say whether the branch {branch} is there ({status}). Nothing was changed.")
    else:
        raise Stop("Every branch name of today is taken. Nothing was changed.")
    there = tree(hub.get, base)
    if any(path not in there or there[path][:2] != ("100644", "blob") for path in files):
        raise Stop("A file is not on main as a plain file.")
    before = {path: text_of(hub.get, there[path][2]) for path in files}
    files = {path: text for path, text in files.items() if text != before[path]}
    if LOCK not in files:
        raise Stop("The lock is the same as on main.")
    entries = [{"path": path, "mode": "100644", "type": "blob", "sha": call("POST", "/git/blobs", {"content": text, "encoding": "utf-8"}, 201)["sha"]}
               for path, text in sorted(files.items())]
    if stale:
        call("PATCH", f"/pulls/{stale}", {"state": "closed"})
        say(f"Closed pull request {stale}, which main has moved past.")
    root = call("GET", f"/git/commits/{base}")["tree"]["sha"]
    new_tree = call("POST", "/git/trees", {"base_tree": root, "tree": entries}, 201)["sha"]
    commit = call("POST", "/git/commits", {"message": f"{title}\n\nOnly package files of the site.", "tree": new_tree, "parents": [base]}, 201)["sha"]
    call("POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit}, 201)
    body = ("Proposed by packages_send.py for security notices about packages of the site. It changes only package files:\n\n"
            + "".join(f"- {one}\n" for one in moves(before[LOCK], files[LOCK]))
            + "\nThe judge App approves it only if every fixed rule of package_rules.py holds, ci is green and the built site stays the same. "
              "What the judge did not pass is for the owner in person, and so is every approval or merge that clears an update which the "
              "judge passed (.github/scripts/packages_cleared.py). No agent ever does either with the owner's account. Nothing can check "
              "that, because GitHub shows only the account.\n")

    def send(method, path, sent=None):
        status, answer = hub.send(method, BASE + path, sent)
        if status is None:
            raise Stop(f"GitHub did not answer {method} {path.split('?')[0]}.")
        return status, answer

    pull = import_evidence.open_pull(send, {"title": title, "head": branch, "base": "main", "body": body}, hub.patience, hub.ask, hub.token)
    say(f"Opened pull request {int(pull['number'])} on {branch}, commit {commit[:12]}.")
    output(env, pull=int(pull["number"]))


def pulls_closed(hub):
    """The numbers of the newest closed proposals that were not merged."""
    some = hub.get(f"{BASE}/pulls?state=closed&sort=updated&direction=desc&per_page=100")
    return [int(one["number"]) for one in some if ours(one) and not one["merged_at"]]


def merge(env, hub, say=print):
    app_is(env, PROPOSER_SLUG)
    pull, base, approved = number_in(env, "PULL"), commit_in(env, "JUDGED_BASE"), commit_in(env, "APPROVED")
    if commit_in(env, "GITHUB_SHA") != base:
        raise Stop("The approval was given on another main.")
    if pull_of(hub, pull) != approved:
        raise Stop("The pull request has a commit that was not approved.")
    sits_on(hub, approved, base)
    words = reviews_of(hub.get, pull)
    if words.get(JUDGE) != ("APPROVED", approved):
        raise Stop("The judge's last word is not a yes to this commit.")
    if owner_said_no(words):
        raise Stop("The owner says no to this pull request.")
    changes(hub.get, base, approved)
    if not ci_of(hub, approved):
        raise Stop("ci is not there, or still runs.")
    # Last, because GitHub's merge holds only the head to what is given, not main.
    main_is(hub, base)
    wanted = {"sha": approved, "merge_method": "squash", "commit_title": f"{TITLE} (#{pull})", "commit_message": "Approved by the fixed rules."}
    status, answer = hub.send("PUT", f"{BASE}/pulls/{pull}/merge", wanted)
    merged = answer.get("sha") if status == 200 and answer else None
    if not (status == 200 and answer and answer.get("merged") is True):
        # Asked for once. After no answer, or an error of GitHub's own, the pull request says whether it happened.
        found = hub.get(f"{BASE}/pulls/{pull}") if status is None or status >= 500 else {}
        if not (found.get("merged") is True and found["head"]["sha"] == approved):
            raise Stop(f"GitHub did not merge ({status or 'no answer'}).")
        merged = found["merge_commit_sha"]
    if not landed(hub.get, merged, approved):
        raise Stop(f"Merged, but main had moved: what is on main now was never built or compared. A person is needed for commit {str(merged)[:40]}.")
    say(f"Merged commit {approved} of pull request {pull}.")


def main(argv, env=os.environ, ask=None, today=None, say=print):
    if argv not in (["propose"], ["merge"]):
        say("usage: packages_send.py propose | merge")
        return 2

    def work():
        hub = Hub(env.get("GH_TOKEN"), ask)
        merge(env, hub, say) if argv == ["merge"] else propose(env, hub, pathlib.Path(env["RUNNER_TEMP"]) / "changed", today, say)

    return run(argv[0], work, env, say)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
