"""The night destroys a stack that stacks.json says it should, with Terraform as its own identity. Stand-ins only: no
Terraform is installed and nothing real is called."""

import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import night
from test_check_sign_in import ACCOUNT, BEARER, BUCKET, CLIENT, ENV, GOOGLE_BUCKET, KEY, OFFER, PROJECT, REPO, SECRET, SESSION, STORE, SUBSCRIPTION, TENANT
from test_night import Night, World

STACK = "nothing-left"
STATES = {"aws": f"{STACK}/terraform.tfstate", "azure": f"{STACK}/terraform.tfstate", "gcp": f"{STACK}/default.tfstate"}
BACKENDS = {
    "aws": [f"-backend-config=bucket={BUCKET}", f"-backend-config=key={REPO}/{STACK}/terraform.tfstate"],
    "azure": [f"-backend-config=storage_account_name={STORE}", f"-backend-config=container_name={REPO}", f"-backend-config=key={STACK}/terraform.tfstate"],
    "gcp": [f"-backend-config=bucket={GOOGLE_BUCKET}", f"-backend-config=prefix={REPO}/{STACK}"],
}
CREDENTIALS = {
    "aws": {"AWS_ACCESS_KEY_ID": KEY, "AWS_SECRET_ACCESS_KEY": SECRET, "AWS_SESSION_TOKEN": SESSION, "TF_VAR_account_id": ACCOUNT},
    "azure": {
        "ARM_CLIENT_ID": CLIENT,
        "ARM_TENANT_ID": TENANT,
        "ARM_SUBSCRIPTION_ID": SUBSCRIPTION,
        "ARM_USE_OIDC": "true",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": OFFER,
        "ACTIONS_ID_TOKEN_REQUEST_URL": ENV["ACTIONS_ID_TOKEN_REQUEST_URL"],
        "TF_VAR_subscription_id": SUBSCRIPTION,
    },
    "gcp": {"GOOGLE_OAUTH_ACCESS_TOKEN": BEARER, "TF_VAR_project_id": PROJECT},
}
# What Terraform says names real things. None of it may reach the public log.
TERRAFORMS_WORDS = "Error: bucket cloud-labs-nothing-left-0123 in arn:aws:s3:::secret-place"


class Destroying(World):
    """The world, and Terraform in it: each step works unless told otherwise, and `left` is what its state still holds."""

    def __init__(self, files, left="", fails=None, installs=True):
        super().__init__(files)
        self.left, self.fails, self.installs, self.terraform, self.installed = left, fails, installs, [], 0

    def run(self, command, env, **options):
        if command[0] in ("bash", "terraform"):
            # Terraform's words are caught, never let through to the public log, and no step may outlast the job.
            assert options.get("capture_output") is True and options.get("text") is True, options
            assert 0 < options["timeout"] <= 1500, options
        if command[0] == "bash" and command[1] == str(night.INSTALL):
            self.installed += 1
            return subprocess.CompletedProcess(command, 0 if self.installs else 1, TERRAFORMS_WORDS, "")
        if command[0] == "terraform":
            self.terraform.append((command, env))
            step = " ".join(command[2:4]) if command[2] == "state" else command[2]
            if step == self.fails:
                return subprocess.CompletedProcess(command, 1, TERRAFORMS_WORDS, TERRAFORMS_WORDS)
            return subprocess.CompletedProcess(command, 0, self.left if step == "state list" else TERRAFORMS_WORDS, "")
        return super().run(command, env, **options)


def declared(cloud, name=STACK):
    return [{"name": name, "clouds": [cloud], "night": "destroyed", "why": "x"}]


