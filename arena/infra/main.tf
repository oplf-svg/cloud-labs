# The arena on AWS, London: a small copy of the platform that visitors may take down, to watch it come back (arena/README.md). It
# stays through the night, like the live receiver. Its roles (the bootstrap's) may reach only names that begin with "arena-"; this
# stack only names them. It names nothing of any other cloud.

locals {
  arena  = jsondecode(file(coalesce(var.settings_file, "${path.module}/../arena.json")))
  region = "eu-west-2"
  arn    = "${local.region}:${var.account_id}"
}

locals {
  # Nothing at all exists until arena.json names webhook-platform's image.
  there = local.arena.image != null
  one   = local.there ? { one = "arena" } : {}

  # The parts from arena/parts. The timeouts are the leases of common.py minus ten seconds, so that a part is dead before somebody else
  # may take its place; the door has no lease. A test ties them to common.py. copies is also what the stop takes away and what
  # deploy.py's start gives back (a test compares). The round opens a new TLS connection for each message: its memory is to be measured.
  # The target is as live-aws runs it. The healer looks for 110 seconds and needs 30 more (webhook-platform, container.md).
  parts = {
    door  = { handler = "door.handler", memory = 256, timeout = 10, copies = 5 }
    round = { handler = "play.handler", memory = 768, timeout = 200, copies = 1 }
    judge = { handler = "judge.handler", memory = 512, timeout = 50, copies = 1 }
    reset = { handler = "reset.handler", memory = 512, timeout = 170, copies = 1 }
  }
  target = { memory = 256, timeout = 10, copies = 5 }
  healer = { memory = 512, timeout = 140, copies = 1 }

  functions = toset(["door", "round", "judge", "reset", "target", "healer"])

  # The broken version writes to a table that is not there, so that /live.json fails at once.
  nowhere = "arena-records-none"

  # The sender's and healer's address of the receiver, without AWS's last "/". It is in no output.
  address = try(trimsuffix(aws_lambda_function_url.target["one"].function_url, "/"), "")

  secret = "/arena/signing"
  bucket = try(aws_s3_bucket.results["one"].bucket, "")
  good   = try(aws_lambda_function.target["one"].version, "")
  commit = try(local.arena.image.commit, "")

  # The site's copy on AWS, under its names, and the front door: the buttons work there only.
  origins = "https://d1uid3ba1puocj.cloudfront.net,https://oplf.dev,https://aws.oplf.dev"

  # Each part gets exactly the settings that it asks for (NAMES in its file; a test compares).
  settings = {
    door = {
      ARENA_ROUNDS  = "arena-rounds"
      ARENA_MOMENTS = "arena-moments"
      ARENA_PLAY    = "arena-round"
      ARENA_ON      = local.arena.on ? "yes" : "no"
      ARENA_ORIGINS = local.origins
    }
    round = {
      ARENA_ROUNDS  = "arena-rounds"
      ARENA_RECORDS = "arena-records"
      ARENA_COPY    = "arena-copy"
      ARENA_TARGET  = "arena-target"
      ARENA_ALIAS   = "live"
      ARENA_ADDRESS = local.address
      ARENA_SECRET  = local.secret
      ARENA_GOOD    = local.good
      ARENA_BROKEN  = var.broken_version
      ARENA_COPIES  = tostring(local.target.copies)
      ARENA_HEALER  = "arena-healer"
      ARENA_JUDGE   = "arena-judge"
    }
    judge = {
      ARENA_ROUNDS  = "arena-rounds"
      ARENA_RECORDS = "arena-records"
      ARENA_MOMENTS = "arena-moments"
      ARENA_BUCKET  = local.bucket
      ARENA_IMAGE   = local.commit
      ARENA_RESET   = "arena-reset"
    }
    reset = {
      ARENA_ROUNDS  = "arena-rounds"
      ARENA_RECORDS = "arena-records"
      ARENA_COPY    = "arena-copy"
      ARENA_TARGET  = "arena-target"
      ARENA_ALIAS   = "live"
      ARENA_ADDRESS = local.address
      ARENA_SECRET  = local.secret
      ARENA_GOOD    = local.good
      ARENA_COPIES  = tostring(local.target.copies)
      ARENA_IMAGE   = local.commit
      ARENA_ON      = local.arena.on ? "yes" : "no"
      ARENA_PLAY    = "arena-round"
      ARENA_MOMENTS = "arena-moments"
      ARENA_BUCKET  = local.bucket
    }
  }

  role = "arn:aws:iam::${var.account_id}:role/workload/arena-"
}

# The tables: on demand, so that nothing costs while nobody plays, each with a highest throughput, so that a flood has a highest
# price. Well above what a round takes: every part tries once, and a throttled call would look like a lost message.

resource "aws_dynamodb_table" "rounds" {
  for_each = local.one

  name                        = "arena-rounds"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "pk"
  range_key                   = "sk"
  deletion_protection_enabled = true

  attribute {
    name = "pk"
    type = "S"
  }

  attribute {
    name = "sk"
    type = "S"
  }

  on_demand_throughput {
    max_read_request_units  = 200
    max_write_request_units = 100
  }
}

