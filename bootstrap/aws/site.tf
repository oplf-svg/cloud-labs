# The public site (site/ in cloud-labs) stays through the night. Prepared here: a role of its own for deploying it, which only a
# job of cloud-labs in the environment site on main can use. Nothing uses it until site.yml names that environment; nobody
# approves those jobs then. So it may change what exists and nothing more: the files, the two edge functions and the
# distribution's cache. It creates and deletes no resource, and changes neither the bucket's rules, the distribution nor a
# certificate. Those rare changes are cloud-labs' apply role's, after a person's approval, as a first creation is. Every other
# role of the pipelines, the night's among them, may only look at the site: AWS gives the night's role delete rights in the
# whole account and every apply role PowerUserAccess, so a deny keeps them off it, and the boundary of every role that a
# pipeline makes carries the same deny (live.tf).

locals {
  site_subject = jsondecode(file("${path.module}/../site.json"))["cloud-labs"]["site"]

  # For the environment of the same name in cloud-labs.
  site_secrets = { site = { AWS_ROLE_ARN = aws_iam_role.site.arn } }

  # The only state the site's role may reach: this key and its lock.
  site_state = ["${local.bucket_arn}/cloud-labs/site/terraform.tfstate", "${local.bucket_arn}/cloud-labs/site/terraform.tfstate.tflock"]

  # The site's resources: the bucket (site/infra/aws makes it with this prefix) and its objects, the two edge functions, and in
  # CloudFront every distribution and origin access control, and the global web firewall that CloudFront's free plan puts in front
  # of it. Distributions and access controls carry ids that AWS chooses, so all of them: no other stack may use CloudFront, until
  # this names that stack's own.
  site_named = [
    "arn:aws:s3:::cloud-labs-site-*",
    "arn:aws:cloudfront::${var.account_id}:function/cloud-labs-site*",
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

  # Every role of the pipelines of the three tiers but cloud-labs' apply, which creates the site and makes its rare changes.
  # The site's own role is none of the tiers, so it is not among them either.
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

resource "aws_iam_role" "site" {
  name                 = "gha-cloud-labs-site"
  path                 = local.ci_path
  description          = "GitHub Actions for the public site: changes its files and functions, creates and deletes nothing"
  max_session_duration = 3600

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = local.oidc_provider_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.issuer}:aud" = local.audience
          "${local.issuer}:sub" = local.site_subject
          "${local.issuer}:ref" = "refs/heads/main"
        }
      }
    }]
  })

  lifecycle {
    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:site:ref:refs/heads/main$", local.site_subject))
      error_message = "The subject in site.json is not the exact immutable form expected for the site's identity."
    }
  }

  depends_on = [aws_iam_openid_connect_provider.github]
}

# The same denies as every other role: no trust changed, no other role used, no keys, no models, no billing. And the ones that
# keep the other pipelines off the receivers and the arena: this role is allowed nothing there, and a deny holds even if a later
# statement allows more than it meant to. The domain's state, the bucket's policy keeps from it (state.tf).
resource "aws_iam_role_policy_attachment" "site_guardrails" {
  role       = aws_iam_role.site.name
  policy_arn = aws_iam_policy.guardrails.arn
}

resource "aws_iam_role_policy_attachment" "site_live_apart" {
  role       = aws_iam_role.site.name
  policy_arn = aws_iam_policy.live_aws_apart.arn
}

resource "aws_iam_role_policy_attachment" "site_arena_apart" {
  role       = aws_iam_role.site.name
  policy_arn = aws_iam_policy.arena_apart.arn
}

