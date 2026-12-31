"""What every workflow has to keep to, so that no code gets a cloud token before a person has approved it into main."""

import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
TRUSTED = [json.loads((ROOT / "bootstrap" / file).read_text()) for file in ("subjects.json", "cost.json", "live.json")]
# The live feed's identities are in one file per cloud, read here as one.
TRUSTED[2] = {"cloud-labs": TRUSTED[2]["cloud-labs"] | json.loads((ROOT / "bootstrap/live-aws.json").read_text())["cloud-labs"] | json.loads((ROOT / "bootstrap/live-gcp.json").read_text())["cloud-labs"]}

# The only places where the clouds trust a job. GitHub lets only main into them, which github_checks.py checks.
TIERS, COSTS, LIVE = ({subject.partition(":environment:")[2].removesuffix(":ref:refs/heads/main") for some in file.values() for subject in some.values()} for file in TRUSTED)
# The domain's identity, for its state on AWS: one environment of its own, in which a person approves every job.
DNS = {subject.partition(":environment:")[2].removesuffix(":ref:refs/heads/main") for some in json.loads((ROOT / "bootstrap/dns.json").read_text()).values() for subject in some.values()}
# The arena's, in which a person approves every job too.
ARENA = {subject.partition(":environment:")[2].removesuffix(":ref:refs/heads/main") for some in json.loads((ROOT / "bootstrap/arena.json").read_text()).values() for subject in some.values()}
ENVIRONMENTS = TIERS | COSTS | LIVE | DNS | ARENA | {"undo", "think"}
# The public site's own, whose identity may deploy the site and little else.
SITE = {subject.partition(":environment:")[2].removesuffix(":ref:refs/heads/main") for some in json.loads((ROOT / "bootstrap/site.json").read_text()).values() for subject in some.values()}
ENVIRONMENTS |= SITE

# The live feed's workflows, one per cloud, are written by agents in live/deploy, live-aws/deploy and live-gcp/deploy and added by
# the owner. Until then each proposal is held to the same rules.
PROPOSED = {"live.yml": ROOT / "live/deploy/workflow.yml", "live-aws.yml": ROOT / "live-aws/deploy/workflow.yml", "live-gcp.yml": ROOT / "live-gcp/deploy/workflow.yml",
            # Brings a receiver back after the automatic stop for its cost, in the environment of its deploy.
            "live-aws-restart.yml": ROOT / "live-aws/deploy/restart-workflow.yml",
            "live-restart.yml": ROOT / "live/deploy/restart-workflow.yml",
            # The domain's zone on Cloudflare (dns/), whose identity is the bootstrap's dns.json.
            "dns.yml": ROOT / "dns/deploy/workflow.yml",
            # The arena, the small copy of the platform that visitors may take down.
            "arena.yml": ROOT / "arena/deploy/workflow.yml",
            # The weekly import of the evidence, which opens a pull request as the App oplf-svg-import.
            "import.yml": ROOT / ".github/proposed/import.yml",
            # The watcher, which keeps one issue open for each problem, as the App oplf-svg-repair.
            "watch.yml": ROOT / ".github/proposed/watch.yml",
            # The workflow that does nothing, for the arrival test after a deploy of a receiver.
            "probe.yml": ROOT / ".github/proposed/probe.yml",
            # The repair, which asks a model for a fix when the watcher opens an issue about a receiver.
            "repair.yml": ROOT / ".github/proposed/repair.yml"}
# Each in the environment of its own name, and running its own folder's deploy.py.
OWN = {"live.yml": "live", "live-aws.yml": "live-aws", "live-gcp.yml": "live-gcp"}
# One cloud each: a job of one never holds an id of another.
OTHERS = {"live.yml": ("AWS_", "GCP_"), "live-aws.yml": ("AZURE_", "GCP_"), "live-gcp.yml": ("AWS_", "AZURE_")}

# No others: some run what is on main for whoever sends something in, and some run what was sent in.
TRIGGERS = {"pull_request", "push", "schedule", "workflow_dispatch"}

RIGHTS = {"actions: read", "attestations: read", "contents: read", "id-token: write", "pull-requests: read"}

# A push to main cancels the older runs that still wait for an approval (.github/scripts/superseded.py), and every deploy of those
# runs first checks that no newer push started one. The job supersede alone may cancel runs, and nothing else.
DEPLOYS = {"arena.yml": {"deploy"}, "dns.yml": {"deploy"}, "live.yml": {"deploy"}, "live-aws.yml": {"deploy"}, "live-gcp.yml": {"deploy"}, "site.yml": {"deploy-azure", "deploy-aws", "deploy-gcp", "release-gcp"}}
# And every look ends by saying whether a newer push exists; each deploy is skipped on its own look's yes, so that an older run's
# deploy is never queued once a newer push exists.
LOOKS = {"arena.yml": {"look": "deploy"}, "dns.yml": {"look": "deploy"}, "live.yml": {"look": "deploy"}, "live-aws.yml": {"look": "deploy"}, "live-gcp.yml": {"look": "deploy"}, "site.yml": {"look-azure": "deploy-azure", "look-aws": "deploy-aws", "look-gcp": "deploy-gcp"}}
CHECKOUT = "- uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n  with:\n    persist-credentials: false\n"
SUPERSEDE = {
    "if": "${{ github.event_name == 'push' && github.ref == 'refs/heads/main' }}",
    "runs-on": "ubuntu-24.04",
    "timeout-minutes": "5",
    "permissions": "actions: write\ncontents: read",
    "env": "GITHUB_TOKEN: ${{ github.token }}",
    "steps": CHECKOUT + "- run: python3 .github/scripts/superseded.py cancel",
}
# After a deploy that left its receiver on (bootstrap/scripts/arrived.py): probe may start workflows, and runs that one step. arrived
# may only read the repo, and waits. Word for word, so neither has an environment, an identity, a secret or a concurrency group.
CLOUD = {"live.yml": "azure", "live-aws.yml": "aws", "live-gcp.yml": "gcp"}
PROBE = {
    "needs": "deploy",
    "if": "${{ needs.deploy.outputs.receiver == 'on' }}",
    "runs-on": "ubuntu-24.04",
    "timeout-minutes": "5",
    "permissions": "actions: write\ncontents: read",
    "outputs": "number: ${{ steps.start.outputs.number }}",
    "env": "GITHUB_TOKEN: ${{ github.token }}",
    "steps": CHECKOUT + "- id: start\n  run: python3 bootstrap/scripts/arrived.py start",
}
ARRIVED = {
    "needs": "probe",
    "runs-on": "ubuntu-24.04",
    "timeout-minutes": "20",
    "permissions": "contents: read",
    "env": "PROBE_RUN: ${{ needs.probe.outputs.number }}",
    "steps": CHECKOUT + "- run: python3 bootstrap/scripts/arrived.py wait ",
}

