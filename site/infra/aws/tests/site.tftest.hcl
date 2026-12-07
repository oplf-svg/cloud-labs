# Against a stand-in for AWS. Nothing real is called.
mock_provider "aws" {
  mock_resource "aws_s3_bucket" {
    defaults = {
      arn    = "arn:aws:s3:::cloud-labs-site-example"
      bucket = "cloud-labs-site-example"
    }
  }

  mock_resource "aws_cloudfront_function" {
    defaults = { arn = "arn:aws:cloudfront::111122223333:function/cloud-labs-site" }
  }

  mock_resource "aws_cloudfront_distribution" {
    defaults = { arn = "arn:aws:cloudfront::111122223333:distribution/EXAMPLE" }
  }
}

# As ACM says once the record is in the zone.
mock_provider "aws" {
  alias = "issued"

  mock_resource "aws_acm_certificate" {
    defaults = {
      arn    = "arn:aws:acm:us-east-1:111122223333:certificate/00000000-0000-0000-0000-000000000000"
      status = "ISSUED"
    }
  }
}

# The same stand-in, for the certificate in us-east-1. As ACM makes it: waiting for its record.
mock_provider "aws" {
  alias = "us_east_1"

  mock_resource "aws_acm_certificate" {
    defaults = {
      arn    = "arn:aws:acm:us-east-1:111122223333:certificate/00000000-0000-0000-0000-000000000000"
      status = "PENDING_VALIDATION"
    }
  }
}

# Two functions, each with an address of its own, so that a test can tell which one comes where.
override_resource {
  target = aws_cloudfront_function.headers
  values = { arn = "arn:aws:cloudfront::111122223333:function/cloud-labs-site-headers" }
}

variables {
  account_id   = "111122223333"
  addresses    = ["/", "/proof/", "/favicon.svg"]
  on_free_plan = false
}

run "off_until_it_is_on_the_free_plan" {
  command = plan

  assert {
    condition     = aws_cloudfront_distribution.site.enabled == false
    error_message = "A distribution that is not on the free plan must not be reachable."
  }
}

run "on_once_it_is" {
  command = plan

  variables {
    on_free_plan = true
  }

  assert {
    condition     = aws_cloudfront_distribution.site.enabled
    error_message = "On the free plan it has to be reachable."
  }
}

