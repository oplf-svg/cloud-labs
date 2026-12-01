# The AWS receiver of the live feed (live-aws/ in cloud-labs) stays through the night. It has a role of its own, which only a job
# of cloud-labs in the environment live-aws on main can use, after a person has approved it, and which may manage the receiver's
# own resources and nothing else. Every other role of the pipelines, the night's among them, may only look at those resources:
# AWS gives the night's role delete rights in the whole account, so a deny keeps it off them.

locals {
  live_aws_subject = jsondecode(file("${path.module}/../live-aws.json"))["cloud-labs"]["live-aws"]

  live_aws = "${var.region}:${var.account_id}"

  # Everything that the receiver consists of, by name. live-aws/infra makes exactly these.
  live_aws_arns = {
    function   = ["arn:aws:lambda:${local.live_aws}:function:live-receiver", "arn:aws:lambda:${local.live_aws}:function:live-receiver:*"]
    table      = ["arn:aws:dynamodb:${local.live_aws}:table/live", "arn:aws:dynamodb:${local.live_aws}:table/live/*"]
    logs       = ["arn:aws:logs:${local.live_aws}:log-group:/aws/lambda/live-receiver", "arn:aws:logs:${local.live_aws}:log-group:/aws/lambda/live-receiver:*"]
    alarms     = ["arn:aws:cloudwatch:${local.live_aws}:alarm:live-*"]
    rules      = ["arn:aws:events:${local.live_aws}:rule/live-*"]
    documents  = ["arn:aws:ssm:${local.live_aws}:document/live-*", "arn:aws:ssm:${local.live_aws}:automation-definition/live-*"]
    parameters = ["arn:aws:ssm:${local.live_aws}:parameter/live-receiver/*"]
    roles      = ["${local.iam}:role${local.workload_path}live-*"]
    topics     = ["arn:aws:sns:${local.live_aws}:live-*"]
  }
  live_aws_all = flatten(values(local.live_aws_arns))

  # What may be read of them by those that only look. Neither the secret nor the table's items, nor a call of the function.
  live_aws_reads = [
    "cloudwatch:Describe*", "cloudwatch:ListTagsForResource",
    "dynamodb:Describe*", "dynamodb:ListTagsOfResource",
    "events:Describe*", "events:ListTagsForResource", "events:ListTargetsByRule",
    "iam:GetRole", "iam:GetRolePolicy", "iam:ListAttachedRolePolicies", "iam:ListRolePolicies", "iam:ListRoleTags",
    "lambda:GetFunction", "lambda:GetFunctionCodeSigningConfig", "lambda:GetFunctionConcurrency", "lambda:GetFunctionConfiguration",
    "lambda:GetFunctionUrlConfig", "lambda:GetPolicy", "lambda:GetRuntimeManagementConfig", "lambda:ListTags", "lambda:ListVersionsByFunction",
    "logs:DescribeLogGroups", "logs:ListTagsForResource", "logs:ListTagsLogGroup",
    "sns:GetTopicAttributes", "sns:ListTagsForResource",
    "ssm:DescribeDocument", "ssm:DescribeDocumentPermission", "ssm:GetDocument", "ssm:ListTagsForResource",
  ]

  # For the environment of the same name in cloud-labs.
  live_aws_secrets = { live-aws = { AWS_ROLE_ARN = aws_iam_role.live_aws.arn } }
}

resource "aws_iam_role" "live_aws" {
  name                 = "gha-cloud-labs-live-aws"
  path                 = local.ci_path
  description          = "GitHub Actions for the live feed's receiver on AWS"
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
          "${local.issuer}:sub" = local.live_aws_subject
          "${local.issuer}:ref" = "refs/heads/main"
        }
      }
    }]
  })

  lifecycle {
    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:live-aws:ref:refs/heads/main$", local.live_aws_subject))
      error_message = "The subject in live.json is not the exact immutable form expected for the live-aws identity."
    }
  }

  depends_on = [aws_iam_openid_connect_provider.github]
}

