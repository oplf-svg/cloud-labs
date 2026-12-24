# The live feed's receiver on AWS, London: webhook-platform's function takes GitHub's news of cloud-labs' runs and gives the
# AWS copy of the site /live.json. It stays through the night. Its role (bootstrap/aws/live.tf) may make exactly these resources
# and nothing else, and no other role of the pipelines may change them. It names nothing of any other cloud.

locals {
  live   = jsondecode(file(coalesce(var.settings_file, "${path.module}/../live-aws.json")))
  region = "eu-west-2"
  arn    = "${local.region}:${var.account_id}"

  # The function exists only once live-aws.json names webhook-platform's image, from which deploy.py takes its files.
  function = local.live.image == null ? {} : { one = "live-receiver" }

  # As webhook-platform's code reads them. The secret is GitHub's for this receiver alone, in SSM, typed in by the owner.
  parameter = "/live-receiver/github-secret"
  settings = {
    PLATFORM_LIVE_TABLE              = "live"
    PLATFORM_GITHUB_FEED             = "github-cloud-labs"
    PLATFORM_GITHUB_SECRET_PARAMETER = local.parameter
    PLATFORM_LIVE_REPOSITORY         = "oplf-svg/cloud-labs"
    # Only the site's copy on AWS, under both its names, and the front door https://oplf.dev (Cloudflare before every copy,
    # which reads the receiver of the copy that answered), may read /live.json. The owner's rule: no process goes from one
    # cloud to another.
    PLATFORM_LIVE_ORIGINS = "https://d1uid3ba1puocj.cloudfront.net,https://oplf.dev,https://aws.oplf.dev"
  }

  roles = { for key, name in { function = "live-receiver", stop = "live-stop", start_stop = "live-start-stop" } : key => "arn:aws:iam::${var.account_id}:role/workload/${name}" }
}

# The table: provisioned, within what AWS gives free for ever (25 write and 25 read units in all). Nothing expires: a delivery
# that was forgotten would let an old recorded body count as new. Items are about 150 bytes, far inside the free 25 GB. A deploy
# never deletes it, and AWS refuses to while deletion protection is on.
resource "aws_dynamodb_table" "live" {
  name                        = "live"
  billing_mode                = "PROVISIONED"
  read_capacity               = 10
  write_capacity              = 10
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

  # Only runs that the repository started itself have these keys, so a fork's run can never be shown. All of each item, because
  # /live.json is read from the index alone.
  global_secondary_index {
    name            = "newest"
    projection_type = "ALL"
    read_capacity   = 5
    write_capacity  = 5

    key_schema {
      attribute_name = "shown_pk"
      key_type       = "HASH"
    }

    key_schema {
      attribute_name = "shown_sk"
      key_type       = "RANGE"
    }
  }
}

resource "aws_cloudwatch_log_group" "live" {
  name              = "/aws/lambda/live-receiver"
  retention_in_days = 7
}

# The receiver's roles and their rights are the bootstrap's (bootstrap/aws/live.tf), where the owner reads them in the plan. This
# stack only names them.
# webhook-platform's function, from the files in its signed image (deploy.py checks the signature and makes the zip). .NET 10 on
# arm64, 256 MB, 10 s, as GitHub waits 10 s. At most 5 at once while on; 0 while off, which makes the address answer 429.
resource "aws_lambda_function" "live" {
  for_each = local.function

  function_name                  = each.value
  role                           = local.roles.function
  runtime                        = "dotnet10"
  architectures                  = ["arm64"]
  handler                        = "Platform.Lambda::Platform.Lambda.Entry::HandleAsync"
  memory_size                    = 256
  timeout                        = 10
  reserved_concurrent_executions = local.live.on ? 5 : 0
  filename                       = var.package
  source_code_hash               = filebase64sha256(var.package)
  # Each change of its files or settings gets a number, and AWS keeps that version as it was, its settings too: so no secret may
  # ever stand in them, only the parameter's name.
  publish = true

  environment {
    variables = local.settings
  }

  logging_config {
    # JSON, so that Lambda's own START, END and REPORT lines (system level INFO) are left out: a flood writes no logs of its own.
    log_format            = "JSON"
    system_log_level      = "WARN"
    application_log_level = "INFO"
    log_group             = aws_cloudwatch_log_group.live.name
  }

}

# Which version answers. An approved deploy moves it to the version that it has just published. It can be moved back without new code:
# that is what an undo will be. The look sees any other place of it as a change.
resource "aws_lambda_alias" "live" {
  for_each = local.function

  name             = "live"
  description      = "The version that answers GitHub and the AWS site"
  function_name    = aws_lambda_function.live[each.key].function_name
  function_version = aws_lambda_function.live[each.key].version
}

# The pointer's own address, with the same two rights as below. It takes the place of the function's address, which always runs the
# newest files and would not follow the pointer. That one stays until GitHub's webhook and the site name this one.
resource "aws_lambda_function_url" "alias" {
  for_each = local.function

  function_name      = aws_lambda_function.live[each.key].function_name
  qualifier          = aws_lambda_alias.live[each.key].name
  authorization_type = "NONE"
}

resource "aws_lambda_permission" "alias_url" {
  for_each = local.function

  statement_id           = "public-address"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.live[each.key].function_name
  qualifier              = aws_lambda_alias.live[each.key].name
  principal              = "*"
  function_url_auth_type = "NONE"

  # The provider writes to the same policy while it makes the address, so one after the other.
  depends_on = [aws_lambda_function_url.alias]
}

resource "aws_lambda_permission" "alias_through_url" {
  for_each = local.function

  statement_id             = "through-the-public-address"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.live[each.key].function_name
  qualifier                = aws_lambda_alias.live[each.key].name
  principal                = "*"
  invoked_via_function_url = true

  # The provider writes to the same policy while it makes the address, so one after the other.
  depends_on = [aws_lambda_function_url.alias]
}

# Its address on the internet. No sign-in of AWS's: GitHub cannot sign for AWS, and GitHub's signature is the wall. No CORS of
# the address's own either: the function sets it, for the AWS site alone.
resource "aws_lambda_function_url" "live" {
  for_each = local.function

  function_name      = aws_lambda_function.live[each.key].function_name
  authorization_type = "NONE"
}

# A public address needs both: the right to call the address, and to call the function through it (and only through it).
resource "aws_lambda_permission" "url" {
  for_each = local.function

  statement_id           = "public-address"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.live[each.key].function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "through_url" {
  for_each = local.function

  statement_id             = "through-the-public-address"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.live[each.key].function_name
  principal                = "*"
  invoked_via_function_url = true
}

output "address" {
  description = "Where GitHub sends its news, and where the AWS site asks."
  value       = length(local.function) == 0 ? null : aws_lambda_function_url.alias["one"].function_url
}
