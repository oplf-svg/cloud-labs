"""deploy.py with stand-ins for GitHub, AWS and Terraform. Nothing real is called."""

import base64
import contextlib
import io
import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

import deploy

PLAN_SUBJECT = deploy.SUBJECTS["cloud-labs"]["plan"]
DNS_SUBJECT = "repo:oplf-svg@1/cloud-labs@2:environment:dns:ref:refs/heads/main"


def token(subject):
    body = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode()).decode().rstrip("=")
    return f"head.{body}.signature"


def change(address, *actions):
    return {"address": address, "change": {"actions": list(actions), "before": None, "after": {"value": "x"}}}


class World:
    """The commands the job runs, and what each answers. It keeps what it was asked."""

    def __init__(self, plan_changes=(), looks_red=False):
        self.plan = {"complete": True, "resource_changes": list(plan_changes)}
        self.looks_red, self.asked = looks_red, []

    def __call__(self, command, env=None, **options):
        self.asked.append((command, env))
        out, code = "", 0
        if command[0] == "aws":
            out = json.dumps({"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}})
        elif command[0] == "terraform" and command[2] == "show":
            out = json.dumps(self.plan)
        elif command[-1].endswith(("names.py", "daily.py")):
            code = 1 if self.looks_red else 0
        return mock.Mock(returncode=code, stdout=out, stderr="")

    def ran(self, word):
        return [command for command, _ in self.asked if command[0] == "terraform" and command[2] == word]


class Job(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.output = pathlib.Path(self.folder.name, "output")
        self.output.touch()

    def go(self, step, world, subject=PLAN_SUBJECT, identity=True, **env):
        base = {
            "PATH": "/usr/bin", "RUNNER_TEMP": self.folder.name, "GITHUB_OUTPUT": str(self.output), "GITHUB_REPOSITORY": "oplf-svg/cloud-labs",
            "GITHUB_REF": "refs/heads/main", "GITHUB_SHA": "abc", "GITHUB_RUN_ID": "1", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_EVENT_NAME": "push",
            "AWS_ROLE_ARN": "role", "AWS_STATE_BUCKET": "bucket", "CLOUDFLARE_API_TOKEN": "cf",
            "ACTIONS_ID_TOKEN_REQUEST_URL": "https://token.example/?a=1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "t",
        } | env
        file = pathlib.Path(self.folder.name, "dns.json")
        if identity:
            file.write_text(json.dumps({"cloud-labs": {"dns": DNS_SUBJECT}}))
        out = io.StringIO()
        with mock.patch.object(deploy, "IDENTITY", file), contextlib.redirect_stdout(out):
            code = deploy.main([step], env=base, run=world, send=lambda *a: (200, {}, json.dumps({"value": token(subject)}).encode()))
        return code, out.getvalue()


class Look(Job):
    def test_a_look_writes_the_fingerprint_and_changes_nothing(self):
        world = World([change('cloudflare_dns_record.copy["aws"]', "create")])
        code, out = self.go("look", world)
        self.assertEqual(code, 0, out)
        self.assertIn('create cloudflare_dns_record.copy["aws"]', out)
        self.assertRegex(self.output.read_text(), r"^fingerprint=[0-9a-f]{64}\n$")
        self.assertEqual(world.ran("apply"), [])
        self.assertIn("-lock=false", world.ran("plan")[0])

    def test_the_token_reaches_terraform_and_the_state_name_does_not_leave(self):
        world = World()
        self.go("look", world)
        (env,) = [env for command, env in world.asked if command[0] == "terraform" and command[2] == "plan"]
        self.assertEqual((env["CLOUDFLARE_API_TOKEN"], env["TF_VAR_copies"], env["TF_VAR_proofs"]), ("cf", "{}", "{}"))
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertEqual(env["TF_VAR_front"], "")
        self.assertNotIn("TF_VAR_balancer", env)

    def test_the_front_reaches_terraform_and_the_looks(self):
        world = World()
        self.go("look", world, DNS_FRONT="azure", GITHUB_EVENT_NAME="schedule", TF_VAR_balancer="true")
        (env,) = [env for command, env in world.asked if command[0] == "terraform" and command[2] == "plan"]
        self.assertEqual(env["TF_VAR_front"], "azure")
        self.assertNotIn("TF_VAR_balancer", env, "Only names.json takes the balancer, never the job's environment.")
        looks = [env for command, env in world.asked if command[-1].endswith(("names.py", "daily.py"))]
        self.assertEqual([env["DNS_FRONT"] for env in looks], ["azure", "azure"])

    def test_the_morning_is_red_when_the_zone_drifted(self):
        code, out = self.go("look", World([change("cloudflare_zone_setting.min_tls_version", "update")]), GITHUB_EVENT_NAME="schedule")
        self.assertEqual(code, 1)
        self.assertIn("not what main says", out)

    def test_the_morning_is_red_when_a_look_of_the_zone_is(self):
        world = World(looks_red=True)
        self.assertEqual(self.go("look", world, GITHUB_EVENT_NAME="schedule")[0], 1)
        self.assertEqual(sum(command[-1].endswith(("names.py", "daily.py")) for command, _ in world.asked), 2)

    def test_the_morning_looks_at_the_zone_even_when_aws_refuses(self):
        class NoAWS(World):
            def __call__(self, command, env=None, **options):
                if command[0] == "aws":
                    self.asked.append((command, env))
                    return mock.Mock(returncode=1, stdout="", stderr="An error occurred (ServiceUnavailable) when calling")
                return super().__call__(command, env, **options)

        world = NoAWS()
        code, out = self.go("look", world, GITHUB_EVENT_NAME="schedule")
        self.assertEqual(code, 1)
        self.assertIn("AWS refused the sign-in: ServiceUnavailable.", out)
        self.assertIn("run all the same", out)
        self.assertEqual(sum(command[-1].endswith(("names.py", "daily.py")) for command, _ in world.asked), 2)
        self.assertEqual(world.ran("plan"), [])

    def test_a_morning_of_another_branch_or_without_its_settings_runs_no_look(self):
        for env in ({"GITHUB_REF": "refs/heads/other"}, {"GITHUB_REPOSITORY": "someone/cloud-labs"}, {"AWS_ROLE_ARN": ""}):
            with self.subTest(env=env):
                world = World()
                self.assertEqual(self.go("look", world, GITHUB_EVENT_NAME="schedule", **env)[0], 1)
                self.assertFalse(any(command[-1].endswith(("names.py", "daily.py")) for command, _ in world.asked))

    def test_looks_that_fail_themselves_do_not_run_twice(self):
        class Breaks(World):
            def __call__(self, command, env=None, **options):
                if command[-1].endswith("names.py"):
                    self.asked.append((command, env))
                    raise subprocess.TimeoutExpired(command, 600)
                return super().__call__(command, env, **options)

        world = Breaks()
        code, out = self.go("look", world, GITHUB_EVENT_NAME="schedule")
        self.assertEqual(code, 1)
        self.assertEqual(sum(command[-1].endswith("names.py") for command, _ in world.asked), 1)
        self.assertNotIn("run all the same", out)

    def test_a_push_that_cannot_plan_runs_no_look(self):
        class NoAWS(World):
            def __call__(self, command, env=None, **options):
                if command[0] == "aws":
                    return mock.Mock(returncode=1, stdout="", stderr="")
                return super().__call__(command, env, **options)

        world = NoAWS()
        self.assertEqual(self.go("look", world)[0], 1)
        self.assertFalse(any(command[-1].endswith(("names.py", "daily.py")) for command, _ in world.asked))

    def test_the_morning_holds(self):
        self.assertEqual(self.go("look", World(), GITHUB_EVENT_NAME="schedule")[0], 0)

    def test_only_main_of_this_repo(self):
        self.assertEqual(self.go("look", World(), GITHUB_REF="refs/heads/other")[0], 1)

    def test_another_subject_is_refused(self):
        code, out = self.go("look", World(), subject=DNS_SUBJECT)
        self.assertEqual(code, 1)
        self.assertIn("subject", out)


class Apply(Job):
    def fingerprint(self, world):
        self.go("look", world)
        return self.output.read_text().strip().split("=")[1]

    def test_it_applies_what_was_looked_at(self):
        world = World([change('cloudflare_dns_record.copy["aws"]', "create")])
        code, out = self.go("apply", world, subject=DNS_SUBJECT, FINGERPRINT=self.fingerprint(world))
        self.assertEqual(code, 0, out)
        self.assertEqual(len(world.ran("apply")), 1)

    def test_something_else_than_was_looked_at_is_not_applied(self):
        world = World([change('cloudflare_dns_record.copy["aws"]', "create")])
        mark = self.fingerprint(world)
        world.plan["resource_changes"].append(change('cloudflare_dns_record.copy["azure"]', "create"))
        code, out = self.go("apply", world, subject=DNS_SUBJECT, FINGERPRINT=mark)
        self.assertEqual(code, 1)
        self.assertIn("not what was looked at", out)
        self.assertEqual(world.ran("apply"), [])

    def test_no_apply_without_a_look(self):
        self.assertIn("Nobody has looked", self.go("apply", World(), subject=DNS_SUBJECT)[1])

    def test_no_apply_before_the_bootstrap_has_its_identity(self):
        code, out = self.go("apply", World(), subject=DNS_SUBJECT, identity=False, FINGERPRINT="0" * 64)
        self.assertEqual(code, 1)
        self.assertIn("no identity for dns yet", out)

    def test_the_plan_role_cannot_apply(self):
        self.assertEqual(self.go("apply", World(), subject=PLAN_SUBJECT, FINGERPRINT="0" * 64)[0], 1)


class Changes(unittest.TestCase):
    def test_what_a_deploy_never_does(self):
        for address, actions in [
            ("cloudflare_dns_record.caa_no_wildcard", ["delete"]),
            ('cloudflare_dns_record.caa_issue["pki.goog"]', ["delete"]),
            ("cloudflare_zone_dnssec.domain", ["delete", "create"]),
            ("cloudflare_universal_ssl_setting.edge", ["delete"]),
            ("cloudflare_universal_ssl_setting.off", ["update"]),
            ("cloudflare_zone_setting.ssl", ["delete"]),
            ("cloudflare_ruleset.rate", ["delete"]),
            ("cloudflare_ruleset.cache", ["delete", "create"]),
            ("cloudflare_bot_management.fight", ["delete"]),
            ('cloudflare_load_balancer_pool.front["oracle"]', ["create"]),
            ("cloudflare_dns_record.front[1]", ["create"]),
            ("cloudflare_workers_script.other[0]", ["create"]),
            ('cloudflare_workers_script.front["aws"]', ["create"]),
            ("cloudflare_workers_route.front[1]", ["create"]),
            ("cloudflare_dns_record.other", ["create"]),
            ("aws_s3_bucket.x", ["create"]),
        ]:
            with self.subTest(address=address), self.assertRaises(deploy.Stop):
                deploy.changes({"resource_changes": [change(address, *actions)]})

    def test_a_name_that_is_no_longer_declared_may_go(self):
        lines = deploy.changes({"resource_changes": [change('cloudflare_dns_record.copy["gcp"]', "delete"), change('cloudflare_dns_record.proof["_x.aws"]', "delete", "create")]})
        self.assertEqual(lines, ['delete cloudflare_dns_record.copy["gcp"]', 'replace cloudflare_dns_record.proof["_x.aws"]'])

    def test_the_front_door_may_come_flip_and_go(self):
        lines = deploy.changes({"resource_changes": [
            change("cloudflare_dns_record.front[0]", "update"),
            change("cloudflare_universal_ssl_setting.edge", "update"),
            change("cloudflare_ruleset.rate", "create"),
            change('cloudflare_load_balancer_pool.front["azure"]', "create"),
            change("cloudflare_load_balancer.front[0]", "delete"),
            change("cloudflare_load_balancer_monitor.files[0]", "delete"),
            change('cloudflare_workers_script.front["gcp"]', "create"),
            change("cloudflare_workers_route.front[0]", "delete"),
            change('cloudflare_workers_script_subdomain.front["azure"]', "delete"),
        ]})
        self.assertEqual(len(lines), 9)

    def test_www_comes_and_goes_with_the_front_door(self):
        for action in ("create", "delete"):
            with self.subTest(action=action):
                lines = deploy.changes({"resource_changes": [change("cloudflare_dns_record.www[0]", action), change("cloudflare_ruleset.www[0]", action)]})
                self.assertEqual(lines, [f"{action} cloudflare_dns_record.www[0]", f"{action} cloudflare_ruleset.www[0]"])
        for address in ("cloudflare_dns_record.www[1]", "cloudflare_ruleset.www", "cloudflare_ruleset.other[0]"):
            with self.subTest(address=address), self.assertRaises(deploy.Stop):
                deploy.changes({"resource_changes": [change(address, "create")]})

    def test_an_import_stops(self):
        imported = change("cloudflare_dns_record.caa_no_wildcard", "no-op")
        imported["change"]["importing"] = {"id": "x"}
        with self.assertRaises(deploy.Stop):
            deploy.changes({"resource_changes": [imported]})

    def test_an_incomplete_plan_stops(self):
        with self.assertRaises(deploy.Stop):
            deploy.changes({"complete": False, "resource_changes": []})


if __name__ == "__main__":
    unittest.main()
