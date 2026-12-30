import contextlib
import copy
import io
import json
import os
import pathlib
import pty
import subprocess
import tempfile
import textwrap
import unittest

import load_secrets as loader

ACCOUNT = "111122223333"
TIERS = {"repository": "plan", "production": "apply", "nightly-destroy": "destroy"}


def guid(number):
    return f"00000000-0000-0000-0000-{number:012x}"


def aws():
    def role(repo, tier):
        return f"arn:aws:iam::{ACCOUNT}:role/github-actions/gha-{repo}-{tier}"

    return {
        "cloud": "aws",
        "repos": {
            repo: {
                "repository": {
                    "AWS_ACCOUNT_ID": ACCOUNT,
                    "AWS_ROLE_ARN": role(repo, "plan"),
                    "AWS_STATE_BUCKET": "tfstate-0a1b2c3d",
                    "AWS_WORKLOAD_BOUNDARY_ARN": f"arn:aws:iam::{ACCOUNT}:policy/github-actions/workload-boundary",
                },
                "production": {"AWS_ROLE_ARN": role(repo, "apply")},
                "nightly-destroy": {"AWS_ROLE_ARN": role(repo, "destroy")},
                **({"cost": {"AWS_ROLE_ARN": role(repo, "cost")}, "live-aws": {"AWS_ROLE_ARN": role(repo, "live-aws")}, "dns": {"AWS_ROLE_ARN": role(repo, "dns")}, "undo": {"AWS_ROLE_ARN": role(repo, "undo")}, "think": {"AWS_ROLE_ARN": role(repo, "think")}, "arena": {"AWS_ROLE_ARN": role(repo, "arena")}, "site": {"AWS_ROLE_ARN": role(repo, "site")}} if repo == "cloud-labs" else {}),
            }
            for repo in loader.REPOS
        },
    }


def azure():
    numbers = iter(range(100, 200))
    return {
        "cloud": "azure",
        "repos": {
            repo: {
                "repository": {
                    "AZURE_CLIENT_ID": guid(next(numbers)),
                    "AZURE_STATE_ACCOUNT": "tfstate0a1b2c3d",
                    "AZURE_SUBSCRIPTION_ID": guid(1),
                    "AZURE_TENANT_ID": guid(2),
                },
                "production": {"AZURE_CLIENT_ID": guid(next(numbers))},
                "nightly-destroy": {"AZURE_CLIENT_ID": guid(next(numbers))},
                **({"cost": {"AZURE_CLIENT_ID": guid(next(numbers))}, "live": {"AZURE_CLIENT_ID": guid(next(numbers))}, "undo": {"AZURE_CLIENT_ID": guid(next(numbers))}, "site": {"AZURE_CLIENT_ID": guid(next(numbers))}} if repo == "cloud-labs" else {}),
            }
            for repo in loader.REPOS
        },
    }


def gcp():
    return {
        "cloud": "gcp",
        "repos": {
            repo: {
                "repository": {
                    "GCP_PROJECT_ID": "example-project-1",
                    "GCP_PROJECT_NUMBER": "210987654321",
                    "GCP_STATE_BUCKET": "tfstate-0a1b2c3d",
                    "GCP_WORKLOAD_IDENTITY_PROVIDER": "projects/123456789012/locations/global/workloadIdentityPools/github-actions/providers/github",
                    **({"GCP_LIVE_PROJECT_ID": "example-live-1"} if repo == "cloud-labs" else {}),
                },
                "production": {"GCP_SITE_PROJECT_ID": "example-site-1"} if repo == "cloud-labs" else {},
                "nightly-destroy": {"GCP_SHOWCASE_PROJECT_ID": "example-live-1"} if repo == "cloud-labs" else {},
                **({"cost": {"GCP_COST_PROJECT_ID": "example-bootstrap-1"}, "live-gcp": {"GCP_LIVE_PROJECT_ID": "example-live-1", "GCP_LIVE_PROJECT_NUMBER": "310987654321"}, "site": {"GCP_SITE_PROJECT_ID": "example-site-1"}} if repo == "cloud-labs" else {}),
            }
            for repo in loader.REPOS
        },
    }


