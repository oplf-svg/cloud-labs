# Against a stand-in for AWS. Nothing real is called. The three zips are one stand-in of a few bytes.
mock_provider "aws" {}

override_resource {
  target = aws_lambda_function.target
  values = { arn = "arn:aws:lambda:eu-west-2:111122223333:function:arena-target", version = "7" }
}

override_resource {
  target = aws_lambda_function.healer
  values = { arn = "arn:aws:lambda:eu-west-2:111122223333:function:arena-healer" }
}

override_resource {
  target = aws_lambda_function.part
  values = { arn = "arn:aws:lambda:eu-west-2:111122223333:function:arena-part" }
}

override_resource {
  target = aws_lambda_function_url.target
  values = { function_url = "https://abcdefghijklmnopqrstuvwxyz012345.lambda-url.eu-west-2.on.aws/" }
}

override_resource {
  target = aws_cloudwatch_event_rule.clock
  values = { arn = "arn:aws:events:eu-west-2:111122223333:rule/arena-clock" }
}

override_resource {
  target = aws_cloudwatch_metric_alarm.requests
  values = { arn = "arn:aws:cloudwatch:eu-west-2:111122223333:alarm:arena-requests" }
}

variables {
  account_id     = "111122223333"
  results_bucket = "arena-results-0a1b2c3d"
  # The runs' own settings, never the repo's arena.json.
  settings_file = "samples/no-image.json"
}

run "before_there_is_an_image_there_is_nothing" {
  command = apply

  assert {
    condition = (
      length(aws_lambda_function.target) + length(aws_lambda_function.healer) + length(aws_lambda_function.part) + length(aws_lambda_alias.target)
      + length(aws_lambda_function_url.target) + length(aws_lambda_function_url.door) + length(aws_dynamodb_table.rounds) + length(aws_dynamodb_table.records)
      + length(aws_dynamodb_table.copy) + length(aws_dynamodb_table.moments) + length(aws_cloudwatch_log_group.function)
      + length(aws_cloudwatch_metric_alarm.requests) + length(aws_cloudwatch_metric_alarm.stuck) + length(aws_ssm_document.stop) + length(aws_cloudwatch_event_rule.clock)
      + length(aws_lambda_function_event_invoke_config.once)
    ) == 0
    error_message = "Without an image there is nothing."
  }
}

