# The public site (site/ in cloud-labs) stays through the night. Only cloud-labs' apply role deploys it, in the environment
# production after a person's approval. Every other role of the pipelines, the night's among them, may only look at it: AWS gives
# the night's role delete rights in the whole account and every apply role PowerUserAccess, so a deny keeps them off it, and the
# boundary of every role that a pipeline makes carries the same deny (live.tf).

locals {
  # The site's resources by name: the bucket (site/infra/aws makes it with this prefix) and its objects, the edge function, and
  # the origin access controls. CloudFront gives an access control no name in its ARN and no tags, so all of them: no other stack
  # uses CloudFront.
  site_named = [
    "arn:aws:s3:::cloud-labs-site-*",
    "arn:aws:cloudfront::${var.account_id}:function/cloud-labs-site",
    "arn:aws:cloudfront::${var.account_id}:origin-access-control/*",
  ]

  # The distribution's ARN holds an id that AWS chooses, so it is known by its tag: site/infra/aws tags all it makes stack = site.
  site_distribution_deny = {
    Sid       = "NotTheSitesDistribution"
    Effect    = "Deny"
    Action    = "*"
    Resource  = "arn:aws:cloudfront::${var.account_id}:distribution/*"
    Condition = { StringEquals = { "aws:ResourceTag/stack" = "site" } }
  }

  # What the look of the site reads, and what any other role may still do: its configuration and its files, which are public.
  site_reads = ["cloudfront:Describe*", "cloudfront:Get*", "cloudfront:List*", "s3:Get*", "s3:List*"]

  # Every role of the pipelines but the one that deploys the site.
  site_apart = { for key, id in local.identities : key => id if key != "cloud-labs/apply" }
}

resource "aws_iam_policy" "site_apart" {
  name        = "site-apart"
  path        = local.ci_path
  description = "Keeps every pipeline but cloud-labs' apply away from the public site, except to look."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "OnlyLookAtTheSite"
        Effect    = "Deny"
        NotAction = local.site_reads
        Resource  = local.site_named
      },
      {
        Sid       = "OnlyLookAtTheSitesDistribution"
        Effect    = "Deny"
        NotAction = local.site_reads
        Resource  = local.site_distribution_deny.Resource
        Condition = local.site_distribution_deny.Condition
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "site_apart" {
  for_each = local.site_apart

  role       = aws_iam_role.ci[each.key].name
  policy_arn = aws_iam_policy.site_apart.arn
}
