#!/usr/bin/env python3
"""Which packages are cleared, so that a site with an update that went without a person can still be deployed without one. site.yml runs
this before every look and deploy.

  packages_cleared.py cleared           says ref=<commit> if main carries one change that is not cleared, ref=none if it carries none
  packages_cleared.py restore           puts the package files of the commit in REF over this one's
  packages_cleared.py hash              says digest=<hash of the built site in site/out>
  packages_cleared.py same              says digest=<the hash that goes out>, from REF, OLD (cleared packages) and NEW (this commit's):
                                        with cleared ones to build, NEW has to be OLD
  packages_cleared.py check             what a job downloaded into site/out has to have the hash in DIGEST
  packages_cleared.py moving <commit>   for a person: what moving TRUSTED to that commit of main would clear, before it is moved

A package could behave in a comparison and not later, so no comparison clears one. Every commit is built twice, on two machines, from
the same source: A with the cleared package files, B with this commit's. Only bytes that are A's go out. A never runs an uncleared
package, so a package that waits, or that lies in B, gives a difference and nothing else. The same holds if the build of the update in
packages.yml was lied to and said main's hash: that gets a merge, and site.yml, which builds both itself, stops loudly.

The rule, for people. A change of the package files, counted from TRUSTED on, is cleared only by the owner, in person: they approved the very
head that was merged and what landed is what stood there, file for file where it changed, or they merged its pull request themselves and
it never was set to merge by itself. Whoever else merged it, a person or an App, and a commit that no pull request brought, needs clearing. The owner in person approves what the
judge did not pass, and also whatever clears what the judge passed. No agent ever approves or merges with the owner's account: this
code sees only the account, so that is a rule and not a check.

While one change waits, every later change of the package files waits with it. It stops waiting when the owner approves it, when the
package files are the cleared ones again, or, if the judge approved it as it landed, when none of the versions that it brought is in the
lock any more: the fixed rules limit what else it can hold.

One change that waits has to be an update that the judge approved, without a notice of an attack. Then it is built beside the cleared
ones. Two, or anything else, or anything that cannot be told, need the owner. Nothing here asks HANDS_OFF, because what was merged
stays on main.

The ways back, each of which ends with a new run of site.yml on main (a merge of site/ or of this file starts one, and so does "Run
workflow"; "Re-run all jobs" of an old run does not see a newer main):
  1. The owner in person approves the pull request of the change, also after its merge. Then "Run workflow".
     Nobody can approve a pull request of their own: the owner's own, merged by itself, takes way 2 or 3.
  2. Put the packages back, with a pull request that the owner approves, or merges by hand. The versions with the notice are back then, and the
     build stops on them: the same pull request names them in site/scripts/looked-at.json, with a reason and a last day. Turn HANDS_OFF
     off before, or the same update is proposed again. After a change that the judge did not approve as it landed, the package files
     have to be exactly the cleared ones: taking its versions out is not enough.
  3. Move TRUSTED below, with a pull request that the owner in person approves. First run "moving <commit>" and read what it clears.
  4. GitHub does not answer. After a change of the packages since TRUSTED, this asks GitHub who decided about it, for some minutes,
     and then stops everything, an urgent fix too. Wait and "Run workflow", or take way 3 to main's newest commit: it asks GitHub
     nothing about what is before TRUSTED. A deploy that changes no package compared with what is live asks all the same: an
     update that is not cleared can be live already, because both builds gave the same site, so "as live" does not say "cleared".
"""

import json
import os
import pathlib
import re
import subprocess
import sys
import time

from import_evidence import Stop
from package_rules import LOCK, PACKAGE, PLACE, Broken, name_of, read
from packages_judge import (BASE, HEX, JUDGE, OWNER, PAGES, REPO, UNREADABLE, Hub, commit_in, fetched, no_malware, notices_of, output, ours,
                            owner_said_no, reviews_of, site_hash, text_of, tree, who)

ROOT = pathlib.Path(__file__).resolve().parents[2]
# main before there was any update without a person.
TRUSTED = "0e358e905786b4e1b69dcc0d9685e0dde2bfb4a8"


