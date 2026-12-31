# The automatic stop. AWS bills every call of the function, and a public address has no limit per caller; costs reach AWS hours
# late. So more than stop_after_requests_in_5_minutes or stop_after_requests_in_a_day calls (live-aws.json) start, through
# EventBridge, a runbook of AWS's own Automation that sets the function's concurrency to 0: the address then answers 429 and
# nothing more runs. No code of ours does it. The owners get a mail through the topic that the bootstrap made. On again by the
# workflow live-aws, started by hand (step start or deploy), or, while the variable RESTART is on, by itself once it is quiet
# (the workflow live-aws-restart).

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
  alarm_description   = "Too many calls of the receiver: the stop was started. If no mail says that it failed, its concurrency is 0."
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

# Not a stop, a mail: the address answers 5xx, for example because the function cannot reach its table or its secret. It catches
# that and answers 503, so Lambda's own metric Errors does not count it. A 429 (off, or too busy) is not a 5xx.
resource "aws_cloudwatch_metric_alarm" "errors" {
  for_each = local.function

  alarm_name          = "live-errors"
  alarm_description   = "The receiver answers 5xx: it may not reach its table or its secret."
  namespace           = "AWS/Lambda"
  metric_name         = "Url5xxCount"
  dimensions          = { FunctionName = "live-receiver" }
  statistic           = "Sum"
  period              = 900
  evaluation_periods  = 1
  threshold           = 2
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [local.mail]
}

# Not a stop, mails: calls turned away (4xx) below the stop's limits. They only mail: the rule that starts the stop listens to
# aws_cloudwatch_metric_alarm.requests alone, and neither alarm mails when it is over. Two cases.
#
# The first one is what a wrong secret looks like: a call turned away in twelve hours in which not one write was made to the
# table, which only a delivery with a right signature makes, so no stranger can set it off or hide it while events arrive. The
# scheduled workflows are due every four hours and often late, so a real event is likely in twelve, not certain. A receiver that is off, stopped or too busy
# answers 429, which counts as 4xx: the function's throttles are taken off. SUM takes a missing number for 0.
# One period and any call at all, on purpose: it turns to ALARM only when a call arrives, or the last write leaves, and a call
# keeps it there for twelve hours. So without events an attacker gets at most one mail in twelve hours, 14 a week, whatever the
# timing. Several shorter periods, or more than one call, let timed calls turn it over and over (175 mails in a week were found).
# The price: a flood that the cost stop then ends can be told by it once, when the last real event is twelve hours old.
resource "aws_cloudwatch_metric_alarm" "refused_all" {
  for_each = local.function

  alarm_name          = "live-refused-all"
  alarm_description   = "Please look today: in twelve hours calls were turned away and none was stored. On a quiet day one call of a stranger is enough for this mail. Look at the webhook's recent deliveries in GitHub: refused there means a wrong secret. After a cost stop it may only be the flood before it. Calls answered 429 (off or too busy) are not counted. This alarm stops nothing."
  evaluation_periods  = 1
  datapoints_to_alarm = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [local.mail]

  metric_query {
    id          = "urgent"
    expression  = "IF(SUM([refused, throttled * -1]) > 0 AND SUM([stored, refused * 0]) < 1, 1, 0)"
    label       = "turned away and nothing stored"
    return_data = true
  }

  metric_query {
    id = "refused"

    metric {
      namespace   = "AWS/Lambda"
      metric_name = "Url4xxCount"
      dimensions  = { FunctionName = "live-receiver" }
      stat        = "Sum"
      period      = 43200
    }
  }

  metric_query {
    id = "throttled"

    metric {
      namespace   = "AWS/Lambda"
      metric_name = "Throttles"
      dimensions  = { FunctionName = "live-receiver" }
      stat        = "Sum"
      period      = 43200
    }
  }

  metric_query {
    id = "stored"

    metric {
      namespace   = "AWS/DynamoDB"
      metric_name = "ConsumedWriteCapacityUnits"
      dimensions  = { TableName = "live" }
      stat        = "Sum"
      period      = 43200
    }
  }
}

# Strangers knock. A minute with many, held for a day: it can turn to ALARM, and so mail, once a day at most, whatever is sent.
resource "aws_cloudwatch_metric_alarm" "refused_many" {
  for_each = local.function

  alarm_name          = "live-refused-many"
  alarm_description   = "No hurry: many calls of the receiver were turned away in one minute (also while it is off). At most one mail a day. This alarm stops nothing."
  namespace           = "AWS/Lambda"
  metric_name         = "Url4xxCount"
  dimensions          = { FunctionName = "live-receiver" }
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1440
  datapoints_to_alarm = 1
  threshold           = 10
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
  role_arn = local.roles.start_stop
  input    = jsonencode({ AutomationAssumeRole = [local.roles.stop] })

  # Not a day of quiet retries: a start that keeps failing counts as failed within ten minutes, and live-stop-not-started mails.
  retry_policy {
    maximum_event_age_in_seconds = 600
    maximum_retry_attempts       = 5
  }
}

# A stop that did not stop must not be silent: the alarm's mail alone would say that it was started. EventBridge could not start
# the runbook (for example, it may not take its role), or the runbook did not end well. Both mail the owners.
resource "aws_cloudwatch_metric_alarm" "stop_failed" {
  for_each = local.function

  alarm_name          = "live-stop-not-started"
  alarm_description   = "EventBridge could not start the stop of the receiver: it is NOT off. Run the workflow live-aws, step stop."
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
  for_each = local.function

  name        = "live-stop-failed"
  description = "The runbook that takes the receiver off did not end well: it may NOT be off."

  event_pattern = jsonencode({
    source        = ["aws.ssm"]
    "detail-type" = ["EC2 Automation Execution Status-change Notification"]
    detail        = { Definition = [aws_ssm_document.stop[each.key].name], Status = ["Failed", "TimedOut", "Cancelled"] }
  })
}

# The topic lets this rule publish (bootstrap/aws/live.tf).
resource "aws_cloudwatch_event_target" "stop_failed" {
  for_each = local.function

  rule = aws_cloudwatch_event_rule.stop_failed[each.key].name
  arn  = local.mail
}
