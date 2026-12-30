#!/usr/bin/env python3
"""Fetches the evidence on file again, and offers it to main as a pull request. import.yml runs it, once a week.

  import_evidence.py fetch     runs the importers of the site, and puts each file that changed aside for the next job
  import_evidence.py propose   checks what was put aside, and opens a pull request with it, as the App oplf-svg-import

The two halves run in two jobs. fetch has a token that can only read, and runs the importers, which read GitHub's public answers
with gh. propose holds the App's token, and runs nothing of the site: it takes only the six files named here, only if each is
JSON, and writes them with GitHub's API, so that GitHub signs the commit as the App. The token is never printed or written.
"""

import datetime
import http.client
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "bootstrap" / "scripts"))
import patient  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPO = "oplf-svg/cloud-labs"
API = "https://api.github.com"
# The importers, in the order in which they run, and the one file that each writes. Nothing else may change.
IMPORTERS = {
    "import-runs.mjs": "site/packages/core/data/runs.json",
    "import-deploys.mjs": "site/packages/core/data/deploys.json",
    "import-receivers.mjs": "site/packages/core/data/receiver-runs.json",
    "import-nights.mjs": "site/packages/core/data/nights.json",
    "import-live.mjs": "site/pages/src/live/copy.json",
    "import-repairs.mjs": "site/evidence/repairs.json",
}
FILES = {pathlib.PurePath(path).name: path for path in IMPORTERS.values()}
# Today the largest is about 80 kB. A file that grows far beyond that is no longer a diff that a person can read.
LARGEST = 1024 * 1024


class Stop(Exception):
    """Why it stopped. Never holds a token."""


def run(command, cwd=ROOT, env=None):
    done = subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if done.returncode:
        raise Stop(f"{' '.join(command[:2])} did not work:\n{done.stderr[-2000:]}")
    return done.stdout


def fetch(env=os.environ, runner=run):
    """Runs each importer, and says whether anything changed. What changed goes into $RUNNER_TEMP/evidence."""
    if not env.get("GH_TOKEN"):
        raise Stop("GH_TOKEN is not set: the importers need gh, and gh needs a token, even for public logs.")
    aside = pathlib.Path(env["RUNNER_TEMP"]) / "evidence"
    aside.mkdir(parents=True, exist_ok=True)
    for script in IMPORTERS:
        print(f"== {script}", flush=True)
        print(runner(["node", f"scripts/{script}"], cwd=ROOT / "site", env=dict(env)), end="", flush=True)
    # -z: paths exactly as they are; --untracked-files: a new file counts as a change too.
    status = runner(["git", "status", "--porcelain", "-z", "--untracked-files=all"]).split("\0")
    changed = sorted(line[3:] for line in status if line)
    other = set(changed) - set(IMPORTERS.values())
    if other:
        raise Stop("An importer changed a file that is not its own: " + ", ".join(sorted(other))[:500])
    for path in changed:
        if not (ROOT / path).is_file():
            raise Stop(f"{path} is gone after its importer ran.")
        shutil.copyfile(ROOT / path, aside / pathlib.PurePath(path).name)
    print(f"Changed: {', '.join(changed) or 'nothing'}")
    with open(env["GITHUB_OUTPUT"], "a") as output:
        output.write(f"changed={'true' if changed else 'false'}\n")
    return changed


def read_aside(aside):
    """The files that fetch put aside, each checked: only the six names, plain files, JSON, and not too large."""
    found = {}
    for path in sorted(pathlib.Path(aside).iterdir()):
        if path.name not in FILES or path.is_symlink() or not path.is_file():
            raise Stop(f"Something was put aside that is not one of the six files: {path.name[:80]!r}")
        data = path.read_bytes()
        if len(data) > LARGEST:
            raise Stop(f"{path.name} is larger than {LARGEST} bytes.")
        try:
            json.loads(data.decode("utf-8"), parse_constant=refuse)
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise Stop(f"{path.name} is not JSON.") from None
        if not data.endswith(b"\n"):
            raise Stop(f"{path.name} does not end as the importers write it.")
        found[FILES[path.name]] = data
    if not found:
        raise Stop("Nothing was put aside, although fetch said that something changed.")
    return found


def refuse(word):
    raise ValueError(f"{word} is not JSON")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The token goes only to the address written here."""

    def redirect_request(self, *args, **more):
        return None


OPEN = urllib.request.build_opener(NoRedirect).open


def github(method, path, body=None, token=None):
    """GitHub's answer: its status and JSON. The token is sent in a header only."""
    request = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "User-Agent": "import-evidence", "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with OPEN(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode() or "null")
    except urllib.error.HTTPError as error:
        return patient.answer(error.headers, error.code, None)


def monday(today):
    """The Monday of the week, in UTC."""
    return (today - datetime.timedelta(days=today.weekday())).isoformat()