class FakeGh:
    def __init__(self, login="oplf-svg", lose=(), fail_on=None):
        self.login, self.lose, self.fail_on = login, lose, fail_on
        self.commands, self.stored = [], {}

    def __call__(self, *args, value=None):
        self.commands.append(args)
        if args[:2] == ("api", "user"):
            return self.login + "\n"
        repo = args[args.index("--repo") + 1]
        scope = args[args.index("--env") + 1] if "--env" in args else "repository"
        if args[:2] == ("secret", "set"):
            if args[2] == self.fail_on:
                raise subprocess.CalledProcessError(1, ["gh", *args])
            self.stored[repo, scope, args[2]] = value
            return ""
        if args[:2] == ("secret", "list"):
            return "\n".join(n for r, s, n in self.stored if (r, s) == (repo, scope) and n not in self.lose) + "\n"
        raise AssertionError(args)


class Load(unittest.TestCase):
    def load(self, data, *argv, gh=None, answer=True):
        self.gh = gh or FakeGh()
        text = data if isinstance(data, str) else json.dumps(data)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = loader.main(list(argv), stdin=io.StringIO(text), run=self.gh, ask=lambda question: answer)
        self.out = out.getvalue()
        # The one rule that must always hold.
        for source in (aws(), azure(), gcp()):
            for scopes in source["repos"].values():
                for values in scopes.values():
                    for value in values.values():
                        self.assertNotIn(value, self.out)
                        self.assertFalse(any(value in arg for command in self.gh.commands for arg in command))
        return code

    def test_stores_every_value_in_its_place(self):
        for make in (aws, azure, gcp):
            with self.subTest(make.__name__):
                data = make()
                self.assertEqual(self.load(data), 0)
                wanted = {
                    (f"oplf-svg/{repo}", scope, name): value
                    for repo, scopes in data["repos"].items()
                    for scope, values in scopes.items()
                    for name, value in values.items()
                }
                self.assertEqual(self.gh.stored, wanted)

    def test_counts(self):
        self.load(aws())
        self.assertEqual(len(self.gh.stored), 37)
        self.load(azure())
        self.assertEqual(len(self.gh.stored), 34)
        self.load(gcp())
        self.assertEqual(len(self.gh.stored), 27)

    def test_the_cost_identity_is_only_for_one_repo(self):
        for make, name in ((aws, "AWS_ROLE_ARN"), (azure, "AZURE_CLIENT_ID"), (gcp, "GCP_COST_PROJECT_ID")):
            self.load(make())
            self.assertEqual([key for key in self.gh.stored if key[1] not in TIERS and not key[1].startswith("live") and key[1] not in ("dns", "undo", "think", "arena", "site")], [("oplf-svg/cloud-labs", "cost", name)])
            self.assertIn(f"  cost             cost     {name} (only in cloud-labs)\n", self.out)
            self.assertIn("cost 1", next(line for line in self.out.splitlines() if line.startswith("  cloud-labs ")))

    def test_the_sites_environment_gets_its_own_identity_on_every_cloud(self):
        for make, name in ((aws, "AWS_ROLE_ARN"), (azure, "AZURE_CLIENT_ID"), (gcp, "GCP_SITE_PROJECT_ID")):
            with self.subTest(make.__name__):
                self.assertEqual(self.load(make()), 0)
                self.assertEqual([key for key in self.gh.stored if key[1] == "site"], [("oplf-svg/cloud-labs", "site", name)])

    def test_the_sites_environment_never_gets_the_apply_identity(self):
        for make, name in ((aws, "AWS_ROLE_ARN"), (azure, "AZURE_CLIENT_ID")):
            with self.subTest(make.__name__):
                data = make()
                data["repos"]["cloud-labs"]["site"][name] = data["repos"]["cloud-labs"]["production"][name]
                self.assertEqual(self.load(data), 1)
                self.assertEqual(self.gh.stored, {})

    def test_each_live_identity_is_only_for_cloud_labs_on_its_own_cloud(self):
        self.load(azure())
        self.assertEqual([key for key in self.gh.stored if key[1].startswith("live")], [("oplf-svg/cloud-labs", "live", "AZURE_CLIENT_ID")])
        self.assertIn("  live             live     AZURE_CLIENT_ID (only in cloud-labs)\n", self.out)
        # The undo's, which can switch an earlier version of the receiver on. The environment has one of each of two clouds.
        self.assertEqual([key for key in self.gh.stored if key[1] == "undo"], [("oplf-svg/cloud-labs", "undo", "AZURE_CLIENT_ID")])
        self.load(aws())
        self.assertEqual([key for key in self.gh.stored if key[1].startswith("live")], [("oplf-svg/cloud-labs", "live-aws", "AWS_ROLE_ARN")])
        self.assertIn("  live-aws         live-aws AWS_ROLE_ARN (only in cloud-labs)\n", self.out)
        # The domain's identity, which keeps its state on AWS: in cloud-labs' environment dns, and only on AWS.
        self.assertEqual([key for key in self.gh.stored if key[1] == "dns"], [("oplf-svg/cloud-labs", "dns", "AWS_ROLE_ARN")])
        # And the undo's, which can move the AWS receiver's pointer.
        self.assertEqual([key for key in self.gh.stored if key[1] == "undo"], [("oplf-svg/cloud-labs", "undo", "AWS_ROLE_ARN")])
        # And the repair's, which can ask one model.
        self.assertEqual([key for key in self.gh.stored if key[1] == "think"], [("oplf-svg/cloud-labs", "think", "AWS_ROLE_ARN")])
        # And the arena's, which deploys the arena.
        self.assertEqual([key for key in self.gh.stored if key[1] == "arena"], [("oplf-svg/cloud-labs", "arena", "AWS_ROLE_ARN")])
        self.load(gcp())
        self.assertEqual(sorted(key for key in self.gh.stored if key[1].startswith("live")), [("oplf-svg/cloud-labs", "live-gcp", "GCP_LIVE_PROJECT_ID"), ("oplf-svg/cloud-labs", "live-gcp", "GCP_LIVE_PROJECT_NUMBER")])
        # And for cloud-labs' plan, which becomes live-look: the repository's, of cloud-labs only.
        self.assertEqual(sorted(key for key in self.gh.stored if key[2] == "GCP_LIVE_PROJECT_ID"), [("oplf-svg/cloud-labs", "live-gcp", "GCP_LIVE_PROJECT_ID"), ("oplf-svg/cloud-labs", "repository", "GCP_LIVE_PROJECT_ID")])
        self.assertIn("  live-gcp         live-gcp GCP_LIVE_PROJECT_ID, GCP_LIVE_PROJECT_NUMBER (only in cloud-labs)\n", self.out)
        # The site's project only for the site's two environments of cloud-labs, never for a whole repository.
        self.assertEqual([key for key in self.gh.stored if key[2] == "GCP_SITE_PROJECT_ID"], [("oplf-svg/cloud-labs", "production", "GCP_SITE_PROJECT_ID"), ("oplf-svg/cloud-labs", "site", "GCP_SITE_PROJECT_ID")])
        self.assertIn("  production       apply    GCP_SITE_PROJECT_ID (only in cloud-labs)\n", self.out)
        self.assertIn("  nightly-destroy  destroy  GCP_SHOWCASE_PROJECT_ID (only in cloud-labs)\n", self.out)
        self.assertEqual([key[1] for key in self.gh.stored if key[2] == "GCP_SHOWCASE_PROJECT_ID"], ["nightly-destroy"])

    def test_survives_a_terminal_copy(self):
        for text in (
            "\n".join(textwrap.wrap(json.dumps(aws()), 60)),
            "~ $ terraform output -json github_secrets | fold -w 100; echo\n-----\n" + json.dumps(aws()) + "\n-----\n~ $ ",
            json.dumps(aws(), indent=2).replace("\n", "\r\n"),
        ):
            with self.subTest(text[:20]):
                self.assertEqual(self.load(text), 0)
                self.assertEqual(len(self.gh.stored), 37)

    def test_reads_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder, "x.json")
            path.write_text(json.dumps(gcp()))
            self.assertEqual(self.load("", str(path)), 0)
            self.assertEqual(self.load("", str(path) + ".missing"), 1)

    def test_check_never_calls_gh(self):
        self.assertEqual(self.load(aws(), "--check"), 0)
        self.assertEqual(self.gh.commands, [])

    def test_no_answer_writes_nothing(self):
        self.assertEqual(self.load(aws(), answer=False), 1)
        self.assertEqual(self.gh.stored, {})

    def test_another_sign_in_writes_nothing(self):
        self.assertEqual(self.load(aws(), gh=FakeGh(login="someone-else")), 1)
        self.assertEqual(self.gh.stored, {})

    def test_reports_what_github_does_not_list(self):
        self.assertEqual(self.load(aws(), gh=FakeGh(lose=("AWS_ROLE_ARN",))), 1)

    def test_gh_failure(self):
        self.assertEqual(self.load(aws(), gh=FakeGh(fail_on="AWS_STATE_BUCKET")), 1)

    def test_rejects_wrong_input(self):
        repo = loader.REPOS[0]

        def edit(make, change):
            data = copy.deepcopy(make())
            change(data["repos"])
            return data

        wrong = {
            "nothing": "",
            "not an output": "{}",
            "cut off": json.dumps(aws())[:-40],
            "another cloud name": {**aws(), "cloud": "other"},
            "a repo missing": edit(aws, lambda r: r.pop(repo)),
            "a repo too many": edit(aws, lambda r: r.update({"oplf-svg": r[repo]})),
            "a scope missing": edit(aws, lambda r: r[repo].pop("production")),
            "a name missing": edit(aws, lambda r: r[repo]["repository"].pop("AWS_ACCOUNT_ID")),
            "another secret": edit(aws, lambda r: r[repo]["repository"].update(BLOCKED_TERMS="x")),
            "an empty value": edit(aws, lambda r: r[repo]["repository"].update(AWS_STATE_BUCKET="")),
            "not text": edit(aws, lambda r: r[repo]["repository"].update(AWS_ACCOUNT_ID=111122223333)),
            "apply role given to plan": edit(aws, lambda r: r[repo]["repository"].update(AWS_ROLE_ARN=r[repo]["production"]["AWS_ROLE_ARN"])),
            "another repo's role": edit(aws, lambda r: r[repo]["production"].update(AWS_ROLE_ARN=r[loader.REPOS[1]]["production"]["AWS_ROLE_ARN"])),
            "no cost identity": edit(aws, lambda r: r["cloud-labs"].pop("cost")),
            "a cost identity for another repo": edit(aws, lambda r: r["webhook-platform"].update(cost=r["cloud-labs"]["cost"])),
            "apply role given to cost": edit(aws, lambda r: r["cloud-labs"]["cost"].update(AWS_ROLE_ARN=r["cloud-labs"]["production"]["AWS_ROLE_ARN"])),
            "cost role given to plan": edit(aws, lambda r: r["cloud-labs"]["repository"].update(AWS_ROLE_ARN=r["cloud-labs"]["cost"]["AWS_ROLE_ARN"])),
            "no live identity": edit(azure, lambda r: r["cloud-labs"].pop("live")),
            "a live identity for another repo": edit(azure, lambda r: r["webhook-platform"].update(live=r["cloud-labs"]["live"])),
            "a live identity on another cloud": edit(aws, lambda r: r["cloud-labs"].update(live=r["cloud-labs"]["cost"])),
            "the AWS one on Azure": edit(azure, lambda r: r["cloud-labs"].update({"live-aws": r["cloud-labs"]["live"]})),
            "no live-aws identity": edit(aws, lambda r: r["cloud-labs"].pop("live-aws")),
            "apply role given to live-aws": edit(aws, lambda r: r["cloud-labs"]["live-aws"].update(AWS_ROLE_ARN=r["cloud-labs"]["production"]["AWS_ROLE_ARN"])),
            "apply identity given to live": edit(azure, lambda r: r["cloud-labs"]["live"].update(AZURE_CLIENT_ID=r["cloud-labs"]["production"]["AZURE_CLIENT_ID"])),
            "apply identity given to cost": edit(azure, lambda r: r["cloud-labs"]["cost"].update(AZURE_CLIENT_ID=r["cloud-labs"]["production"]["AZURE_CLIENT_ID"])),
            "the costs where the repos deploy": edit(gcp, lambda r: r["cloud-labs"]["cost"].update(GCP_COST_PROJECT_ID="example-project-1")),
            "the receiver where the repos deploy": edit(gcp, lambda r: r["cloud-labs"]["live-gcp"].update(GCP_LIVE_PROJECT_ID="example-project-1")),
            "the site and the receiver in one project": edit(gcp, lambda r: r["cloud-labs"]["production"].update(GCP_SITE_PROJECT_ID="example-live-1")),
            "the site's project for another repo": edit(gcp, lambda r: r["webhook-platform"]["production"].update(GCP_SITE_PROJECT_ID="example-site-1")),
            "the receiver's project for another repo": edit(gcp, lambda r: r["webhook-platform"]["repository"].update(GCP_LIVE_PROJECT_ID="example-live-1")),
            "the receiver's project missing for the plan": edit(gcp, lambda r: r["cloud-labs"]["repository"].pop("GCP_LIVE_PROJECT_ID")),
            "no live-gcp identity": edit(gcp, lambda r: r["cloud-labs"].pop("live-gcp")),
            "no number of the receiver's project": edit(gcp, lambda r: r["cloud-labs"]["live-gcp"].pop("GCP_LIVE_PROJECT_NUMBER")),
            "another project for the night": edit(gcp, lambda r: r["cloud-labs"]["nightly-destroy"].update(GCP_SHOWCASE_PROJECT_ID="example-site-1")),
            "the place of the costs in every job": edit(gcp, lambda r: r["cloud-labs"]["repository"].update(GCP_COST_PROJECT_ID="example-bootstrap-1")),
            "two roles swapped": edit(aws, lambda r: r[repo].update({"production": r[repo]["nightly-destroy"], "nightly-destroy": r[repo]["production"]})),
            "the roles of costs and apply swapped": edit(aws, lambda r: r["cloud-labs"].update({"production": r["cloud-labs"]["cost"], "cost": r["cloud-labs"]["production"]})),
            "two accounts": edit(aws, lambda r: r[repo]["repository"].update(AWS_ACCOUNT_ID="444455556666")),
            "roles of another account": edit(aws, lambda r: [s["repository"].update(AWS_ACCOUNT_ID="444455556666") for s in r.values()]),
            "one identity twice": edit(azure, lambda r: r[repo]["production"].update(AZURE_CLIENT_ID=r[repo]["repository"]["AZURE_CLIENT_ID"])),
            "two subscriptions": edit(azure, lambda r: r[repo]["repository"].update(AZURE_SUBSCRIPTION_ID=guid(9))),
            "a secret for a tier": edit(gcp, lambda r: r[repo]["production"].update(GCP_PROJECT_ID="example-project-1")),
            "another provider": edit(gcp, lambda r: r[repo]["repository"].update(GCP_WORKLOAD_IDENTITY_PROVIDER="projects/123456789012/locations/global/workloadIdentityPools/github-actions/providers/other")),
        }
        for name, data in wrong.items():
            with self.subTest(name):
                self.assertEqual(self.load(data), 1)
                self.assertEqual(self.gh.commands, [], "nothing may be asked of gh")


class ConfirmTest(unittest.TestCase):
    """The prompt at a real terminal, with something else on standard input, as with pbpaste."""

    def answered(self, typed):
        child, terminal = pty.fork()
        if child == 0:
            code = 2
            try:
                os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
                code = 0 if loader.confirm("Store them now? ") else 1
            finally:
                os._exit(code)
        os.write(terminal, typed.encode())
        with contextlib.suppress(OSError):
            while os.read(terminal, 1024):
                pass
        os.close(terminal)
        return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])

    def test_yes_goes_on(self):
        self.assertEqual(self.answered("yes\n"), 0)

    def test_anything_else_stops(self):
        for typed in ("no\n", "\n", "y\n", "yes please\n"):
            with self.subTest(typed):
                self.assertEqual(self.answered(typed), 1)


if __name__ == "__main__":
    unittest.main()