# The one kind of job that changes something in a cloud and that nobody approves. Its identity can only move the AWS receiver's pointer
# (bootstrap/aws/undo.tf), or switch an earlier version of the Azure receiver on (bootstrap/azure/undo.tf). Word for word: after a deploy of the same run, only while the owner has UNDO on, never by the clock.
UNDO = {subject.partition(":environment:")[2].removesuffix(":ref:refs/heads/main") for some in json.loads((ROOT / "bootstrap/undo.json").read_text()).values() for subject in some.values()}
UNDOES = {
    "undo": {
        "needs": "[deploy, probe, arrived]",
        "if": "${{ !cancelled() && vars.UNDO == 'on' && github.event_name != 'schedule' && (needs.deploy.result == 'success' || needs.deploy.result == 'failure') && needs.deploy.outputs.began == github.run_attempt }}",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": "30",
        "environment": "undo",
        "permissions": "contents: read\nid-token: write",
        "outputs": "undone: ${{ steps.undo.outputs.undone }}",
        "env": "ARRIVED: ${{ needs.arrived.result }}\nAWS_ROLE_ARN: ${{ secrets.AWS_ROLE_ARN }}\nDEPLOY: ${{ needs.deploy.result }}\n"
               "PROBE_RUN: ${{ needs.probe.outputs.number }}\nSLOWED: ${{ needs.arrived.outputs.slowed }}\nUNDO: ${{ vars.UNDO }}",
        "steps": CHECKOUT + "- id: undo\n  run: python3 live-aws/deploy/undo.py",
    },
    # The arrival test again, in jobs without an identity.
    "probe-again": PROBE | {"needs": "undo", "if": "${{ !cancelled() && needs.undo.result == 'success' && needs.undo.outputs.undone == 'yes' }}"},
    "arrived-again": ARRIVED | {"needs": "probe-again", "if": "${{ !cancelled() && needs.probe-again.result == 'success' }}",
                                "env": "PROBE_RUN: ${{ needs.probe-again.outputs.number }}", "steps": CHECKOUT + "- run: python3 bootstrap/scripts/arrived.py again aws"},
}
UNDOING = {"live-aws.yml": UNDOES, "live.yml": UNDOES | {
    "undo": UNDOES["undo"] | {
        "env": "AFTER: ${{ needs.deploy.outputs.after }}\nARRIVED: ${{ needs.arrived.result }}\nAZURE_CLIENT_ID: ${{ secrets.AZURE_CLIENT_ID }}\n"
               "AZURE_SUBSCRIPTION_ID: ${{ secrets.AZURE_SUBSCRIPTION_ID }}\nAZURE_TENANT_ID: ${{ secrets.AZURE_TENANT_ID }}\nBACK: ${{ needs.deploy.outputs.back }}\n"
               "BEFORE: ${{ needs.deploy.outputs.before }}\nDEPLOY: ${{ needs.deploy.result }}\nPROBE_RUN: ${{ needs.probe.outputs.number }}\nSLOWED: ${{ needs.arrived.outputs.slowed }}\nUNDO: ${{ vars.UNDO }}",
        "steps": CHECKOUT + "- id: undo\n  run: python3 live/deploy/undo.py\n"
                 "- name: A version was switched\n  if: ${{ always() && steps.undo.outputs.switched == 'yes' }}\n  run: python3 live/deploy/undo.py switched",
    },
    "arrived-again": UNDOES["arrived-again"] | {"steps": CHECKOUT + "- run: python3 bootstrap/scripts/arrived.py again azure"},
}}


# The job that asks GitHub to send a lost delivery again (bootstrap/scripts/resend.py), word for word, the same in the three but for
# the cloud's name: no id-token, so no cloud; an App's token that does this repo's webhooks and nothing else; and only on a morning
# whose look wrote `missing`, which it does only while RESEND is exactly on (test_resend.py). GitHub's == does not tell On from on.
def resend(file):
    return {
        "needs": "look",
        "if": "${{ !cancelled() && vars.RESEND == 'on' && github.event_name == 'schedule' && needs.look.outputs.missing != '' }}",
        "concurrency": f"group: {OWN[file]}-resend\ncancel-in-progress: false",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": "10",
        "environment": "resend",
        "permissions": "contents: read",
        "env": "MISSING: ${{ needs.look.outputs.missing }}\nRESEND: ${{ vars.RESEND }}",
        # For the job proof: what the receiver answered not stored.
        "outputs": "unkept: ${{ steps.ask.outputs.unkept }}",
        "steps": CHECKOUT + "- id: token\n  uses: actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc # v3.4.0\n  with:\n"
                 "    client-id: ${{ vars.RESEND_APP_CLIENT_ID }}\n    private-key: ${{ secrets.RESEND_APP_PRIVATE_KEY }}\n"
                 "    repositories: cloud-labs\n    permission-repository-hooks: write\n"
                 f"- id: ask\n  run: python3 bootstrap/scripts/resend.py {CLOUD[file]}\n  env:\n    HOOKS_TOKEN: ${{{{ steps.token.outputs.token }}}}",
    }


# The job that says whether what was lost has arrived (bootstrap/scripts/proof.py), word for word. It signs in as the look does, with
# the identity that can only look. It runs whatever became of resend, and also on a morning without a loss, but not where the look
# failed and passed nothing on: a green word then would end what is not over.
LOOKS_AT = {"live.yml": "AZURE_CLIENT_ID AZURE_STATE_ACCOUNT AZURE_SUBSCRIPTION_ID AZURE_TENANT_ID",
            "live-aws.yml": "AWS_ACCOUNT_ID AWS_ROLE_ARN AWS_STATE_BUCKET",
            "live-gcp.yml": "GCP_LIVE_PROJECT_ID GCP_STATE_BUCKET GCP_WORKLOAD_IDENTITY_PROVIDER"}


def proof(file):
    secrets = "".join(f"{name}: ${{{{ secrets.{name} }}}}\n" for name in LOOKS_AT[file].split())
    return {
        "needs": "[look, resend]",
        "if": "${{ !cancelled() && github.event_name == 'schedule' && (needs.look.result == 'success' || needs.look.outputs.missing != '' || (needs.look.outputs.passed != '' && needs.look.outputs.passed != '0')) }}",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": "20",
        "environment": "plan",
        "permissions": "actions: read\ncontents: read\nid-token: write",
        "env": secrets + "GITHUB_TOKEN: ${{ github.token }}\nMISSING: ${{ needs.look.outputs.missing }}\nPASSED: ${{ needs.look.outputs.passed }}\nRESENT: ${{ needs.resend.result }}\nUNKEPT: ${{ needs.resend.outputs.unkept }}",
        "steps": CHECKOUT + f"- run: python3 {OWN[file]}/deploy/deploy.py proof",
    }


