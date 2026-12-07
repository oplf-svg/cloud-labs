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
  headers  = replace(file("${path.module}/headers.js"), "/* receiver */\"", "${local.receiver}\"")
}

# L1: the one header that no policy that AWS provides can set. Only this copy's own receiver may be called from its pages.
resource "aws_cloudfront_function" "headers" {
  name    = "cloud-labs-site-headers"
  comment = "Lets the pages call GitHub and the receiver on AWS, and nothing else."
  runtime = "cloudfront-js-2.0"
  code    = local.headers
  publish = true

  lifecycle {
    precondition {
      condition     = can(regex("^https://[a-z0-9]+([.-][a-z0-9]+)*\\.[a-z]{2,}$", local.receiver))
      error_message = "receivers.json: the receiver on AWS is not an address of the form https://name."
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
# The apex (the front door) later: a second certificate, for both names, next to this one (and in the deploy's STACK), proven the
# same way; then the distribution points at it. A certificate's names never change in place: ACM would replace it, and a deploy
# never replaces or deletes, so this one is removed afterwards by a person, if at all. If ACM ever stops calling this one ISSUED
# (it expires because its record left the zone), the name falls back to nothing here, and the dns stack's look of the name is red.
locals {
  name = "aws.oplf.dev"

  # Known only after a refresh: in the plan that makes the certificate it is not, and the apply then finds it pending.
  certified = aws_acm_certificate.site.status == "ISSUED"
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

# Switched off until it is on the free plan, because without the plan a flood of requests would cost money.
resource "aws_cloudfront_distribution" "site" {
  enabled         = var.on_free_plan
  comment         = "cloud-labs site"
  aliases         = local.certified ? [local.name] : []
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
    cloudfront_default_certificate = local.certified ? null : true
    acm_certificate_arn            = local.certified ? aws_acm_certificate.site.arn : null
    ssl_support_method             = local.certified ? "sni-only" : null
    minimum_protocol_version       = local.certified ? "TLSv1.2_2021" : "TLSv1"
  }

  lifecycle {
    # The plan brings its own firewall, and AWS attaches it.
    ignore_changes = [web_acl_id]
  }
}
