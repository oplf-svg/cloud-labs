# The files. Private: only this distribution can read them.
resource "aws_s3_bucket" "site" {
  bucket_prefix = "cloud-labs-site-"
}

resource "aws_s3_bucket_public_access_block" "site" {
  bucket = aws_s3_bucket.site.bucket

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "site" {
  bucket = aws_s3_bucket.site.bucket

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# What was served stays there for 30 days after it was replaced.
resource "aws_s3_bucket_versioning" "site" {
  bucket = aws_s3_bucket.site.bucket

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "site" {
  bucket = aws_s3_bucket.site.bucket

  rule {
    id     = "old-versions"
    status = "Enabled"

    filter {}

    expiration {
      expired_object_delete_marker = true
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  depends_on = [aws_s3_bucket_versioning.site]
}

resource "aws_s3_bucket_policy" "site" {
  bucket = aws_s3_bucket.site.bucket

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "OnlyThisDistributionReads"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.site.arn}/*"
        Condition = { StringEquals = { "aws:SourceArn" = aws_cloudfront_distribution.site.arn } }
      },
      {
        # So that a missing file is a 404, which CloudFront keeps, and not a 403, which it asks for again each time.
        # A visitor cannot reach the list: edge.js lets no request through to the bucket itself.
        Sid       = "MissingMeansMissing"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.site.arn
        Condition = { StringEquals = { "aws:SourceArn" = aws_cloudfront_distribution.site.arn } }
      },
      {
        Sid       = "TlsOnly"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.site.arn, "${aws_s3_bucket.site.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.site]
}

resource "aws_cloudfront_origin_access_control" "site" {
  name                              = "cloud-labs-site"
  description                       = "Signs what CloudFront asks the bucket."
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

locals {
  # With its brackets, because Terraform takes text between two slashes for a pattern.
  edge = replace(file("${path.module}/edge.js"), "[/* addresses */]", "[${join(", ", [for address in sort(var.addresses) : jsonencode(address)])}]")

  # The receiver on AWS, from the same file that the page reads. With the quote after it, for the same reason.
  receiver = jsondecode(file("${path.module}/../../packages/core/data/receivers.json")).aws
  # The arena's two addresses, from the file that the page is built with. One that is null adds nothing.
  arena   = jsondecode(file("${path.module}/../../packages/core/data/arena.json"))
  doors   = [for one in [local.arena.start, local.arena.read] : one if one != null]
  headers = replace(file("${path.module}/headers.js"), "/* receiver *//* door */\"", "${join(" ", concat([local.receiver], local.doors))}\"")
}

# L1: the one header that no policy that AWS provides can set. Only this copy's own receiver may be called from its pages.
resource "aws_cloudfront_function" "headers" {
  name    = "cloud-labs-site-headers"
  comment = "Lets the pages call GitHub, the receiver on AWS and the arena there, and nothing else."
  runtime = "cloudfront-js-2.0"
  code    = local.headers
  publish = true

  lifecycle {
    precondition {
      condition     = can(regex("^https://[a-z0-9]+([.-][a-z0-9]+)*\\.[a-z]{2,}$", local.receiver))
      error_message = "receivers.json: the receiver on AWS is not an address of the form https://name."
    }
    precondition {
      condition = (
        (local.arena.start == null || can(regex("^https://[a-z0-9]{10,64}\\.lambda-url\\.eu-west-2\\.on\\.aws$", local.arena.start))) &&
        (local.arena.read == null || can(regex("^https://([a-z0-9]([a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}$", local.arena.read)))
      )
      error_message = "arena.json: start is https://name.lambda-url.eu-west-2.on.aws, read is https://host without a path."
    }
  }
}

resource "aws_cloudfront_function" "edge" {
  name    = "cloud-labs-site"
  comment = "Keeps addresses that do not exist away from the storage."
  runtime = "cloudfront-js-2.0"
  code    = local.edge
  publish = true

  lifecycle {
    precondition {
      condition     = length(local.edge) <= 10240
      error_message = "CloudFront takes 10 KB of code for a function."
    }
  }
}

# The copy's own name under the owner's domain: aws.oplf.dev. The dns stack makes the record from dns/names.json, and a test of
# the deploy keeps the two the same (the site's workflow does not run on a change in dns/). CloudFront takes a certificate for
# it only from ACM in us-east-1. ACM gives it once the CNAME that it asks for is in the zone: the deploy prints that record after
# the apply, for the dns stack's variable DNS_PROOFS (dns/README.md). Until ACM says ISSUED the distribution keeps only its own
# *.cloudfront.net name, which stays in any case; the first deploy after that adds the name. Nothing waits in between.
#
# The front door, oplf.dev, comes through Cloudflare's proxy, which asks this distribution for oplf.dev itself: Cloudflare sends
# that name as Host and in TLS (SNI), and checks the certificate against it (Full strict). Only its Enterprise plan can send
# another name. So the distribution answers for the apex too, with a second certificate, for both names, proven the same way
# (ACM keeps one record per name in an account, so aws.oplf.dev's stays as it is and only the apex's is new). Once ACM says
# ISSUED, the distribution moves to it and takes both names. A certificate's names never change in place: ACM would replace
# it, and a deploy never replaces or deletes. So the first one stays; nothing uses it any more, ACM then no longer renews it,
# and the deploy no longer looks at it. If ACM ever stops calling the one in use ISSUED (it expires because its records left
# the zone), the names fall back to what is left here, and the dns stack's look of the names is red.
locals {
  name  = "aws.oplf.dev"
  front = "oplf.dev"

  # Known only after a refresh: in the plan that makes a certificate it is not, and the apply then finds it pending.
  certified       = aws_acm_certificate.site.status == "ISSUED"
  front_certified = aws_acm_certificate.front.status == "ISSUED"

  aliases     = local.front_certified ? [local.front, local.name] : local.certified ? [local.name] : []
  certificate = local.front_certified ? aws_acm_certificate.front.arn : local.certified ? aws_acm_certificate.site.arn : null
}

resource "aws_acm_certificate" "site" {
  provider          = aws.us_east_1
  domain_name       = local.name
  validation_method = "DNS"

  lifecycle {
    # Never a wildcard: the zone's CAA records allow none.
    precondition {
      condition     = can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*\\.[a-z]{2,63}$", local.name))
      error_message = "The copy's name on AWS has to be a plain lower-case name, not a wildcard."
    }
  }
}

resource "aws_acm_certificate" "front" {
  provider                  = aws.us_east_1
  domain_name               = local.front
  subject_alternative_names = [local.name]
  validation_method         = "DNS"

  lifecycle {
    # The apex itself, and the copy's name right under it: never a wildcard, never a name of someone else's.
    precondition {
      condition     = can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?\\.[a-z]{2,63}$", local.front)) && endswith(local.name, ".${local.front}")
      error_message = "The front door has to be a plain apex, with the copy's name under it."
    }
  }
}

# Switched off until it is on the free plan, because without the plan a flood of requests would cost money.
resource "aws_cloudfront_distribution" "site" {
  enabled         = var.on_free_plan
  comment         = "cloud-labs site"
  aliases         = local.aliases
  http_version    = "http2and3"
  is_ipv6_enabled = true

  origin {
    origin_id                = "bucket"
    domain_name              = aws_s3_bucket.site.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.site.id
  }

  # The free plan allows only the policies that AWS provides.
  default_cache_behavior {
    target_origin_id           = "bucket"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = "658327ea-f89d-4fab-a63d-7e88639e58f6" # CachingOptimized: no query string, cookie or header makes a new copy
    response_headers_policy_id = "67f7725c-6f97-4210-82d7-5512b31e9d03" # SecurityHeadersPolicy

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.edge.arn
    }

    function_association {
      event_type   = "viewer-response"
      function_arn = aws_cloudfront_function.headers.arn
    }
  }

  custom_error_response {
    error_code            = 404
    response_code         = 404
    response_page_path    = "/404.html"
    error_caching_min_ttl = 86400
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  # Its own *.cloudfront.net name keeps CloudFront's certificate whatever this says.
  viewer_certificate {
    # Left out, not false, next to ACM's: the provider takes the two as conflicting when both are set.
    cloudfront_default_certificate = local.certificate == null ? true : null
    acm_certificate_arn            = local.certificate
    ssl_support_method             = local.certificate == null ? null : "sni-only"
    minimum_protocol_version       = local.certificate == null ? "TLSv1" : "TLSv1.2_2021"
  }

  lifecycle {
    # The plan brings its own firewall, and AWS attaches it.
    ignore_changes = [web_acl_id]
  }
}