# The same denies as every other role: no trust changed, no other role used, no keys, no models, no billing.
resource "aws_iam_role_policy_attachment" "live_aws_guardrails" {
  role       = aws_iam_role.live_aws.name
  policy_arn = aws_iam_policy.guardrails.arn
}

resource "aws_iam_role_policy" "live_aws" {
  name = "live-receiver"
  role = aws_iam_role.live_aws.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "TheFunction"
        Effect   = "Allow"
        Action   = ["lambda:*"]
        Resource = local.live_aws_arns.function
      },
      {
        # Not the items: those are the receiver's.
        Sid    = "TheTable"
        Effect = "Allow"
        Action = [
          "dynamodb:CreateTable", "dynamodb:DeleteTable", "dynamodb:Describe*", "dynamodb:ListTagsOfResource", "dynamodb:TagResource",
          "dynamodb:UntagResource", "dynamodb:UpdateContinuousBackups", "dynamodb:UpdateTable", "dynamodb:UpdateTimeToLive",
        ]
        Resource = local.live_aws_arns.table
      },
      {
        Sid      = "TheLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:DeleteRetentionPolicy", "logs:ListTagsForResource", "logs:ListTagsLogGroup", "logs:PutRetentionPolicy", "logs:TagLogGroup", "logs:TagResource", "logs:UntagLogGroup", "logs:UntagResource"]
        Resource = local.live_aws_arns.logs
      },
      {
        Sid      = "FindLogGroups"
        Effect   = "Allow"
        Action   = ["logs:DescribeLogGroups"]
        Resource = "*"
      },
      {
        Sid      = "TheAlarms"
        Effect   = "Allow"
        Action   = ["cloudwatch:DeleteAlarms", "cloudwatch:DescribeAlarms", "cloudwatch:ListTagsForResource", "cloudwatch:PutMetricAlarm", "cloudwatch:TagResource", "cloudwatch:UntagResource"]
        Resource = local.live_aws_arns.alarms
      },
      {
        Sid      = "TheRules"
        Effect   = "Allow"
        Action   = ["events:DeleteRule", "events:DescribeRule", "events:ListTagsForResource", "events:ListTargetsByRule", "events:PutRule", "events:PutTargets", "events:RemoveTargets", "events:TagResource", "events:UntagResource"]
        Resource = local.live_aws_arns.rules
      },
      {
        Sid    = "TheStopsRunbook"
        Effect = "Allow"
        Action = [
          "ssm:AddTagsToResource", "ssm:CreateDocument", "ssm:DeleteDocument", "ssm:DescribeDocument", "ssm:DescribeDocumentPermission",
          "ssm:GetDocument", "ssm:ListTagsForResource", "ssm:RemoveTagsFromResource", "ssm:UpdateDocument", "ssm:UpdateDocumentDefaultVersion",
        ]
        Resource = local.live_aws_arns.documents
      },
      {
        # Roles for the function and the stop, always under the boundary that every role of a workload carries.
        Sid       = "ItsRolesUnderTheBoundary"
        Effect    = "Allow"
        Action    = ["iam:CreateRole", "iam:PutRolePermissionsBoundary"]
        Resource  = local.live_aws_arns.roles
        Condition = { StringEquals = { "iam:PermissionsBoundary" = local.workload_boundary } }
      },
      {
        Sid    = "ItsRoles"
        Effect = "Allow"
        Action = [
          "iam:DeleteRole", "iam:DeleteRolePolicy", "iam:GetRole", "iam:GetRolePolicy", "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole",
          "iam:ListRolePolicies", "iam:ListRoleTags", "iam:PutRolePolicy", "iam:TagRole", "iam:UntagRole", "iam:UpdateAssumeRolePolicy", "iam:UpdateRole",
        ]
        Resource = local.live_aws_arns.roles
      },
      {
        Sid       = "PassItsRolesToItsServices"
        Effect    = "Allow"
        Action    = ["iam:PassRole"]
        Resource  = local.live_aws_arns.roles
        Condition = { StringEquals = { "iam:PassedToService" = ["events.amazonaws.com", "lambda.amazonaws.com", "ssm.amazonaws.com"] } }
      },
      {
        Sid      = "FindItsState"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = local.bucket_arn
      },
      {
        Sid      = "ItsState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = "${local.bucket_arn}/cloud-labs-live/*"
      },
      {
        Sid      = "ReleaseItsLock"
        Effect   = "Allow"
        Action   = ["s3:DeleteObject"]
        Resource = "${local.bucket_arn}/cloud-labs-live/*.tflock"
      },
    ]
  })
}

# cloud-labs' plan role looks at the receiver before each deploy, as at the site: configuration, not data.
resource "aws_iam_role_policy" "live_aws_look" {
  name = "look-at-live-receiver"
  role = aws_iam_role.ci["cloud-labs/plan"].name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "LookAtTheReceiver"
        Effect   = "Allow"
        Action   = local.live_aws_reads
        Resource = local.live_aws_all
      },
      {
        Sid      = "ReadItsState"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${local.bucket_arn}/cloud-labs-live/*"
      },
    ]
  })
}

# Every other role of the pipelines, the night's too, may only look at the receiver: not change it, delete it, call it, read its
# secret or its items. Attached to the 15 roles of the three tiers.
resource "aws_iam_policy" "live_aws_apart" {
  name        = "live-aws-apart"
  path        = local.ci_path
  description = "Keeps every pipeline but the live feed's own away from the live feed's receiver."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "OnlyLookAtTheReceiver"
      Effect    = "Deny"
      NotAction = local.live_aws_reads
      Resource  = local.live_aws_all
    }]
  })
}

resource "aws_iam_role_policy_attachment" "live_aws_apart" {
  for_each = local.identities

  role       = aws_iam_role.ci[each.key].name
  policy_arn = aws_iam_policy.live_aws_apart.arn
}

# The second net, after the automatic stop: costs reach AWS hours late. It mails through a topic, to which the owner subscribes
# by hand, so that no address is in this repo or its state. The budget counts what carries the tag stack = live-aws, once the
# owner has turned that tag on for costs (Billing, cost allocation tags; AWS takes up to two days).
resource "aws_sns_topic" "live_aws_mail" {
  name = "live-aws-mail"
}

# The budget and the receiver's alarms tell the owners through it.
resource "aws_sns_topic_policy" "live_aws_mail" {
  arn = aws_sns_topic.live_aws_mail.arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "BudgetsMayTell"
        Effect    = "Allow"
        Principal = { Service = "budgets.amazonaws.com" }
        Action    = "SNS:Publish"
        Resource  = aws_sns_topic.live_aws_mail.arn
        Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } }
      },
      {
        Sid       = "TheReceiversAlarmsMayTell"
        Effect    = "Allow"
        Principal = { Service = "cloudwatch.amazonaws.com" }
        Action    = "SNS:Publish"
        Resource  = aws_sns_topic.live_aws_mail.arn
        Condition = { ArnLike = { "aws:SourceArn" = "arn:aws:cloudwatch:${local.live_aws}:alarm:live-*" } }
      },
    ]
  })
}

resource "aws_budgets_budget" "live_aws" {
  name         = "live-aws-monthly"
  budget_type  = "COST"
  limit_amount = "2"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = ["user:stack$live-aws"]
  }

  notification {
    comparison_operator       = "GREATER_THAN"
    threshold                 = 50
    threshold_type            = "PERCENTAGE"
    notification_type         = "ACTUAL"
    subscriber_sns_topic_arns = [aws_sns_topic.live_aws_mail.arn]
  }

  notification {
    comparison_operator       = "GREATER_THAN"
    threshold                 = 100
    threshold_type            = "PERCENTAGE"
    notification_type         = "FORECASTED"
    subscriber_sns_topic_arns = [aws_sns_topic.live_aws_mail.arn]
  }

  depends_on = [aws_sns_topic_policy.live_aws_mail]
}
