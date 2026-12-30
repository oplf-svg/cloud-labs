# The automatic stop, as in live-aws: AWS bills every call, a public address has no limit per caller, and costs reach AWS hours late.
# More calls of the door or the receiver than arena.json allows, in five minutes or in a day, start a runbook of AWS's own
# Automation. The owners get a mail through the topic that the bootstrap made. On again only by the workflow of the arena, with the
# owner's approval: start, or any deploy.
#
# A stop has to win against the parts that may set the receiver's copies: the healer and the reset, which give them back, and the
# round, which holds the same right. So the runbook takes their copies first. That does not end a copy that runs already (the
# round for up to 200 seconds, the healer for up to 140, the reset for up to 170), so after 210 seconds, when all are gone and
# none can start, it sets the receiver to 0 once more. deploy.py's stop does the same, in the same order.

locals {
  limits = {
    door-five-minutes   = { function = "arena-door", period = 300, most = local.arena.stop_door_in_5_minutes }
    door-a-day          = { function = "arena-door", period = 86400, most = local.arena.stop_door_in_a_day }
    target-five-minutes = { function = "arena-target", period = 300, most = local.arena.stop_target_in_5_minutes }
    target-a-day        = { function = "arena-target", period = 86400, most = local.arena.stop_target_in_a_day }
  }
  mail = "arn:aws:sns:${local.arn}:arena-mail"

  # Those that may set the receiver's copies first, the receiver last. The judge changes nothing of the receiver, so it is left.
  stopped = ["reset", "healer", "round", "door", "target"]
  off = [for name in local.stopped : {
    name   = "off_${name}"
    action = "aws:executeAwsApi"
    # One that fails is tried three times. It does not keep the others on, and the run still ends as failed, which mails.
    maxAttempts = 3
    onFailure   = "Continue"
    isCritical  = true
    inputs      = { Service = "lambda", Api = "PutFunctionConcurrency", FunctionName = "arena-${name}", ReservedConcurrentExecutions = 0 }
  }]
}

resource "aws_cloudwatch_metric_alarm" "requests" {
  for_each = { for key, limit in local.limits : key => limit if local.there }

  alarm_name          = "arena-requests-${each.key}"
  alarm_description   = "Too many calls of ${each.value.function}: the stop of the arena was started. If no mail says that it failed, it is off."
  namespace           = "AWS/Lambda"
  metric_name         = "Invocations"
  dimensions          = { FunctionName = each.value.function }
  statistic           = "Sum"
  period              = each.value.period
  evaluation_periods  = 1
  threshold           = each.value.most
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [local.mail]
}

resource "aws_ssm_document" "stop" {
  for_each = local.one

  name            = "arena-stop"
  document_type   = "Automation"
  document_format = "JSON"

  content = jsonencode({
    schemaVersion = "0.3"
    description   = "Takes the arena off: no copy for any part that could run it or bring it back."
    assumeRole    = "{{ AutomationAssumeRole }}"
    parameters    = { AutomationAssumeRole = { type = "String" } }
    mainSteps = concat(local.off, [
      {
        name       = "wait_for_those_that_run"
        action     = "aws:sleep"
        onFailure  = "Continue"
        isCritical = true
        inputs     = { Duration = "PT3M30S" }
      },
      {
        name        = "off_target_again"
        action      = "aws:executeAwsApi"
        maxAttempts = 3
        isCritical  = true
        inputs      = { Service = "lambda", Api = "PutFunctionConcurrency", FunctionName = "arena-target", ReservedConcurrentExecutions = 0 }
      },
    ])
  })
}

resource "aws_cloudwatch_event_rule" "stop" {
  for_each = local.one

  name        = "arena-stop"
  description = "An alarm of too many calls starts the runbook that takes the arena off."

  event_pattern = jsonencode({
    source        = ["aws.cloudwatch"]
    "detail-type" = ["CloudWatch Alarm State Change"]
    resources     = [for alarm in aws_cloudwatch_metric_alarm.requests : alarm.arn]
    detail        = { state = { value = ["ALARM"] } }
  })
}

resource "aws_cloudwatch_event_target" "stop" {
  for_each = local.one

  rule     = aws_cloudwatch_event_rule.stop[each.key].name
  arn      = "arn:aws:ssm:${local.arn}:automation-definition/${aws_ssm_document.stop[each.key].name}:$DEFAULT"
  role_arn = "${local.role}start-stop"
  input    = jsonencode({ AutomationAssumeRole = ["${local.role}stop"] })

  # A start that keeps failing counts as failed within ten minutes, and arena-stop-not-started mails.
  retry_policy {
    maximum_event_age_in_seconds = 600
    maximum_retry_attempts       = 5
  }
}

# A stop that did not stop must not be silent.
resource "aws_cloudwatch_metric_alarm" "stop_failed" {
  for_each = local.one

  alarm_name          = "arena-stop-not-started"
  alarm_description   = "EventBridge could not start the stop of the arena: it is NOT off. Run the arena's workflow, step stop."
  namespace           = "AWS/Events"
  metric_name         = "FailedInvocations"
  dimensions          = { RuleName = aws_cloudwatch_event_rule.stop[each.key].name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [local.mail]
}

resource "aws_cloudwatch_event_rule" "stop_failed" {
  for_each = local.one

  name        = "arena-stop-failed"
  description = "The runbook that takes the arena off did not end well: it may NOT be off."

  event_pattern = jsonencode({
    source        = ["aws.ssm"]
    "detail-type" = ["EC2 Automation Execution Status-change Notification"]
    detail        = { Definition = [aws_ssm_document.stop[each.key].name], Status = ["Failed", "TimedOut", "Cancelled"] }
  })
}

# The topic has to let this rule publish: the bootstrap's.
resource "aws_cloudwatch_event_target" "stop_failed" {
  for_each = local.one

  rule = aws_cloudwatch_event_rule.stop_failed[each.key].name
  arn  = local.mail
}

# An arena that stays stuck must not be silent either: nobody can start a round, and nothing else says so. The reset ends in an error
# when its try went wrong, and tries again after five minutes. One error is not mailed, because the next try may put it right. Two in
# half an hour are, and so is a reset that dies twice. A shorter window would lose sight of an error between two slow tries, and mail
# again each time. It cannot see a reset or a round that is never started, a deploy that died and holds the arena for an hour, or a
# door that is broken.
resource "aws_cloudwatch_metric_alarm" "stuck" {
  for_each = local.one

  alarm_name          = "arena-stuck"
  alarm_description   = "arena-reset failed twice in half an hour. Probably nobody can start a round of the arena. It goes on trying: see its logs."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = "arena-reset" }
  statistic           = "Sum"
  period              = 1800
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [local.mail]
}
