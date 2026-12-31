#!/usr/bin/env python3
"""Says yes or no to an update of the site's packages that packages_send.py proposed. No workflow runs this yet.

  packages_judge.py build main     builds main, and gives the hash of the site
  packages_judge.py build update   asks every rule, builds the proposed commit, and gives the hash of the site
  packages_judge.py judge          asks every rule again, waits for ci, and approves that exact commit, as the judge App

It does nothing unless HANDS_OFF is exactly "on". It believes nothing that the proposal says of itself: it takes the number of a pull
request, and fetches the rest from GitHub, npm and OSV. The rules are those of package_rules.py as they are on main, which has to be
the commit that this run started from. build runs without a key, and judge runs nothing of a package. The only yes is the approval
of one commit. Whatever cannot be told is a no, and then the update is the owner's.

The two builds are two jobs, on two machines: the one that builds main never sees a new package, and the one that builds the update
cannot say what main gives. Each hands over "commit:hash of its site" as the output of a job, and the judge wants the same hash. An
approval does not decide what is deployed: packages_cleared.py and site.yml build the last packages that were cleared, once more. So a
build here that lies about main gets a merge and no bytes on the site.
"""

import base64
import datetime
import hashlib
import http.client
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "bootstrap" / "scripts"))
import patient  # noqa: E402

import import_evidence  # noqa: E402
import packages_try  # noqa: E402
from import_evidence import REPO, Stop  # noqa: E402
from package_rules import LOCK, NAME, PACKAGE, PLACE, Broken, changed_places, name_of, read, rules  # noqa: E402
from packages_find import KNOWN, LARGEST, NPM, OSV  # noqa: E402

# Who is who: the name and GitHub's number of the account, both. A name can be taken again by somebody else, a number cannot. The two
# Apps are not made yet. Their numbers are written here by the owner, and until then nothing of theirs is taken. One proposes and
# merges, one judges.
PROPOSER_SLUG, JUDGE_SLUG = "oplf-svg-packages", "oplf-svg-judge"
PROPOSER, JUDGE = (f"{PROPOSER_SLUG}[bot]", 0), (f"{JUDGE_SLUG}[bot]", 0)
OWNER = ("oplf-svg", 228823995)
# GitHub's number of the App that runs workflows.
ACTIONS = 15368
DIGEST = re.compile(r"[0-9a-f]{64}")
BRANCH = "packages/"
BASE = f"/repos/{REPO}"
HEX = re.compile(r"[0-9a-f]{40}")
NOTICE = re.compile(r"[A-Z]{2,10}-[0-9A-Za-z-]{4,40}")
SHORT = "application/vnd.npm.install-v1+json"
# The lock and every package.json of the site are far below both.
MOST_FILES = 20
LARGEST_FILE = 4 * 1024 * 1024
# How often ci is asked for, and how long between.
TRIES, BETWEEN = 30, 60
PAGES = 10
# What an answer that is not of the expected form can raise.
UNREADABLE = (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, subprocess.SubprocessError)


def on(env):
    """The owner's switch. Exactly this word: a workflow's own "==" would take "ON" too."""
    return env.get("HANDS_OFF") == "on"


def app_is(env, slug):
    """The token is of the App that it has to be. A wrong one fails here and aloud, before anything is written."""
    if env.get("APP_SLUG") != slug:
        raise Stop(f"The token is not of the App {slug}.")


def number_in(env, name):
    said = env.get(name, "")
    if not re.fullmatch(r"[1-9][0-9]{0,19}", said):
        raise Stop(f"{name} is not the number that it has to be.")
    return int(said)


def commit_in(env, name):
    said = env.get(name, "")
    if not HEX.fullmatch(said):
        raise Stop(f"{name} is not a commit.")
    return said