run "with_an_image" {
  command = apply

  variables {
    settings_file  = "samples/with-image.json"
    target_package = "samples/function.zip"
    healer_package = "samples/function.zip"
    parts_package  = "samples/function.zip"
    broken_version = "6"
  }

  assert {
    condition = (
      aws_lambda_function.target["one"].publish == true && aws_lambda_function.target["one"].reserved_concurrent_executions == 5
      && aws_lambda_function.target["one"].memory_size == 256 && aws_lambda_function.target["one"].timeout == 10
      && one(aws_lambda_function.target["one"].environment).variables == tomap({
        PLATFORM_LIVE_TABLE              = "arena-records"
        PLATFORM_GITHUB_FEED             = "github-arena"
        PLATFORM_GITHUB_SECRET_PARAMETER = "/arena/signing"
        PLATFORM_LIVE_REPOSITORY         = "oplf-svg/arena"
        PLATFORM_LIVE_ORIGINS            = "https://d1uid3ba1puocj.cloudfront.net,https://oplf.dev,https://aws.oplf.dev"
      })
    )
    error_message = "The receiver as live-aws runs it, with the arena's table, feed, repository and secret."
  }

  assert {
    condition = (
      aws_lambda_alias.target["one"].function_version == "7" && aws_lambda_function_url.target["one"].qualifier == "live"
      && one(aws_lambda_function.part["round"].environment).variables["ARENA_ADDRESS"] == "https://abcdefghijklmnopqrstuvwxyz012345.lambda-url.eu-west-2.on.aws"
      && one(aws_lambda_function.part["round"].environment).variables["ARENA_GOOD"] == "7"
      && one(aws_lambda_function.part["round"].environment).variables["ARENA_BROKEN"] == "6"
      && one(aws_lambda_function.healer["one"].environment).variables["ARENA_SECONDS"] == "110"
    )
    error_message = "The address is the pointer's, without its last /, and every part knows the good and the broken version."
  }

  assert {
    condition = (
      [for p in [aws_lambda_permission.door_url["one"], aws_lambda_permission.door_through_url["one"]] : [p.principal, p.action]] == [["*", "lambda:InvokeFunctionUrl"], ["*", "lambda:InvokeFunction"]]
      && aws_lambda_permission.door_through_url["one"].invoked_via_function_url == true && aws_lambda_permission.target_through_url["one"].invoked_via_function_url == true
      && aws_lambda_permission.target_url["one"].qualifier == "live" && length(aws_lambda_function_url.door["one"].cors) == 0
    )
    error_message = "Anybody may come through the two addresses, and in no other way."
  }

  assert {
    condition = (
      length(aws_lambda_function_event_invoke_config.once) == 3
      && alltrue([for c in aws_lambda_function_event_invoke_config.once : c.maximum_retry_attempts == 0 && c.maximum_event_age_in_seconds == 60])
      && aws_cloudwatch_event_rule.clock["one"].schedule_expression == "rate(1 minute)"
    )
    error_message = "No start by event is repeated, or waits longer than a minute. The clock starts the reset each minute."
  }

  # The bucket is the bootstrap's. Only the two that publish a round know its name.
  assert {
    condition     = toset([for k, f in aws_lambda_function.part : k if try(one(f.environment).variables.ARENA_BUCKET, "") == "arena-results-0a1b2c3d"]) == toset(["judge", "reset"])
    error_message = "The judge and the reset write the results, and no other part."
  }

  assert {
    condition = (
      one(aws_dynamodb_table.records["one"].global_secondary_index).name == "newest"
      && aws_dynamodb_table.moments["one"].range_key == "number"
      && alltrue([for t in [aws_dynamodb_table.rounds["one"], aws_dynamodb_table.records["one"], aws_dynamodb_table.copy["one"], aws_dynamodb_table.moments["one"]] : t.billing_mode == "PAY_PER_REQUEST" && one(t.on_demand_throughput).max_write_request_units <= 200])
    )
    error_message = "Four tables on demand with a highest throughput."
  }

  assert {
    condition = (
      length(jsondecode(aws_ssm_document.stop["one"].content).mainSteps) == 7
      && [for s in slice(jsondecode(aws_ssm_document.stop["one"].content).mainSteps, 0, 5) : s.inputs.FunctionName] == ["arena-reset", "arena-healer", "arena-round", "arena-door", "arena-target"]
      && jsondecode(aws_ssm_document.stop["one"].content).mainSteps[5].inputs.Duration == "PT3M30S"
      && jsondecode(aws_ssm_document.stop["one"].content).mainSteps[6].inputs.FunctionName == "arena-target"
      && alltrue([for s in jsondecode(aws_ssm_document.stop["one"].content).mainSteps : s.isCritical])
      && aws_cloudwatch_metric_alarm.requests["door-a-day"].threshold == 100000 && aws_cloudwatch_metric_alarm.requests["target-a-day"].threshold == 60000
    )
    error_message = "The stop takes the round, the healer and the reset first, waits for those that run, and sets the receiver to 0 again."
  }

  assert {
    condition = (
      alltrue([for s in slice(jsondecode(aws_ssm_document.stop["one"].content).mainSteps, 0, 5) : s.onFailure == "Continue" && s.maxAttempts == 3 && s.inputs.ReservedConcurrentExecutions == 0])
      && jsondecode(aws_ssm_document.stop["one"].content).mainSteps[6].maxAttempts == 3
      && jsondecode(aws_ssm_document.stop["one"].content).mainSteps[6].inputs.ReservedConcurrentExecutions == 0
    )
    error_message = "Each switch-off sets no copy and is tried three times, and one that fails does not end the run."
  }

  assert {
    condition = (
      aws_cloudwatch_event_target.stop["one"].role_arn == "arn:aws:iam::111122223333:role/workload/arena-start-stop"
      && jsondecode(aws_cloudwatch_event_target.stop["one"].input) == { AutomationAssumeRole = ["arn:aws:iam::111122223333:role/workload/arena-stop"] }
      && jsondecode(aws_cloudwatch_event_rule.stop["one"].event_pattern).detail.state.value == ["ALARM"]
    )
    error_message = "An alarm that turns to ALARM starts the runbook, as arena-start-stop, which hands it arena-stop."
  }

  assert {
    condition = alltrue([for a in aws_cloudwatch_metric_alarm.requests :
      a.namespace == "AWS/Lambda" && a.metric_name == "Invocations" && a.statistic == "Sum" && a.alarm_actions == toset(["arn:aws:sns:eu-west-2:111122223333:arena-mail"])
    ])
    error_message = "The alarms count calls, and mail."
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.stuck["one"].namespace == "AWS/Lambda" && aws_cloudwatch_metric_alarm.stuck["one"].metric_name == "Errors"
      && aws_cloudwatch_metric_alarm.stuck["one"].dimensions == tomap({ FunctionName = "arena-reset" })
      && aws_cloudwatch_metric_alarm.stuck["one"].period == 900 && aws_cloudwatch_metric_alarm.stuck["one"].threshold == 1
      && aws_cloudwatch_metric_alarm.stuck["one"].alarm_actions == toset(["arn:aws:sns:eu-west-2:111122223333:arena-mail"])
    )
    error_message = "Two errors of the reset in a quarter of an hour mail."
  }
}

run "the_broken_version" {
  command = plan

  variables {
    settings_file  = "samples/with-image.json"
    target_package = "samples/function.zip"
    healer_package = "samples/function.zip"
    parts_package  = "samples/function.zip"
    release        = "broken"
  }

  assert {
    condition     = one(aws_lambda_function.target["one"].environment).variables["PLATFORM_LIVE_TABLE"] == "arena-records-none"
    error_message = "The broken version is the same program with a table that is not there."
  }
}

run "visitors_may_start" {
  command = plan

  variables {
    settings_file  = "samples/on.json"
    target_package = "samples/function.zip"
    healer_package = "samples/function.zip"
    parts_package  = "samples/function.zip"
  }

  assert {
    condition     = one(aws_lambda_function.part["door"].environment).variables["ARENA_ON"] == "yes" && aws_lambda_function.target["one"].reserved_concurrent_executions == 5
    error_message = "on only says whether visitors may start."
  }
}

run "refuses_another_kind_of_id" {
  command         = plan
  expect_failures = [var.account_id]

  variables {
    account_id = "my account"
  }
}