run "only_this_distribution_reads_the_files" {
  assert {
    condition = [for s in jsondecode(aws_s3_bucket_policy.site.policy).Statement : s if s.Effect == "Allow"] == [
      {
        Sid       = "OnlyThisDistributionReads"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.site.arn}/*"
        Condition = { StringEquals = { "aws:SourceArn" = aws_cloudfront_distribution.site.arn } }
      },
      {
        Sid       = "MissingMeansMissing"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.site.arn
        Condition = { StringEquals = { "aws:SourceArn" = aws_cloudfront_distribution.site.arn } }
      },
    ]
    error_message = "The bucket lets in something other than this distribution."
  }

  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.site.block_public_acls,
      aws_s3_bucket_public_access_block.site.block_public_policy,
      aws_s3_bucket_public_access_block.site.ignore_public_acls,
      aws_s3_bucket_public_access_block.site.restrict_public_buckets,
    ])
    error_message = "The bucket could be made public."
  }

  assert {
    condition     = one(aws_cloudfront_distribution.site.origin).origin_access_control_id == aws_cloudfront_origin_access_control.site.id
    error_message = "CloudFront does not sign what it asks the bucket."
  }
}

run "takes_nothing_from_visitors" {
  command = plan

  assert {
    condition     = toset(one(aws_cloudfront_distribution.site.default_cache_behavior).allowed_methods) == toset(["GET", "HEAD"])
    error_message = "Visitors may only read."
  }

  assert {
    condition     = one(aws_cloudfront_distribution.site.default_cache_behavior).viewer_protocol_policy == "redirect-to-https"
    error_message = "Nothing may be served without TLS."
  }
}

run "needs_only_what_the_free_plan_allows" {
  command = plan

  assert {
    condition = alltrue([
      one(aws_cloudfront_distribution.site.default_cache_behavior).cache_policy_id == "658327ea-f89d-4fab-a63d-7e88639e58f6",
      one(aws_cloudfront_distribution.site.default_cache_behavior).response_headers_policy_id == "67f7725c-6f97-4210-82d7-5512b31e9d03",
      length(coalesce(aws_cloudfront_distribution.site.ordered_cache_behavior, [])) == 0,
      length(coalesce(aws_cloudfront_distribution.site.logging_config, [])) == 0,
      length(aws_cloudfront_distribution.site.origin) == 1,
    ])
    error_message = "The free plan has no policies of one's own, no real-time logs and no second origin."
  }
}

run "keeps_unknown_addresses_away_from_the_storage" {
  command = plan

  assert {
    condition     = strcontains(aws_cloudfront_function.edge.code, "const addresses = [\"/\", \"/favicon.svg\", \"/proof/\"];")
    error_message = "The function does not know the addresses of the site."
  }

  assert {
    condition     = [for one in one(aws_cloudfront_distribution.site.default_cache_behavior).function_association : one.event_type if one.function_arn == aws_cloudfront_function.edge.arn] == ["viewer-request"] && aws_cloudfront_function.edge.publish
    error_message = "The function has to come before the cache."
  }
}

run "lets_the_pages_call_only_this_copys_receiver" {
  command = plan

  assert {
    condition     = toset([for one in one(aws_cloudfront_distribution.site.default_cache_behavior).function_association : one.event_type]) == toset(["viewer-request", "viewer-response"]) && aws_cloudfront_function.headers.publish
    error_message = "The headers have to be added to every answer."
  }

  assert {
    condition     = strcontains(aws_cloudfront_function.headers.code, "const policy = \"connect-src 'self' https://api.github.com ${jsondecode(file("../../packages/core/data/receivers.json")).aws}\";")
    error_message = "The pages may call this site, GitHub and the receiver on AWS, and nothing else."
  }

  assert {
    condition     = !strcontains(aws_cloudfront_function.headers.code, jsondecode(file("../../packages/core/data/receivers.json")).azure)
    error_message = "The copy on AWS must never reach the receiver on Azure."
  }

  # CloudFront keeps only some errors, and 403 is not one of them.
  assert {
    condition = one(aws_cloudfront_distribution.site.custom_error_response) == {
      error_code            = 404
      response_code         = 404
      response_page_path    = "/404.html"
      error_caching_min_ttl = 86400
    }
    error_message = "An address that does not exist has to say so, and the storage must not be asked about it again."
  }

  # With a root object, / could reach the function as /index.html, which it sends back to /.
  assert {
    condition     = aws_cloudfront_distribution.site.default_root_object == null
    error_message = "The function looks after the start page."
  }
}

run "refuses_a_list_without_the_start_page" {
  command         = plan
  expect_failures = [var.addresses]

  variables {
    addresses = ["/proof/"]
  }
}

run "refuses_code_among_the_addresses" {
  command         = plan
  expect_failures = [var.addresses]

  variables {
    addresses = ["/", "/\"]; stolen(); //"]
  }
}

run "refuses_a_way_up" {
  command         = plan
  expect_failures = [var.addresses]

  variables {
    addresses = ["/", "/../other/"]
  }
}

run "refuses_a_function_that_is_too_big" {
  command         = plan
  expect_failures = [aws_cloudfront_function.edge]

  variables {
    addresses = concat(["/"], [for i in range(400) : "/a-page-with-a-rather-long-name-${i}/"])
  }
}

run "refuses_another_kind_of_account" {
  command         = plan
  expect_failures = [var.account_id]

  variables {
    account_id = "my account"
  }
}

# aws.oplf.dev: a certificate of ACM for that one name, proven by DNS. Until ACM says ISSUED the distribution keeps only its own
# *.cloudfront.net name and CloudFront's certificate, so a deploy never waits for the zone and never serves a name it cannot prove.
run "the_name_waits_for_its_certificate" {
  assert {
    condition = (
      aws_acm_certificate.site.domain_name == "aws.oplf.dev"
      && aws_acm_certificate.site.validation_method == "DNS"

    )
    error_message = "The certificate is for aws.oplf.dev alone, proven by DNS."
  }

  assert {
    condition = (
      length(aws_cloudfront_distribution.site.aliases) == 0
      && one(aws_cloudfront_distribution.site.viewer_certificate).cloudfront_default_certificate
      && one(aws_cloudfront_distribution.site.viewer_certificate).acm_certificate_arn == null
    )
    error_message = "While ACM waits, the distribution answers only for its own name, with CloudFront's certificate."
  }
}

run "the_name_is_served_once_acm_has_issued" {
  # A state of its own: in the shared one the certificate is already there, still waiting, and a stand-in never refreshes it.
  state_key = "issued"

  providers = {
    aws           = aws
    aws.us_east_1 = aws.issued
  }

  assert {
    condition = (
      aws_cloudfront_distribution.site.aliases == toset(["aws.oplf.dev"])
      && one(aws_cloudfront_distribution.site.viewer_certificate).cloudfront_default_certificate == null
      && one(aws_cloudfront_distribution.site.viewer_certificate).acm_certificate_arn == "arn:aws:acm:us-east-1:111122223333:certificate/00000000-0000-0000-0000-000000000000"
      && one(aws_cloudfront_distribution.site.viewer_certificate).ssl_support_method == "sni-only"
      && one(aws_cloudfront_distribution.site.viewer_certificate).minimum_protocol_version == "TLSv1.2_2021"
    )
    error_message = "Once issued: the name, ACM's certificate from us-east-1, by SNI only (no dedicated addresses, which cost money), TLS 1.2 at least."
  }
}
