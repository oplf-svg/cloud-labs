# Against a stand-in for AWS. Nothing real is called. The function's zip is a stand-in of a few bytes.
mock_provider "aws" {}

override_resource {
  target = aws_dynamodb_table.live
  values = { arn = "arn:aws:dynamodb:eu-west-2:111122223333:table/live" }
}

override_resource {
  target = aws_cloudwatch_log_group.live
  values = { arn = "arn:aws:logs:eu-west-2:111122223333:log-group:/aws/lambda/live-receiver" }
}

override_resource {
  target = aws_lambda_function.live
  values = { arn = "arn:aws:lambda:eu-west-2:111122223333:function:live-receiver", function_name = "live-receiver", version = "7" }
}

override_resource {
  target = aws_lambda_function_url.alias
  values = { function_url = "https://pointer.lambda-url.eu-west-2.on.aws/" }
}

override_resource {
  target = aws_cloudwatch_metric_alarm.requests
  values = { arn = "arn:aws:cloudwatch:eu-west-2:111122223333:alarm:live-requests" }
}

variables {
  account_id = "111122223333"
  # The runs' own settings, never the repo's live file, which names the image and then on from release day.
  settings_file = "samples/no-image.json"
}

run "before_there_is_an_image" {
  command = apply

  assert {
    condition = (
      length(aws_lambda_function.live) + length(aws_lambda_alias.live) + length(aws_lambda_function_url.alias) + length(aws_lambda_permission.alias_url) + length(aws_lambda_permission.alias_through_url)
      + length(aws_cloudwatch_metric_alarm.requests) + length(aws_cloudwatch_metric_alarm.errors) + length(aws_cloudwatch_metric_alarm.refused_all) + length(aws_cloudwatch_metric_alarm.refused_many) + length(aws_ssm_document.stop) + length(aws_cloudwatch_event_rule.stop)
    ) == 0
    error_message = "Without an image there is no function, and nothing to stop."
  }

  assert {
    condition     = output.address == null
    error_message = "There is no address before there is a function."
  }
}

run "the_table_is_free_and_kept" {
  command = plan

  assert {
    condition = (
      aws_dynamodb_table.live.name == "live" && aws_dynamodb_table.live.billing_mode == "PROVISIONED"
      && aws_dynamodb_table.live.read_capacity + one(aws_dynamodb_table.live.global_secondary_index).read_capacity <= 25
      && aws_dynamodb_table.live.write_capacity + one(aws_dynamodb_table.live.global_secondary_index).write_capacity <= 25
      && aws_dynamodb_table.live.deletion_protection_enabled == true
      && alltrue([for t in aws_dynamodb_table.live.ttl : !t.enabled])
      && one(aws_dynamodb_table.live.global_secondary_index).projection_type == "ALL"
      && one(aws_dynamodb_table.live.global_secondary_index).name == "newest"
      && [for k in one(aws_dynamodb_table.live.global_secondary_index).key_schema : [k.attribute_name, k.key_type]] == [["shown_pk", "HASH"], ["shown_sk", "RANGE"]]
    )
    error_message = "Provisioned within AWS's free 25 write and 25 read units, deliveries expiring, deletion protection on."
  }

  assert {
    condition     = aws_cloudwatch_log_group.live.name == "/aws/lambda/live-receiver" && aws_cloudwatch_log_group.live.retention_in_days == 30
    error_message = "The function's logs, kept 30 days."
  }
}