# After the automatic stop for its cost (bootstrap/scripts/after_stop.py): the workflow of each cloud that brings its receiver
# back, and the deploy workflow that it must leave alone.
RESTARTS = {"live-aws-restart.yml": "live-aws.yml", "live-restart.yml": "live.yml"}


def block(text):
    """The keys of a block and what belongs to each, two columns further to the left."""
    found = re.findall(r"^([A-Za-z_-]+):(.*(?:\n(?: .*)?)*)", text, re.M)
    return {key: re.sub(r"(?m)^  ", "", value).strip() for key, value in found}


# The site's deploy to a cloud with a resource that only production may make: site, or production if a person starts it so.
BY_HAND = "${{ inputs.as-production && 'production' || 'site' }}"


def environment(job):
    """The name of a job's environment. It can also be written in a way that keeps the job out of GitHub's list of deployments."""
    if job.get("environment") == BY_HAND:
        return "site"
    return re.sub(r"\Aname: ([a-z-]+)\ndeployment: false\Z", r"\1", job["environment"]) if "environment" in job else None


class Workflows(unittest.TestCase):
    def setUp(self):
        paths = {path.name: path for path in (ROOT / ".github/workflows").iterdir()}
        for name, proposed in PROPOSED.items():
            paths.setdefault(name, proposed)
        self.texts = {name: re.sub(r"(?m)^ *#.*\n", "", path.read_text()) for name, path in paths.items()}
        self.assertEqual(set(self.texts), {"arena.yml", "ci.yml", "cost.yml", "dns.yml", "import.yml", "live.yml", "live-aws.yml", "live-aws-restart.yml", "live-gcp.yml", "live-restart.yml", "nightly-destroy.yml", "packages.yml", "probe.yml", "repair.yml", "sign-in.yml", "site.yml", "watch.yml"})
        self.workflows = {file: block(text) for file, text in self.texts.items()}

    def each_job(self):
        for file, workflow in self.workflows.items():
            jobs = {name: block(text) for name, text in block(workflow["jobs"]).items()}
            # None is missed, however it is written.
            self.assertEqual(sum("runs-on" in job for job in jobs.values()), self.texts[file].count("runs-on:"), file)
            for name, job in jobs.items():
                with self.subTest(file=file, job=name):
                    yield file, name, job, jobs

    def test_the_environments_are_the_five(self):
        self.assertEqual((TIERS, COSTS, LIVE), ({"plan", "production", "nightly-destroy"}, {"cost"}, {"live", "live-aws", "live-gcp"}))

    def test_the_owner_adds_the_proposals_unchanged(self):
        for name, proposed in PROPOSED.items():
            added = ROOT / ".github/workflows" / name
            if added.exists():
                self.assertEqual(added.read_bytes(), proposed.read_bytes(), name)

    def test_only_the_live_feed_is_in_its_environment(self):
        found = {(file, name) for file, name, job, _ in self.each_job() if environment(job) in LIVE}
        self.assertEqual(found, {(file, job) for file in OWN for job in ("deploy", "switch")} | {(file, "restart") for file in RESTARTS})
        for file, name, job, _ in self.each_job():
            if (file, name) in found and name != "restart":
                folder = OWN[file]
                self.assertEqual(job["environment"], folder)
                self.assertTrue(job["steps"].endswith((f"- id: apply\n  run: python3 {folder}/deploy/deploy.py apply", f'- run: python3 {folder}/deploy/deploy.py "$STEP"')))
            # Only those workflows may name the step of the switch, and only from the list of its input.
            self.assertNotIn("deploy.py stop", "\n".join(job.values()))
        for file in OWN:
            self.assertIn("type: choice\n        options: [deploy, stop, start]", self.texts[file])
            # What the clock starts only looks; nothing that waits for an approval may follow it.
            jobs = {name: block(text) for name, text in block(self.workflows[file]["jobs"]).items()}
            self.assertIn("github.event_name != 'schedule'", jobs["deploy"]["if"])
            self.assertIn("github.event_name == 'workflow_dispatch'", jobs["switch"]["if"])
            for other in OTHERS[file]:
                self.assertNotIn(other, self.texts[file])

    def test_the_arena_is_alone_in_its_environment_and_nothing_starts_it_by_itself(self):
        self.assertEqual(ARENA, {"arena"})
        self.assertEqual({(file, name) for file, name, job, _ in self.each_job() if environment(job) in ARENA}, {("arena.yml", name) for name in ("deploy", "switch", "rounds")})
        workflow, text = self.workflows["arena.yml"], self.texts["arena.yml"]
        jobs = {name: block(job) for name, job in block(workflow["jobs"]).items()}
        self.assertEqual(set(jobs), {"supersede", "look", "deploy", "switch", "rounds"})
        # Only the push of a merge, for its own files, and a person. A visitor starts a round at the door, never here.
        starts = block(workflow["on"])
        self.assertEqual((set(starts), block(starts["push"])["paths"]), ({"push", "workflow_dispatch"}, "- arena/**\n- bootstrap/arena.json"))
        asked = "${{ github.event_name == 'workflow_dispatch' && "
        self.assertEqual(jobs["switch"]["if"], asked + "(inputs.step == 'stop' || inputs.step == 'start') }}")
        self.assertEqual(jobs["rounds"]["if"], asked + "inputs.step == 'rounds' }}")
        self.assertEqual(jobs["look"]["if"], "${{ github.event_name != 'workflow_dispatch' || inputs.step == 'deploy' }}")
        self.assertEqual(jobs["deploy"]["needs"], "look")
        for name in ("deploy", "switch", "rounds"):
            # Written so that it stands in GitHub's list of deployments.
            self.assertEqual(jobs[name]["environment"], "arena")
        ran = {name: re.findall(r"run: (.*)", job["steps"])[-1] for name, job in jobs.items() if name in ("deploy", "switch", "rounds")}
        self.assertEqual(ran, {"deploy": "python3 arena/deploy/deploy.py apply", "switch": 'python3 arena/deploy/deploy.py "$STEP"',
                               "rounds": 'python3 arena/deploy/deploy.py rounds --attack "$ATTACK" --times "$TIMES"'})
        # What a person picks comes from a list, and reaches a program as a value and never as part of a command.
        self.assertEqual(text.count("type: choice"), 3)
        self.assertIn("type: choice\n        options: [deploy, stop, start, rounds]", text)
        for line in re.findall(r"run: (.*)", text):
            self.assertNotIn("${{", line)
        self.assertEqual(sorted(set(re.findall(r"secrets\.\w+", text))), ["secrets.AWS_ACCOUNT_ID", "secrets.AWS_ROLE_ARN", "secrets.AWS_STATE_BUCKET"])

    def test_only_the_jobs_about_costs_are_in_the_environment_for_them(self):
        found = {(file, name) for file, name, job, _ in self.each_job() if environment(job) in COSTS}
        self.assertEqual(found, {("cost.yml", cloud) for cloud in ("aws", "azure", "gcp")})
        for file, name, job, _ in self.each_job():
            if file == "cost.yml":
                self.assertEqual(environment(job), "cost")
                self.assertRegex(job["steps"], r"\A- uses: actions/checkout@[0-9a-f]{40} # v[0-9.]+\n  with:\n    persist-credentials: false\n- run: python3 bootstrap/scripts/check_cost\.py (?:aws|azure|gcp)\Z")
            else:
                self.assertNotIn("GCP_COST_PROJECT_ID", "\n".join(job.values()))

    def test_what_deploys_is_in_the_list_of_deployments(self):
        for file, name, job, _ in self.each_job():
            if environment(job) == "production":
                self.assertEqual(job["environment"], "production")

    def test_what_the_clock_starts(self):
        """The night is set for two times, because GitHub may drop a start or start it late. The site's looks are set for one."""
        starts = {file: block(workflow["on"]).get("schedule", "").split("\n") for file, workflow in self.workflows.items()}
        night, morning, never = ['- cron: "17 2 * * *"', '- cron: "17 4 * * *"'], ['- cron: "41 6 * * *"'], [""]
        live, live_aws, live_gcp = ['- cron: "23 7 * * *"'], ['- cron: "41 7 * * *"'], ['- cron: "53 7 * * *"']
        weekly = ['- cron: "0 6 * * 1"']
        domain = ['- cron: "11 8 * * *"']
        watch = ['- cron: "47 8 * * *"', '- cron: "47 20 * * *"']
        expected = {"nightly-destroy.yml": night, "site.yml": morning, "live.yml": live, "live-aws.yml": live_aws, "live-gcp.yml": live_gcp, "import.yml": weekly, "dns.yml": domain, "watch.yml": watch, "packages.yml": ['- cron: "17 7 * * *"'],
                    "live-aws-restart.yml": ['- cron: "37 */4 * * *"'],
                    "live-restart.yml": ['- cron: "17 */4 * * *"']}
        self.assertEqual(starts, dict.fromkeys(self.workflows, never) | expected)

    def test_the_rules_are_looked_at_without_an_identity(self):
        (job,) = [job for file, name, job, _ in self.each_job() if (file, name) == ("nightly-destroy.yml", "github")]
        self.assertEqual(job["permissions"], "actions: read\ncontents: read")
        self.assertNotIn("environment", job)
        self.assertNotIn("secrets", "\n".join(job.values()))
        self.assertTrue(job["steps"].endswith("- run: python3 bootstrap/scripts/night.py github"))

    def test_the_job_that_tells_runs_nothing_of_the_repo(self):
        ((jobs, job),) = [(jobs, job) for file, name, job, jobs in self.each_job() if (file, name) == ("nightly-destroy.yml", "tell")]
        self.assertEqual((job["if"], job["permissions"]), ("${{ always() }}", "issues: write"))
        self.assertEqual(job["needs"], "[" + ", ".join(name for name in jobs if name != "tell") + "]")
        self.assertEqual(set(job), {"if", "needs", "runs-on", "timeout-minutes", "permissions", "steps"})
        (step,) = re.split(r"(?m)^- ", job["steps"])[1:]
        self.assertNotRegex(step, r"uses:|bootstrap|python|secrets")
        self.assertEqual(re.findall(r"\$\{\{ (.*?) \}\}", step), ["github.token", "toJSON(needs)"])
        self.assertNotIn("${{", step.partition("run: |")[2])

    def test_nothing_else_starts_a_workflow(self):
        for file, workflow in self.workflows.items():
            with self.subTest(file):
                starts = block(workflow["on"])
                self.assertGreater(len(starts), 0)
                # An issue can be opened by anybody. test_only_the_watcher_and_the_owner_start_a_repair holds the one that listens.
                self.assertLessEqual(set(starts), TRIGGERS | ({"issues"} if file == "repair.yml" else set()))
                if "push" in starts:
                    self.assertEqual(block(starts["push"])["branches"], "[main]")
                    self.assertLessEqual(set(block(starts["push"])), {"branches", "paths"})

    def test_no_job_has_other_rights(self):
        for file, workflow in self.workflows.items():
            self.assertEqual(workflow["permissions"], "{}", file)
            self.assertNotRegex(self.texts[file], "write-all|read-all")
        for file, name, job, _ in self.each_job():
            tells = (file, name) == ("nightly-destroy.yml", "tell")
            if (file, name) in {(one, "supersede") for one in DEPLOYS}:
                continue  # Held word for word in test_a_newer_push_cancels_what_waits_and_nothing_else.
            if (file, name) in {(one, "probe") for one in CLOUD} | {(one, "probe-again") for one in UNDOING}:
                continue  # Held word for word in test_after_a_deploy_a_real_delivery_is_waited_for.
            if (file, name) == ("repair.yml", "read"):
                continue  # Held in test_only_the_watcher_and_the_owner_start_a_repair.
            self.assertLessEqual(set(filter(None, job.get("permissions", "").split("\n"))), {"issues: write"} if tells else RIGHTS)
            # What another workflow would ask for cannot be seen here.
            self.assertNotIn("uses", job)

    def test_a_newer_push_cancels_what_waits_and_nothing_else(self):
        for file in self.workflows:
            jobs = {name: block(text) for name, text in block(self.workflows[file]["jobs"]).items()}
            with self.subTest(file=file):
                if file not in DEPLOYS:
                    self.assertNotIn("supersede", jobs)
                    self.assertNotIn("superseded.py", self.texts[file])
                    self.assertNotIn("actions: write", self.texts[file])
                    continue
                # Word for word: a push to main only, the right to cancel runs and to read the repo, no environment, no
                # identity, no secret, no concurrency group, and one step after the checkout.
                self.assertEqual(jobs["supersede"], SUPERSEDE)
                self.assertNotIn("needs", jobs["supersede"])
                self.assertEqual(self.texts[file].count("actions: write"), 1 + (file in CLOUD) + (file in UNDOING))
                self.assertEqual(self.texts[file].count("superseded.py cancel"), 1)
                # Every job that deploys checks first, right after the checkout and before anything else; a job that a person
                # starts (stop, start) never does, so that a merge never stops it.
                deploying = {name for name, job in jobs.items() if environment(job) in LIVE | DNS | ARENA | SITE | {"production"} and name not in ("switch", "rounds")}
                self.assertEqual(deploying, DEPLOYS[file])
                for name in deploying:
                    self.assertTrue(jobs[name]["steps"].startswith(CHECKOUT + "- run: python3 .github/scripts/superseded.py check\n"), name)
                    self.assertIn("actions: read", jobs[name]["permissions"])
                    self.assertIn("GITHUB_TOKEN: ${{ github.token }}", jobs[name]["env"])
                # The job proof only reads, and no deploy waits for it.
                looking = {name for name, job in jobs.items() if environment(job) == "plan"} - ({"proof"} if file in OWN else set())
                self.assertEqual(looking, set(LOOKS[file]))
                for name, deploy in LOOKS[file].items():
                    # The token on the job, or on this step alone, so that the look's own program never holds it.
                    last = "\n- id: newer\n  run: python3 .github/scripts/superseded.py look"
                    on_step = jobs[name]["steps"].endswith(last + "\n  env:\n    GITHUB_TOKEN: ${{ github.token }}")
                    self.assertTrue(on_step or jobs[name]["steps"].endswith(last), name)
                    self.assertTrue(on_step or "GITHUB_TOKEN: ${{ github.token }}" in jobs[name].get("env", ""), name)
                    self.assertIn("\nnewer: ${{ steps.newer.outputs.newer }}", "\n" + jobs[name]["outputs"])
                    self.assertIn("actions: read", jobs[name]["permissions"])
                    # Skipped on its own look's yes only: an empty or missing answer deploys, and check is the second net.
                    self.assertTrue(jobs[deploy]["if"].endswith(f" && needs.{name}.outputs.newer != 'true' }}}}"), deploy)
                    self.assertRegex(jobs[deploy]["if"], r"\A\$\{\{ !cancelled\(\) && ")
                self.assertEqual(self.texts[file].count("superseded.py check"), len(deploying))
                # The site's deploys wait for no person, so before the second and third a small job asks once more, and skips
                # them on a yes. It has no environment, so no identity, and it holds back nothing when it has no answer.
                asking = {name for name in jobs if name.startswith("newer-")}
                self.assertEqual(asking, {"newer-aws", "newer-gcp"} if file == "site.yml" else set())
                for name in asking:
                    self.assertNotIn("environment", jobs[name])
                    self.assertNotIn("id-token", jobs[name]["permissions"])
                    deploy = name.replace("newer-", "deploy-")
                    self.assertIn(f"&& needs.{name}.outputs.newer != 'true' &&", jobs[deploy]["if"], deploy)
                self.assertEqual(self.texts[file].count("superseded.py look"), len(looking) + len(asking))
                self.assertEqual(self.texts[file].count(".outputs.newer != 'true'"), len(looking) + len(asking))
                # A group for the whole run holds the job supersede back behind the run it cancels, unless each run that a push
                # starts has one of its own. And supersede is in none.
                if "concurrency" in self.workflows[file]:
                    self.assertIn("github.run_id", block(self.workflows[file]["concurrency"])["group"])
                self.assertNotIn("concurrency", jobs["supersede"])

    def test_a_look_of_the_site_waits_for_an_older_deploy_of_the_same_cloud(self):
        # What the look sees gives the mark that the deploy has to come to, so it must not change under it. Google's mark holds
        # nothing of what is live.
        jobs = {name: block(text) for name, text in block(self.workflows["site.yml"]["jobs"]).items()}
        self.assertEqual(self.texts["site.yml"].count("superseded.py wait"), 2)
        for cloud in ("azure", "aws"):
            steps = jobs[f"look-{cloud}"]["steps"]
            self.assertLess(steps.index(f"superseded.py wait deploy-{cloud}\n"), steps.index(f"deploy.py look {cloud}"))
            self.assertEqual(jobs[f"look-{cloud}"]["timeout-minutes"], "60")

    def test_after_a_deploy_a_real_delivery_is_waited_for(self):
        for file, workflow in self.workflows.items():
            jobs = {name: block(text) for name, text in block(workflow["jobs"]).items()}
            with self.subTest(file=file):
                if file not in CLOUD:
                    self.assertNotIn("arrived.py", self.texts[file])
                    continue
                self.assertEqual(jobs["probe"], PROBE)
                # Where there is an undo, the test also hands it its word that the receiver turned calls away.
                wanted = ARRIVED | {"steps": ARRIVED["steps"] + CLOUD[file]}
                if file in UNDOING:
                    wanted |= {"outputs": "slowed: ${{ steps.wait.outputs.slowed }}",
                               "steps": wanted["steps"].replace("- run: python3 bootstrap", "- id: wait\n  run: python3 bootstrap")}
                self.assertEqual(jobs["arrived"], wanted)
                # The word that starts it is the deploy's own, from the step that asked the receiver.
                began = {"live-aws.yml": ("began",), "live.yml": ("after", "back", "before", "began")}.get(file, ())
                self.assertEqual(jobs["deploy"]["outputs"], "\n".join(f"{name}: ${{{{ steps.apply.outputs.{name} }}}}" for name in (*began, "receiver")))
                self.assertEqual(self.texts[file].count("arrived.py"), 4 if file in UNDOING else 2)

    def test_only_the_undo_jobs_run_as_the_undo(self):
        self.assertEqual(UNDO, {"undo"})
        self.assertEqual({(file, name) for file, name, job, _ in self.each_job() if environment(job) in UNDO}, {(file, "undo") for file in UNDOING})
        for file, undoes in UNDOING.items():
            jobs = {name: block(text) for name, text in block(self.workflows[file]["jobs"]).items()}
            for name, job in undoes.items():
                self.assertEqual(jobs[name], job)
        for file, text in self.texts.items():
            self.assertEqual(("undo.py" in text, "vars.UNDO" in text), (file in UNDOING,) * 2, file)

    def test_each_deploy_with_an_undo_is_told_whether_the_undo_is_on(self):
        # The script refuses a push's deploy without it (deploy.py): no undo, no deploy by itself.
        for file in UNDOING:
            jobs = {name: block(text) for name, text in block(self.workflows[file]["jobs"]).items()}
            self.assertIn("UNDO: ${{ vars.UNDO }}", jobs["deploy"]["env"].split("\n"), file)

    def test_the_resend_has_no_cloud_and_one_right_at_github(self):
        self.assertEqual({(file, name) for file, name, job, _ in self.each_job() if environment(job) == "resend"}, {(file, "resend") for file in OWN})
        for file in OWN:
            jobs = {name: block(text) for name, text in block(self.workflows[file]["jobs"]).items()}
            with self.subTest(file=file):
                self.assertEqual(jobs["resend"], resend(file))
                self.assertIn("missing: ${{ steps.look.outputs.missing }}", jobs["look"]["outputs"].split("\n"))
                self.assertIn("RESEND: ${{ vars.RESEND }}", jobs["look"]["env"].split("\n"))
        for file, text in self.texts.items():
            # Its key is for that job alone, and no other workflow knows the switch.
            self.assertEqual((text.count("secrets.RESEND_APP_PRIVATE_KEY"), "vars.RESEND" in text, "resend.py" in text), (int(file in OWN), file in OWN, file in OWN), file)

    def test_a_loss_that_the_look_passes_on_is_judged_by_the_job_proof(self):
        for file in OWN:
            jobs = {name: block(text) for name, text in block(self.workflows[file]["jobs"]).items()}
            with self.subTest(file=file):
                self.assertEqual(jobs["proof"], proof(file))
                # The look leaves a loss to it only where this stands, and it stands only where the job does (proof.py).
                self.assertIn("PROOF: follows", jobs["look"]["env"].split("\n"))
                self.assertIn("passed: ${{ steps.look.outputs.passed }}", jobs["look"]["outputs"].split("\n"))
        for file, text in self.texts.items():
            self.assertEqual(("PROOF: follows" in text, "deploy.py proof" in text), (file in OWN,) * 2, file)

    def test_a_receiver_comes_back_only_by_the_clock_and_while_the_owner_has_it_on(self):
        for file, deploys in RESTARTS.items():
            folder = OWN[deploys]
            workflow = self.workflows[file]
            self.assertEqual(set(block(workflow["on"])), {"schedule"})
            # A group of its own: it never takes the place of a deploy that is queued, and two of it never run at once.
            self.assertEqual(block(workflow["concurrency"]), {"group": f"{folder}-restart", "cancel-in-progress": "false"})
            (job,) = [block(text) for text in block(workflow["jobs"]).values()]
            self.assertEqual(job["if"], "${{ vars.RESTART == 'on' }}")
            self.assertEqual((job["environment"], job["permissions"]), (folder, "actions: read\ncontents: read\nid-token: write"))
            self.assertIn("RESTART: ${{ vars.RESTART }}", job["env"].split("\n"))
            # The second step's name is the record of a try, and it runs only on the first's word (after_stop.py).
            self.assertEqual(job["steps"], CHECKOUT + f"- id: decide\n  run: python3 {folder}/deploy/restart.py decide\n"
                             "- name: Switch the receiver on again\n  if: ${{ steps.decide.outputs.go == 'yes' }}\n"
                             f"  run: python3 {folder}/deploy/restart.py switch")
            # A stop by hand is told apart by the title of the run.
            self.assertEqual(self.workflows[deploys]["run-name"], "${{ github.event_name == 'workflow_dispatch' && format('" + folder + " step {0}', inputs.step) || '' }}")
        for file, text in self.texts.items():
            self.assertEqual(("restart.py" in text, "vars.RESTART" in text), (file in RESTARTS,) * 2, file)

    def test_the_probe_does_nothing(self):
        self.assertEqual(self.texts["probe.yml"], 'name: probe\n\non:\n  workflow_dispatch:\n\npermissions: {}\n\njobs:\n  nothing:\n'
                         '    runs-on: ubuntu-24.04\n    timeout-minutes: 5\n    steps:\n      - run: "true"\n')

    def test_a_token_is_only_for_jobs_in_an_environment(self):
        found = {file: set() for file in self.workflows}
        for file, name, job, _ in self.each_job():
            if "id-token" in job.get("permissions", ""):
                found[file].add(name)
                self.assertIn(environment(job), ENVIRONMENTS)
        clouds = {"aws", "azure", "gcp"}
        # Google's look signs in nowhere.
        site = {"look-aws", "look-azure", "deploy-aws", "deploy-azure", "deploy-gcp", "release-gcp"}
        live = {"look", "deploy", "switch"}
        judged = live | {"proof"}
        self.assertEqual(found, {"arena.yml": live | {"rounds"}, "ci.yml": set(), "import.yml": set(), "probe.yml": set(), "watch.yml": set(), "packages.yml": set(), "cost.yml": clouds, "live.yml": judged | {"undo"}, "live-aws.yml": judged | {"undo"}, "live-aws-restart.yml": {"restart"}, "live-gcp.yml": judged, "live-restart.yml": {"restart"}, "repair.yml": {"think", "think-again"}, "dns.yml": {"look", "deploy"}, "nightly-destroy.yml": clouds, "sign-in.yml": clouds, "site.yml": site})
        for file, text in self.texts.items():
            self.assertEqual(text.count("id-token"), len(found[file]), file)

    def test_a_pull_request_skips_every_job_that_could_ask_for_one(self):
        def skipped(job, jobs):
            condition = job.get("if", "")
            needed = re.findall(r"needs\.([a-z-]+)\.result == 'success'", condition)
            return condition == "${{ github.event_name != 'pull_request' }}" or any(skipped(jobs[name], jobs) for name in needed)

        for file, name, job, jobs in self.each_job():
            if "id-token" in job.get("permissions", "") and "pull_request" in block(self.workflows[file]["on"]):
                self.assertTrue(skipped(job, jobs))

    def test_ids_of_a_cloud_are_only_for_jobs_in_an_environment(self):
        for file, name, job, _ in self.each_job():
            if re.search(r"secrets(?:\.|\[')(?:AWS|AZURE|GCP)_", "\n".join(job.values())):
                self.assertIn(environment(job), ENVIRONMENTS)
        for file, workflow in self.workflows.items():
            self.assertNotIn("env", workflow, file)
            self.assertNotIn("toJSON(secrets)", self.texts[file])


    def test_the_import_keeps_its_key_apart_from_what_it_runs(self):
        """Only main may use the App's key, in the environment import. The job that holds it runs nothing of the site, and the job
        that runs the importers holds no key and can only read."""
        jobs = {name: block(text) for name, text in block(self.workflows["import.yml"]["jobs"]).items()}
        self.assertEqual(set(jobs), {"fetch", "propose"})
        self.assertEqual({(file, name) for file, name, job, _ in self.each_job() if environment(job) == "import"}, {("import.yml", "propose")})
        self.assertEqual(jobs["propose"]["environment"], "import")
        self.assertEqual(block(self.workflows["import.yml"]["concurrency"]), {"group": "import", "cancel-in-progress": "false"})
        self.assertEqual(jobs["fetch"]["if"], "${{ github.ref == 'refs/heads/main' }}")
        self.assertEqual(jobs["propose"]["if"], "${{ github.ref == 'refs/heads/main' && needs.fetch.outputs.changed == 'true' }}")
        self.assertEqual(jobs["propose"]["needs"], "fetch")
        fetch, propose = ("\n".join(jobs[name].values()) for name in ("fetch", "propose"))
        self.assertEqual(jobs["fetch"]["permissions"], "actions: read\nattestations: read\ncontents: read")
        self.assertNotIn("secrets", fetch)
        self.assertEqual(re.findall(r"run: (.*)", fetch), ["python3 .github/scripts/import_evidence.py fetch"])
        self.assertEqual(jobs["propose"]["permissions"], "contents: read")
        self.assertEqual(re.findall(r"secrets\.\w+", propose), ["secrets.IMPORT_APP_PRIVATE_KEY"])
        self.assertEqual(re.findall(r"run: (.*)", propose), ["python3 .github/scripts/import_evidence.py propose"])
        self.assertNotRegex(propose, r"setup-node|npm|node |\.mjs")
        # Each action is GitHub's own, at a commit.
        for line in re.findall(r"uses: (.*)", self.texts["import.yml"]):
            self.assertRegex(line, r"\Aactions/[a-z-]+@[0-9a-f]{40} # v\d+(\.\d+)*\Z")
        for name in ("secrets.IMPORT_APP_PRIVATE_KEY", "steps.token.outputs.token"):
            self.assertEqual(self.texts["import.yml"].count(name), 1, name)
        for file, text in self.texts.items():
            if file != "import.yml":
                self.assertNotIn("IMPORT_APP", text, file)

    def test_the_watcher_keeps_its_key_apart_from_what_it_reads(self):
        """The job that reads logs and asks OSV holds no key and can only read. The one with the App's key gets a token for issues alone."""
        jobs = {name: block(text) for name, text in block(self.workflows["watch.yml"]["jobs"]).items()}
        self.assertEqual(set(jobs), {"look", "tell"})
        self.assertEqual({(file, name) for file, name, job, _ in self.each_job() if environment(job) == "watch"}, {("watch.yml", "tell"), ("repair.yml", "answer")})
        self.assertEqual(jobs["tell"]["environment"], "watch")
        self.assertNotIn("environment", jobs["look"])
        self.assertEqual(block(self.workflows["watch.yml"]["concurrency"]), {"group": "watch", "cancel-in-progress": "false"})
        self.assertEqual({job["if"] for job in jobs.values()}, {"${{ github.ref == 'refs/heads/main' }}"})
        self.assertEqual(jobs["tell"]["needs"], "look")
        look, tell = ("\n".join(jobs[name].values()) for name in ("look", "tell"))
        self.assertEqual(jobs["look"]["permissions"], "actions: read\ncontents: read\npull-requests: read")
        self.assertNotIn("secrets", look)
        self.assertEqual(re.findall(r"run: (.*)", look), ["python3 .github/scripts/watch.py look"])
        self.assertEqual(jobs["tell"]["permissions"], "contents: read")
        self.assertEqual(re.findall(r"secrets\.\w+", tell), ["secrets.REPAIR_APP_PRIVATE_KEY"])
        self.assertEqual(re.findall(r"permission-[a-z-]+: \w+", tell), ["permission-issues: write"])
        self.assertEqual(re.findall(r"run: (.*)", tell), ["python3 .github/scripts/watch.py tell"])
        self.assertNotRegex(tell, r"setup-node|npm|node |\.mjs")
        for line in re.findall(r"uses: (.*)", self.texts["watch.yml"]):
            self.assertRegex(line, r"\Aactions/[a-z-]+@[0-9a-f]{40} # v\d+(\.\d+)*\Z")
        for name in ("secrets.REPAIR_APP_PRIVATE_KEY", "steps.token.outputs.token"):
            self.assertEqual(self.texts["watch.yml"].count(name), 1, name)
        for file, text in self.texts.items():
            if file not in ("watch.yml", "repair.yml"):
                self.assertNotIn("REPAIR_APP", text, file)

    def test_only_the_watcher_and_the_owner_start_a_repair(self):
        """Anybody may open an issue here. So the first job asks who it was, by number, before it does anything, and every other needs that one."""
        workflow = self.workflows["repair.yml"]
        jobs = {name: block(text) for name, text in block(workflow["jobs"]).items()}
        self.assertEqual(set(jobs), {"read", "ready", "think", "check", "think-again", "check-again", "propose", "answer"})
        starts = block(workflow["on"])
        self.assertEqual((set(starts), block(starts["issues"])), ({"issues", "workflow_dispatch"}, {"types": "[opened, unlabeled]"}))
        self.assertEqual(jobs["read"]["if"],
            "${{ github.run_attempt == 1 && github.ref == 'refs/heads/main' && (github.event_name == 'workflow_dispatch' && github.event.sender.id == 228823995 "
            "|| github.event_name == 'issues' && vars.REPAIR == 'on' && github.event.sender.id == 373231382 && github.event.issue.user.id == 373231382 && github.event.issue.user.type == 'Bot') }}")
        self.assertEqual(jobs["read"]["permissions"], "actions: read\ncontents: read\nissues: read")
        for name, job in jobs.items():
            # A job that is started again would be paid and not be counted, so it does nothing.
            self.assertRegex(job["if"], r"\A\$\{\{ (?:!cancelled\(\) && )?github\.run_attempt == 1 && ", name)
            if name != "read":
                self.assertRegex(job["needs"], r"\A(?:read|\[read, .*\])\Z", name)
        # One after the other and none dropped, so that the tries are counted right. A stranger's issue waits in no line but its own:
        # GitHub drops what comes after the hundredth, and the watcher's run could be that.
        self.assertEqual(block(workflow["concurrency"]), {
            "group": "${{ (github.event_name == 'workflow_dispatch' || github.event.sender.id == 373231382) && 'repair' || format('repair-other-{0}', github.run_id) }}",
            "cancel-in-progress": "false", "queue": "max"})
        # What one job leaves in a cache, a later run would take out: no job gets a token that could.
        self.assertEqual(workflow["cache-mode"], "none")
        for name, job in jobs.items():
            self.assertNotIn("cache-mode", job, name)
        # The script looks at the switch again: GitHub's == does not tell On from on.
        self.assertIn("REPAIR: ${{ vars.REPAIR }}", jobs["read"]["steps"])
        # Nothing of an issue but its number is written out, and that only as the name of the run.
        self.assertEqual(set(re.findall(r"github\.event\.[a-z.]+", self.texts["repair.yml"])), {"github.event.sender.id", "github.event.issue.user.id", "github.event.issue.user.type", "github.event.issue.number"})
        cases = json.loads((ROOT / ".github/scripts/repair_cases.json").read_text())
        self.assertIn('options: ["", ' + ", ".join(cases) + "]", self.texts["repair.yml"])

    def test_the_parts_of_a_repair_share_no_key(self):
        jobs = {name: block(text) for name, text in block(self.workflows["repair.yml"]["jobs"]).items()}
        whole = {name: "\n".join(job.values()) for name, job in jobs.items()}
        self.assertEqual({name: environment(job) for name, job in jobs.items() if "environment" in job}, {"ready": "repair", "think": "think", "think-again": "think", "propose": "repair", "answer": "watch"})
        self.assertEqual({name: set(re.findall(r"secrets\.\w+", text)) for name, text in whole.items()}, {
            "read": set(), "check": set(), "check-again": set(), "think": {"secrets.AWS_ROLE_ARN"}, "think-again": {"secrets.AWS_ROLE_ARN"},
            "ready": {"secrets.FIX_APP_PRIVATE_KEY"}, "propose": {"secrets.FIX_APP_PRIVATE_KEY"}, "answer": {"secrets.REPAIR_APP_PRIVATE_KEY"}})
        # What runs the model's words can only read public code, and holds not even the job's token.
        for name in ("check", "check-again"):
            self.assertEqual(jobs[name]["permissions"], "contents: read")
            self.assertNotRegex(whole[name], r"github\.token|GH_TOKEN|GITHUB_TOKEN|outputs\.token")
        for name in ("propose", "answer"):
            self.assertEqual(jobs[name]["permissions"], "contents: read")
        self.assertEqual(sorted(re.findall(r"(?:permission-[a-z-]+|repositories|owner): \S+", whole["propose"])), ["owner: oplf-svg", "permission-contents: write", "permission-pull-requests: write", "repositories: webhook-platform"])
        self.assertEqual(re.findall(r"permission-[a-z-]+: \S+", whole["answer"]), ["permission-issues: write"])
        # Each job runs its own part. The thinking ones fetch their packages first, before anything that they were given is used.
        # A key that is missing or no longer good is found before anything is paid for: ready asks for the very token that propose
        # will ask for, and does nothing with it. No model is asked unless it got one.
        token = lambda name: re.search(r"(?s)uses: actions/create-github-app-token@.*?permission-pull-requests: write", jobs[name]["steps"])[0]
        self.assertEqual(token("ready"), token("propose"))
        self.assertEqual(jobs["ready"]["steps"], "- " + token("ready"))
        self.assertEqual((jobs["ready"]["permissions"], jobs["ready"]["needs"], jobs["ready"]["if"]), ("contents: read", "read", jobs["think"]["if"]))
        self.assertEqual(jobs["think"]["needs"], "[read, ready]")
        for name, text in whole.items():
            if name == "ready":
                continue
            part = name.removesuffix("-again")
            self.assertEqual(re.findall(r"run: (.*)", text), [f"python3 .github/scripts/repair.py {one}" for one in (["packages"] if part == "think" else []) + [part]], name)
        # What was left for another job is taken by its name, into a folder of its own.
        self.assertNotRegex(self.texts["repair.yml"], r"pattern:|merge-multiple:")
        self.assertEqual({name: re.findall(r"download-artifact@.*\n  with:\n    name: (.*)\n    path: (.*)", text) for name, text in whole.items() if "download-artifact" in text}, {
            "check": [("fix-1", "${{ runner.temp }}/fix")], "check-again": [("fix-2", "${{ runner.temp }}/fix")], "think-again": [("fix-1", "${{ runner.temp }}/last")],
            "propose": [("fix-1", "${{ runner.temp }}/fix"), ("fix-2", "${{ runner.temp }}/fix")],
            "answer": [("fix-1", "${{ runner.temp }}/fix-1"), ("fix-2", "${{ runner.temp }}/fix-2")]})
        # Of the two only the one that passed is taken.
        self.assertEqual(re.findall(r"if: (.*)\n  uses: actions/download-artifact", whole["propose"]), ["${{ needs.check.outputs.passed == 'yes' }}", "${{ needs.check.outputs.passed != 'yes' }}"])
        # The code is the same commit for all, and the fix is the one that the thinking job wrote.
        self.assertEqual(self.texts["repair.yml"].count("ref: ${{ needs.read.outputs.commit }}"), 5)
        for name, value in (("check", "needs.think.outputs.fix"), ("check-again", "needs.think-again.outputs.fix")):
            self.assertIn(f"FIX: ${{{{ {value} }}}}", whole[name])
        for line in re.findall(r"uses: (.*)", self.texts["repair.yml"]):
            self.assertRegex(line, r"\Aactions/[a-z-]+@[0-9a-f]{40} # v\d+(\.\d+)*\Z")
        for file, text in self.texts.items():
            if file != "repair.yml":
                self.assertNotRegex(text, r"FIX_APP|repair\.py|vars\.REPAIR\b|environment: think", file)

    def test_no_workflow_keeps_anything_for_another_run(self):
        """What runs a model's words could otherwise leave something behind in a cache that a job with a key takes out."""
        for file, text in self.texts.items():
            self.assertNotRegex(text, r"actions/cache|cache: |cache-dependency-path", file)

    def test_both_folders_of_tests_are_started(self):
        # A test cannot notice that nobody starts it, so each folder looks for the line of the other too.
        for folder in ("bootstrap/scripts", ".github/scripts"):
            self.assertIn(f"\n      - run: python3 -m unittest discover --start-directory {folder}\n", self.texts["ci.yml"])

    def test_what_reads_the_private_terms_was_approved(self):
        """A pull request could otherwise change the check, and print the terms into a public log."""
        for file, name, job, _ in self.each_job():
            held = re.findall(r"secrets(?:\.|\[)[^}]*", "\n".join(job.values()))
            if (file, name) != ("ci.yml", "blocked-terms"):
                self.assertNotRegex("\n".join(job.values()), r"(?i)BLOCKED_TERMS|PRIVATE_TERMS")
                if file == "ci.yml":
                    self.assertEqual(held, [])
                continue
            self.assertEqual([one.strip() for one in held], ["secrets.PRIVATE_TERMS"])
            steps = re.split(r"(?m)^- ", job["steps"])[1:]
            approved, aside, pull, title, look = steps
            self.assertRegex(approved, r"\Auses: actions/checkout@[0-9a-f]{40} # v[0-9.]+\n  with:\n    ref: [0-9a-f]{40}\n    persist-credentials: false\s*\Z")
            self.assertEqual(aside.strip(), 'run: cp .github/scripts/blocked_terms.py "$RUNNER_TEMP/blocked_terms.py"')
            self.assertRegex(pull, r"\Auses: actions/checkout@[0-9a-f]{40} # v[0-9.]+\n  with:\n    fetch-depth: 0\n    persist-credentials: false\s*\Z")
            self.assertEqual(re.findall(r"run: (.*)", title), ['gh api "repos/$GITHUB_REPOSITORY/pulls/$NUMBER" > "$RUNNER_TEMP/pull.json"'])
            self.assertEqual(re.findall(r"run: (.*)", look), ['python3 -I "$RUNNER_TEMP/blocked_terms.py"'])
            self.assertNotIn("env", job)
        for file in self.texts:
            self.assertEqual(self.texts[file].count("secrets.PRIVATE_TERMS"), int(file == "ci.yml"), file)


if __name__ == "__main__":
    unittest.main()
