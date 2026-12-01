# The automatic stop. AWS bills every call of the function, and a public address has no limit per caller; costs reach AWS hours
# late. So more than stop_after_requests_in_5_minutes or stop_after_requests_in_a_day calls (live-aws.json) start, through
# EventBridge, a runbook of AWS's own Automation that sets the function's concurrency to 0: the address then answers 429 and
# nothing more runs. No code of ours does it. The owners get a mail through the topic that the bootstrap made. On again only by
# the workflow live-aws, with the owner's approval: start, or any deploy.

locals {
  limits = length(local.function) == 0 ? {} : {
    five-minutes = { period = 300, most = local.live.stop_after_requests_in_5_minutes }
    day          = { period = 86400, most = local.live.stop_after_requests_in_a_day }
  }
  mail = "arn:aws:sns:${local.arn}:live-aws-mail"
}

resource "aws_cloudwatch_metric_alarm" "requests" {
  for_each = local.limits

  alarm_name          = "live-requests-${each.key}"
  alarm_description   = "Too many calls of the receiver: its concurrency is set to 0."
  namespace           = "AWS/Lambda"
  metric_name         = "Invocations"
  dimensions          = { FunctionName = "live-receiver" }
  statistic           = "Sum"
  period              = each.value.period
  evaluation_periods  = 1
  threshold           = each.value.most
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [local.mail]
}

# Not a stop, a mail: the function fails, for example because it cannot reach its table or its secret.
resource "aws_cloudwatch_metric_alarm" "errors" {
  for_each = local.function

  alarm_name          = "live-errors"
  alarm_description   = "The receiver fails: it may not reach its table or its secret."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = "live-receiver" }
  statistic           = "Sum"
  period              = 900
  evaluation_periods  = 1
  threshold           = 2
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [local.mail]
}

# The runbook: one call, PutFunctionConcurrency to 0, and nothing else.
resource "aws_ssm_document" "stop" {
  for_each = local.function

  name            = "live-stop"
  document_type   = "Automation"
  document_format = "JSON"

  content = jsonencode({
    schemaVersion = "0.3"
    description   = "Takes the live feed's receiver off: its concurrency to 0."
    assumeRole    = "{{ AutomationAssumeRole }}"
    parameters    = { AutomationAssumeRole = { type = "String" } }
    mainSteps = [{
      name   = "off"
      action = "aws:executeAwsApi"
      inputs = { Service = "lambda", Api = "PutFunctionConcurrency", FunctionName = "live-receiver", ReservedConcurrentExecutions = 0 }
    }]
  })
}

# What the runbook acts as: it may set this function's concurrency, and nothing else.
resource "aws_iam_role" "stop" {
  for_each = local.function

  name                 = "live-stop"
  path                 = "/workload/"
  permissions_boundary = local.boundary

  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ssm.amazonaws.com" }, Action = "sts:AssumeRole", Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } } }]
  })
}

resource "aws_iam_role_policy" "stop" {
  for_each = local.function

  name = "live-stop"
  role = aws_iam_role.stop[each.key].id

  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Sid = "OnlyItsConcurrency", Effect = "Allow", Action = ["lambda:PutFunctionConcurrency"], Resource = aws_lambda_function.live[each.key].arn }]
  })
}

# What EventBridge acts as to start the runbook: start it, and hand it its role, nothing else.
resource "aws_iam_role" "start_stop" {
  for_each = local.function

  name                 = "live-start-stop"
  path                 = "/workload/"
  permissions_boundary = local.boundary

  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "events.amazonaws.com" }, Action = "sts:AssumeRole", Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } } }]
  })
}

resource "aws_iam_role_policy" "start_stop" {
  for_each = local.function

  name = "live-start-stop"
  role = aws_iam_role.start_stop[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "StartTheRunbook", Effect = "Allow", Action = ["ssm:StartAutomationExecution"], Resource = "arn:aws:ssm:${local.arn}:automation-definition/live-stop:*" },
      { Sid = "HandItItsRole", Effect = "Allow", Action = ["iam:PassRole"], Resource = aws_iam_role.stop[each.key].arn, Condition = { StringEquals = { "iam:PassedToService" = "ssm.amazonaws.com" } } },
    ]
  })
}

resource "aws_cloudwatch_event_rule" "stop" {
  for_each = local.function

  name        = "live-stop"
  description = "An alarm of too many calls of the receiver starts the runbook that takes it off."

  event_pattern = jsonencode({
    source        = ["aws.cloudwatch"]
    "detail-type" = ["CloudWatch Alarm State Change"]
    resources     = [for alarm in aws_cloudwatch_metric_alarm.requests : alarm.arn]
    detail        = { state = { value = ["ALARM"] } }
  })
}

resource "aws_cloudwatch_event_target" "stop" {
  for_each = local.function

  rule     = aws_cloudwatch_event_rule.stop[each.key].name
  arn      = "arn:aws:ssm:${local.arn}:automation-definition/${aws_ssm_document.stop[each.key].name}:$DEFAULT"
  role_arn = aws_iam_role.start_stop[each.key].arn
  input    = jsonencode({ AutomationAssumeRole = [aws_iam_role.stop[each.key].arn] })
}