class Hub:
    """GitHub's API with one token. A question is asked again after a bad moment (patient.py), a change never is."""

    def __init__(self, token, ask=None, patience=None):
        if not token:
            raise Stop("GH_TOKEN is not set.")
        self.token, self.ask, self.patience = token, ask or import_evidence.github, patience or patient.Patience()

    def send(self, method, path, body=None):
        """(status, answer). No answer at all is (None, None)."""
        def once():
            return self.ask(method, path, body, self.token)

        try:
            return tuple(self.patience(once, lambda answer: answer[0]) if method == "GET" else once())[:2]
        except (OSError, http.client.HTTPException, ValueError):
            return None, None

    def get(self, path):
        status, answer = self.send("GET", path)
        if status != 200 or answer is None:
            raise Stop(f"GitHub answered {status or 'nothing'} to {path.split('?')[0]}.")
        return answer


def fetched(url, body=None, accept="application/json", opener=urllib.request.urlopen, patience=None):
    """The JSON at an address of npm or OSV. Only questions are asked there."""
    def once():
        data = None if body is None else json.dumps(body).encode()
        with opener(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "Accept": accept}), timeout=60) as reply:
            return reply.read(LARGEST + 1)

    text = (patience or patient.Patience())(once)
    if len(text) > LARGEST:
        raise Broken("An answer is too long.")
    return json.loads(text)


def registry_of(get):
    """npm's document of a package, from both of its answers: only the short one says hasInstallScript, only the long one says when
    a version came. Where both say something of a version, they have to say the same."""
    known = {}

    def registry(name):
        if not NAME.fullmatch(name):
            raise Broken("A name is not a package of npm.")
        if name not in known:
            url = NPM + urllib.parse.quote(name, safe="@")
            long, short = get(url), get(url, accept=SHORT)
            if long["name"] != name or short["name"] != name or set(long["versions"]) != set(short["versions"]):
                raise Broken("npm's two answers do not name the same versions of one package.")
            versions = {}
            for version, one in long["versions"].items():
                other = short["versions"][version]
                if any(json.dumps(one[key], sort_keys=True) != json.dumps(other[key], sort_keys=True) for key in set(one) & set(other)):
                    raise Broken("npm's two answers do not agree.")
                versions[version] = one | other
            known[name] = {"name": name, "time": long["time"], "versions": versions}
        return known[name]

    return registry


def notices_of(get):
    """The notices that OSV has for a version and has not withdrawn. The known attack is in each question, so that no question is
    answered with nothing."""
    known, withdrawn, malicious = {}, {}, set()

    def stands(notice):
        if notice not in withdrawn:
            record = get(OSV + "vulns/" + notice)
            if record["id"] != notice:
                raise Broken("OSV answered about another notice.")
            withdrawn[notice] = bool(record.get("withdrawn"))
            if any(str(one).startswith("MAL-") for one in [notice, *record.get("aliases", [])]):
                malicious.add(notice)
        return not withdrawn[notice]

    def notices(name, version):
        if (name, version) not in known:
            queries = [{"package": {"ecosystem": "npm", "name": one}, "version": at} for one, at in (KNOWN, (name, version))]
            results = get(OSV + "querybatch", {"queries": queries})["results"]
            if len(results) != 2 or any(result.get("next_page_token") for result in results):
                raise Broken("OSV did not answer every question in full.")
            if not any(one["id"].startswith("MAL-") for one in results[0].get("vulns", [])):
                raise Broken("OSV does not know an attack that it has to know.")
            ids = [one["id"] for one in results[1].get("vulns", [])]
            if not all(NOTICE.fullmatch(one) for one in ids):
                raise Broken("OSV named a notice in an unknown form.")
            known[name, version] = [one for one in ids if stands(one)]
        return known[name, version]

    notices.malicious = malicious
    return notices


def no_malware(before, after, notices):
    """Stops if a version that the update takes away has a notice that calls it an attack. Somebody has to look at what it did, and
    main's own build would still run it."""
    old, new = read(before), read(after)
    for place in changed_places(old, new):
        if PLACE in place and place in old["packages"]:
            name, version = old["packages"][place].get("name", name_of(place)), old["packages"][place]["version"]
            if any(one in notices.malicious for one in notices(name, version)):
                raise Stop("A notice says that a package here is an attack. A person looks.")


