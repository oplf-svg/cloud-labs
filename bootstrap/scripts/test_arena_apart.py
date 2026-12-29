"""The arena's folder and the bootstrap's rights for it have to name the same things. No AWS and no Terraform: the files are read."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


class ArenaApart(unittest.TestCase):
    def setUp(self):
        self.rights = read("bootstrap/aws/arena.tf")
        self.arena = "".join(path.read_text(encoding="utf-8") for path in sorted((ROOT / "arena" / "infra").glob("*.tf")))

    def test_the_rights_know_every_table_and_function_of_the_arena(self):
        tables = set(re.findall(r'resource "aws_dynamodb_table" "\w+" \{[^}]*?name += "arena-(\w+)"', self.arena))
        self.assertTrue(tables)
        listed = re.search(r'arena_tables += \{ for name in \[([^\]]*)\]', self.rights).group(1)
        self.assertEqual(tables, set(re.findall(r'"(\w+)"', listed)))
        functions = set(re.findall(r'function_name += "arena-(\w+)"', self.arena))
        # The other four are made by one block, over the set of names.
        functions |= set(re.findall(r'"(\w+)"', re.search(r'functions += toset\(\[([^\]]*)\]', self.arena).group(1)))
        names = re.search(r"arena_role_names = \{(.*?)\n  \}", self.rights, re.S).group(1)
        self.assertLessEqual(functions, set(re.findall(r'"arena-(\w+)"', names)))

    def test_every_role_that_the_arena_names_is_made(self):
        names = set(re.findall(r'"(arena-[\w-]+)"', re.search(r"arena_role_names = \{(.*?)\n  \}", self.rights, re.S).group(1)))
        # The arena writes a role as "${local.role}door": the prefix says where the roles are.
        self.assertRegex(self.arena, r'role += "arn:aws:iam::\$\{[^}]+\}:role/workload/arena-"')
        used = {f"arena-{name}" for name in re.findall(r'"\$\{local\.role\}([\w-]+)"', self.arena)}
        self.assertTrue(used)
        self.assertLessEqual(used, names)

    def test_one_subject_for_the_environment_arena(self):
        self.assertEqual(json.loads(read("bootstrap/arena.json")),
                         {"cloud-labs": {"arena": "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:arena:ref:refs/heads/main"}})

    def test_every_pipeline_role_the_nights_too_is_kept_off_it(self):
        attached = re.search(r'resource "aws_iam_role_policy_attachment" "arena_apart" \{(.*?)\n\}', self.rights, re.S).group(1)
        self.assertRegex(attached, r"for_each\s*=\s*local\.identities\b")
        self.assertRegex(attached, r"policy_arn\s*=\s*aws_iam_policy\.arena_apart\.arn")

    def statement(self, sid):
        """The one statement of that name in the rights, on one line."""
        found = re.findall(rf'\{{(?:\s*#[^\n]*)*\s*Sid\s*=\s*"{sid}".*?\n      \}},', self.rights, re.S)
        self.assertEqual(len(found), 1, sid)
        return re.sub(r"\s+", " ", re.sub(r"#[^\n]*", "", found[0]))

    def test_the_deploy_has_no_say_over_the_results(self):
        # The bucket's rules keep a round as it was. So the bucket is made here, where only the owner applies.
        self.assertNotIn("aws_s3_", self.arena)
        self.assertNotIn("aws_s3_", read("arena/deploy/deploy.py"))
        self.assertRegex(self.statement("NeverTheResults"), r'Effect = "Deny" Action = "s3:\*" Resource = local\.arena_bucket_and_all\b')
        self.assertIn('arena_bucket_and_all = [local.arena_arns.results[0], "${local.arena_arns.results[0]}/*"]', self.rights)
        role = re.search(r'resource "aws_iam_role_policy" "arena" \{(.*?)\n\}', self.rights, re.S).group(1)
        self.assertEqual(role.count("local.arena_arns.results") + role.count("local.arena_results"), 0)
        for action in ("s3:PutBucket", "s3:CreateBucket", "s3:TagResource"):
            self.assertNotIn(action, role)

    def test_a_round_is_never_changed_and_only_two_may_add_one(self):
        # No other setting of the bucket, such as one that lets objects run out. The policy as a whole: bootstrap.tftest.hcl.
        self.assertEqual(re.findall(r'resource "(aws_s3_\w+)" "arena_results"', self.rights), ["aws_s3_bucket", "aws_s3_bucket_public_access_block", "aws_s3_bucket_versioning", "aws_s3_bucket_policy"])
        self.assertEqual(self.rights.count('resource "aws_s3_'), 4)
        self.assertEqual(self.rights.count("bucket = aws_s3_bucket.arena_results.bucket"), 3)
        self.assertRegex(self.statement("NoWritingOver"), r'Effect = "Deny" Principal = "\*" Action = "s3:PutObject" .*Null = \{ "s3:if-none-match" = "true" \}')
        self.assertRegex(self.statement("NoTakingAway"), r'Effect = "Deny" Principal = "\*" Action = \["s3:DeleteObject", "s3:DeleteObjectVersion"\] Resource = "[^"]+/\*" \}')
        self.assertRegex(self.statement("OnlyTheTwoThatPublish"), r'Effect = "Deny" .*ArnNotEquals = \{ "aws:PrincipalArn" = \[local\.arena_roles\.judge, local\.arena_roles\.reset\] \}')
        self.assertRegex(self.statement("PipelinesCannotChangeTheBucket"), r'Effect = "Deny" .*NotAction = .*concat\(\[local\.ci_roles\], local\.arena_arns\.roles\)')
        self.assertRegex(self.statement("NotThroughAnAccessPoint"), r'Effect = "Deny" .*Null = \{ "s3:DataAccessPointArn" = "false" \}')

    def test_a_permission_is_only_for_an_address_or_the_clock(self):
        self.assertEqual(self.rights.count('"lambda:AddPermission"'), 3)
        self.assertIn('Condition = { StringEquals = { "lambda:Principal" = "*", "lambda:FunctionUrlAuthType" = "NONE" } }', self.statement("OnlyThePublicAddresses"))
        self.assertIn('StringEquals = { "lambda:Principal" = "*" } BoolIfExists = { "lambda:InvokedViaFunctionUrl" = "true" } "ForAllValues:StringEquals" = { "lambda:FunctionUrlAuthType" = ["NONE"] }', self.statement("OnlyThroughThePublicAddresses"))
        self.assertIn('"lambda:Principal" = "events.amazonaws.com"', self.statement("OnlyTheClockStartsTheReset"))

    def test_no_pipeline_and_no_role_of_one_stops_the_stop(self):
        # In the deny that the boundary of every role that a stack makes has too, and that the pipelines' own roles have.
        live = read("bootstrap/aws/live.tf")
        deny = re.search(r"live_aws_no_account_logs = \{(.*?)\n  \}", live, re.S).group(1)
        self.assertRegex(deny, r'Effect   = "Deny"\n    Action   = \[.*"ssm:SendA\*", "ssm:Stop\*"\]\n    Resource = "\*"')
        self.assertEqual(live.count("local.live_aws_no_account_logs,"), 2)
        self.assertIn("aws_iam_policy.live_aws_apart.arn", re.search(r'"arena_live_apart" \{(.*?)\n\}', self.rights, re.S).group(1))

    def test_every_part_is_under_the_boundary_and_the_deploy_trusts_one_subject(self):
        part = re.search(r'resource "aws_iam_role" "arena_part" \{(.*?)\n\}', self.rights, re.S).group(1)
        self.assertRegex(part, r"permissions_boundary\s*=\s*aws_iam_policy\.arena_boundary\.arn")
        role = re.search(r'resource "aws_iam_role" "arena" \{(.*?)\n\}', self.rights, re.S).group(1)
        self.assertRegex(role, r'"\$\{local\.issuer\}:sub" = local\.arena_subject')
        self.assertIn('StringEquals = {', role)
        self.assertNotIn("StringLike", role)


if __name__ == "__main__":
    unittest.main()
