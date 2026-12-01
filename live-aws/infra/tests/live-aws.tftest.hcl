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
  target = aws_iam_role.function
  values = { arn = "arn:aws:iam::111122223333:role/workload/live-receiver" }
}

override_resource {
  target = aws_lambda_function.live
  values = { arn = "arn:aws:lambda:eu-west-2:111122223333:function:live-receiver", function_name = "live-receiver" }
}

override_resource {
  target = aws_lambda_function_url.live
  values = { function_url = "https://example.lambda-url.eu-west-2.on.aws/" }
}

override_resource {
  target = aws_iam_role.stop
  values = { arn = "arn:aws:iam::111122223333:role/workload/live-stop" }
}

override_resource {
  target = aws_iam_role.start_stop
  values = { arn = "arn:aws:iam::111122223333:role/workload/live-start-stop" }
}

override_resource {
  target = aws_cloudwatch_metric_alarm.requests
  values = { arn = "arn:aws:cloudwatch:eu-west-2:111122223333:alarm:live-requests" }
}

variables {
  account_id = "111122223333"
}

run "before_there_is_an_image" {
  command = apply

  assert {
    condition = (
      length(aws_lambda_function.live) + length(aws_lambda_function_url.live) + length(aws_lambda_permission.url) + length(aws_lambda_permission.through_url)
      + length(aws_cloudwatch_metric_alarm.requests) + length(aws_cloudwatch_metric_alarm.errors) + length(aws_ssm_document.stop) + length(aws_cloudwatch_event_rule.stop)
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
    condition     = aws_cloudwatch_log_group.live.name == "/aws/lambda/live-receiver" && aws_cloudwatch_log_group.live.retention_in_days == 7
    error_message = "The function's logs, kept 7 days."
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
      PLATFORM_LIVE_ORIGINS            = "https://d1uid3ba1puocj.cloudfront.net"
    })
    error_message = "The function gets the settings that it reads, the secret only by its parameter's name, and only the AWS site may read /live.json."
  }

  assert {
    condition = (
      aws_lambda_function_url.live["one"].authorization_type == "NONE" && length(aws_lambda_function_url.live["one"].cors) == 0
      && aws_lambda_permission.url["one"].action == "lambda:InvokeFunctionUrl" && aws_lambda_permission.url["one"].function_url_auth_type == "NONE"
      && aws_lambda_permission.through_url["one"].action == "lambda:InvokeFunction" && aws_lambda_permission.through_url["one"].invoked_via_function_url == true
      && output.address == "https://example.lambda-url.eu-west-2.on.aws/"
    )
    error_message = "A public address without AWS's sign-in and without CORS of its own (the function sets it), callable only through the address."
  }

  assert {
    condition = (
      aws_iam_role.function.path == "/workload/" && aws_iam_role.function.permissions_boundary == "arn:aws:iam::111122223333:policy/github-actions/workload-boundary"
      && jsonencode({ for s in jsondecode(aws_iam_role_policy.function.policy).Statement : s.Sid => [sort(s.Action), s.Resource] }) == jsonencode({
        ItsTable      = [["dynamodb:ConditionCheckItem", "dynamodb:PutItem", "dynamodb:TransactWriteItems", "dynamodb:UpdateItem"], "arn:aws:dynamodb:eu-west-2:111122223333:table/live"]
        ItsIndex      = [["dynamodb:Query"], "arn:aws:dynamodb:eu-west-2:111122223333:table/live/index/newest"]
        ItsSecret     = [["ssm:GetParameter"], "arn:aws:ssm:eu-west-2:111122223333:parameter/live-receiver/github-secret"]
        OpenItsSecret = [["kms:Decrypt"], "arn:aws:kms:eu-west-2:111122223333:key/*"]
        ItsLogs       = [["logs:CreateLogStream", "logs:PutLogEvents"], "arn:aws:logs:eu-west-2:111122223333:log-group:/aws/lambda/live-receiver:*"]
      })
      && one([for s in jsondecode(aws_iam_role_policy.function.policy).Statement : s.Condition if s.Sid == "OpenItsSecret"]).StringEquals["kms:ViaService"] == "ssm.eu-west-2.amazonaws.com"
    )
    error_message = "The function may use its table, its index, its one secret and its logs, and nothing else: no other call, no Scan, no GetItem."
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
      && jsondecode(aws_iam_role_policy.stop["one"].policy).Statement == [{ Sid = "OnlyItsConcurrency", Effect = "Allow", Action = ["lambda:PutFunctionConcurrency"], Resource = "arn:aws:lambda:eu-west-2:111122223333:function:live-receiver" }]
      && length(jsondecode(aws_iam_role_policy.start_stop["one"].policy).Statement) == 2
      && one([for s in jsondecode(aws_iam_role_policy.start_stop["one"].policy).Statement : s.Resource if s.Sid == "StartTheRunbook"]) == "arn:aws:ssm:eu-west-2:111122223333:automation-definition/live-stop:*"
      && alltrue([for r in [aws_iam_role.stop["one"], aws_iam_role.start_stop["one"]] : r.path == "/workload/" && r.permissions_boundary == "arn:aws:iam::111122223333:policy/github-actions/workload-boundary"])
    )
    error_message = "The runbook only sets the function's concurrency to 0, as a role that may do that and nothing else."
  }

  assert {
    condition     = aws_cloudwatch_metric_alarm.errors["one"].metric_name == "Errors" && aws_cloudwatch_metric_alarm.errors["one"].alarm_actions == toset(["arn:aws:sns:eu-west-2:111122223333:live-aws-mail"])
    error_message = "Failures of the function mail the owners, and stop nothing."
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

run "refuses_another_kind_of_id" {
  command         = plan
  expect_failures = [var.account_id]

  variables {
    account_id = "my account"
  }
}