# What is waited before each new try when GitHub did not answer, in seconds, all questions of a run together.
WAITS = (30, 60, 120)


def patiently(get, sleep):
    """get, asked again after a wait. Only for questions."""
    waits = iter(WAITS)

    def ask(path):
        while True:
            try:
                return get(path)
            except Stop:
                wait = next(waits, None)
                if wait is None:
                    raise
                sleep(wait)

    return ask


def git(*words, root=ROOT):
    return subprocess.run(["git", *words], cwd=root, capture_output=True, text=True, check=True).stdout


def is_package(path):
    return path == LOCK or bool(PACKAGE.fullmatch(path))


def files_of(commit, run=git):
    """{path: (mode, type, id)} of the package files of a commit."""
    found = {}
    for line in run("ls-tree", "-r", "-z", commit, "--", "site").split("\0"):
        if line:
            what, path = line.split("\t", 1)
            if is_package(path):
                found[path] = tuple(what.split(" "))
    if LOCK not in found:
        raise Stop("A commit has no lock.")
    return found


def brought(get, sha):
    """The merged pull requests that brought this commit to main. Merged by rebase, a commit is not the one that its pull request names."""
    return [one for one in get(f"{BASE}/commits/{sha}/pulls?per_page=100") if one["merged_at"]
            and one["base"]["ref"] == "main" and one["base"]["repo"]["full_name"] == REPO]


def as_approved(get, pull, files):
    """Whether these package files are the ones at the head of the pull request, which is what was looked at."""
    return {path: entry for path, entry in tree(get, pull["head"]["sha"]).items() if is_package(path)} == files


def held_to_the_rules(get, pulls, files):
    """Whether the judge approved what landed. The fixed rules limit what that can hold, so it is gone once its versions are."""
    return any(as_approved(get, pull, files) and any(login == JUDGE[0] and word == ("APPROVED", pull["head"]["sha"])
                                                     for (login, _), word in reviews_of(get, pull["number"]).items()) for pull in pulls)


def only_as_seen(before, after, seen):
    """Whether everything that changed from before to after is in seen as it came to be. None: not there."""
    if before == after:
        return True
    if all(isinstance(one, dict) for one in (before, after, seen)):
        return all(only_as_seen(before.get(key), after.get(key), seen.get(key)) for key in set(before) | set(after))
    return after == seen


def landed_as_seen(get, pull, sha, run=git):
    """Whether each package file that this commit changed holds, where it changed, what stood at the head of the pull request. Merged
    behind another change, a file is a mix of both, and the other's part is no part of this commit."""
    old, new, seen = files_of(f"{sha}^", run), files_of(sha, run), tree(get, pull["head"]["sha"])
    for path in set(old) | set(new):
        if old.get(path) == new.get(path) or new.get(path) == seen.get(path):
            continue
        entries = (old.get(path), new.get(path), seen.get(path))
        if not all(entry and entry[:2] == ("100644", "blob") for entry in entries):
            return False
        texts = (run("show", f"{sha}^:{path}"), run("show", f"{sha}:{path}"), text_of(get, entries[2][2]))
        if not only_as_seen(*(json.loads(text) for text in texts)):
            return False
    return True


# What GitHub writes on a pull request that was ever set to merge by itself.
BY_ITSELF = ("auto_merge_enabled", "auto_squash_enabled", "auto_rebase_enabled", "added_to_merge_queue")


def merged_by_hand(get, number):
    """Whether this pull request never was set to merge by itself. Where it was, GitHub names as merger who switched that on, also
    when a later head went in."""
    for page in range(1, PAGES + 1):
        some = get(f"{BASE}/issues/{number}/events?per_page=100&page={page}")
        if any(one["event"] in BY_ITSELF for one in some):
            return False
        if len(some) < 100:
            return True
    raise Stop("There are more events than are read.")


def decided(get, pulls, sha, run=git):
    """Whether the owner decided about this commit: approved the very head that was merged, or merged it by hand. Where GitHub names more
    than one pull request, about each: a yes to one says nothing about what another brought."""
    def about(pull):
        if reviews_of(get, pull["number"]).get(OWNER) == ("APPROVED", pull["head"]["sha"]) and landed_as_seen(get, pull, sha, run):
            return True
        return who(get(f"{BASE}/pulls/{pull['number']}")["merged_by"]) == OWNER and merged_by_hand(get, pull["number"])

    return bool(pulls) and all(about(pull) for pull in pulls)


