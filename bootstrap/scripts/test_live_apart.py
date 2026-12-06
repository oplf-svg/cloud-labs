"""The live feed stays through the night, on Azure (live/) and on AWS (live-aws/). These fail if anything of the night could
touch it, or read or write its state. (The census role of cloud-labs' night sees the names of all resource groups, this one's
too, and nothing in them. On AWS every role of the night may look at the receiver's configuration, and do nothing else to it.
Every role of the pipelines may also list the names of the keys in the state bucket, as for any repo's state; night.py only
lists its own repo's.)"""

import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SUBJECTS = json.loads((ROOT / "bootstrap/subjects.json").read_text())
# One file per cloud, so that neither stack's files name the other cloud.
LIVE = {"cloud-labs": {name: subject for file in ("live.json", "live-aws.json", "live-gcp.json") for name, subject in json.loads((ROOT / "bootstrap" / file).read_text())["cloud-labs"].items()}}
GROUP, CONTAINER = "rg-cloud-labs-live", "cloud-labs-live"
# On AWS the receiver's state is under this prefix of the state bucket. night.py of each repo lists "<repo>/" only (IAM lets every
# pipeline role list the names of the keys in the bucket, but read or write only its own).
PREFIX = "cloud-labs-live/"


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


def without_comments(source):
    return re.sub(r"(?m)^\s*#.*\n", "", source)


