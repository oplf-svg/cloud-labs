"""quiet.py: a deploy is skipped only when it certainly would do nothing."""

import contextlib
import io
import pathlib
import re
import tempfile
import unittest
import urllib.error
import unittest.mock

import quiet

NOW, BEFORE, OLDER = "a" * 40, "b" * 40, "c" * 40
JOBS = ("deploy-azure", "deploy-aws", "deploy-gcp", "release-gcp")


def run(number, event="push", status="completed", sha=BEFORE, **jobs):
    """A run whose deploys were all green, but for those named: deploy_aws="failure", or one conclusion for each attempt."""
    found = [{"name": "build", "run_attempt": 1, "conclusion": "success"}]
    for name in JOBS:
        said = jobs.get(name.replace("-", "_"), jobs.get("every", "success"))
        for attempt, conclusion in enumerate(said if isinstance(said, tuple) else (said,), start=1):
            found.append({"name": name, "run_attempt": attempt, "conclusion": conclusion})
    return {"id": number * 10, "run_number": number, "event": event, "status": status, "conclusion": "success", "head_sha": sha, "jobs": found}


class Quiet(unittest.TestCase):
    def go(self, runs=None, trees=None, broken=None, cloud="aws", short=0, **env):
        """What is written, for these runs and these fingerprints: {(commit, name): sha}, "1" * 40 where none is given."""
        runs, trees, asked = [run(7)] if runs is None else runs, trees or {}, []

        def ask(path):
            asked.append(path)
            if broken and broken in path:
                raise OSError("a secret answer")
            if "/workflows/site.yml/runs?" in path:
                return {"workflow_runs": [{name: value for name, value in each.items() if name != "jobs"} for each in runs]}
            if jobs := re.fullmatch(r"/actions/runs/([0-9]+)/jobs\?filter=all&per_page=100", path):
                found = next(each["jobs"] for each in runs if each["id"] == int(jobs[1]))
                return {"total_count": len(found) + short, "jobs": found}
            folder, commit = path.removeprefix("/contents/").split("?ref=")
            names = {".github/workflows": ["ci.yml", "site.yml"], "site": ["deploy", "infra", "pages"], "dns": ["names.json", "README.md"], "bootstrap/scripts": ["patient.py", "check_sign_in.py", "night.py"]}[folder]
            found = {name: trees.get((commit, name), "1" * 40) for name in names}
            return [{"name": name, "sha": sha} for name, sha in found.items() if sha]

        with tempfile.TemporaryDirectory() as folder:
            file = pathlib.Path(folder, "output")
            given = {"GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/main", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_RUN_NUMBER": "8", "GITHUB_SHA": NOW, "SAME": "1", "GITHUB_OUTPUT": str(file)}
            screen = io.StringIO()
            with contextlib.redirect_stdout(screen):
                self.assertEqual(quiet.main(cloud, given | env, ask), 0)
            self.assertNotIn("secret", screen.getvalue())
            return file.read_text(), asked

    def skipped(self, *arguments, **options):
        self.assertEqual(self.go(*arguments, **options)[0], "changes=0\n", (arguments, options))

    def asks(self, *arguments, **options):
        self.assertEqual(self.go(*arguments, **options)[0], "changes=1\n", (arguments, options))

    def test_skipped_when_nothing_would_change(self):
        for cloud in quiet.DEPLOYS:
            self.skipped(cloud=cloud)
        # The clock's runs only look, a newer run says nothing about this one, and the order of GitHub's list does not matter.
        self.skipped([run(5, every="failure"), run(9, every="failure"), run(7), run(6, "schedule", every="failure")])
        self.skipped([run(7, "workflow_dispatch")])
        # What is not part of how the site is deployed may change.
        self.skipped(trees={(NOW, "pages"): "2" * 40, (NOW, "ci.yml"): "2" * 40})

    def test_a_difference_is_a_change(self):
        for same in ("0", "", "true", "11"):
            self.assertEqual(self.go(SAME=same), ("changes=1\n", []), same)

    def test_what_a_person_starts_or_starts_again_is_always_carried_out(self):
        # A deploy that failed after its files were there looks as if nothing were left to do.
        for env in ({"GITHUB_EVENT_NAME": "workflow_dispatch"}, {"GITHUB_EVENT_NAME": "schedule"}, {"GITHUB_REF": "refs/heads/other"}, {"GITHUB_RUN_ATTEMPT": "2"}, {"GITHUB_RUN_ATTEMPT": ""}):
            self.assertEqual(self.go(**env), ("changes=1\n", []), env)

    def test_the_last_deploy_to_this_cloud_has_to_be_green(self):
        for conclusion in ("failure", "cancelled", "timed_out", None):
            self.asks([run(6), run(7, deploy_aws=conclusion)])
            # Each cloud's own deploy decides.
            self.skipped([run(6), run(7, deploy_azure=conclusion)])
            for job in ("deploy_gcp", "release_gcp"):
                self.asks([run(6), run(7, **{job: conclusion})], cloud="gcp")
        # A preview that was never released.
        self.asks([run(6), run(7, release_gcp="skipped")], cloud="gcp")
        self.asks([])
        self.asks([run(8), run(7, "schedule")])

    def test_a_green_run_whose_deploys_were_skipped_was_no_deploy(self):
        # Run 7 changed how the site is deployed, and was skipped for a newer push. Compared is the last real deploy, run 6.
        changed = {(NOW, "deploy"): "2" * 40, (BEFORE, "deploy"): "2" * 40}
        for cloud in quiet.DEPLOYS:
            self.asks([run(6, sha=OLDER), run(7, every="skipped")], changed, cloud=cloud)
            self.skipped([run(6, sha=OLDER), run(7, every="skipped")], cloud=cloud)
            self.asks([run(5), run(6, every="failure"), run(7, every="skipped")], cloud=cloud)
            # Before its looks are done, a run has no deploys yet.
            self.asks([run(6), run(7, status="in_progress", every="skipped")], cloud=cloud)
            self.asks([run(7, every="skipped")], cloud=cloud)

    def test_the_last_attempt_of_a_run_counts(self):
        self.skipped([run(7, deploy_aws=("failure", "success"))])
        self.asks([run(7, deploy_aws=("success", "failure"))])
        # Failed, then started again and skipped, because a newer push had come.
        self.asks([run(6), run(7, deploy_aws=("failure", "skipped"))])
        # The preview of one attempt and the release of another.
        self.asks([run(7, deploy_gcp=("success", "failure"), release_gcp=("success", "skipped"))], cloud="gcp")

    def test_how_it_is_deployed_has_to_be_the_same(self):
        for name in ("site.yml", "deploy", "infra", "names.json"):
            for commit in (NOW, BEFORE):
                self.asks(trees={(commit, name): "2" * 40})
            # Missing on both sides is not the same: it means that this script looks in the wrong place.
            self.asks(trees={(NOW, name): None, (BEFORE, name): None})

    def test_what_it_cannot_tell_is_a_change(self):
        for broken in ("/runs?", "/jobs?", "/contents/site?", "/contents/.github", "/contents/dns"):
            self.asks(broken=broken)
        self.asks([{"event": "push", "jobs": []}])
        self.asks([run(7, sha="main")])
        self.asks(GITHUB_RUN_NUMBER="")
        # More jobs than one answer holds.
        self.asks(short=1)
        # It goes back a while, and not for ever.
        self.skipped([run(100 - quiet.BACK)] + [run(number, every="skipped") for number in range(101 - quiet.BACK, 100)], GITHUB_RUN_NUMBER="100")
        self.asks([run(99 - quiet.BACK)] + [run(number, every="skipped") for number in range(100 - quiet.BACK, 100)], GITHUB_RUN_NUMBER="100")

    def test_it_names_files_and_jobs_that_exist(self):
        repo = pathlib.Path(__file__).resolve().parents[2]
        for folder, name in quiet.DECIDES:
            self.assertTrue((repo / folder / name).exists(), name)
        text = (repo / ".github/workflows" / quiet.WORKFLOW).read_text()
        # Every job that deploys, and no other: a new one has to be named here too. An environment written in any
        # other way would be missed here, so there is none.
        jobs = re.split(r"^  ([A-Za-z0-9_-]+):\n", text[text.index("\njobs:\n"):], flags=re.M)[1:]
        deploying = []
        for name, job in zip(jobs[::2], jobs[1::2]):
            for line in re.findall(r"^ *environment.*$", job, re.M):
                by_hand = "    environment: ${{ inputs.as-production && 'production' || 'site' }}"
                self.assertIn(line, ("    environment: plan", "    environment: site", by_hand), name)
                deploying += [name] if line in ("    environment: site", by_hand) else []
        self.assertEqual(sorted(deploying), sorted(job for jobs in quiet.DEPLOYS.values() for job in jobs))


class Patient(unittest.TestCase):
    def ask(self, *said):
        """github() against these answers, and the waits."""
        said, waits, asked = list(said), [], []

        def urlopen(request, timeout):
            asked.append(request.full_url)
            answer = said.pop(0) if len(said) > 1 else said[0]
            if isinstance(answer, int):
                raise urllib.error.HTTPError(request.full_url, answer, "words", {}, None)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer)

        env = {"GITHUB_REPOSITORY": "oplf-svg/cloud-labs", "GITHUB_TOKEN": "t"}
        with unittest.mock.patch("urllib.request.urlopen", urlopen):
            try:
                got = quiet.github("/x", env, quiet.patient.Patience(sleep=waits.append))
            except OSError as problem:
                got = problem
        self.assertLessEqual(sum(waits), 60)
        return got, len(asked)

    def test_one_bad_answer_passes(self):
        for bad in (502, 429, TimeoutError()):
            self.assertEqual(self.ask(bad, b"[1]"), ([1], 2))

    def test_a_refusal_is_asked_once_and_a_lasting_failure_is_raised(self):
        for code in (403, 404):
            self.assertEqual(self.ask(code)[1], 1)
        self.assertEqual(self.ask(502)[0].code, 502)


if __name__ == "__main__":
    unittest.main()
