"""The public site stays through the night, on AWS as on Azure. On AWS only cloud-labs' apply role, in the environment
production, deploys it. These fail if any other role of the pipelines, the night's among them, or any role that a pipeline
makes, could change it, and if the deny no longer names what site/infra/aws makes."""

import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


def without_comments(source):
    return re.sub(r"(?m)^\s*#.*$", "", source)


SITE = without_comments(text("bootstrap/aws/site.tf"))
INFRA = without_comments(text("site/infra/aws/main.tf"))


class SiteApart(unittest.TestCase):
    def test_every_role_but_the_one_that_deploys_it(self):
        self.assertRegex(SITE, r'site_apart = \{ for key, id in local\.identities : key => id if key != "cloud-labs/apply" \}')
        attached = re.search(r'resource "aws_iam_role_policy_attachment" "site_apart" \{(.*?)\n\}', SITE, re.S).group(1)
        self.assertRegex(attached, r"for_each\s*=\s*local\.site_apart\b")
        self.assertRegex(attached, r"policy_arn\s*=\s*aws_iam_policy\.site_apart\.arn")

    def test_the_site_is_deployed_by_that_role_alone(self):
        workflow = text(".github/workflows/site.yml")
        # The apply waits for the environment production, whose secret is cloud-labs' apply role; the looks are in plan.
        self.assertRegex(workflow, r"environment: production[\s\S]*deploy\.py apply")
        outputs = text("bootstrap/aws/outputs.tf")
        self.assertRegex(outputs, r'production = \{\s*AWS_ROLE_ARN = aws_iam_role\.ci\["\$\{repo\}/apply"\]\.arn\s*\}')

    def test_the_deny_names_what_the_site_makes(self):
        self.assertRegex(INFRA, r'bucket_prefix = "cloud-labs-site-"')
        self.assertIn('"arn:aws:s3:::cloud-labs-site-*"', SITE)
        (function,) = re.findall(r'resource "aws_cloudfront_function" "edge" \{\s*name\s*=\s*"([^"]+)"', INFRA)
        self.assertIn(f'function/{function}"', SITE)
        self.assertIn('origin-access-control/*"', SITE)
        # The distribution is known by its tag, which the provider puts on all that the site makes.
        self.assertRegex(text("site/infra/aws/versions.tf"), r'default_tags \{\s*tags = \{[^}]*stack\s*=\s*"site"')
        self.assertRegex(SITE, r'"aws:ResourceTag/stack" = "site"')

    def test_the_others_may_only_look(self):
        reads = re.search(r"site_reads = \[(.*?)\]", SITE, re.S).group(1)
        for action in re.findall(r'"([a-z0-9]+:[A-Za-z*]+)"', reads):
            self.assertRegex(action.partition(":")[2], r"\A(?:Get|List|Describe)")
        patterns = [re.compile(re.escape(found).replace(r"\*", ".*") + r"\Z") for found in re.findall(r'"([a-z0-9]+:[A-Za-z*]+)"', reads)]
        for action in ("s3:PutObject", "s3:DeleteObject", "s3:DeleteBucket", "s3:PutBucketPolicy", "cloudfront:UpdateDistribution",
                       "cloudfront:DeleteDistribution", "cloudfront:CreateInvalidation", "cloudfront:UntagResource", "cloudfront:UpdateFunction"):
            with self.subTest(action=action):
                self.assertFalse([p.pattern for p in patterns if p.match(action)])

    def test_nothing_a_pipeline_makes_may_touch_it(self):
        live = without_comments(text("bootstrap/aws/live.tf"))
        self.assertRegex(live, r"Resource\s*=\s*concat\(local\.live_aws_boundary_arns, local\.site_named\)")
        self.assertRegex(live, r"local\.site_distribution_deny,")
        self.assertIn("local.live_aws_boundary_denies", text("bootstrap/aws/permissions.tf"))

    def test_the_site_stays_through_the_night(self):
        stacks = {stack["name"]: stack for stack in json.loads(text("stacks.json"))["stacks"]}
        self.assertEqual((stacks["site"]["night"], "aws" in stacks["site"]["clouds"]), ("stays", True))


if __name__ == "__main__":
    unittest.main()