def versions(commit, run=git):
    """{(name, version)} of everything in the lock of a commit."""
    packages = read(run("show", f"{commit}:{LOCK}"))["packages"]
    return {(entry.get("name", name_of(place)), entry["version"]) for place, entry in packages.items() if PLACE in place and "version" in entry}


def uncleared(get, head, run=git):
    """(the newest cleared commit, the changes of the package files after it, oldest first)."""
    run("merge-base", "--is-ancestor", TRUSTED, head)
    changes = run("log", "--first-parent", "--reverse", "--format=%H", f"{TRUSTED}..{head}", "--", LOCK, ":(glob)site/**/package.json").split()
    # new: what each change that the owner did not decide about brought with it.
    cleared, waiting, new = TRUSTED, [], []
    for sha in changes:
        files = files_of(sha, run)
        if files == files_of(cleared, run):
            cleared, waiting, new = sha, [], []
            continue
        pulls = brought(get, sha)
        by_owner = decided(get, pulls, sha, run)
        if not waiting and by_owner:
            cleared = sha
            continue
        waiting.append(sha)
        if not by_owner:
            # Anything else may carry what no version shows, such as a script: it never counts as gone this way.
            new.append(versions(sha, run) - versions(f"{sha}^", run) if held_to_the_rules(get, pulls, files) else set())
        # Reverted: nothing of what waited is left.
        if all(some and not some & versions(sha, run) for some in new):
            cleared, waiting, new = sha, [], []
    return cleared, waiting


def waiting(get, head, run=git):
    """For the judge: whether there is an update that is not cleared."""
    return bool(uncleared(get, head, run)[1])


def cleared_for(get, head, ask=fetched, run=git):
    """The commit whose packages have to be built beside this one's, or "" if every change is cleared. Stop: a person is needed."""
    cleared, changes = uncleared(get, head, run)
    if not changes:
        return ""
    if len(changes) > 1:
        raise Stop(f"{len(changes)} changes of the packages are not cleared.")
    sha = changes[0]
    pulls = brought(get, sha)
    if len(pulls) != 1:
        raise Stop(f"Commit {sha[:12]} changed the packages and is not the merge of one pull request.")
    pull = pulls[0]
    words = reviews_of(get, pull["number"])
    if owner_said_no(words):
        raise Stop(f"The owner does not say yes to commit {sha[:12]}.")
    if not (ours(pull) and words.get(JUDGE) == ("APPROVED", pull["head"]["sha"]) and as_approved(get, pull, files_of(sha, run))):
        raise Stop(f"Commit {sha[:12]} changed packages without the owner's decision, and is not an update that the judge approved as it is.")
    no_malware(run("show", f"{cleared}:{LOCK}"), run("show", f"{sha}:{LOCK}"), notices_of(ask))
    return cleared


def restore(commit, root=ROOT):
    """The package files of that commit, over the ones that are there."""
    run = lambda *words: git(*words, root=root)
    there, wanted = files_of("HEAD", run), files_of(commit, run)
    for path in set(there) - set(wanted):
        (root / path).unlink()
    for path, (mode, kind, blob) in wanted.items():
        if (mode, kind) != ("100644", "blob"):
            raise Stop("A package file of that commit is no plain file.")
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(subprocess.run(["git", "cat-file", "blob", blob], cwd=root, capture_output=True, check=True).stdout)


def holds(found, wanted, words="This is not the site that has to go out."):
    if not re.fullmatch(r"[0-9a-f]{64}", wanted or "") or found != wanted:
        raise Stop(words)


def scripts(commit, path, run=git):
    """{name: command} of a package.json of a commit; none if it is not there."""
    return json.loads(run("show", f"{commit}:{path}")).get("scripts", {}) if path in files_of(commit, run) else {}


def installers(commit, run=git):
    """{name@version} of the lock of a commit that runs a script when it is installed."""
    return {f"{entry.get('name', name_of(place))}@{entry.get('version')}" for place, entry in read(run("show", f"{commit}:{LOCK}"))["packages"].items()
            if PLACE in place and entry.get("hasInstallScript")}