run "with_an_image" {
  command = apply

  variables {
    settings_file = "samples/with-image.json"
    package       = "samples/function.zip"
  }

  assert {
    condition = (
      aws_lambda_function.live["one"].function_name == "live-receiver"
      && aws_lambda_function.live["one"].runtime == "dotnet10" && aws_lambda_function.live["one"].architectures == tolist(["arm64"])
      && aws_lambda_function.live["one"].handler == "Platform.Lambda::Platform.Lambda.Entry::HandleAsync"
      && one(aws_lambda_function.live["one"].logging_config).log_format == "JSON"
      && one(aws_lambda_function.live["one"].logging_config).system_log_level == "WARN"
      && aws_lambda_function.live["one"].memory_size == 256 && aws_lambda_function.live["one"].timeout == 10
      && aws_lambda_function.live["one"].reserved_concurrent_executions == 5
      && aws_lambda_function.live["one"].source_code_hash == filebase64sha256("samples/function.zip")
    )
    error_message = "webhook-platform's function from its zip, .NET 10 on arm64, 256 MB, 10 s, at most 5 at once."
  }

  assert {
    condition = one(aws_lambda_function.live["one"].environment).variables == tomap({
      PLATFORM_LIVE_TABLE              = "live"
      PLATFORM_GITHUB_FEED             = "github-cloud-labs"
      PLATFORM_GITHUB_SECRET_PARAMETER = "/live-receiver/github-secret"
      PLATFORM_LIVE_REPOSITORY         = "oplf-svg/cloud-labs"
      PLATFORM_LIVE_ORIGINS            = "https://d1uid3ba1puocj.cloudfront.net,https://oplf.dev,https://aws.oplf.dev"
    })
    error_message = "The function gets the settings that it reads, the secret only by its parameter's name, and only the AWS copy, under both its names, and the front door may read /live.json."
  }

  assert {
    condition = (
      aws_lambda_function.live["one"].publish == true
      && aws_lambda_alias.live["one"].name == "live" && aws_lambda_alias.live["one"].function_name == "live-receiver"
      && aws_lambda_alias.live["one"].function_version == "7" && length(aws_lambda_alias.live["one"].routing_config) == 0
    )
    error_message = "Each deploy publishes a version, and one pointer stands on it for every call."
  }

  assert {
    condition = (
      aws_lambda_function_url.alias["one"].qualifier == "live" && aws_lambda_function_url.alias["one"].authorization_type == "NONE" && length(aws_lambda_function_url.alias["one"].cors) == 0
      && [for p in [aws_lambda_permission.alias_url["one"], aws_lambda_permission.alias_through_url["one"]] : [p.qualifier, p.principal, p.action]] == [["live", "*", "lambda:InvokeFunctionUrl"], ["live", "*", "lambda:InvokeFunction"]]
      && aws_lambda_permission.alias_url["one"].function_url_auth_type == "NONE" && aws_lambda_permission.alias_through_url["one"].invoked_via_function_url == true
      && output.address == "https://pointer.lambda-url.eu-west-2.on.aws/"
    )
    error_message = "One public address, the pointer's: without AWS's sign-in and without CORS of its own (the function sets it), callable only through the address, and that is the address the deploy says."
  }

  assert {
    condition     = aws_lambda_function.live["one"].role == "arn:aws:iam::111122223333:role/workload/live-receiver"
    error_message = "The function acts as its role, which the bootstrap makes with its rights: its table, its index, its one secret and its logs."
  }
}

run "made_switched_off" {
  command = plan

  variables {
    settings_file = "samples/first-start.json"
    package       = "samples/function.zip"
  }

  assert {
    condition     = aws_lambda_function.live["one"].reserved_concurrent_executions == 0
    error_message = "The function is made switched off, so that its secret is there before it answers."
  }
}

