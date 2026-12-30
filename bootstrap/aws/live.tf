# The AWS receiver of the live feed (live-aws/ in cloud-labs) stays through the night. It has a role of its own, which only a job
# of cloud-labs in the environment live-aws on main can use, with no approval since 30 December 2026, and which may manage the receiver's
# own resources and nothing else. Every other role of the pipelines, the night's among them, may only look at those resources:
# AWS gives the night's role delete rights in the whole account, so a deny keeps it off them, and the boundary of every role that
# a pipeline makes carries the same deny. The receiver's three roles and their rights are made here, where the owner reads them
# in the plan: its own role may hand them to Lambda, EventBridge and SSM, and change none of them.
# The one read of the receiver's data by another role: cloud-labs' plan role may Scan the table, for the check before each deploy.
# It alone may also list the subscriptions of the topic live-aws-mail, so that every look counts whether anyone gets the stop's mails.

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

  # What may be read of them by those that only look: the configuration, whatever Terraform's provider asks for to read it. Not
  # the secret (ssm:GetParameter*), the table's items (dynamodb:GetItem, Query, Scan), the logs' lines (logs:GetLogEvents,
  # FilterLogEvents) or a call of the function (lambda:Invoke*).
  live_aws_reads = [
    "cloudwatch:Describe*", "cloudwatch:List*",
    "dynamodb:Describe*", "dynamodb:GetResourcePolicy", "dynamodb:List*",
    "events:Describe*", "events:List*",
    "iam:GetRole", "iam:GetRolePolicy", "iam:List*",
    "lambda:GetAlias", "lambda:GetEventSourceMapping", "lambda:GetFunction", "lambda:GetFunctionCodeSigningConfig", "lambda:GetFunctionConcurrency",
    "lambda:GetFunctionConfiguration", "lambda:GetFunctionEventInvokeConfig", "lambda:GetFunctionRecursionConfig", "lambda:GetFunctionScalingConfig",
    "lambda:GetFunctionUrlConfig", "lambda:GetPolicy", "lambda:GetProvisionedConcurrencyConfig", "lambda:GetRuntimeManagementConfig", "lambda:List*",
    "logs:Describe*", "logs:GetDataProtectionPolicy", "logs:ListTagsForResource", "logs:ListTagsLogGroup",
    "sns:GetTopicAttributes", "sns:ListTagsForResource",
    "ssm:DescribeDocument", "ssm:DescribeDocumentPermission", "ssm:GetDocument", "ssm:ListDocumentVersions", "ssm:ListTagsForResource",
  ]

  # The roles that act for the receiver: the function, the stop's runbook, and EventBridge starting that runbook.
  live_aws_role_names = { function = "live-receiver", stop = "live-stop", start_stop = "live-start-stop" }
  live_aws_roles      = { for key, name in local.live_aws_role_names : key => "${local.iam}:role${local.workload_path}${name}" }

  # Calls that reach the receiver but that AWS checks against no resource of it, so the denies by name miss them (for the 15
  # roles; in the boundary only the bus, see below):
  # - every parameter under a path: it is authorised on the path, so the secret could be read from "/" or "/live-receiver";
  # - the default event bus, which carries the alarms to the stop: a key of one's own on it, then switched off, would hold the stop.
  # Other stacks keep their own paths and buses. (AWS checks a call from "/" against "parameter/"; not checked against AWS.)
  live_aws_no_path_reads = {
    Sid      = "NoReachAround"
    Effect   = "Deny"
    Action   = ["events:UpdateEventBus", "ssm:GetParametersByPath"]
    Resource = ["arn:aws:events:${local.live_aws}:event-bus/default", "arn:aws:ssm:${local.live_aws}:parameter/", "arn:aws:ssm:${local.live_aws}:parameter/live-receiver"]
  }

  # Whatever path or call reaches the secret, only the function's role may open it: SSM decrypts a SecureString with its parameter's
  # ARN in the encryption context. This holds even if AWS checks a call by path against another string than the ones above.
  live_aws_no_secret = {
    Sid      = "NoOpeningTheSecret"
    Effect   = "Deny"
    Action   = "kms:Decrypt"
    Resource = "*"
    Condition = {
      StringLike = { "kms:EncryptionContext:PARAMETER_ARN" = "*:parameter/live-receiver/*" }
      ArnNotLike = { "aws:PrincipalArn" = local.live_aws_roles.function }
    }
  }

  # A subscription filter for the whole account would get every line of the receiver's logs. It is a policy of the account, so
  # no stack may set one. And a run of a stop's runbook has only a number for a name: so no pipeline, and no role that one makes,
  # cancels or answers any run. The short forms are ssm:SendAutomationSignal and ssm:StopAutomationExecution alone; the boundary has
  # no room for the long ones.
  live_aws_no_account_logs = {
    Sid      = "NoAccountWideLogs"
    Effect   = "Deny"
    Action   = ["logs:DeleteAccountPolicy", "logs:PutAccountPolicy", "ssm:SendA*", "ssm:Stop*"]
    Resource = "*"
  }

  # Lambda checks a mapping of a queue or a stream against the mapping, with the function as a condition. One that points at the
  # receiver would make Lambda call it as the receiver's own role.
  live_aws_no_mappings = {
    Sid      = "NoMappingToIt"
    Effect   = "Deny"
    Action   = ["lambda:CreateEventSourceMapping", "lambda:UpdateEventSourceMapping"]
    Resource = "*"
    # By whole ARN, by partial ARN or by name, whichever the caller passed.
    Condition = { StringLike = { "lambda:FunctionArn" = ["*function:live-receiver*", "live-receiver*"] } }
  }

  # In the boundary of every role that a pipeline makes, but for the receiver's own three roles: nothing at all on the receiver, not
  # even a look (no workload needs one, and AWS takes only so many characters). Else an apply role could make a role of another
  # name, with rights on the receiver, and use it through a service.
  #
  # AWS takes at most 6,144 characters in the boundary, so here the receiver's resources are named by pattern: in the services
  # that it is made of, a name that starts with "live-", and the table "live" in London, are the receiver's (README; a test checks
  # that every one of live_aws_all matches, and that names such as "livestock" or a stage "live" do not). IAM takes no wildcard in
  # an ARN's service ("Resource vendor must be fully qualified"), so each service is named; region and account are left open,
  # which only reserves the names more widely, because the boundary acts in this account alone.
  live_aws_boundary_services = { "*:live-*" = ["cloudwatch", "lambda"], "*/live-*" = ["events", "logs", "ssm"], "live-*" = ["sns"] }
  live_aws_boundary_arns = concat(
    flatten([for form, services in local.live_aws_boundary_services : [for service in services : "arn:aws:${service}:*:*:${form}"]]),
    [
      "arn:aws:dynamodb:${var.region}:*:table/live",
      "arn:aws:dynamodb:${var.region}:*:table/live/*",
      "arn:aws:iam::*:role${local.workload_path}live-*",
    ],
  )
  # Without their names: AWS takes at most 6,144 characters. The statements are the same as in live-aws-apart and site-apart.
  live_aws_boundary_denies = [for statement in [
    {
      Sid       = "OnlyTheReceiversRolesReachIt"
      Effect    = "Deny"
      Action    = "*"
      Resource  = local.live_aws_boundary_arns
      Condition = { ArnNotLike = { "aws:PrincipalArn" = values(local.live_aws_roles) } }
    },
    # The site (site.tf) and the arena (arena.tf), to every role that a pipeline makes, the receiver's too. In one statement, for
    # the room. The arena's own roles do not carry this boundary, so it needs no exception.
    { Sid = "NotTheSiteNorTheArena", Effect = "Deny", Action = "*", Resource = concat(local.site_named, local.arena_boundary_arns) },
    # The bus only: a workload may list "/live-receiver" by path and see that the secret exists, encrypted, and when it changed,
    # but not open it: the deny on opening the secret holds whatever path it asks for.
    { Effect = "Deny", Action = "events:UpdateEventBus", Resource = local.live_aws_no_path_reads.Resource[0] },
    # The arena's secret too: a workload could otherwise ask for every parameter from "/" and open it. No statement on mappings
    # for the arena: a mapping needs a right of the function's role to read the source, and the arena's boundary has none.
    merge(local.live_aws_no_secret, { Condition = merge(local.live_aws_no_secret.Condition, {
      StringLike = { "kms:EncryptionContext:PARAMETER_ARN" = ["*:parameter/live-receiver/*", "*:parameter/arena/*"] }
    }) }),
    local.live_aws_no_account_logs,
    local.live_aws_no_mappings,
  ] : { for key, value in statement : key => value if key != "Sid" }]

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
        # What Terraform does to the function, its versions, its pointer, its addresses and its concurrency. Not a call of it, no
        # permission but the two below, and not the pointer's end: its address would go with it.
        Sid    = "TheFunction"
        Effect = "Allow"
        Action = [
          "lambda:CreateAlias", "lambda:CreateFunction", "lambda:CreateFunctionUrlConfig", "lambda:DeleteFunction", "lambda:DeleteFunctionConcurrency",
          "lambda:DeleteFunctionUrlConfig", "lambda:Get*", "lambda:List*", "lambda:PublishVersion", "lambda:PutFunctionConcurrency", "lambda:RemovePermission",
          "lambda:TagResource", "lambda:UntagResource", "lambda:UpdateAlias", "lambda:UpdateFunctionCode", "lambda:UpdateFunctionConfiguration", "lambda:UpdateFunctionUrlConfig",
        ]
        Resource = local.live_aws_arns.function
      },
      {
        # Only to anyone, as main.tf grants: through its address, without AWS's sign-in. Never to an account or a role. IAM cannot
        # hold which right is granted; every look checks the function's policy statement by statement (deploy.py).
        Sid      = "OnlyItsPublicAddress"
        Effect   = "Allow"
        Action   = ["lambda:AddPermission"]
        Resource = local.live_aws_arns.function
        Condition = {
          StringEquals                = { "lambda:Principal" = "*" }
          "ForAllValues:StringEquals" = { "lambda:FunctionUrlAuthType" = ["NONE"] }
        }
      },
      {
        # Not the items: those are the receiver's.
        Sid    = "TheTable"
        Effect = "Allow"
        Action = [
          "dynamodb:CreateTable", "dynamodb:DeleteTable", "dynamodb:Describe*", "dynamodb:GetResourcePolicy", "dynamodb:ListTagsOfResource", "dynamodb:TagResource",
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
        # Reads that AWS checks against no resource: log groups by name, the calls of the last day before a start, and whether
        # anything else makes Lambda call the function.
        Sid      = "ReadsOfNoResource"
        Effect   = "Allow"
        Action   = ["cloudwatch:GetMetricStatistics", "lambda:ListEventSourceMappings", "logs:DescribeLogGroups"]
        Resource = "*"
      },
      {
        Sid      = "TheAlarms"
        Effect   = "Allow"
        Action   = ["cloudwatch:DeleteAlarms", "cloudwatch:DescribeAlarms", "cloudwatch:ListTagsForResource", "cloudwatch:TagResource", "cloudwatch:UntagResource"]
        Resource = local.live_aws_arns.alarms
      },
      {
        # An alarm can act on its own, for example stop or end a machine of another stack. These only mail.
        Sid      = "AlarmsThatOnlyMail"
        Effect   = "Allow"
        Action   = ["cloudwatch:PutMetricAlarm"]
        Resource = local.live_aws_arns.alarms
        # Null false: if AWS did not give the key, the deploy fails, rather than allowing any action.
        Condition = {
          "ForAllValues:StringEquals" = { "cloudwatch:AlarmActions" = ["arn:aws:sns:${local.live_aws}:live-aws-mail"] }
          Null                        = { "cloudwatch:AlarmActions" = "false" }
        }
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
          "ssm:GetDocument", "ssm:ListDocumentVersions", "ssm:ListTagsForResource", "ssm:RemoveTagsFromResource", "ssm:UpdateDocument", "ssm:UpdateDocumentDefaultVersion",
        ]
        Resource = local.live_aws_arns.documents
      },
      {
        # Its roles are made here, in the bootstrap. It may only hand each to the service that acts as it, and change none.
        Sid       = "PassItsRolesToItsServices"
        Effect    = "Allow"
        Action    = ["iam:PassRole"]
        Resource  = values(local.live_aws_roles)
        Condition = { StringEquals = { "iam:PassedToService" = ["events.amazonaws.com", "lambda.amazonaws.com", "ssm.amazonaws.com"] } }
      },
      {
        # After a start or a deploy that switches it on: the alarms of the automatic stop back to OK, so that they can start it again.
        Sid      = "ArmTheStopAgain"
        Effect   = "Allow"
        Action   = ["cloudwatch:SetAlarmState"]
        Resource = ["arn:aws:cloudwatch:${local.live_aws}:alarm:live-requests-*"]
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

# cloud-labs' plan role looks at the receiver before each deploy, as at the site: its configuration, and of its data only a Scan
# of the table, for the check that every delivery the receiver stored was worked on once (seen == stored per run). Not GetItem,
# Query or the index, not the secret, not the logs.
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
        Sid      = "CountItsItems"
        Effect   = "Allow"
        Action   = ["dynamodb:Scan"]
        Resource = local.live_aws_arns.table[0]
      },
      {
        Sid      = "ReadItsState"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${local.bucket_arn}/cloud-labs-live/*"
      },
      {
        # The owner subscribes to the stop's mails by hand, so no address is in this repo; from 2 to 6 December 2026 nobody had,
        # and nothing said so. Every look counts the confirmed subscriptions (live-aws/deploy/deploy.py) and prints only the number.
        Sid      = "CountWhoHearsTheMails"
        Effect   = "Allow"
        Action   = ["sns:ListSubscriptionsByTopic"]
        Resource = local.live_aws_mail
      },
    ]
  })
}

# Every other role of the pipelines, the night's too, may only look at the receiver: not change it, delete it, call it, read its
# secret or its items. Attached to the 15 roles of the three tiers. The exceptions are the Scan above and the list of the mail's
# subscriptions (it shows where the mails go), for cloud-labs' plan role alone: the first deny leaves each to a deny of its own,
# which keeps it from every other role.
resource "aws_iam_policy" "live_aws_apart" {
  name        = "live-aws-apart"
  path        = local.ci_path
  description = "Keeps every pipeline but the live feed's own away from the live feed's receiver."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "OnlyLookAtTheReceiver"
        Effect    = "Deny"
        NotAction = concat(local.live_aws_reads, ["dynamodb:Scan", "sns:ListSubscriptionsByTopic"])
        Resource  = local.live_aws_all
      },
      {
        Sid       = "OnlyThePlanCountsItsItems"
        Effect    = "Deny"
        Action    = "dynamodb:Scan"
        Resource  = local.live_aws_arns.table
        Condition = { ArnNotEquals = { "aws:PrincipalArn" = local.role_arns["cloud-labs/plan"] } }
      },
      {
        Sid       = "OnlyThePlanCountsWhoHearsTheMails"
        Effect    = "Deny"
        Action    = "sns:ListSubscriptionsByTopic"
        Resource  = local.live_aws_arns.topics
        Condition = { ArnNotEquals = { "aws:PrincipalArn" = local.role_arns["cloud-labs/plan"] } }
      },
      local.live_aws_no_path_reads,
      local.live_aws_no_secret,
      local.live_aws_no_account_logs,
      local.live_aws_no_mappings,
    ]
  })
}

resource "aws_iam_role_policy_attachment" "live_aws_apart" {
  for_each = local.identities

  role       = aws_iam_role.ci[each.key].name
  policy_arn = aws_iam_policy.live_aws_apart.arn
}

# The receiver's roles. Under the boundary of every workload's role, like any role that acts in the account for a project.
resource "aws_iam_role" "live_receiver" {
  for_each = local.live_aws_role_names

  name                 = each.value
  path                 = local.workload_path
  description          = "The live feed's receiver on AWS: ${replace(each.key, "_", " ")}"
  permissions_boundary = aws_iam_policy.workload_boundary.arn

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    # The stop's two roles only for this account's SSM and EventBridge. Whether Lambda says which account it acts for, when it takes
    # the role of a function, was not checked; with a condition that it does not meet the first deploy would fail, so that role has
    # none (only Lambda may take it, and only this stack's function names it). The rehearsal of the stop shows the other two.
    Statement = [merge(
      { Effect = "Allow", Principal = { Service = local.live_aws_role_services[each.key] }, Action = "sts:AssumeRole" },
      each.key == "function" ? {} : { Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } } },
    )]
  })
}

resource "aws_iam_role_policy" "live_receiver" {
  for_each = local.live_aws_role_names

  name   = each.value
  role   = aws_iam_role.live_receiver[each.key].name
  policy = jsonencode({ Version = "2012-10-17", Statement = local.live_aws_role_rights[each.key] })
}

locals {
  live_aws_role_services = { function = "lambda.amazonaws.com", stop = "ssm.amazonaws.com", start_stop = "events.amazonaws.com" }
  live_aws_parameter     = "arn:aws:ssm:${local.live_aws}:parameter/live-receiver/github-secret"
  live_aws_mail          = "arn:aws:sns:${local.live_aws}:live-aws-mail"

  live_aws_role_rights = {
    # Its own table and index, its one parameter, its own logs. No reads of single items, no scans.
    function = [
      {
        # IAM checks each part of a transaction as its own action.
        Sid      = "ItsTable"
        Effect   = "Allow"
        Action   = ["dynamodb:ConditionCheckItem", "dynamodb:PutItem", "dynamodb:TransactWriteItems", "dynamodb:UpdateItem"]
        Resource = "arn:aws:dynamodb:${local.live_aws}:table/live"
      },
      {
        Sid      = "ItsIndex"
        Effect   = "Allow"
        Action   = ["dynamodb:Query"]
        Resource = "arn:aws:dynamodb:${local.live_aws}:table/live/index/newest"
      },
      {
        Sid      = "ItsSecret"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = local.live_aws_parameter
      },
      {
        # The key that AWS keeps for SSM, and only to read that parameter through SSM.
        Sid      = "OpenItsSecret"
        Effect   = "Allow"
        Action   = ["kms:Decrypt"]
        Resource = "arn:aws:kms:${local.live_aws}:key/*"
        Condition = {
          StringEquals = {
            "kms:ViaService"                      = "ssm.${var.region}.amazonaws.com"
            "kms:EncryptionContext:PARAMETER_ARN" = local.live_aws_parameter
          }
        }
      },
      {
        Sid      = "ItsLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:${local.live_aws}:log-group:/aws/lambda/live-receiver:*"
      },
    ]
    # What the runbook acts as: the function's concurrency, and nothing else.
    stop = [
      { Sid = "OnlyItsConcurrency", Effect = "Allow", Action = ["lambda:PutFunctionConcurrency"], Resource = "arn:aws:lambda:${local.live_aws}:function:live-receiver" },
    ]
    # What EventBridge acts as: start the runbook, and hand it its role. AWS checks the start on the document and on the execution
    # that it makes (Service Authorization Reference: both required), and EventBridge names the automation definition. The
    # rehearsals of 3 December were refused twice, first on the document and then on the execution, and the stop did not start.
    start_stop = [
      { Sid = "StartTheRunbook", Effect = "Allow", Action = ["ssm:StartAutomationExecution"], Resource = ["arn:aws:ssm:${local.live_aws}:automation-definition/live-stop:*", "arn:aws:ssm:${local.live_aws}:document/live-stop", "arn:aws:ssm:${local.live_aws}:automation-execution/*"] },
      { Sid = "HandItItsRole", Effect = "Allow", Action = ["iam:PassRole"], Resource = local.live_aws_roles.stop, Condition = { StringEquals = { "iam:PassedToService" = "ssm.amazonaws.com" } } },
    ]
  }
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
        # A stop that failed: the rule live-stop-failed.
        Sid       = "TheStopsFailureMayTell"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "SNS:Publish"
        Resource  = aws_sns_topic.live_aws_mail.arn
        Condition = { ArnEquals = { "aws:SourceArn" = "arn:aws:events:${local.live_aws}:rule/live-stop-failed" } }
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