def tree(get, commit):
    """{path: (mode, type, id)} of everything in a commit that is not a folder."""
    found = get(f"{BASE}/git/trees/{get(f'{BASE}/git/commits/{commit}')['tree']['sha']}?recursive=1")
    if found.get("truncated") is not False:
        raise Stop("GitHub did not give the whole list of files.")
    entries = {one["path"]: (one["mode"], one["type"], one["sha"]) for one in found["tree"] if one["type"] != "tree"}
    if len(entries) != sum(one["type"] != "tree" for one in found["tree"]):
        raise Stop("GitHub named a file twice.")
    return entries


def text_of(get, blob):
    found = get(f"{BASE}/git/blobs/{blob}")
    if found["encoding"] != "base64":
        raise Stop("GitHub did not give a file as it has to be.")
    data = base64.b64decode(found["content"])
    if len(data) > LARGEST_FILE or hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != blob:
        raise Stop("A file is too large, or is not the one that was asked for.")
    return data.decode("utf-8")


def changes(get, base, head):
    """(before, after), {path: text} of every file that differs. Only package files of the site may, and they stay plain files."""
    old, new = tree(get, base), tree(get, head)
    differ = sorted(path for path in set(old) | set(new) if old.get(path) != new.get(path))
    if not differ or len(differ) > MOST_FILES:
        raise Stop(f"{len(differ)} files differ.")
    for path in differ:
        if not (path == LOCK or PACKAGE.fullmatch(path)) or path not in old or path not in new or old[path][:2] != ("100644", "blob") or new[path][:2] != ("100644", "blob"):
            raise Stop("Something differs that is not the content of a package file of the site.")
    return tuple({path: text_of(get, side[path][2]) for path in differ} for side in (old, new))


def pull_of(hub, pull):
    """The head of a pull request that is one to judge: open, of the proposer, a branch of this repository, onto main."""
    found = hub.get(f"{BASE}/pulls/{pull}")
    if not (found["state"] == "open" and found["draft"] is False and found["base"]["ref"] == "main" and found["base"]["repo"]["full_name"] == REPO
            and found["head"]["repo"]["full_name"] == REPO and found["head"]["ref"].startswith(BRANCH) and who(found["user"]) == PROPOSER):
        raise Stop(f"Pull request {pull} is not an open package update of {PROPOSER[0]}.")
    head = found["head"]["sha"]
    if not HEX.fullmatch(head):
        raise Stop("GitHub named a commit that is none.")
    return head


def main_is(hub, base):
    """main is still the commit that this run started from, so the code that runs is main's."""
    if hub.get(f"{BASE}/git/ref/heads/main")["object"]["sha"] != base:
        raise Stop("main has moved since this run started.")


def sits_on(hub, head, base):
    """One commit on top of main, so that what was judged is what main becomes."""
    if [one["sha"] for one in hub.get(f"{BASE}/git/commits/{head}")["parents"]] != [base]:
        raise Stop("The update is not one commit on main as it is now.")


def proposed(env, hub):
    """(number, main's commit, head) of the update that this run is about."""
    pull, base = number_in(env, "PULL"), commit_in(env, "GITHUB_SHA")
    head = pull_of(hub, pull)
    main_is(hub, base)
    sits_on(hub, head, base)
    return pull, base, head


def checked(hub, base, head, get, now):
    """The files of the update, after every fixed rule has said yes."""
    before, after = changes(hub.get, base, head)
    notices = notices_of(get)
    broken = rules(before, after, registry_of(get), notices, now)
    if broken:
        raise Stop("Not allowed:\n" + "\n".join(f"- {rule}" for rule in broken))
    no_malware(before[LOCK], after[LOCK], notices)
    return before, after


def ci_of(hub, head):
    """True if the check ci is green for this commit, False if it is not there or still runs. Anything else is a no."""
    found = hub.get(f"{BASE}/commits/{head}/check-runs?check_name=ci&filter=latest&per_page=100")
    runs = found["check_runs"]
    if found["total_count"] != len(runs):
        raise Stop("GitHub did not give every check run.")
    if any(run["name"] != "ci" or run["head_sha"] != head or run["app"]["id"] != ACTIONS for run in runs):
        raise Stop("A check run with the name ci is not the one of ci.")
    if any(run["status"] == "completed" and run["conclusion"] != "success" for run in runs):
        raise Stop("ci is not green.")
    return bool(runs) and all(run["status"] == "completed" for run in runs)