run "the_automatic_stop" {
  command = apply

  variables {
    settings_file = "samples/with-image.json"
    package       = "samples/function.zip"
  }

  assert {
    condition = (
      [for key in ["five-minutes", "day"] : [aws_cloudwatch_metric_alarm.requests[key].period, aws_cloudwatch_metric_alarm.requests[key].threshold]] == [[300, 50000], [86400, 300000]]
      && alltrue([for a in aws_cloudwatch_metric_alarm.requests : a.metric_name == "Invocations" && a.statistic == "Sum" && a.dimensions == tomap({ FunctionName = "live-receiver" }) && a.alarm_actions == toset(["arn:aws:sns:eu-west-2:111122223333:live-aws-mail"])])
    )
    error_message = "More calls than live-aws.json allows in five minutes or in a day fire an alarm, which also mails the owners."
  }

  assert {
    condition = (
      jsondecode(aws_cloudwatch_event_rule.stop["one"].event_pattern).detail == { state = { value = ["ALARM"] } }
      && jsondecode(aws_cloudwatch_event_rule.stop["one"].event_pattern)["detail-type"] == ["CloudWatch Alarm State Change"]
      && aws_cloudwatch_event_target.stop["one"].arn == "arn:aws:ssm:eu-west-2:111122223333:automation-definition/live-stop:$DEFAULT"
      && jsondecode(aws_cloudwatch_event_target.stop["one"].input) == { AutomationAssumeRole = ["arn:aws:iam::111122223333:role/workload/live-stop"] }
    )
    error_message = "The alarm starts the runbook through EventBridge, which hands it the role of the stop."
  }

  assert {
    condition = (
      one(jsondecode(aws_ssm_document.stop["one"].content).mainSteps).inputs == { Service = "lambda", Api = "PutFunctionConcurrency", FunctionName = "live-receiver", ReservedConcurrentExecutions = 0 }
      && length(jsondecode(aws_ssm_document.stop["one"].content).mainSteps) == 1
      && aws_cloudwatch_event_target.stop["one"].role_arn == "arn:aws:iam::111122223333:role/workload/live-start-stop"
    )
    error_message = "The runbook only sets the function's concurrency to 0; EventBridge starts it as its role (both roles are the bootstrap's)."
  }

  # A stop that did not stop is told, never silent.
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.stop_failed["one"].namespace == "AWS/Events" && aws_cloudwatch_metric_alarm.stop_failed["one"].metric_name == "FailedInvocations"
      && aws_cloudwatch_metric_alarm.stop_failed["one"].dimensions == tomap({ RuleName = "live-stop" })
      && aws_cloudwatch_metric_alarm.stop_failed["one"].threshold == 0 && aws_cloudwatch_metric_alarm.stop_failed["one"].period == 300
      && aws_cloudwatch_metric_alarm.stop_failed["one"].alarm_actions == toset(["arn:aws:sns:eu-west-2:111122223333:live-aws-mail"])
      && jsondecode(aws_cloudwatch_event_rule.stop_failed["one"].event_pattern) == {
        source        = ["aws.ssm"]
        "detail-type" = ["EC2 Automation Execution Status-change Notification"]
        detail        = { Definition = ["live-stop"], Status = ["Failed", "TimedOut", "Cancelled"] }
      }
      && aws_cloudwatch_event_target.stop_failed["one"].arn == "arn:aws:sns:eu-west-2:111122223333:live-aws-mail"
      && aws_cloudwatch_event_rule.stop_failed["one"].name == "live-stop-failed"
      && one(aws_cloudwatch_event_target.stop["one"].retry_policy).maximum_event_age_in_seconds <= 600
      && one(aws_cloudwatch_event_target.stop["one"].retry_policy).maximum_retry_attempts >= 1
      && !strcontains(aws_cloudwatch_metric_alarm.requests["day"].alarm_description, "is set to 0")
    )
    error_message = "If EventBridge cannot start the stop, or the runbook fails, the owners get a mail; the alarm's own mail does not claim it is off."
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.errors["one"].namespace == "AWS/Lambda" && aws_cloudwatch_metric_alarm.errors["one"].metric_name == "Url5xxCount"
      && aws_cloudwatch_metric_alarm.errors["one"].dimensions == tomap({ FunctionName = "live-receiver" }) && aws_cloudwatch_metric_alarm.errors["one"].statistic == "Sum"
      && aws_cloudwatch_metric_alarm.errors["one"].period == 900 && aws_cloudwatch_metric_alarm.errors["one"].evaluation_periods == 1
      && aws_cloudwatch_metric_alarm.errors["one"].threshold == 2 && aws_cloudwatch_metric_alarm.errors["one"].comparison_operator == "GreaterThanThreshold"
      && aws_cloudwatch_metric_alarm.errors["one"].treat_missing_data == "notBreaching"
      && aws_cloudwatch_metric_alarm.errors["one"].alarm_actions == toset(["arn:aws:sns:eu-west-2:111122223333:live-aws-mail"])
    )
    error_message = "More than two answers of 5xx in 15 minutes mail the owners, and stop nothing: a store that fails is answered with 503, which is no error of the function."
  }
}

run "the_rehearsal" {
  command = plan

  variables {
    settings_file = "samples/rehearsal.json"
    package       = "samples/function.zip"
  }

  assert {
    condition     = aws_cloudwatch_metric_alarm.requests["five-minutes"].threshold == 1
    error_message = "For the rehearsal one call is enough."
  }
}

# One more setting makes a new version with the same program, and nothing else.
run "the_rehearsal_of_the_undo" {
  command = plan

  variables {
    settings_file = "samples/rehearsal-of-the-undo.json"
    package       = "samples/function.zip"
  }

  assert {
    condition = one(aws_lambda_function.live["one"].environment).variables == tomap({
      PLATFORM_LIVE_TABLE              = "live"
      PLATFORM_GITHUB_FEED             = "github-cloud-labs"
      PLATFORM_GITHUB_SECRET_PARAMETER = "/live-receiver/github-secret"
      PLATFORM_LIVE_REPOSITORY         = "oplf-svg/cloud-labs"
      PLATFORM_LIVE_ORIGINS            = "https://d1uid3ba1puocj.cloudfront.net,https://oplf.dev,https://aws.oplf.dev"
      REHEARSAL                        = "1"
    })
    error_message = "A rehearsal adds its number to the function's settings, and changes none of them."
  }
}

run "refuses_another_kind_of_id" {
  command         = plan
  expect_failures = [var.account_id]

  variables {
    account_id = "my account"
  }
}
