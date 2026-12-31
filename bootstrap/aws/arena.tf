# The arena (arena/ in cloud-labs): a small copy of the platform that visitors may take down. It stays through the night, like the
# live receiver (live.tf), and is held apart in the same way. Its stack makes no role: the eight roles that act for it are made
# here, where the owner reads them in the plan, under a boundary of their own that holds nothing but the arena. A role of its own
# deploys it, only for a job of cloud-labs in the environment arena on main, after a person has approved it. Every other role of the
# pipelines, the night's too, may only look at it, and no role that a pipeline makes may do anything to it (live.tf, NotTheSiteNorTheArena).
# The secret /arena/signing is the owner's: Terraform only names it, so it is in no plan and no state.

locals {
  arena_subject = jsondecode(file("${path.module}/../arena.json"))["cloud-labs"]["arena"]

  # Everything that the arena consists of, by name. arena/infra makes these, but for the bucket, the roles, the topic
  # and the parameter, which are not its.
  arena_arns = {
    function   = ["arn:aws:lambda:${local.live_aws}:function:arena-*"]
    table      = ["arn:aws:dynamodb:${local.live_aws}:table/arena-*"]
    results    = ["arn:aws:s3:::arena-results-*"]
    logs       = ["arn:aws:logs:${local.live_aws}:log-group:/aws/lambda/arena-*"]
    alarms     = ["arn:aws:cloudwatch:${local.live_aws}:alarm:arena-*"]
    rules      = ["arn:aws:events:${local.live_aws}:rule/arena-*"]
    documents  = ["arn:aws:ssm:${local.live_aws}:document/arena-*", "arn:aws:ssm:${local.live_aws}:automation-definition/arena-*"]
    parameters = ["arn:aws:ssm:${local.live_aws}:parameter/arena", "arn:aws:ssm:${local.live_aws}:parameter/arena/*"]
    roles      = ["${local.iam}:role${local.workload_path}arena-*"]
    topics     = ["arn:aws:sns:${local.live_aws}:arena-*"]
  }
  arena_all = flatten(values(local.arena_arns))

  arena_bucket_and_all = [local.arena_arns.results[0], "${local.arena_arns.results[0]}/*"]

  # The same, as short as it goes, for the boundary of the roles that pipelines make: it has no room for more (live.tf). IAM's "*"
  # also matches "/", so a table's indexes and a bucket's objects are in. "*/arena*" without the dash is for the parameter
  # /arena/signing; it reserves a few more names, in this account alone.
  arena_boundary_arns = [
    "arn:aws:cloudwatch:*:*:*:arena-*",
    "arn:aws:lambda:*:*:*:arena-*",
    "arn:aws:events:*:*:*/arena-*",
    "arn:aws:logs:*:*:*/arena-*",
    "arn:aws:ssm:*:*:*/arena*",
    "arn:aws:sns:*:*:arena-*",
    "arn:aws:dynamodb:${var.region}:*:table/arena-*",
    "arn:aws:s3:::arena-results-*",
    "arn:aws:iam::*:role${local.workload_path}arena-*",
  ]

  # The roles that act for the arena: its six functions, the stop's runbook, and EventBridge starting that runbook.
  arena_role_names = {
    door       = "arena-door"
    round      = "arena-round"
    judge      = "arena-judge"
    reset      = "arena-reset"
    target     = "arena-target"
    healer     = "arena-healer"
    stop       = "arena-stop"
    start_stop = "arena-start-stop"
  }
  arena_roles         = { for key, name in local.arena_role_names : key => "${local.iam}:role${local.workload_path}${name}" }
  arena_role_services = { for key, name in local.arena_role_names : key => lookup({ stop = "ssm.amazonaws.com", start_stop = "events.amazonaws.com" }, key, "lambda.amazonaws.com") }

  arena_functions = { for key, name in local.arena_role_names : key => "arn:aws:lambda:${local.live_aws}:function:${name}" }
  arena_tables    = { for name in ["rounds", "records", "copy", "moments"] : name => "arn:aws:dynamodb:${local.live_aws}:table/arena-${name}" }
  arena_index     = "${local.arena_tables.records}/index/newest"
  arena_results   = "arn:aws:s3:::arena-results-*/rounds/*"
  arena_parameter = "arn:aws:ssm:${local.live_aws}:parameter/arena/signing"
  arena_mail      = "arn:aws:sns:${local.live_aws}:arena-mail"
  arena_logs      = "arn:aws:logs:${local.live_aws}:log-group:/aws/lambda/arena-*:*"
  arena_keys      = "arn:aws:kms:${local.live_aws}:key/*"
  # The alarm of a day of calls of the door, which the daily opening reads.
  arena_door_alarm = "arn:aws:cloudwatch:${local.live_aws}:alarm:arena-requests-door-a-day"
  arena_runbook = [
    "arn:aws:ssm:${local.live_aws}:automation-definition/arena-stop:*",
    "arn:aws:ssm:${local.live_aws}:document/arena-stop",
    # Too many calls of the door alone close only the door, and the same way opens it again (arena/infra/stop.tf).
    "arn:aws:ssm:${local.live_aws}:automation-definition/arena-close-door:*",
    "arn:aws:ssm:${local.live_aws}:document/arena-close-door",
    "arn:aws:ssm:${local.live_aws}:automation-definition/arena-open-door:*",
    "arn:aws:ssm:${local.live_aws}:document/arena-open-door",
    "arn:aws:ssm:${local.live_aws}:automation-execution/*",
  ]

  # The key that AWS keeps for SSM, and only to read that parameter through SSM.
  arena_open_secret = {
    Sid      = "OpenItsSecret"
    Effect   = "Allow"
    Action   = ["kms:Decrypt"]
    Resource = local.arena_keys
    Condition = {
      StringEquals = {
        "kms:ViaService"                      = "ssm.${var.region}.amazonaws.com"
        "kms:EncryptionContext:PARAMETER_ARN" = local.arena_parameter
      }
    }
  }

  # For the three that sign or check messages: the round, the reset and the receiver.
  arena_secret = [
    { Sid = "ItsSecret", Effect = "Allow", Action = ["ssm:GetParameter"], Resource = local.arena_parameter },
    local.arena_open_secret,
  ]

  # What each part calls, and no more (arena/parts; the healer is webhook-platform's). Each function also writes its own logs.
  arena_role_rights = merge(
    {
      for key, statements in {
        # It tells how the round stands, and starts one. Nothing on the receiver.
        door = [
          { Sid = "TheRounds", Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:UpdateItem"], Resource = local.arena_tables.rounds },
          { Sid = "TheMoments", Effect = "Allow", Action = ["dynamodb:Query"], Resource = local.arena_tables.moments },
          { Sid = "StartARound", Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = local.arena_functions.round },
        ]
        round = concat([
          { Sid = "TheRounds", Effect = "Allow", Action = ["dynamodb:PutItem", "dynamodb:UpdateItem"], Resource = local.arena_tables.rounds },
          { Sid = "TheRecords", Effect = "Allow", Action = ["dynamodb:Scan", "dynamodb:UpdateItem"], Resource = local.arena_tables.records },
          { Sid = "TheCopy", Effect = "Allow", Action = ["dynamodb:Scan"], Resource = local.arena_tables.copy },
          { Sid = "Attack", Effect = "Allow", Action = ["lambda:GetAlias", "lambda:GetFunctionConcurrency", "lambda:PutFunctionConcurrency", "lambda:UpdateAlias"], Resource = local.arena_functions.target },
          { Sid = "StartOthers", Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = [local.arena_functions.healer, local.arena_functions.judge] },
        ], local.arena_secret)
        # It counts and publishes, and changes nothing of the receiver or its records. A transaction is checked as its parts.
        judge = [
          { Sid = "TheRounds", Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query", "dynamodb:UpdateItem"], Resource = local.arena_tables.rounds },
          { Sid = "TheRecords", Effect = "Allow", Action = ["dynamodb:Scan"], Resource = local.arena_tables.records },
          { Sid = "TheMoments", Effect = "Allow", Action = ["dynamodb:Query"], Resource = local.arena_tables.moments },
          { Sid = "TheResults", Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = local.arena_results },
          { Sid = "StartTheReset", Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = local.arena_functions.reset },
        ]
        reset = concat([
          { Sid = "TheRounds", Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query", "dynamodb:UpdateItem"], Resource = local.arena_tables.rounds },
          { Sid = "EmptyTheRecords", Effect = "Allow", Action = ["dynamodb:DeleteItem", "dynamodb:GetItem", "dynamodb:Scan"], Resource = local.arena_tables.records },
          { Sid = "EmptyTheCopy", Effect = "Allow", Action = ["dynamodb:DeleteItem", "dynamodb:Scan"], Resource = local.arena_tables.copy },
          { Sid = "TheMoments", Effect = "Allow", Action = ["dynamodb:Query"], Resource = local.arena_tables.moments },
          { Sid = "TheResults", Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = local.arena_results },
          { Sid = "PutBack", Effect = "Allow", Action = ["lambda:PutFunctionConcurrency", "lambda:UpdateAlias"], Resource = local.arena_functions.target },
          { Sid = "ARepeat", Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = local.arena_functions.round },
        ], local.arena_secret)
        # As the live receiver. Nothing on arena-records-none, the broken version's table: it must fail there.
        target = concat([
          { Sid = "ItsTable", Effect = "Allow", Action = ["dynamodb:ConditionCheckItem", "dynamodb:PutItem", "dynamodb:UpdateItem"], Resource = local.arena_tables.records },
          { Sid = "ItsIndex", Effect = "Allow", Action = ["dynamodb:Query"], Resource = local.arena_index },
        ], local.arena_secret)
        # It may not read the rounds: it is told a round's name and nothing else.
        healer = [
          { Sid = "TheRecordsAndTheCopy", Effect = "Allow", Action = ["dynamodb:PutItem", "dynamodb:Scan"], Resource = [local.arena_tables.records, local.arena_tables.copy] },
          { Sid = "TheMoments", Effect = "Allow", Action = ["dynamodb:PutItem"], Resource = local.arena_tables.moments },
          { Sid = "Repair", Effect = "Allow", Action = ["lambda:GetAlias", "lambda:GetFunctionConcurrency", "lambda:PutFunctionConcurrency", "lambda:UpdateAlias"], Resource = local.arena_functions.target },
          { Sid = "NeverTheRounds", Effect = "Deny", Action = "dynamodb:*", Resource = [local.arena_tables.rounds, "${local.arena_tables.rounds}/*"] },
        ]
        } : key => concat(statements, [
          { Sid = "ItsLogs", Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "arn:aws:logs:${local.live_aws}:log-group:/aws/lambda/arena-${key}:*" },
      ])
    },
    {
      # What the runbooks act as: the copies of the five that could run the arena or bring it back, and nothing else it can change.
      # It looks at the reset's, so that the door is not opened while the arena is off, and at the door's and its day's alarm, so
      # that the door opens only when the last day allows it.
      stop = [
        { Sid = "LookAtTheCopies", Effect = "Allow", Action = ["lambda:GetFunctionConcurrency"], Resource = [local.arena_functions.reset, local.arena_functions.door] },
        { Sid = "LookAtTheDoorsAlarm", Effect = "Allow", Action = ["cloudwatch:DescribeAlarms"], Resource = local.arena_door_alarm },
        { Sid = "OnlyTheCopies", Effect = "Allow", Action = ["lambda:PutFunctionConcurrency"], Resource = [for key in ["target", "door", "round", "healer", "reset"] : local.arena_functions[key]] },
      ]
      # What EventBridge acts as (live.tf says why the start needs all three).
      start_stop = [
        { Sid = "StartTheRunbook", Effect = "Allow", Action = ["ssm:StartAutomationExecution"], Resource = local.arena_runbook },
        { Sid = "HandItItsRole", Effect = "Allow", Action = ["iam:PassRole"], Resource = local.arena_roles.stop, Condition = { StringEquals = { "iam:PassedToService" = "ssm.amazonaws.com" } } },
      ]
    },
  )

  # For the environment of the same name in cloud-labs.
  arena_secrets = { arena = { AWS_ROLE_ARN = aws_iam_role.arena.arn } }
}

# The most that any of the eight roles can ever do, whatever is attached to it. The workload boundary would not do: it has to keep
# every other role away from the arena. It also keeps them from the live receiver, the site, the state and everything else.
resource "aws_iam_policy" "arena_boundary" {
  name        = "arena-boundary"
  path        = local.ci_path
  description = "Permissions boundary of the arena's own roles: nothing but the arena."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "TheArena"
        Effect = "Allow"
        Action = [
          "cloudwatch:DescribeAlarms", "dynamodb:ConditionCheckItem", "dynamodb:DeleteItem", "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query", "dynamodb:Scan", "dynamodb:UpdateItem",
          "lambda:GetAlias", "lambda:GetFunctionConcurrency", "lambda:InvokeFunction", "lambda:PutFunctionConcurrency", "lambda:UpdateAlias",
          "logs:CreateLogStream", "logs:PutLogEvents", "s3:GetObject", "s3:PutObject", "ssm:GetParameter", "ssm:StartAutomationExecution",
        ]
        Resource = concat(
          [local.arena_arns.function[0], local.arena_arns.table[0], local.arena_results, local.arena_parameter, local.arena_logs, local.arena_door_alarm],
          local.arena_runbook,
        )
      },
      local.arena_open_secret,
      { Sid = "HandTheStopItsRole", Effect = "Allow", Action = ["iam:PassRole"], Resource = local.arena_roles.stop },
      {
        # Also against a grant in another resource's own policy.
        Sid    = "NothingElse"
        Effect = "Deny"
        Action = "*"
        NotResource = concat(
          [local.arena_arns.function[0], local.arena_arns.table[0], local.arena_results, local.arena_parameter, local.arena_logs, local.arena_keys, local.arena_roles.stop, local.arena_door_alarm],
          local.arena_runbook,
        )
      },
    ]
  })
}