# The receiver's table, with the index "newest" as in live-aws.
resource "aws_dynamodb_table" "records" {
  for_each = local.one

  name                        = "arena-records"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "pk"
  deletion_protection_enabled = true

  attribute {
    name = "pk"
    type = "S"
  }

  attribute {
    name = "shown_pk"
    type = "S"
  }

  attribute {
    name = "shown_sk"
    type = "S"
  }

  on_demand_throughput {
    max_read_request_units  = 200
    max_write_request_units = 200
  }

  global_secondary_index {
    name            = "newest"
    projection_type = "ALL"

    key_schema {
      attribute_name = "shown_pk"
      key_type       = "HASH"
    }

    key_schema {
      attribute_name = "shown_sk"
      key_type       = "RANGE"
    }

    on_demand_throughput {
      max_read_request_units  = 100
      max_write_request_units = 200
    }
  }
}

resource "aws_dynamodb_table" "copy" {
  for_each = local.one

  name                        = "arena-copy"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "pk"
  deletion_protection_enabled = true

  attribute {
    name = "pk"
    type = "S"
  }

  on_demand_throughput {
    max_read_request_units  = 100
    max_write_request_units = 200
  }
}

resource "aws_dynamodb_table" "moments" {
  for_each = local.one

  name                        = "arena-moments"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "pk"
  range_key                   = "number"
  deletion_protection_enabled = true

  attribute {
    name = "pk"
    type = "S"
  }

  attribute {
    name = "number"
    type = "N"
  }

  on_demand_throughput {
    max_read_request_units  = 100
    max_write_request_units = 50
  }
}

# The results, each written once. AWS adds its own digits to the name: it is unique, and says nothing of the account.
resource "aws_s3_bucket" "results" {
  for_each = local.one

  bucket_prefix = "arena-results-"
}