def propose(env=os.environ, ask=github, today=None, patience=None):
    """One commit with the files on top of the commit that this run started from, on import/<date>, and a pull request."""
    token, base = env.get("GH_TOKEN", ""), env.get("GITHUB_SHA", "")
    if not token:
        raise Stop("GH_TOKEN is not set: the App's token did not come.")
    if not re.fullmatch(r"[0-9a-f]{40}", base):
        raise Stop("GITHUB_SHA is not a commit.")
    files = read_aside(pathlib.Path(env["RUNNER_TEMP"]) / "evidence")
    date = today or datetime.datetime.now(datetime.timezone.utc).date()
    week = monday(date)
    branch = f"import/{date.isoformat()}"
    title = f"Evidence on file, week of {week}"

    patience = patience or patient.Patience()

    def send(method, path, body=None, repeat=False):
        """GitHub's status and answer. repeat: only for a question, and for a change that does no harm when made twice."""
        def once():
            return ask(method, f"/repos/{REPO}{path}", body, token)

        try:
            return patience(once, lambda answer: answer[0]) if repeat or method == "GET" else once()
        except (OSError, http.client.HTTPException):
            raise Stop(f"GitHub did not answer {method} {path.split('?')[0]}.") from None

    def call(method, path, body=None, wanted=(200,), repeat=False):
        status, answer = send(method, path, body, repeat)
        if status not in wanted:
            raise Stop(f"GitHub answered {status} to {method} {path.split('?')[0]}.")
        return answer

    # An import that waits for the owner is not followed by a second one on the same files: this run is red, and says why.
    waiting = [pull["head"]["ref"] for pull in call("GET", "/pulls?state=open&per_page=100") or [] if pull.get("head", {}).get("ref", "").startswith("import/")]
    if waiting:
        raise Stop(f"The import on {waiting[0]} still waits to be merged or closed. Nothing was changed.")
    status, _ = send("GET", f"/git/ref/heads/{urllib.parse.quote(branch)}")
    if status != 404:
        raise Stop(f"The branch {branch} is there already, or GitHub did not say ({status}). Nothing was changed.")
    tree = call("GET", f"/git/commits/{base}")["tree"]["sha"]
    # Blobs and trees are named by what is in them, so one made twice is one. A commit made twice leaves one that no branch holds.
    # The branch and the pull request are asked for once: the second request would be refused, or make a second one.
    entries = []
    for path, data in sorted(files.items()):
        blob = call("POST", "/git/blobs", {"content": data.decode("utf-8"), "encoding": "utf-8"}, wanted=(201,), repeat=True)["sha"]
        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob})
    new_tree = call("POST", "/git/trees", {"base_tree": tree, "tree": entries}, wanted=(201,), repeat=True)["sha"]
    if new_tree == tree:
        print("The files are the same as on main. Nothing was changed.")
        return None
    message = f"{title}\n\nFetched again by import.yml from GitHub's public answers: {', '.join(sorted(files))}."
    commit = call("POST", "/git/commits", {"message": message, "tree": new_tree, "parents": [base]}, wanted=(201,), repeat=True)["sha"]
    call("POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit}, wanted=(201,))
    body = ("Fetched again by the workflow import.yml, as every Monday, from GitHub's public answers. It changes only these files:\n\n"
            + "".join(f"- `{path}`\n" for path in sorted(files))
            + "\nApprove it only if the diff holds nothing but these data files. Merged, /proof/ shows the newer dates.\n")
    pull = open_pull(send, {"title": title, "head": branch, "base": "main", "body": body}, patience, ask, token)
    print(f"Opened {pull.get('html_url', 'a pull request')} on {branch}, commit {commit[:12]}.")
    return commit


def open_pull(send, wanted, patience, ask, token):
    """The pull request. The branch is deleted only when it is certain that none was made: deleting it would close one."""
    branch = wanted["head"]
    try:
        status, answer = send("POST", "/pulls", wanted)
        if status == 201:
            return answer
        problem = Stop(f"GitHub answered {status} to POST /pulls.")
    except Stop as unanswered:
        status, problem = None, unanswered
    # A refusal made nothing. After no answer, or an error of GitHub's own, it may have been made all the same.
    if status is None or not 400 <= status < 500:
        head = urllib.parse.quote(f"{REPO.split('/')[0]}:{branch}", safe="")
        try:
            status, found = send("GET", f"/pulls?head={head}&state=open")
        except Stop:
            status, found = None, None
        if status != 200 or not isinstance(found, list):
            raise Stop(f"{problem} Whether a pull request was made cannot be told, so the branch {branch} is left as it is.")
        if found:
            return found[0]
    delete_branch(branch, patience, ask, token)
    raise problem


def delete_branch(branch, patience, ask, token):
    """Without its pull request the branch would only stop the next run of the day. Deleting twice does no harm, and a delete
    that fails must not hide why the pull request was not opened."""
    tries = []

    def once():
        tries.append(1)
        return ask("DELETE", f"/repos/{REPO}/git/refs/heads/{urllib.parse.quote(branch)}", None, token)

    try:
        status = patience(once, lambda answer: answer[0])[0]
    except (OSError, http.client.HTTPException):
        status = None
    # Not there at a later try: an earlier one, whose answer was bad, deleted it.
    if status != 204 and not (status in (404, 422) and len(tries) > 1):
        print(f"The branch {branch} is left behind. GitHub {f'answered {status} to' if status else 'did not answer'} the delete.")


def main(arguments):
    if arguments not in (["fetch"], ["propose"]):
        print("usage: import_evidence.py fetch|propose", file=sys.stderr)
        return 2
    try:
        fetch() if arguments == ["fetch"] else propose()
    except Stop as reason:
        print(f"Stopped. {reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