resource "aws_iam_role" "arena_part" {
  for_each = local.arena_role_names

  name                 = each.value
  path                 = local.workload_path
  description          = "The arena: ${replace(each.key, "_", " ")}"
  permissions_boundary = aws_iam_policy.arena_boundary.arn

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    # The stop's two roles only for this account's SSM and EventBridge. The functions' have no such condition (live.tf says why).
    Statement = [merge(
      { Effect = "Allow", Principal = { Service = local.arena_role_services[each.key] }, Action = "sts:AssumeRole" },
      local.arena_role_services[each.key] == "lambda.amazonaws.com" ? {} : { Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } } },
    )]
  })
}

resource "aws_iam_role_policy" "arena_part" {
  for_each = local.arena_role_names

  name   = each.value
  role   = aws_iam_role.arena_part[each.key].name
  policy = jsonencode({ Version = "2012-10-17", Statement = local.arena_role_rights[each.key] })
}

# The deploy's role. What it may do is what arena/deploy/deploy.py and Terraform call for arena/infra, by name. Whoever may call
# arena-door counts as the owner, and this role may, for the step rounds. It can also change the parts' code, which is what a
# deploy is; that is why a person approves each of its jobs.
resource "aws_iam_role" "arena" {
  name                 = "gha-cloud-labs-arena"
  path                 = local.ci_path
  description          = "GitHub Actions for the arena on AWS"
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
          "${local.issuer}:sub" = local.arena_subject
          "${local.issuer}:ref" = "refs/heads/main"
        }
      }
    }]
  })

  lifecycle {
    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:arena:ref:refs/heads/main$", local.arena_subject))
      error_message = "The subject in arena.json is not the exact immutable form expected for the arena's identity."
    }
  }

  depends_on = [aws_iam_openid_connect_provider.github]
}