class LiveApart(unittest.TestCase):
    def test_each_is_declared_as_staying_on_its_one_cloud(self):
        stacks = {stack["name"]: stack for stack in json.loads(text("stacks.json"))["stacks"]}
        self.assertEqual((stacks["live"]["clouds"], stacks["live"]["night"]), (["azure"], "stays"))
        self.assertEqual((stacks["live-aws"]["clouds"], stacks["live-aws"]["night"]), (["aws"], "stays"))
        self.assertEqual((stacks["live-gcp"]["clouds"], stacks["live-gcp"]["night"], stacks["live-gcp"]["until"]), (["gcp"], "stays", "2027-02-14"))

    def test_no_repo_of_the_night_has_its_name(self):
        # Each repo's night may delete in rg-<repo> and write the container <repo>. A repo called cloud-labs-live would reach both.
        self.assertNotIn(CONTAINER, SUBJECTS)
        self.assertNotIn(GROUP.removeprefix("rg-"), SUBJECTS)

    def test_its_identity_is_never_one_of_the_night(self):
        self.assertEqual(LIVE, {"cloud-labs": {
            "live": "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:live:ref:refs/heads/main",
            "live-aws": "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:live-aws:ref:refs/heads/main",
            "live-gcp": "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:live-gcp:ref:refs/heads/main",
        }})
        night = {subject for tiers in SUBJECTS.values() for subject in tiers.values()}
        self.assertFalse(night & {subject for some in LIVE.values() for subject in some.values()})

    def test_its_state_is_in_a_container_that_the_night_does_not_list(self):
        versions = without_comments(text("live/infra/versions.tf"))
        self.assertRegex(versions, rf'container_name\s*=\s*"{CONTAINER}"')
        night = text("bootstrap/scripts/night.py")
        # The night lists the container of its own repo, and no other.
        self.assertEqual(re.findall(r"blob\.core\.windows\.net/\{([a-z_]+)\}\?restype=container", night), ["repo"])
        self.assertNotIn(CONTAINER, night)

    def test_the_bootstrap_gives_the_night_nothing_of_it(self):
        live = without_comments(text("bootstrap/azure/live.tf"))
        # What is given on the group and the container, and to whom.
        given = re.findall(r'resource "azurerm_role_assignment" "([a-z_]+)" \{(.*?)\n\}', live, re.S)
        self.assertEqual({name for name, _ in given}, {"live", "live_grants", "live_register", "live_state", "live_look", "live_look_state", "live_stop", "live_see_look"})
        for name, body in given:
            with self.subTest(name):
                self.assertNotRegex(body, r"destroy|nightly|census")
                principals = re.findall(r"(?:principal_id\s*=|^\s*[a-z]+\s*=)\s*(azurerm_user_assigned_identity\S+\.principal_id|each\.value)\s*$", body, re.M)
                if name == "live_see_look":
                    # The one assignment for two: the live feed's identity and cloud-labs' plan, which may only read the plan identity.
                    self.assertEqual(principals[-1], "each.value")
                    principals = principals[:-1]
                    self.assertEqual(len(principals), 2)
                    self.assertIn('scope              = azurerm_user_assigned_identity.ci["cloud-labs/plan"].id', body)
                    self.assertIn("azurerm_role_definition.live_see_look.", body)
                    role = re.search(r'resource "azurerm_role_definition" "live_see_look" \{(.*?)\n\}', live, re.S).group(1)
                    self.assertRegex(role, r'actions\s*=\s*\["Microsoft\.ManagedIdentity/userAssignedIdentities/read"\]')
                else:
                    self.assertEqual(len(principals), 1)
                for principal in principals:
                    self.assertIn(principal, {
                        "azurerm_user_assigned_identity.live.principal_id",
                        'azurerm_user_assigned_identity.ci["cloud-labs/plan"].principal_id',
                        "azurerm_user_assigned_identity.live_stop.principal_id",
                    })
        # The plan identity only reads there.
        for name in ("live_look", "live_look_state"):
            body = dict(given)[name]
            self.assertRegex(body, r"azurerm_role_definition\.plan\.|Storage Blob Data Reader")
        permissions = without_comments(text("bootstrap/azure/permissions.tf"))
        # The night's identities are given rights on rg-<repo> of their own repo only.
        destroy = re.search(r'resource "azurerm_role_assignment" "destroy" \{(.*?)\n\}', permissions, re.S).group(1)
        self.assertIn("scope              = azurerm_resource_group.repo[each.value.repo].id", destroy)
        self.assertNotIn("live", permissions.replace("live_", ""))

    def test_on_aws_its_state_is_under_a_prefix_that_the_night_does_not_list(self):
        versions = without_comments(text("live-aws/infra/versions.tf"))
        self.assertRegex(versions, rf'key\s*=\s*"{PREFIX}live-aws/terraform\.tfstate"')
        night = text("bootstrap/scripts/night.py")
        self.assertEqual(re.findall(r'"--prefix", f"\{([a-z_]+)\}/"', night), ["repo"])
        # The bucket's own policy: the night and the apply of cloud-labs are kept out, the plan only reads.
        state = without_comments(text("bootstrap/aws/state.tf"))
        out = re.search(r'Sid\s*=\s*"LiveAwsStateNotForTheNightOrApply"(.*?)\n\s*\}', state, re.S).group(1)
        self.assertRegex(out, r'Effect\s*=\s*"Deny"')
        self.assertRegex(out, r'Action\s*=\s*"s3:\*"')
        self.assertIn('[local.role_arns["cloud-labs/apply"], local.role_arns["cloud-labs/destroy"]]', out)

    def test_on_aws_every_role_of_the_pipelines_may_only_look_at_it(self):
        live = without_comments(text("bootstrap/aws/live.tf"))
        apart = re.search(r'resource "aws_iam_policy" "live_aws_apart" \{(.*?)\n\}', live, re.S).group(1)
        self.assertRegex(apart, r'Effect\s*=\s*"Deny"')
        self.assertRegex(apart, r'NotAction\s*=\s*concat\(local\.live_aws_reads, \["dynamodb:Scan"\]\)')
        # Scan is left to a deny of its own, which spares cloud-labs' plan role alone: on the table and its index.
        scan = re.search(r'Sid\s*=\s*"OnlyThePlanCountsItsItems"(.*?)\n\s*\}', apart, re.S).group(1)
        self.assertRegex(scan, r'Effect\s*=\s*"Deny"')
        self.assertRegex(scan, r'Action\s*=\s*"dynamodb:Scan"')
        self.assertRegex(scan, r"Resource\s*=\s*local\.live_aws_arns\.table\n")
        self.assertIn('ArnNotEquals = { "aws:PrincipalArn" = local.role_arns["cloud-labs/plan"] }', scan)
        self.assertRegex(apart, r"Resource\s*=\s*local\.live_aws_all")
        attached = re.search(r'resource "aws_iam_role_policy_attachment" "live_aws_apart" \{(.*?)\n\}', live, re.S).group(1)
        # On every role of every tier, the night's included.
        self.assertRegex(attached, r"for_each\s*=\s*local\.identities\b")
        reads = re.search(r"live_aws_reads = \[(.*?)\]", live, re.S).group(1)
        for action in re.findall(r'"([a-z0-9]+:[A-Za-z*]+)"', reads):
            with self.subTest(action):
                self.assertRegex(action.partition(":")[2], r"\A(?:Get|List|Describe)")
        # Neither the secret nor an item, a log line or a call is a read here, also not through a wildcard.
        patterns = [re.compile(re.escape(found).replace(r"\*", ".*") + r"\Z") for found in re.findall(r'"([a-z0-9]+:[A-Za-z*]+)"', reads)]
        for action in (
            "ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath", "ssm:GetParameterHistory",
            "dynamodb:GetItem", "dynamodb:BatchGetItem", "dynamodb:Query", "dynamodb:Scan", "dynamodb:GetRecords", "dynamodb:PartiQLSelect",
            "lambda:InvokeFunction", "lambda:InvokeFunctionUrl", "logs:GetLogEvents", "logs:FilterLogEvents", "logs:StartQuery",
        ):
            with self.subTest(forbidden=action):
                self.assertFalse([p.pattern for p in patterns if p.match(action)])
        # Nobody else may ask for the parameters under a path: it is authorised on the path, not on the secret.
        reach = re.search(r"live_aws_no_path_reads = \{(.*?)\n  \}", live, re.S).group(1)
        self.assertRegex(reach, r'Effect\s*=\s*"Deny"')
        self.assertRegex(reach, r'"ssm:GetParametersByPath"')
        # From the root and from the receiver's own path, which is where its secret could be read; other paths stay other stacks'.
        self.assertIn('"arn:aws:ssm:${local.live_aws}:parameter/"', reach)
        self.assertIn('"arn:aws:ssm:${local.live_aws}:parameter/live-receiver"', reach)
        self.assertRegex(apart, r"local\.live_aws_no_path_reads")
        self.assertRegex(apart, r"local\.live_aws_no_account_logs")
        # Nor through a mapping that makes Lambda call it, which AWS checks against the mapping, not the function.
        self.assertRegex(apart, r"local\.live_aws_no_mappings")

    def test_the_night_workflow_does_not_name_it(self):
        self.assertNotRegex(text(".github/workflows/nightly-destroy.yml").lower(), "live")
        self.assertNotRegex(text("bootstrap/scripts/night.py").lower(), r"\blive\b|cloud-labs-live")


if __name__ == "__main__":
    unittest.main()