# What a plan of site/infra/aws reads and what a usual deploy changes, and nothing else. No person approves this role's jobs.
resource "aws_iam_role_policy" "site" {
  name = "deploy-the-site"
  role = aws_iam_role.site.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # What a plan reads of the bucket and its settings, and the list of its files. No right to change a setting.
        Sid    = "ReadTheBucket"
        Effect = "Allow"
        Action = [
          "s3:GetAccelerateConfiguration",
          "s3:GetBucketAcl",
          "s3:GetBucketCORS",
          "s3:GetBucketLogging",
          "s3:GetBucketObjectLockConfiguration",
          "s3:GetBucketOwnershipControls",
          "s3:GetBucketPolicy",
          "s3:GetBucketPublicAccessBlock",
          "s3:GetBucketRequestPayment",
          "s3:GetBucketTagging",
          "s3:GetBucketVersioning",
          "s3:GetBucketWebsite",
          "s3:GetEncryptionConfiguration",
          "s3:GetLifecycleConfiguration",
          "s3:GetReplicationConfiguration",
          "s3:ListBucket",
          "s3:ListTagsForResource",
        ]
        Resource = "arn:aws:s3:::cloud-labs-site-*"
      },
      {
        # The pages. A file that is no longer built is removed; the bucket keeps its versions, which this role cannot remove.
        Sid      = "TheFiles"
        Effect   = "Allow"
        Action   = ["s3:DeleteObject", "s3:PutObject"]
        Resource = "arn:aws:s3:::cloud-labs-site-*/*"
      },
      {
        # The list of addresses is in a function's code, so a new page changes it. Never a new function, and never one removed.
        Sid    = "ChangeTheTwoFunctions"
        Effect = "Allow"
        Action = [
          "cloudfront:DescribeFunction",
          "cloudfront:GetFunction",
          "cloudfront:ListTagsForResource",
          "cloudfront:PublishFunction",
          "cloudfront:UpdateFunction",
        ]
        Resource = [
          "arn:aws:cloudfront::${var.account_id}:function/cloud-labs-site",
          "arn:aws:cloudfront::${var.account_id}:function/cloud-labs-site-headers",
        ]
      },
      {
        # What a plan reads. AWS chooses the ids, and these show only configuration.
        Sid    = "ReadTheDistribution"
        Effect = "Allow"
        Action = [
          "cloudfront:GetDistribution",
          "cloudfront:GetInvalidation",
          "cloudfront:ListTagsForResource",
        ]
        Resource = "arn:aws:cloudfront::${var.account_id}:distribution/*"
      },
      {
        # Only the site's distribution, by the tag that its stack gives it (site/infra/aws). This role has no right to tag, so it
        # cannot make another one match.
        Sid       = "EmptyTheSitesCache"
        Effect    = "Allow"
        Action    = ["cloudfront:CreateInvalidation"]
        Resource  = "arn:aws:cloudfront::${var.account_id}:distribution/*"
        Condition = { StringEquals = { "aws:ResourceTag/stack" = "site" } }
      },
      {
        Sid      = "OnlyReadTheFirewall"
        Effect   = "Allow"
        Action   = ["wafv2:GetWebACL"]
        Resource = "arn:aws:wafv2:us-east-1:${var.account_id}:global/webacl/*"
      },
      {
        Sid      = "ReadTheAccessControl"
        Effect   = "Allow"
        Action   = ["cloudfront:GetOriginAccessControl"]
        Resource = "arn:aws:cloudfront::${var.account_id}:origin-access-control/*"
      },
      {
        Sid      = "ReadTheCertificates"
        Effect   = "Allow"
        Action   = ["acm:DescribeCertificate", "acm:ListTagsForCertificate"]
        Resource = local.site_certificates
      },
      {
        # The deploy asks whether the distribution is on the free plan. The list is the account's: AWS offers no narrower one.
        Sid      = "ListThePricePlans"
        Effect   = "Allow"
        Action   = ["pricingplanmanager:ListSubscriptions"]
        Resource = "*"
      },
      {
        # Without a condition on the prefix: Terraform's init lists env:/ too, and S3 answers a missing state with 404 only to a
        # role that may list. It sees the names and sizes of the keys, and nothing more.
        Sid      = "FindItsState"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = local.bucket_arn
      },
      {
        Sid      = "ItsState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = local.site_state
      },
      {
        Sid      = "ReleaseItsLock"
        Effect   = "Allow"
        Action   = ["s3:DeleteObject"]
        Resource = local.site_state[1]
      },
    ]
  })
}