def moving(commit, say, run=git):
    """What moving TRUSTED to this commit would clear, asked of the history alone."""
    if not HEX.fullmatch(commit):
        raise Stop("That is not a commit.")
    try:
        run("merge-base", "--is-ancestor", commit, "origin/main")
    except subprocess.CalledProcessError:
        raise Stop("That commit is not on main, as far as origin/main here says: git fetch first.") from None
    run("merge-base", "--is-ancestor", TRUSTED, commit)
    say(f"Moving TRUSTED to {commit[:12]} clears each of these, whoever approved it or did not:")
    for line in run("log", "--first-parent", "--reverse", "--format=%H %s", f"{TRUSTED}..{commit}", "--", LOCK,
                    ":(glob)site/**/package.json").splitlines():
        sha, subject = line.split(" ", 1)
        new = sorted(f"{name}@{version}" for name, version in versions(sha, run) - versions(f"{sha}^", run))
        say(f"{sha[:12]} {ascii(subject)}: {', '.join(new) or 'no new version'}")
        # What runs a command is said by itself. ascii() lets nothing of a file steer the terminal.
        for path in sorted(path for path in set(files_of(sha, run)) | set(files_of(f"{sha}^", run)) if path != LOCK):
            old, now = scripts(f"{sha}^", path, run), scripts(sha, path, run)
            for name in sorted(set(old) | set(now)):
                if old.get(name) != now.get(name):
                    say(f"  SCRIPT {path} {ascii(name)}: {ascii(now[name]) if name in now else 'removed'}")
        for one in sorted(installers(sha, run) - installers(f"{sha}^", run)):
            say(f"  RUNS AT INSTALL {one}")


def work(command, env, ask, get_notices, say, folder, sleep, root):
    if command == "cleared":
        get = patiently(Hub(env.get("GH_TOKEN"), ask).get, sleep)
        ref = cleared_for(get, commit_in(env, "GITHUB_SHA"), get_notices, lambda *words: git(*words, root=root))
        say(f"Built beside this commit's packages: those of {ref}." if ref else "No package update waits for the owner: one build.")
        output(env, ref=ref or "none")
    elif command == "restore":
        ref = env.get("REF") or ""
        if not HEX.fullmatch(ref):
            raise Stop("That is not a commit.")
        restore(ref)
    elif command == "hash":
        output(env, digest=site_hash(folder))
    elif command == "same":
        # Which one counts is decided here, so that an empty output of a job that failed never falls back to the other.
        ref = env.get("REF") or ""
        # An empty one is a job that did not say: that is unknown, not "none".
        if not (ref == "none" or HEX.fullmatch(ref)):
            raise Stop("Which packages have to be built beside this commit's was not told.")
        wanted = env.get("OLD" if ref != "none" else "NEW")
        holds(env.get("NEW"), wanted, "The two builds did not give the same site, so nothing goes out. The ways back stand at the top of "
                                      ".github/scripts/packages_cleared.py.")
        output(env, digest=wanted)
    else:
        holds(site_hash(folder), env.get("DIGEST"))
        say("This is the site that has to go out.")


def main(argv, env=os.environ, ask=None, get=fetched, say=print, folder=ROOT / "site/out", root=ROOT, sleep=time.sleep):
    if not (argv in (["cleared"], ["restore"], ["hash"], ["same"], ["check"]) or len(argv) == 2 and argv[0] == "moving"):
        say("usage: packages_cleared.py cleared|restore|hash|same|check | moving <commit>")
        return 2
    try:
        if argv[0] == "moving":
            moving(argv[1], say, lambda *words: git(*words, root=root))
        else:
            work(argv[0], env, ask, get, say, folder, sleep, root)
    except (Stop, Broken) as reason:
        if argv == ["cleared"]:
            say("The ways back stand at the top of .github/scripts/packages_cleared.py.")
        say(f"A person is needed. {reason}")
        return 1
    except UNREADABLE as problem:
        say(f"A person is needed. It could not be told: {type(problem).__name__}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
