#!/usr/bin/env python3
"""Says whether a deploy of the site to one cloud would do nothing at all, so that nobody is asked to approve nothing.

  quiet.py aws | azure | gcp

A step of every look, after deploy.py. Writes changes=0 to the job's outputs only if all of this is certain:

  - a push to main started this run, and it is its first attempt. A deploy that a person starts, or starts again, is always
    carried out: a deploy can stop after its files are there and before they are checked.
  - deploy.py saw no difference: SAME is 1.
  - the last deploy to this cloud that was more than skipped was green, in every one of its jobs. That a run is green is not
    enough: it also is when a newer push had all its deploys skipped.
  - that deploy had the same workflow, the same folders site/deploy and site/infra, and the same dns/names.json. deploy.py
    look cannot see everything that they decide: not Azure's settings and the name it answers for, and not how long AWS lets
    browsers keep a file.

Else, and also when GitHub does not answer or says something unexpected, changes=1, and the deploy asks for its approval as
always. It is never red: whatever is not certain is a change.

It asks GitHub's API with the job's GITHUB_TOKEN only. The log is public, so it prints its own words, never an answer.
"""

import json
import os
import pathlib
import re
import sys
import urllib.request

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "bootstrap" / "scripts"))
import patient  # noqa: E402

WORKFLOW = "site.yml"
# The jobs that change what is live on each cloud, or prepare it.
DEPLOYS = {"aws": ("deploy-aws",), "azure": ("deploy-azure",), "gcp": ("deploy-gcp", "release-gcp")}
# What decides how the site is deployed, beside its files: the folder it stands in, and its name there.
DECIDES = ((".github/workflows", WORKFLOW), ("site", "deploy"), ("site", "infra"), ("dns", "names.json"),
           ("bootstrap/scripts", "patient.py"), ("bootstrap/scripts", "check_sign_in.py"))
# How many runs it goes back. Most of them deployed to every cloud, so it seldom needs more than the first.
BACK = 15


def github(path, env, patience):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{env['GITHUB_REPOSITORY']}{path}",
        headers={"Authorization": f"Bearer {env['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "cloud-labs-quiet"},
    )
    def once():
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    return patience(once)


def before(number, ask):
    """The runs before this one that could deploy, the newest first: those that a push to main or a person started."""
    runs = ask(f"/actions/workflows/{WORKFLOW}/runs?branch=main&per_page=100")["workflow_runs"]
    could = [run for run in runs if run["event"] in ("push", "workflow_dispatch") and run["run_number"] < number]
    return sorted(could, key=lambda run: run["run_number"], reverse=True)[:BACK]


def last_deploy(cloud, number, ask):
    """The commit of the last deploy to this cloud, or None if it was not green or none is found. A deploy that was skipped is
    none. One that was cancelled, or still waits or runs, is one that was not green."""
    for run in before(number, ask):
        answer = ask(f"/actions/runs/{int(run['id'])}/jobs?filter=all&per_page=100")
        if answer["total_count"] != len(answer["jobs"]):
            return None
        jobs = [job for job in answer["jobs"] if job["name"] in DEPLOYS[cloud] and job["conclusion"] != "skipped"]
        if not jobs:
            if run["status"] != "completed":
                return None
            continue
        latest = max(job["run_attempt"] for job in jobs)
        green = {job["name"] for job in jobs if job["run_attempt"] == latest and job["conclusion"] == "success"}
        return run["head_sha"] if green == set(DEPLOYS[cloud]) else None
    return None


def decides(commit, ask):
    """Git's own fingerprints of what decides how the site is deployed, at this commit."""
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError
    found = []
    for folder, name in DECIDES:
        found += [entry["sha"] for entry in ask(f"/contents/{folder}?ref={commit}") if entry["name"] == name]
    if len(found) != len(DECIDES) or not all(re.fullmatch("[0-9a-f]{40}", sha) for sha in found):
        raise ValueError
    return found


def why_not(cloud, env, ask):
    """Why a deploy could change something, or None if it certainly would not."""
    if (env.get("GITHUB_EVENT_NAME"), env.get("GITHUB_REF"), env.get("GITHUB_RUN_ATTEMPT")) != ("push", "refs/heads/main", "1"):
        return "only the first attempt of a push to main can go without a deploy"
    if env.get("SAME") != "1":
        return "what is live is not what would be deployed"
    last = last_deploy(cloud, int(env["GITHUB_RUN_NUMBER"]), ask)
    if last is None:
        return "the last deploy to this cloud was not green, or is not found"
    if decides(last, ask) != decides(env["GITHUB_SHA"], ask):
        return "how the site is deployed is not the same as in the last deploy"
    return None


def main(cloud, env=os.environ, ask=None, patience=None):
    patience = patience or patient.Patience()
    try:
        reason = why_not(cloud, env, ask or (lambda path: github(path, env, patience)))
    except Exception as problem:
        # Not the problem itself: it could quote an answer.
        reason = f"it could not be told ({type(problem).__name__})"
    print(f"The deploy is not skipped: {reason}." if reason else "The deploy is skipped: it would change nothing.")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"changes={1 if reason else 0}\n")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in DEPLOYS:
        sys.exit("usage: quiet.py aws | azure | gcp")
    sys.exit(main(sys.argv[1]))
