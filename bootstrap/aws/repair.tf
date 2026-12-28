# The repair (.github/scripts/repair.py) asks one model for a fix when a receiver has an error. This is the only identity of GitHub that
# may call a model: this one, in London, in this one way. It reads nothing of the account and changes nothing in it, so whoever got hold
# of it could only spend money. How much one call may cost is the script's part, how many there are is counted from GitHub's own list of
# runs. AWS has no condition for either. The account's budget of 20 USD a month, which was made by hand, mails the owner, but late.
# Only a job of cloud-labs in the environment think on main can use it. That environment has no reviewer, on purpose.

locals {
  think_subject = jsondecode(file("${path.module}/../repair.json"))["cloud-labs"]["think"]

  # The only call that this role may make, and the only model.
  think_actions = ["bedrock:InvokeModelWithResponseStream"]
  think_model   = "arn:aws:bedrock:eu-west-2::foundation-model/anthropic.claude-opus-5-5"

  # For the environment of the same name in cloud-labs.
  think_secrets = { think = { AWS_ROLE_ARN = aws_iam_role.think.arn } }
}

resource "aws_iam_role" "think" {
  name                 = "gha-cloud-labs-think"
  path                 = local.ci_path
  description          = "GitHub Actions for the repair: calls one model and nothing else"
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
          "${local.issuer}:sub" = local.think_subject
          "${local.issuer}:ref" = "refs/heads/main"
        }
      }
    }]
  })

  lifecycle {
    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:think:ref:refs/heads/main$", local.think_subject))
      error_message = "The subject in repair.json is not the exact immutable form expected for the repair's identity."
    }
  }

  depends_on = [aws_iam_openid_connect_provider.github]
}

# No managed policy, and not the guardrails: they deny every model. Its own two denies are narrower than those.
resource "aws_iam_role_policy" "think" {
  name = "ask-one-model"
  role = aws_iam_role.think.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "AskOneModel"
        Effect   = "Allow"
        Action   = local.think_actions
        Resource = local.think_model
      },
      {
        # Both hold even if someone attaches more to this role.
        Sid       = "NothingElse"
        Effect    = "Deny"
        NotAction = local.think_actions
        Resource  = "*"
      },
      {
        Sid         = "NoOtherModel"
        Effect      = "Deny"
        Action      = "*"
        NotResource = local.think_model
      },
    ]
  })
}
