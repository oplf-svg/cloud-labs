# The repair (.github/scripts/repair.py) asks one model for a fix when a receiver has an error. This is the only identity of GitHub that
# may call a model: this one, through AWS's EU profile from London, in this one way. The profile runs it in London or in an EU
# region. It reads nothing of the account and changes nothing in it, so whoever got hold of it could only spend money. How much one call
# may cost is the script's part, how many there are is counted from GitHub's own list of runs.
# AWS has no condition for either. The account's budget of 20 USD a month, which was made by hand, mails the owner, but late.
# Only a job of cloud-labs in the environment think on main can use it. That environment has no reviewer, on purpose.

locals {
  think_subject = jsondecode(file("${path.module}/../repair.json"))["cloud-labs"]["think"]

  # The only call that this role may make, and the only model.
  think_actions = ["bedrock:InvokeModelWithResponseStream"]
  think_profile = "arn:aws:bedrock:eu-west-2:${var.account_id}:inference-profile/eu.anthropic.claude-opus-5-5"
  # AWS asks for the right to the account's default project too when a model is called. A project is not a model.
  think_project = "arn:aws:bedrock:eu-west-2:${var.account_id}:project/default"
  # Where the EU profile can send a call from eu-west-2 (the model's card in AWS's documentation). AWS asks for the model in each.
  think_regions = ["eu-central-1", "eu-north-1", "eu-south-1", "eu-south-2", "eu-west-1", "eu-west-2", "eu-west-3"]
  think_models  = [for region in local.think_regions : "arn:aws:bedrock:${region}::foundation-model/anthropic.claude-opus-5-5"]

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

# No managed policy, and not the guardrails: they deny every model. Its own three denies are narrower than those.
resource "aws_iam_role_policy" "think" {
  name = "ask-one-model"
  role = aws_iam_role.think.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "AskThroughTheProfile"
        Effect   = "Allow"
        Action   = local.think_actions
        Resource = [local.think_profile, local.think_project]
      },
      {
        # AWS names the profile only when it checks the model, not when it checks the profile itself.
        Sid       = "AndItsModel"
        Effect    = "Allow"
        Action    = local.think_actions
        Resource  = local.think_models
        Condition = { StringEquals = { "bedrock:InferenceProfileArn" = local.think_profile } }
      },
      {
        # This deny and the two below hold even if someone attaches more to this role.
        Sid       = "NothingElse"
        Effect    = "Deny"
        NotAction = local.think_actions
        Resource  = "*"
      },
      {
        Sid         = "NoOtherModel"
        Effect      = "Deny"
        Action      = "*"
        NotResource = concat([local.think_profile, local.think_project], local.think_models)
      },
      {
        # Without the profile the key is missing, and a missing key matches StringNotEquals.
        Sid       = "NotWithoutTheProfile"
        Effect    = "Deny"
        Action    = local.think_actions
        Resource  = local.think_models
        Condition = { StringNotEquals = { "bedrock:InferenceProfileArn" = local.think_profile } }
      },
    ]
  })
}
