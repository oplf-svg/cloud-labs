# The undo of the AWS receiver (live-aws/deploy/undo.py) takes a bad release back without a person. So AWS itself has to hold it to
# that: this role may read the pointer of the one function and move it, and nothing else. It has no right to a file, a setting or a
# permission, so whoever got hold of it could bring nothing new: only point to what approved deploys have left there,
# split the calls between two of those, or write another description, which stops the next deploy until somebody looks.
# AWS has no condition for which version (Service Authorization Reference, read on 24 December 2026): that is the script's part.
# Only a job of cloud-labs in the environment undo on main can use it. That environment has no reviewer, on purpose.

locals {
  undo_subject = jsondecode(file("${path.module}/../undo.json"))["cloud-labs"]["undo"]

  # For the environment of the same name in cloud-labs.
  undo_secrets = { undo = { AWS_ROLE_ARN = aws_iam_role.undo.arn } }
}

resource "aws_iam_role" "undo" {
  name                 = "gha-cloud-labs-undo"
  path                 = local.ci_path
  description          = "GitHub Actions for the undo of the AWS receiver: its pointer only"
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
          "${local.issuer}:sub" = local.undo_subject
          "${local.issuer}:ref" = "refs/heads/main"
        }
      }
    }]
  })

  lifecycle {
    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:undo:ref:refs/heads/main$", local.undo_subject))
      error_message = "The subject in undo.json is not the exact immutable form expected for the undo identity."
    }
  }

  depends_on = [aws_iam_openid_connect_provider.github]
}

# The same denies as every other role: no trust changed, no other role used, no keys, no models, no billing.
resource "aws_iam_role_policy_attachment" "undo_guardrails" {
  role       = aws_iam_role.undo.name
  policy_arn = aws_iam_policy.guardrails.arn
}

resource "aws_iam_role_policy" "undo" {
  name = "move-the-pointer"
  role = aws_iam_role.undo.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "OnlyThePointer"
      Effect   = "Allow"
      Action   = ["lambda:GetAlias", "lambda:UpdateAlias"]
      Resource = "arn:aws:lambda:${local.live_aws}:function:live-receiver"
    }]
  })
}