class Destroys(unittest.TestCase):
    go = Night.go

    def test_destroys_with_its_own_identity_and_finds_the_state_empty(self):
        for cloud in night.NIGHTS:
            with self.subTest(cloud):
                world = Destroying([STATES[cloud]])
                code, output = self.go(cloud, world, declared(cloud))
                self.assertEqual((code, output[-2:]), (0, [f"ok   destroy {STACK}: destroyed", "ok   find states that nobody declared: none"]), output)
                self.assertEqual(world.installed, 1)
                self.assertNotIn("secret-place", "\n".join(output))
                folder = "-chdir=" + str(night.ROOT / STACK / "infra" / cloud)
                self.assertEqual(
                    [command for command, _ in world.terraform],
                    [
                        ["terraform", folder, "init", "-no-color", "-input=false", "-lockfile=readonly", "-reconfigure", *BACKENDS[cloud]],
                        ["terraform", folder, "destroy", "-no-color", "-input=false", "-auto-approve", "-lock-timeout=60s"],
                        ["terraform", folder, "state", "list", "-no-color"],
                    ],
                )
                for _, env in world.terraform:
                    self.assertLessEqual(CREDENTIALS[cloud].items(), env.items())
                    # Only what Terraform needs: none of the job's other values, and none of another cloud's.
                    self.assertFalse({"AWS_ROLE_ARN", "GITHUB_REPOSITORY", "GCP_SHOWCASE_PROJECT_ID"} & set(env), env)
                    self.assertEqual({name.split("_")[0] for name in env} - {"TF", "PATH", "HOME", "CHECKPOINT", "ACTIONS"}, {"aws": {"AWS"}, "azure": {"ARM"}, "gcp": {"GOOGLE"}}[cloud])

    def test_something_left_in_the_state_fails(self):
        for cloud in night.NIGHTS:
            with self.subTest(cloud):
                code, output = self.go(cloud, Destroying([STATES[cloud]], left="aws_s3_bucket.one\nazapi_resource.two\n"), declared(cloud))
                self.assertEqual((code, f"FAIL destroy {STACK}: 2 left in its state, should be destroyed" in output), (1, True), output)

    def test_a_step_that_fails_is_named_and_terraforms_words_are_not_shown(self):
        for cloud in night.NIGHTS:
            for step in ("init", "destroy", "state list"):
                with self.subTest(cloud=cloud, step=step):
                    world = Destroying([STATES[cloud]], fails=step)
                    code, output = self.go(cloud, world, declared(cloud))
                    self.assertEqual((code, f"FAIL destroy {STACK}: terraform {step} failed, should be destroyed" in output), (1, True), output)
                    self.assertNotIn("secret-place", "\n".join(output))
                    # Nothing after a step that failed.
                    self.assertEqual(world.terraform[-1][0][2], step.split()[0])

    def test_no_terraform_no_destroy(self):
        world = Destroying([STATES["aws"]], installs=False)
        code, output = self.go("aws", world, declared("aws"))
        self.assertEqual((code, f"FAIL destroy {STACK}: Terraform could not be installed, should be destroyed" in output), (1, True), output)
        self.assertEqual(world.terraform, [])
        self.assertNotIn("secret-place", "\n".join(output))

    def test_a_folder_of_that_name_that_keeps_its_state_elsewhere_is_not_destroyed_from(self):
        # live-aws/infra is the receiver on AWS, with its state out of the night's reach: if a state of that name turned up
        # under this repo's own, its folder would still not be the stack of that state.
        world = Destroying(["live-aws/terraform.tfstate"])
        code, output = self.go("aws", world, declared("aws", "live-aws"))
        self.assertEqual((code, "FAIL destroy live-aws: not destroyed: live-aws/infra keeps its state elsewhere, should be destroyed" in output), (1, True), output)
        self.assertEqual((world.installed, world.terraform), (0, []))

    def test_on_azure_the_container_has_to_be_this_repos_too(self):
        # live/infra is the Azure receiver: its key is live/terraform.tfstate, but in a container of its own.
        world = Destroying(["live/terraform.tfstate"])
        code, output = self.go("azure", world, declared("azure", "live"))
        self.assertEqual((code, "FAIL destroy live: not destroyed: live/infra keeps its state elsewhere, should be destroyed" in output), (1, True), output)
        self.assertEqual((world.installed, world.terraform), (0, []))

    def test_the_place_has_to_be_set_and_not_only_said(self):
        for text, got in (
            (f'# key = "{REPO}/{STACK}/terraform.tfstate"\n', f"not destroyed: {STACK}/infra/aws keeps its state elsewhere"),
            (f'backend "s3" {{\n  key = "{REPO}/{STACK}/terraform.tfstate.old"\n}}\n', f"not destroyed: {STACK}/infra/aws keeps its state elsewhere"),
            (f'backend "s3" {{\n  key          = "{REPO}/{STACK}/terraform.tfstate"\n}}\n', "destroyed"),
        ):
            with self.subTest(text), tempfile.TemporaryDirectory() as root:
                pathlib.Path(root, STACK, "infra", "aws").mkdir(parents=True)
                pathlib.Path(root, STACK, "infra", "aws", "versions.tf").write_text(text)
                with mock.patch.object(night, "ROOT", pathlib.Path(root)):
                    code, output = self.go("aws", Destroying([STATES["aws"]]), declared("aws"))
                self.assertIn(f"{'ok  ' if got == 'destroyed' else 'FAIL'} destroy {STACK}: {got}", "\n".join(output))

    def test_without_a_state_there_is_nothing_to_destroy(self):
        for cloud in night.NIGHTS:
            with self.subTest(cloud):
                world = Destroying([])
                code, output = self.go(cloud, world, declared(cloud))
                self.assertEqual((code, world.installed, world.terraform), (0, 0, []), output)

    def test_the_real_stack_is_declared_on_each_cloud_and_says_where_its_state_is(self):
        stack = {one["name"]: one for one in night.listed()}[STACK]
        self.assertEqual((sorted(stack["clouds"]), stack["night"]), (sorted(night.NIGHTS), night.DESTROYED))
        for cloud, (_, place) in ((cloud, backend[-1].split("=", 2)[1:]) for cloud, backend in BACKENDS.items()):
            self.assertIn(f'"{place}"', (night.ROOT / STACK / "infra" / cloud / "versions.tf").read_text(encoding="utf-8"), cloud)


if __name__ == "__main__":
    unittest.main()
