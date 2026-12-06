# Against a stand-in for AWS. Nothing real is called.
mock_provider "aws" {}

variables {
  account_id = "111111111111"
}

run "is_one_empty_bucket_and_nothing_else" {
  command = plan

  assert {
    condition     = aws_s3_bucket.nothing_left.force_destroy == false
    error_message = "The night may delete an empty bucket only, never what is in one."
  }

  assert {
    condition     = startswith(aws_s3_bucket.nothing_left.bucket_prefix, "cloud-labs-nothing-left-")
    error_message = "Its name says what it is for."
  }
}

run "refuses_another_account" {
  command = plan

  variables {
    account_id = "not-an-account"
  }

  expect_failures = [var.account_id]
}
