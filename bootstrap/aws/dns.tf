# The domain's zone on Cloudflare (dns/ in cloud-labs) keeps its Terraform state here, under cloud-labs-dns/. Its role reaches that
# state and nothing else of AWS: Cloudflare's token does the rest, from the environment dns. Only a job of cloud-labs in the
# environment dns on main can use it, after a person has approved it. cloud-labs' plan role may read the state, for the look
# before each apply and each morning. The bucket's policy (state.tf) keeps every other role out, the night's included.

locals {
  dns_subject = jsondecode(file("${path.module}/../dns.json"))["cloud-labs"]["dns"]
  dns_state   = "${local.bucket_arn}/cloud-labs-dns/*"
  dns_role    = "${local.iam}:role${local.ci_path}gha-cloud-labs-dns"

  # For the environment of the same name in cloud-labs.
  dns_secrets = { dns = { AWS_ROLE_ARN = aws_iam_role.dns.arn } }
}

resource "aws_iam_role" "dns" {
  name                 = "gha-cloud-labs-dns"
  path                 = local.ci_path
  description          = "GitHub Actions for the domain's zone: its state only"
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
          "${local.issuer}:sub" = local.dns_subject
          "${local.issuer}:ref" = "refs/heads/main"
        }
      }
    }]
  })

  lifecycle {
    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:dns:ref:refs/heads/main$", local.dns_subject))
      error_message = "The subject in dns.json is not the exact immutable form expected for the dns identity."
    }
  }

  depends_on = [aws_iam_openid_connect_provider.github]
}

# The same denies as every other role: no trust changed, no other role used, no keys, no models, no billing.
resource "aws_iam_role_policy_attachment" "dns_guardrails" {
  role       = aws_iam_role.dns.name
  policy_arn = aws_iam_policy.guardrails.arn
}

resource "aws_iam_role_policy" "dns" {
  name = "dns-state"
  role = aws_iam_role.dns.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Without a condition on the prefix: Terraform's init lists env:/ too, and S3 answers a missing state with 404 only to a
        # role that may list. As for every repo's state, it sees the names and sizes of the keys, and nothing more.
        Sid      = "FindItsState"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = local.bucket_arn
      },
      {
        Sid      = "ItsState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = local.dns_state
      },
      {
        Sid      = "ReleaseItsLock"
        Effect   = "Allow"
        Action   = ["s3:DeleteObject"]
        Resource = "${local.bucket_arn}/cloud-labs-dns/*.tflock"
      },
    ]
  })
}

# The look before each apply, and each morning, plans as cloud-labs' plan role: it reads the state, and nothing more of it.
resource "aws_iam_role_policy" "dns_look" {
  name = "look-at-dns-state"
  role = aws_iam_role.ci["cloud-labs/plan"].name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "ReadItsState"
      Effect   = "Allow"
      Action   = ["s3:GetObject"]
      Resource = local.dns_state
    }]
  })
}