# The same denies as every other role, and the live receiver's: the arena's deploy may only look at that, like every other.
resource "aws_iam_role_policy_attachment" "arena_guardrails" {
  role       = aws_iam_role.arena.name
  policy_arn = aws_iam_policy.guardrails.arn
}

resource "aws_iam_role_policy_attachment" "arena_live_apart" {
  role       = aws_iam_role.arena.name
  policy_arn = aws_iam_policy.live_aws_apart.arn
}

resource "aws_iam_role_policy" "arena" {
  name = "arena"
  role = aws_iam_role.arena.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # No delete of a function, its address or its copies: a deploy never does that (deploy.py stops on it).
        Sid    = "TheFunctions"
        Effect = "Allow"
        Action = [
          "lambda:CreateAlias", "lambda:CreateFunction", "lambda:CreateFunctionUrlConfig", "lambda:DeleteFunctionEventInvokeConfig", "lambda:Get*",
          "lambda:List*", "lambda:PublishVersion", "lambda:PutFunctionConcurrency", "lambda:PutFunctionEventInvokeConfig", "lambda:TagResource",
          "lambda:UntagResource", "lambda:UpdateAlias", "lambda:UpdateFunctionCode", "lambda:UpdateFunctionConfiguration",
          "lambda:UpdateFunctionEventInvokeConfig", "lambda:UpdateFunctionUrlConfig",
        ]
        Resource = local.arena_arns.function
      },
      {
        # A public address needs two permissions, and only the receiver's address is public. This is the first: to call it. A
        # request without the kind of sign-in, which is every other permission, does not match.
        Sid       = "OnlyThePublicAddresses"
        Effect    = "Allow"
        Action    = ["lambda:AddPermission"]
        Resource  = [local.arena_functions.target, "${local.arena_functions.target}:*"]
        Condition = { StringEquals = { "lambda:Principal" = "*", "lambda:FunctionUrlAuthType" = "NONE" } }
      },
      {
        # And the second: to run the function through its address, and in no other way. AWS lists this condition for AddPermission
        # in one table and leaves it out in another (Service Authorization Reference). So it holds where AWS tells it, and where
        # AWS does not, the request is let through: refused, the first deploy would stop halfway, with an address that no deploy
        # may make again. So this right alone does not keep a permission to the address: deploy.py reads every one before and
        # after it applies, and switches the arena off where one says more. The kind of sign-in, where a request names one, is none.
        Sid      = "OnlyThroughThePublicAddresses"
        Effect   = "Allow"
        Action   = ["lambda:AddPermission"]
        Resource = [local.arena_functions.target, "${local.arena_functions.target}:*"]
        Condition = {
          StringEquals                = { "lambda:Principal" = "*" }
          BoolIfExists                = { "lambda:InvokedViaFunctionUrl" = "true" }
          "ForAllValues:StringEquals" = { "lambda:FunctionUrlAuthType" = ["NONE"] }
        }
      },
      {
        Sid       = "OnlyTheClockStartsTheReset"
        Effect    = "Allow"
        Action    = ["lambda:AddPermission"]
        Resource  = local.arena_functions.reset
        Condition = { StringEquals = { "lambda:Principal" = "events.amazonaws.com" } }
      },
      {
        Sid      = "MakeAPermissionAgain"
        Effect   = "Allow"
        Action   = ["lambda:RemovePermission"]
        Resource = [local.arena_functions.door, local.arena_functions.target, "${local.arena_functions.target}:*", local.arena_functions.reset]
      },
      {
        # The step rounds. The door takes a direct call as the owner's. No other call.
        Sid      = "CallTheDoorOnly"
        Effect   = "Allow"
        Action   = ["lambda:InvokeFunction"]
        Resource = local.arena_functions.door
      },
      {
        # Not DeleteTable. No backups, which cost, and no time to live, which would delete items.
        Sid    = "TheTables"
        Effect = "Allow"
        Action = [
          "dynamodb:CreateTable", "dynamodb:Describe*", "dynamodb:GetResourcePolicy", "dynamodb:ListTagsOfResource", "dynamodb:TagResource",
          "dynamodb:UntagResource", "dynamodb:UpdateTable",
        ]
        Resource = local.arena_arns.table
      },
      {
        Sid      = "ReadTheRounds"
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem"]
        Resource = local.arena_tables.rounds
      },
      {
        # The deploy's hold, on the one item "now".
        Sid       = "HoldTheArena"
        Effect    = "Allow"
        Action    = ["dynamodb:UpdateItem"]
        Resource  = local.arena_tables.rounds
        Condition = { "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = ["now"] } }
      },
      {
        # The bucket of results and its rules are the owner's (below). The deploy has no right on it, and this holds against one
        # that comes from elsewhere.
        Sid      = "NeverTheResults"
        Effect   = "Deny"
        Action   = "s3:*"
        Resource = local.arena_bucket_and_all
      },
      {
        Sid      = "TheLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:ListTagsForResource", "logs:ListTagsLogGroup", "logs:PutRetentionPolicy", "logs:TagLogGroup", "logs:TagResource", "logs:UntagLogGroup", "logs:UntagResource"]
        Resource = local.arena_arns.logs
      },
      {
        # Reads that AWS checks against no resource (live.tf), and the account's room for the reserved copies.
        Sid      = "ReadsOfNoResource"
        Effect   = "Allow"
        Action   = ["cloudwatch:GetMetricStatistics", "lambda:GetAccountSettings", "lambda:ListEventSourceMappings", "logs:DescribeLogGroups"]
        Resource = "*"
      },
      {
        Sid      = "TheAlarms"
        Effect   = "Allow"
        Action   = ["cloudwatch:DeleteAlarms", "cloudwatch:DescribeAlarms", "cloudwatch:ListTagsForResource", "cloudwatch:TagResource", "cloudwatch:UntagResource"]
        Resource = local.arena_arns.alarms
      },
      {
        Sid      = "AlarmsThatOnlyMail"
        Effect   = "Allow"
        Action   = ["cloudwatch:PutMetricAlarm"]
        Resource = local.arena_arns.alarms
        Condition = {
          "ForAllValues:StringEquals" = { "cloudwatch:AlarmActions" = [local.arena_mail] }
          Null                        = { "cloudwatch:AlarmActions" = "false" }
        }
      },
      {
        Sid      = "ArmTheStopAgain"
        Effect   = "Allow"
        Action   = ["cloudwatch:SetAlarmState"]
        Resource = ["arn:aws:cloudwatch:${local.live_aws}:alarm:arena-requests-*"]
      },
      {
        Sid      = "TheRules"
        Effect   = "Allow"
        Action   = ["events:DeleteRule", "events:DescribeRule", "events:ListTagsForResource", "events:ListTargetsByRule", "events:PutRule", "events:PutTargets", "events:RemoveTargets", "events:TagResource", "events:UntagResource"]
        Resource = local.arena_arns.rules
      },
      {
        Sid    = "TheStopsRunbook"
        Effect = "Allow"
        Action = [
          "ssm:AddTagsToResource", "ssm:CreateDocument", "ssm:DeleteDocument", "ssm:DescribeDocument", "ssm:DescribeDocumentPermission",
          "ssm:GetDocument", "ssm:ListDocumentVersions", "ssm:ListTagsForResource", "ssm:RemoveTagsFromResource", "ssm:UpdateDocument", "ssm:UpdateDocumentDefaultVersion",
        ]
        Resource = local.arena_arns.documents
      },
      {
        # The six functions' roles to Lambda, and the one to EventBridge. The deploy never hands over the stop's own role: the
        # rule's input only names it, and arena-start-stop passes it on.
        Sid       = "PassTheFunctionsTheirRoles"
        Effect    = "Allow"
        Action    = ["iam:PassRole"]
        Resource  = [for key, arn in local.arena_roles : arn if local.arena_role_services[key] == "lambda.amazonaws.com"]
        Condition = { StringEquals = { "iam:PassedToService" = "lambda.amazonaws.com" } }
      },
      {
        Sid       = "PassTheRuleItsRole"
        Effect    = "Allow"
        Action    = ["iam:PassRole"]
        Resource  = local.arena_roles.start_stop
        Condition = { StringEquals = { "iam:PassedToService" = "events.amazonaws.com" } }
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
        Resource = local.arena_state
      },
      {
        Sid      = "ReleaseItsLock"
        Effect   = "Allow"
        Action   = ["s3:DeleteObject"]
        Resource = "${local.bucket_arn}/cloud-labs-live/arena/*.tflock"
      },
    ]
  })
}