resource "aws_s3_bucket_public_access_block" "results" {
  for_each = local.one

  bucket                  = aws_s3_bucket.results[each.key].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "results" {
  for_each = local.one

  bucket = aws_s3_bucket.results[each.key].id

  versioning_configuration {
    status = "Enabled"
  }
}

# A result can be written where none is, and never over one or away: a write has to say "only if nothing is there" (judge.py does).
# AWS's own form for this, "Enforce conditional writes on Amazon S3 buckets".
resource "aws_s3_bucket_policy" "results" {
  for_each = local.one

  bucket = aws_s3_bucket.results[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "NoWritingOver"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.results[each.key].arn}/rounds/*"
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
        Resource  = "${aws_s3_bucket.results[each.key].arn}/rounds/*"
      },
      {
        Sid       = "OnlyEncryptedOnTheWay"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.results[each.key].arn, "${aws_s3_bucket.results[each.key].arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.results]
}

resource "aws_cloudwatch_log_group" "function" {
  for_each = local.there ? local.functions : toset([])

  name              = "/aws/lambda/arena-${each.key}"
  retention_in_days = 7
}

# The receiver: webhook-platform's function from its signed image, as live-aws runs it, with the arena's table, feed, repository and
# secret. publish gives each change of files or settings a number. The number of copies is set to 0 by the "off" attack and by the
# stop, and put back by the healer and the reset.
resource "aws_lambda_function" "target" {
  for_each = local.one

  function_name                  = "arena-target"
  role                           = "${local.role}target"
  runtime                        = "dotnet10"
  architectures                  = ["arm64"]
  handler                        = "Platform.Lambda::Platform.Lambda.Entry::HandleAsync"
  memory_size                    = local.target.memory
  timeout                        = local.target.timeout
  reserved_concurrent_executions = local.target.copies
  filename                       = var.target_package
  source_code_hash               = filebase64sha256(var.target_package)
  publish                        = true

  environment {
    variables = {
      PLATFORM_LIVE_TABLE              = var.release == "broken" ? local.nowhere : "arena-records"
      PLATFORM_GITHUB_FEED             = "github-arena"
      PLATFORM_GITHUB_SECRET_PARAMETER = local.secret
      PLATFORM_LIVE_REPOSITORY         = "oplf-svg/arena"
      PLATFORM_LIVE_ORIGINS            = local.origins
    }
  }

  logging_config {
    log_format            = "JSON"
    system_log_level      = "WARN"
    application_log_level = "INFO"
    log_group             = aws_cloudwatch_log_group.function["target"].name
  }
}

# Which version answers. The "broken" attack moves it, the healer and the reset move it back. deploy.py holds the arena while it
# deploys, so no round is under way when the look sees where it stands.
resource "aws_lambda_alias" "target" {
  for_each = local.one

  name             = "live"
  description      = "The version that answers the arena's sender"
  function_name    = aws_lambda_function.target[each.key].function_name
  function_version = aws_lambda_function.target[each.key].version
}

# The address is the pointer's own: with the function's, moving the pointer would change nothing.
resource "aws_lambda_function_url" "target" {
  for_each = local.one

  function_name      = aws_lambda_function.target[each.key].function_name
  qualifier          = aws_lambda_alias.target[each.key].name
  authorization_type = "NONE"
}

# The healer: from the same image, told a round's name and nothing else.
resource "aws_lambda_function" "healer" {
  for_each = local.one

  function_name                  = "arena-healer"
  role                           = "${local.role}healer"
  runtime                        = "dotnet10"
  architectures                  = ["arm64"]
  handler                        = "Platform.HealerAws::Platform.HealerAws.Entry::HandleAsync"
  memory_size                    = local.healer.memory
  timeout                        = local.healer.timeout
  reserved_concurrent_executions = local.healer.copies
  filename                       = var.healer_package
  source_code_hash               = filebase64sha256(var.healer_package)

  environment {
    variables = {
      ARENA_FUNCTION = "arena-target"
      ARENA_ALIAS    = "live"
      ARENA_ADDRESS  = local.address
      ARENA_RECORDS  = "arena-records"
      ARENA_COPY     = "arena-copy"
      ARENA_MOMENTS  = "arena-moments"
      ARENA_COPIES   = tostring(local.target.copies)
      ARENA_SECONDS  = "110"
    }
  }

  logging_config {
    log_format            = "JSON"
    system_log_level      = "WARN"
    application_log_level = "INFO"
    log_group             = aws_cloudwatch_log_group.function["healer"].name
  }
}

resource "aws_lambda_function" "part" {
  for_each = { for name, part in local.parts : name => part if local.there }

  function_name                  = "arena-${each.key}"
  role                           = "${local.role}${each.key}"
  runtime                        = "python3.13"
  architectures                  = ["arm64"]
  handler                        = each.value.handler
  memory_size                    = each.value.memory
  timeout                        = each.value.timeout
  reserved_concurrent_executions = each.value.copies
  filename                       = var.parts_package
  source_code_hash               = filebase64sha256(var.parts_package)

  environment {
    variables = local.settings[each.key]
  }

  logging_config {
    log_format            = "JSON"
    system_log_level      = "WARN"
    application_log_level = "INFO"
    log_group             = aws_cloudwatch_log_group.function[each.key].name
  }
}

# Started and not waited for: AWS must not repeat one, and must drop one that it could not start within a minute.
resource "aws_lambda_function_event_invoke_config" "once" {
  for_each = local.there ? toset(["round", "judge", "reset"]) : toset([])

  function_name                = aws_lambda_function.part[each.key].function_name
  maximum_retry_attempts       = 0
  maximum_event_age_in_seconds = 60
}

# The door's address, the only one that visitors know. No CORS of its own: the door sets it.
resource "aws_lambda_function_url" "door" {
  for_each = local.one

  function_name      = aws_lambda_function.part["door"].function_name
  authorization_type = "NONE"
}

# A public address needs both: the right to call the address, and to call the function through it (and only through it). Without the
# condition of the second, anybody with an account on AWS could call the door itself, and it would take them for the owner.
resource "aws_lambda_permission" "target_url" {
  for_each = local.one

  statement_id           = "public-address"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.target[each.key].function_name
  qualifier              = aws_lambda_alias.target[each.key].name
  principal              = "*"
  function_url_auth_type = "NONE"

  depends_on = [aws_lambda_function_url.target]
}

resource "aws_lambda_permission" "target_through_url" {
  for_each = local.one

  statement_id             = "through-the-public-address"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.target[each.key].function_name
  qualifier                = aws_lambda_alias.target[each.key].name
  principal                = "*"
  invoked_via_function_url = true

  depends_on = [aws_lambda_function_url.target]
}

resource "aws_lambda_permission" "door_url" {
  for_each = local.one

  statement_id           = "public-address"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.part["door"].function_name
  principal              = "*"
  function_url_auth_type = "NONE"

  depends_on = [aws_lambda_function_url.door]
}

resource "aws_lambda_permission" "door_through_url" {
  for_each = local.one

  statement_id             = "through-the-public-address"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.part["door"].function_name
  principal                = "*"
  invoked_via_function_url = true

  depends_on = [aws_lambda_function_url.door]
}

# AWS's clock starts the reset each minute. It does something only if a part died, a try went wrong or an attack is to be repeated.
resource "aws_cloudwatch_event_rule" "clock" {
  for_each = local.one

  name                = "arena-clock"
  description         = "Starts arena-reset each minute."
  schedule_expression = "rate(1 minute)"
}

resource "aws_cloudwatch_event_target" "clock" {
  for_each = local.one

  rule  = aws_cloudwatch_event_rule.clock[each.key].name
  arn   = aws_lambda_function.part["reset"].arn
  input = "{}"

  retry_policy {
    maximum_event_age_in_seconds = 60
    maximum_retry_attempts       = 0
  }
}

resource "aws_lambda_permission" "clock" {
  for_each = local.one

  statement_id  = "clock"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.part["reset"].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.clock[each.key].arn
}
