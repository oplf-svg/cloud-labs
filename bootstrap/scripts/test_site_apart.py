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
# Every file of the site's AWS stack: a resource in a file of its own counts too.
INFRA = "".join(without_comments(path.read_text(encoding="utf-8")) for path in sorted((ROOT / "site/infra/aws").rglob("*.tf"))
                if ".terraform" not in path.parts)


def test_no_json_configuration():
    """Terraform also reads .tf.json; the site has none, and the test below reads only .tf."""
    return [path for path in (ROOT / "site/infra/aws").rglob("*.tf.json") if ".terraform" not in path.parts]


class SiteApart(unittest.TestCase):
    def test_every_role_but_the_one_that_deploys_it(self):
        self.assertRegex(SITE, r'site_apart = \{ for key, id in local\.identities : key => id if key != "cloud-labs/apply" \}')
        attached = re.search(r'resource "aws_iam_role_policy_attachment" "site_apart" \{(.*?)\n\}', SITE, re.S).group(1)
        self.assertRegex(attached, r"for_each\s*=\s*local\.site_apart\b")
        self.assertRegex(attached, r"policy_arn\s*=\s*aws_iam_policy\.site_apart\.arn")

    def test_the_sites_own_identities_create_and_delete_nothing(self):
        # Nobody approves their jobs. Terraform's own tests hold the lists word for word; this runs without Terraform.
        own = SITE[SITE.index('resource "aws_iam_role_policy" "site"'):]
        writes = {action for action in re.findall(r'"((?:s3|cloudfront|acm|wafv2|pricingplanmanager):[A-Za-z]+)"', own) if not re.match(r"[a-z0-9]+:(Get|List|Describe)", action)}
        self.assertEqual(writes, {"cloudfront:CreateInvalidation", "cloudfront:PublishFunction", "cloudfront:UpdateFunction", "s3:DeleteObject", "s3:PutObject"})
        azure = without_comments(text("bootstrap/azure/site.tf"))
        self.assertEqual(set(re.findall(r'"(Microsoft\.(?:Web|Resources)/[^"]+)"', azure)) - {"Microsoft.Web/staticSites/read", "Microsoft.Web/staticSites/customDomains/read", "Microsoft.Resources/subscriptions/providers/read"},
                         {"Microsoft.Web/staticSites/listSecrets/action", "Microsoft.Web/staticSites/resetapikey/action", "Microsoft.Web/staticSites/customDomains/write"})
        self.assertRegex(azure, r'resource "azurerm_role_assignment" "site" \{\s*scope\s*= local\.site_app\b')
        self.assertIn('name      = "cloud-labs-site"', text("site/infra/azure/main.tf"))
        self.assertIn('stack      = "site"', text("site/infra/aws/versions.tf"))

    def test_the_site_is_deployed_by_that_role_alone(self):
        workflow = text(".github/workflows/site.yml")
        # The AWS deploy job runs in the environment site, whose secret is the site's own role. cloud-labs' apply role may still
        # deploy the site, so that the workflow can be switched back.
        job = re.search(r"(?ms)^  deploy-aws:\n(.*?)(?=^  [a-z][a-z-]*:\n|\Z)", workflow).group(1)
        self.assertRegex(job, r"(?m)^    environment: \$\{\{ inputs\.as-production && 'production' \|\| 'site' \}\}$")
        self.assertIn("deploy.py apply aws", job)
        self.assertNotRegex(job, r"environment: plan")
        outputs = text("bootstrap/aws/outputs.tf")
        self.assertRegex(outputs, r'local\.site_secrets')
        self.assertRegex(SITE, r'site_secrets = \{ site = \{ AWS_ROLE_ARN = aws_iam_role\.site\.arn \} \}')
        self.assertRegex(outputs, r'production = \{\s*AWS_ROLE_ARN = aws_iam_role\.ci\["\$\{repo\}/apply"\]\.arn\s*\}')

    def test_the_deny_names_what_the_site_makes(self):
        self.assertRegex(INFRA, r'bucket_prefix = "cloud-labs-site-"')
        self.assertIn('"arn:aws:s3:::cloud-labs-site-*"', SITE)
        (function,) = re.findall(r'resource "aws_cloudfront_function" "edge" \{\s*name\s*=\s*"([^"]+)"', INFRA)
        self.assertIn(f'function/{function}"', SITE)
        self.assertIn('origin-access-control/*"', SITE)
        # The deny names every distribution by its ARN, not by a tag: whether CloudFront fills the tag for each call is not known.
        # One allow goes by the tag, where a call that it does not fill is refused: emptying the site's cache.
        self.assertIn('distribution/*"', SITE)
        apart, own = SITE.split('resource "aws_iam_role_policy" "site"')
        self.assertNotIn("aws:ResourceTag", apart)
        self.assertEqual(own.count("aws:ResourceTag"), 1)
        self.assertRegex(own, r'Action\s*= \["cloudfront:CreateInvalidation"\]\s*Resource\s*= "[^"]+"\s*Condition = \{ StringEquals = \{ "aws:ResourceTag/stack" = "site" \} \}')
        # The free plan's firewall, which stands in CloudFront's global scope.
        self.assertIn('"arn:aws:wafv2:us-east-1:${var.account_id}:global/*"', SITE)
        # The certificate of the copy's own name, which CloudFront takes only from ACM in us-east-1.
        self.assertRegex(INFRA, r'resource "aws_acm_certificate" "site" \{\s*provider\s*=\s*aws\.us_east_1\b')
        self.assertRegex(text("site/infra/aws/versions.tf"), r'alias\s*=\s*"us_east_1"\s*region\s*=\s*"us-east-1"')
        self.assertIn('site_certificates = ["arn:aws:acm:us-east-1:${var.account_id}:certificate/*"]', SITE)
        self.assertRegex(SITE, r"Resource\s*=\s*concat\(local\.site_named, local\.site_certificates\)")

    def test_the_site_has_only_tf_files(self):
        self.assertEqual(test_no_json_configuration(), [])

    def test_every_kind_of_thing_the_site_makes_is_named(self):
        kinds = set(re.findall(r'resource "(aws_[a-z0-9_]+)"', INFRA))
        named = {
            "aws_s3_bucket", "aws_s3_bucket_public_access_block", "aws_s3_bucket_ownership_controls", "aws_s3_bucket_versioning",
            "aws_s3_bucket_lifecycle_configuration", "aws_s3_bucket_policy", "aws_cloudfront_origin_access_control",
            "aws_cloudfront_function", "aws_cloudfront_distribution", "aws_acm_certificate",
        }
        # A new kind of resource anywhere in site/infra/aws has to be added to the deny (bootstrap/aws/site.tf) and here.
        self.assertEqual(kinds, named)

    def test_the_others_may_only_look(self):
        reads = re.search(r"site_reads = \[(.*?)\]", SITE, re.S).group(1)
        for action in re.findall(r'"([a-z0-9]+:[A-Za-z*]+)"', reads):
            self.assertRegex(action.partition(":")[2], r"\A(?:Get|List|Describe)")
        patterns = [re.compile(re.escape(found).replace(r"\*", ".*") + r"\Z") for found in re.findall(r'"([a-z0-9]+:[A-Za-z*]+)"', reads)]
        for action in ("s3:PutObject", "s3:DeleteObject", "s3:DeleteBucket", "s3:PutBucketPolicy", "cloudfront:UpdateDistribution",
                       "cloudfront:DeleteDistribution", "cloudfront:CreateInvalidation", "cloudfront:UntagResource", "cloudfront:UpdateFunction",
                       "acm:DeleteCertificate", "acm:RequestCertificate", "acm:ImportCertificate", "acm:ExportCertificate"):
            with self.subTest(action=action):
                self.assertFalse([p.pattern for p in patterns if p.match(action)])

    def test_nothing_a_pipeline_makes_may_touch_it(self):
        live = without_comments(text("bootstrap/aws/live.tf"))
        # With no exception, so also not for the receiver's three roles.
        self.assertRegex(live, r'\{ Sid = "NotTheSiteNorTheArena", Effect = "Deny", Action = "\*", Resource = concat\(local\.site_named, local\.arena_boundary_arns\) \}')
        self.assertIn("local.live_aws_boundary_denies", text("bootstrap/aws/permissions.tf"))

    def test_the_site_stays_through_the_night(self):
        stacks = {stack["name"]: stack for stack in json.loads(text("stacks.json"))["stacks"]}
        self.assertEqual((stacks["site"]["night"], "aws" in stacks["site"]["clouds"]), ("stays", True))


if __name__ == "__main__":
    unittest.main()