# cloud-labs' plan role looks at the arena before each deploy: its configuration, of its data only the items about the one round
# that runs, and how many get the stop's mails. It reads the state already (live.tf, ReadItsState).
resource "aws_iam_role_policy" "arena_look" {
  name = "look-at-arena"
  role = aws_iam_role.ci["cloud-labs/plan"].name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "LookAtTheArena"
        Effect   = "Allow"
        Action   = local.arena_reads
        Resource = local.arena_all
      },
      {
        Sid       = "SeeWhetherARoundRuns"
        Effect    = "Allow"
        Action    = ["dynamodb:GetItem"]
        Resource  = local.arena_tables.rounds
        Condition = { "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = ["now"] } }
      },
      {
        Sid      = "CountWhoHearsTheMails"
        Effect   = "Allow"
        Action   = ["sns:ListSubscriptionsByTopic"]
        Resource = local.arena_mail
      },
      {
        # The evidence on the site is taken from here, where no result can be written over (NoWritingOver below), and never from the
        # door. This bucket and its rounds only, by their exact name.
        Sid      = "ReadTheResults"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${local.arena_results_arn}/rounds/*"
      },
      {
        # And may list them, so that a copy that lacks one is noticed. Their names are all that this adds.
        Sid       = "ListTheResults"
        Effect    = "Allow"
        Action    = ["s3:ListBucket"]
        Resource  = local.arena_results_arn
        Condition = { StringLike = { "s3:prefix" = "rounds/*" } }
      },
      {
        # The daily look: the public address has its plan and its limit by address.
        Sid      = "SeeWhatStandsInFront"
        Effect   = "Allow"
        Action   = ["cloudfront:ListDistributions", "pricingplanmanager:ListSubscriptions", "wafv2:GetWebACL"]
        Resource = "*"
      },
      {
        Sid      = "SeeTheAccountsRoom"
        Effect   = "Allow"
        Action   = ["lambda:GetAccountSettings"]
        Resource = "*"
      },
    ]
  })
}

locals {
  arena_state = "${local.bucket_arn}/cloud-labs-live/arena/*"

  # What may be read of the arena by those that only look: as of the receiver (live.tf), and the settings of the bucket. Not
  # s3:Get*, which would read the results.
  arena_reads = concat(local.live_aws_reads, [
    "s3:GetAccelerateConfiguration", "s3:GetBucket*", "s3:GetEncryptionConfiguration", "s3:GetLifecycleConfiguration",
    "s3:GetReplicationConfiguration", "s3:ListBucket", "s3:ListTagsForResource",
  ])
}

# Every role of the pipelines, the night's too, may only look at the arena: not change it, delete it, call it, read its secret, its
# items or its results, or hand on its roles. The receiver's denies that reach by no name of its own (live.tf, NoReachAround and
# NoAccountWideLogs) hold for the arena too: these roles carry both.
# By name: site-apart, which names every distribution, leaves cloud-labs' apply out (site.tf).
locals {
  arena_front = [
    aws_cloudfront_distribution.arena.arn,
    "arn:aws:cloudfront::${var.account_id}:origin-access-control/${aws_cloudfront_origin_access_control.arena.id}",
    aws_cloudfront_function.arena.arn,
  ]
}

resource "aws_iam_policy" "arena_apart" {
  name        = "arena-apart"
  path        = local.ci_path
  description = "Keeps every pipeline but the arena's own away from the arena."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "OnlyLookAtTheArena"
        Effect    = "Deny"
        NotAction = concat(local.arena_reads, ["dynamodb:GetItem", "s3:GetObject", "sns:ListSubscriptionsByTopic"])
        Resource  = local.arena_all
      },
      {
        Sid       = "OnlyThePlanReadsAResult"
        Effect    = "Deny"
        Action    = "s3:GetObject"
        Resource  = local.arena_bucket_and_all
        Condition = { ArnNotEquals = { "aws:PrincipalArn" = local.role_arns["cloud-labs/plan"] } }
      },
      {
        Sid       = "OnlyThePlanReadsAnItem"
        Effect    = "Deny"
        Action    = "dynamodb:GetItem"
        Resource  = local.arena_arns.table
        Condition = { ArnNotEquals = { "aws:PrincipalArn" = local.role_arns["cloud-labs/plan"] } }
      },
      {
        Sid       = "OnlyThePlanCountsWhoHearsTheMails"
        Effect    = "Deny"
        Action    = "sns:ListSubscriptionsByTopic"
        Resource  = local.arena_arns.topics
        Condition = { ArnNotEquals = { "aws:PrincipalArn" = local.role_arns["cloud-labs/plan"] } }
      },
      {
        # The distributions, what signs for them and their edge functions (below): the owner's alone.
        Sid       = "OnlyLookAtTheArenasFront"
        Effect    = "Deny"
        NotAction = ["cloudfront:Describe*", "cloudfront:Get*", "cloudfront:List*"]
        Resource  = local.arena_front
      },
      {
        # The flat-rate plans of the distributions: the owner's alone to make, change and end.
        Sid      = "OnlyLookAtThePlans"
        Effect   = "Deny"
        Action   = ["pricingplanmanager:Approve*", "pricingplanmanager:Associate*", "pricingplanmanager:Cancel*", "pricingplanmanager:Create*", "pricingplanmanager:Disassociate*", "pricingplanmanager:Update*"]
        Resource = "*"
      },
      {
        # The web firewalls in front of CloudFront: the owner's alone to make and change.
        Sid       = "OnlyLookAtTheWebFirewalls"
        Effect    = "Deny"
        NotAction = ["wafv2:Get*", "wafv2:List*", "wafv2:Describe*"]
        Resource  = "arn:aws:wafv2:us-east-1:${var.account_id}:global/webacl/*"
      },
      {
        Sid       = "NoOpeningTheArenasSecret"
        Effect    = "Deny"
        Action    = "kms:Decrypt"
        Resource  = "*"
        Condition = { StringLike = { "kms:EncryptionContext:PARAMETER_ARN" = "*:parameter/arena/*" } }
      },
      {
        Sid       = "NoMappingToTheArena"
        Effect    = "Deny"
        Action    = ["lambda:CreateEventSourceMapping", "lambda:UpdateEventSourceMapping"]
        Resource  = "*"
        Condition = { StringLike = { "lambda:FunctionArn" = ["*function:arena-*", "arena-*"] } }
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "arena_apart" {
  for_each = local.identities

  role       = aws_iam_role.ci[each.key].name
  policy_arn = aws_iam_policy.arena_apart.arn
}

# The results, each written once. The bucket is made here and not by the arena's own stack: whoever may write a bucket's rules may
# also take them off, and the deploy is not to be trusted with that.
resource "aws_s3_bucket" "arena_results" {
  bucket        = "arena-results-${random_id.suffix.hex}"
  force_destroy = var.allow_state_deletion
  tags          = { stack = "arena" }

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_public_access_block" "arena_results" {
  bucket = aws_s3_bucket.arena_results.bucket

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "arena_results" {
  bucket = aws_s3_bucket.arena_results.bucket

  versioning_configuration {
    status = "Enabled"
  }
}

locals {
  arena_results_arn = "arn:aws:s3:::arena-results-${random_id.suffix.hex}"
}

# A result can be written where none is, and never over one or away: a write has to say "only if nothing is there" (judge.py does).
# AWS's own form for this, "Enforce conditional writes on Amazon S3 buckets".
resource "aws_s3_bucket_policy" "arena_results" {
  bucket = aws_s3_bucket.arena_results.bucket

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "NoWritingOver"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:PutObject"
        Resource  = "${local.arena_results_arn}/*"
        Condition = {
          Null = { "s3:if-none-match" = "true" }
          Bool = { "s3:ObjectCreationOperation" = "true" }
        }
      },
      {
        Sid       = "NoTakingAway"
        Effect    = "Deny"
        Principal = "*"
        Action    = ["s3:DeleteObject", "s3:DeleteObjectVersion"]
        Resource  = "${local.arena_results_arn}/*"
      },
      {
        Sid       = "OnlyTheTwoThatPublish"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:PutObject"
        Resource  = "${local.arena_results_arn}/*"
        Condition = { ArnNotEquals = { "aws:PrincipalArn" = [local.arena_roles.judge, local.arena_roles.reset] } }
      },
      {
        # As the state's bucket (state.tf), and for the arena's own roles too.
        Sid       = "PipelinesCannotChangeTheBucket"
        Effect    = "Deny"
        Principal = "*"
        NotAction = ["s3:GetBucket*", "s3:GetEncryptionConfiguration", "s3:GetLifecycleConfiguration", "s3:ListBucket"]
        Resource  = local.arena_results_arn
        Condition = { ArnLike = { "aws:PrincipalArn" = concat([local.ci_roles], local.arena_arns.roles) } }
      },
      {
        # An access point has a name of its own, which no deny by the bucket's name would hold.
        Sid       = "NotThroughAnAccessPoint"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [local.arena_results_arn, "${local.arena_results_arn}/*"]
        Condition = { Null = { "s3:DataAccessPointArn" = "false" } }
      },
      {
        Sid       = "TlsOnly"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [local.arena_results_arn, "${local.arena_results_arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.arena_results]
}

# The arena's one public address: a CloudFront distribution in front of the door. It signs what it sends, and the door's address
# answers signed calls only (arena/infra). Made switched off and without a firewall: run.sh gives it both a firewall with a limit by
# address and CloudFront's free plan, after a yes, and only then switches it on. So nothing that costs by the hour is made before
# the plan is certain. The data source reads the door's address, so that it is written down nowhere.
data "aws_lambda_function_url" "arena_door" {
  function_name = "arena-door"
}

resource "aws_cloudfront_origin_access_control" "arena" {
  name                              = "cloud-labs-arena-door"
  description                       = "Only the arena's distribution may call the door"
  origin_access_control_origin_type = "lambda"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_function" "arena" {
  name    = "cloud-labs-site-arena-door"
  comment = "The arena's door: a start from the site's pages, or one round by its ticket."
  runtime = "cloudfront-js-2.0"
  code    = file("${path.module}/arena-door.js")
  publish = true
}

resource "aws_cloudfront_distribution" "arena" {
  enabled         = false
  comment         = "cloud-labs arena door"
  http_version    = "http2and3"
  is_ipv6_enabled = false # A limit by address is to count one address a visitor: a single IPv6 line has countless ones.
  tags            = { stack = "arena" }

  origin {
    origin_id                = "door"
    domain_name              = replace(replace(data.aws_lambda_function_url.arena_door.function_url, "https://", ""), "/", "")
    origin_access_control_id = aws_cloudfront_origin_access_control.arena.id

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  # The free plan allows only the policies that AWS provides.
  default_cache_behavior {
    target_origin_id           = "door"
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad" # CachingDisabled
    origin_request_policy_id   = "b689b0a8-53d0-40ab-baf2-68738e2966ac" # AllViewerExceptHostHeader: everything of the visitor's but the host
    response_headers_policy_id = "e61eb60c-9c35-4d20-a928-2b84e02af89c" # CORS-and-SecurityHeadersPolicy: also on AWS's own refusals, so that the page can read them

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.arena.arn
    }
  }

  # Nothing is kept longer than a second: a refusal by the firewall or by AWS, and the answer to a name that no round has.
  dynamic "custom_error_response" {
    for_each = [403, 404, 429, 500, 502, 503, 504]
    content {
      error_code            = custom_error_response.value
      error_caching_min_ttl = 1
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }

  lifecycle {
    # run.sh switches it on and gives it its firewall.
    ignore_changes = [enabled, web_acl_id]
  }
}

# The two rights that CloudFront needs to call a function's signed address, for this one distribution. Given here, by the owner,
# so that no pipeline has to be able to give them.
resource "aws_lambda_permission" "arena_door" {
  statement_id           = "arena-door-address"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = "arena-door"
  principal              = "cloudfront.amazonaws.com"
  source_arn             = aws_cloudfront_distribution.arena.arn
  function_url_auth_type = "AWS_IAM"
}

resource "aws_lambda_permission" "arena_door_through" {
  statement_id  = "arena-door-through-address"
  action        = "lambda:InvokeFunction"
  function_name = "arena-door"
  principal     = "cloudfront.amazonaws.com"
  source_arn    = aws_cloudfront_distribution.arena.arn
}

# The stop's mails, as live.tf: the owner subscribes by hand, so that no address is in this repo or its state.
resource "aws_sns_topic" "arena_mail" {
  name = "arena-mail"
}

resource "aws_sns_topic_policy" "arena_mail" {
  arn = aws_sns_topic.arena_mail.arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "BudgetsMayTell"
        Effect    = "Allow"
        Principal = { Service = "budgets.amazonaws.com" }
        Action    = "SNS:Publish"
        Resource  = aws_sns_topic.arena_mail.arn
        Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } }
      },
      {
        Sid       = "TheStopsFailureMayTell"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "SNS:Publish"
        Resource  = aws_sns_topic.arena_mail.arn
        Condition = { ArnEquals = { "aws:SourceArn" = "arn:aws:events:${local.live_aws}:rule/arena-stop-failed" } }
      },
      {
        Sid       = "TheArenasAlarmsMayTell"
        Effect    = "Allow"
        Principal = { Service = "cloudwatch.amazonaws.com" }
        Action    = "SNS:Publish"
        Resource  = aws_sns_topic.arena_mail.arn
        Condition = { ArnLike = { "aws:SourceArn" = "arn:aws:cloudwatch:${local.live_aws}:alarm:arena-*" } }
      },
    ]
  })
}

# The second net, after the automatic stop. About 3.50 USD a month is expected and about 7.80 is the most (arena/README.md): so 8,
# which mails at 4 spent, and when the month's forecast is above 8. It counts once the tag stack is turned on for costs.
resource "aws_budgets_budget" "arena" {
  name         = "arena-monthly"
  budget_type  = "COST"
  limit_amount = "8"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = ["user:stack$arena"]
  }

  notification {
    comparison_operator       = "GREATER_THAN"
    threshold                 = 50
    threshold_type            = "PERCENTAGE"
    notification_type         = "ACTUAL"
    subscriber_sns_topic_arns = [aws_sns_topic.arena_mail.arn]
  }

  notification {
    comparison_operator       = "GREATER_THAN"
    threshold                 = 100
    threshold_type            = "PERCENTAGE"
    notification_type         = "FORECASTED"
    subscriber_sns_topic_arns = [aws_sns_topic.arena_mail.arn]
  }

  depends_on = [aws_sns_topic_policy.arena_mail]
}