def who(user):
    """A user as this file names one. GitHub has none for an account that is gone."""
    return (user.get("login"), user.get("id")) if user else (None, None)


def reviews_of(get, pull):
    """{(name, number): (state, commit)}: each one's last word that decides something."""
    words = {}
    for page in range(1, PAGES + 1):
        some = get(f"{BASE}/pulls/{pull}/reviews?per_page=100&page={page}")
        for one in some:
            if one["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
                words[who(one["user"])] = (one["state"], one["commit_id"])
        if len(some) < 100:
            return words
    raise Stop("There are more reviews than are read.")


def owner_said_no(words):
    """The owner's no always wins. A yes or no that was taken back counts as a no, because whoever may write can take one back. A
    stranger's review decides nothing: anybody can write one."""
    return words.get(OWNER, ("",))[0] in ("CHANGES_REQUESTED", "DISMISSED")


def landed(get, merged, head):
    """Whether what reached main is exactly what was approved: the same files, on the same commit of main. GitHub's merge holds only
    the head to what is given, so main can move under it."""
    one, other = get(f"{BASE}/git/commits/{merged}"), get(f"{BASE}/git/commits/{head}")
    parents = [[parent["sha"] for parent in commit["parents"]] for commit in (one, other)]
    return len(parents[1]) == 1 and parents[0] == parents[1] and one["tree"]["sha"] == other["tree"]["sha"]


def site_hash(folder):
    """One hash of every file of a built site, by name and content. Folders are left out, because an artifact drops empty ones."""
    folder, found = pathlib.Path(folder), []
    if folder.is_symlink() or not folder.is_dir():
        raise Stop("There is no built site.")
    for place, folders, files in os.walk(folder, onerror=unreadable):
        for name in [*folders, *files]:
            path = pathlib.Path(place, name)
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise Stop("Something in the site is neither a file nor a folder.")
        for name in files:
            path = pathlib.Path(place, name)
            found.append((path.relative_to(folder).as_posix().encode(), hashlib.sha256(path.read_bytes()).hexdigest()))
    if not found:
        raise Stop("The built site is empty.")
    return hashlib.sha256(b"".join(b"%d:%s%s\n" % (len(name), name, content.encode()) for name, content in sorted(found))).hexdigest()


def unreadable(problem):
    raise problem


def output(env, **values):
    with open(env["GITHUB_OUTPUT"], "a") as file:
        file.writelines(f"{name}={value}\n" for name, value in values.items())


def built(before, after, copied=packages_try.copy, inside=packages_try.contained):
    """The hash of the site of main, with these files in the place of main's. Those are only given after the rules have said yes."""
    with tempfile.TemporaryDirectory() as place:
        repo = pathlib.Path(place).resolve() / "1"
        copied(repo)
        for path, text in after.items():
            if (repo / path).read_text(encoding="utf-8") != before[path]:
                raise Stop("The copy of main is not main.")
            (repo / path).write_text(text, encoding="utf-8")
        return site_hash(packages_try.build(repo, inside))


def build_main(env, **how):
    base = commit_in(env, "GITHUB_SHA")
    output(env, built=f"{base}:{built({}, {}, **how)}")


def build_update(env, hub, get, now, **how):
    _, base, head = proposed(env, hub)
    output(env, built=f"{head}:{built(*checked(hub, base, head, get, now), **how)}")


def same_builds(env, base, head):
    """Both builds are of these commits, and gave the same site."""
    found = [(env.get(name) or "").split(":") for name in ("BUILT_MAIN", "BUILT_UPDATE")]
    if not ([one[0] for one in found] == [base, head] and all(len(one) == 2 and DIGEST.fullmatch(one[1]) for one in found) and found[0][1] == found[1][1]):
        raise Stop("The builds of main and of this commit did not give the same site.")


def judge(env, hub, get, now, say=print, sleep=time.sleep, waiting=None):
    import packages_cleared  # It uses this file, so it cannot be imported at the top.

    pull, base, head = proposed(env, hub)
    app_is(env, JUDGE_SLUG)
    # site.yml could not build the packages of before any more: a second update on top is a person's.
    if (waiting or packages_cleared.waiting)(hub.get, base):
        raise Stop("main carries a package update that is not cleared.")
    checked(hub, base, head, get, now)
    same_builds(env, base, head)
    for _ in range(TRIES):
        if ci_of(hub, head):
            break
        sleep(BETWEEN)
    else:
        raise Stop("ci has not ended.")
    # The wait was long: look once more. The merge looks again, too.
    if pull_of(hub, pull) != head:
        raise Stop("The pull request has a new commit.")
    main_is(hub, base)
    if owner_said_no(reviews_of(hub.get, pull)):
        raise Stop("The owner says no to this pull request.")
    body = ("Every fixed rule of package_rules.py holds, ci is green, and the site that is built from this commit is the same, byte for byte, "
            "as the one built from main. This approves this commit only.")
    status, answer = hub.send("POST", f"{BASE}/pulls/{pull}/reviews", {"commit_id": head, "event": "APPROVE", "body": body})
    if not (status == 200 and answer and answer.get("state") == "APPROVED" and answer.get("commit_id") == head):
        # Asked for once. Whether it arrived all the same, GitHub's list says.
        if reviews_of(hub.get, pull).get(JUDGE) != ("APPROVED", head):
            raise Stop(f"GitHub did not take the approval ({status or 'no answer'}).")
    say(f"Approved commit {head} of pull request {pull}.")
    output(env, approved=head, base=base)


def ours(pull):
    """Whether a pull request is a proposal: the proposer's, from a branch of this repository. A stranger's with the same name is not."""
    head = pull["head"]
    return bool(head["repo"]) and head["repo"]["full_name"] == REPO and who(pull["user"]) == PROPOSER and head["ref"].startswith(BRANCH)


def judged(get, repo, pull, commit, ask=fetched, env=os.environ):
    """For watch.py: whether a commit of main is a package update that the judge approved, that is exactly what was approved and that
    still passes the rules. get(path)
    is GitHub's answer. The rules are asked again, so that the judge's word alone is not enough. No answer of npm or OSV is no. What
    get raises for GitHub is left to the caller, whose look then fails."""
    if not on(env) or repo != REPO:
        return False
    try:
        if not ours(pull):
            return False
        words = reviews_of(get, pull["number"])
        if words.get(JUDGE) != ("APPROVED", pull["head"]["sha"]) or owner_said_no(words) or not landed(get, commit["sha"], pull["head"]["sha"]):
            return False
        before, after = changes(get, commit["parents"][0]["sha"], commit["sha"])
        merged = datetime.datetime.fromisoformat(pull["merged_at"].replace("Z", "+00:00"))
        return rules(before, after, registry_of(ask), notices_of(ask), merged) == []
    except (Stop, Broken, *UNREADABLE):
        return False


def run(command, work, env, say):
    """0 if done, or if the switch is off. 1 if not."""
    if not on(env):
        say("HANDS_OFF is not on. Nothing was asked or changed.")
        return 0
    try:
        work()
    except (Stop, Broken, packages_try.Failed) as reason:
        say(f"No. {reason}")
        return 1
    except UNREADABLE as problem:
        # An answer that cannot be read may quote itself, so only the kind of problem is said.
        say(f"No. {command} could not tell: {type(problem).__name__}.")
        return 1
    return 0


def main(argv, env=os.environ, ask=None, get=fetched, now=None, say=print):
    if argv not in (["build", "main"], ["build", "update"], ["judge"]):
        say("usage: packages_judge.py build main|update | judge")
        return 2
    now = now or datetime.datetime.now(datetime.timezone.utc)

    def work():
        if argv == ["build", "main"]:
            return build_main(env)
        hub = Hub(env.get("GH_TOKEN"), ask)
        return build_update(env, hub, get, now) if argv[0] == "build" else judge(env, hub, get, now, say=say)

    return run(argv[0], work, env, say)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
