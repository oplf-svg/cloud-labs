# The public site (site/ in cloud-labs) stays through the night. Only cloud-labs' apply role deploys it, in the environment
# production after a person's approval. Every other role of the pipelines, the night's among them, may only look at it: AWS gives
# the night's role delete rights in the whole account and every apply role PowerUserAccess, so a deny keeps them off it, and the
# boundary of every role that a pipeline makes carries the same deny (live.tf).

locals {
  # The site's resources: the bucket (site/infra/aws makes it with this prefix) and its objects, the edge function, and in
  # CloudFront every distribution and origin access control, and the global web firewall that CloudFront's free plan puts in front
  # of it. Distributions and access controls carry ids that AWS chooses, so all of them: no other stack may use CloudFront, until
  # this names that stack's own.
  site_named = [
    "arn:aws:s3:::cloud-labs-site-*",
    "arn:aws:cloudfront::${var.account_id}:function/cloud-labs-site",
    "arn:aws:cloudfront::${var.account_id}:distribution/*",
    "arn:aws:cloudfront::${var.account_id}:origin-access-control/*",
    "arn:aws:wafv2:us-east-1:${var.account_id}:global/*",
  ]

  # The certificate of the copy's own name, which CloudFront takes only from ACM in us-east-1; its id is AWS's too, so every one
  # there. Only in site-apart, for the roles of the pipelines: the boundary of the workloads' roles has no room for it (AWS takes
  # at most 6,144 characters), and ACM refuses to delete a certificate that the distribution uses.
  site_certificates = ["arn:aws:acm:us-east-1:${var.account_id}:certificate/*"]

  # What the look of the site reads, and what any other role may still do: its configuration and its files, which are public.
  site_reads = ["acm:Describe*", "acm:Get*", "acm:List*", "cloudfront:Describe*", "cloudfront:Get*", "cloudfront:List*", "s3:Get*", "s3:List*", "wafv2:Get*", "wafv2:List*"]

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
        Resource  = concat(local.site_named, local.site_certificates)
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "site_apart" {
  for_each = local.site_apart

  role       = aws_iam_role.ci[each.key].name
  policy_arn = aws_iam_policy.site_apart.arn
}
