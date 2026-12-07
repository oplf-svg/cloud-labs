# The dns stack against a mocked Cloudflare: nothing real is called. example.com is a name kept for examples (RFC 2606).

mock_provider "cloudflare" {
  mock_data "cloudflare_zone" {
    defaults = { id = "zone-of-the-test" }
  }
}

variables {
  domain = "example.com"
}

run "the_zone_is_signed_and_takes_https_only" {
  command = plan

  assert {
    condition     = cloudflare_zone_dnssec.domain.status == "active"
    error_message = "DNSSEC must be on."
  }
  assert {
    condition     = cloudflare_zone_setting.always_use_https.setting_id == "always_use_https" && cloudflare_zone_setting.always_use_https.value == "on"
    error_message = "Always HTTPS must be on."
  }
  assert {
    condition     = cloudflare_zone_setting.min_tls_version.setting_id == "min_tls_version" && cloudflare_zone_setting.min_tls_version.value == "1.2"
    error_message = "TLS below 1.2 must be refused."
  }
}

run "only_the_clouds_cas_may_issue_and_no_wildcard" {
  command = plan

  assert {
    condition     = cloudflare_universal_ssl_setting.off.enabled == false && cloudflare_universal_ssl_setting.off.zone_id == "zone-of-the-test"
    error_message = "Cloudflare's own certificate must be off, or it adds CAA records of its own CAs."
  }

  assert {
    condition = toset([for record in cloudflare_dns_record.caa_issue : record.data.value]) == toset([
      "amazon.com", "amazontrust.com", "awstrust.com", "amazonaws.com", "digicert.com", "letsencrypt.org", "pki.goog",
    ])
    error_message = "CAA must name exactly the CAs of the three clouds' own certificates."
  }
  assert {
    condition     = alltrue([for record in cloudflare_dns_record.caa_issue : record.type == "CAA" && record.data.tag == "issue" && record.data.flags == 0 && record.name == "example.com"])
    error_message = "Each CA stands in its own issue record at the apex."
  }
  assert {
    condition     = cloudflare_dns_record.caa_no_wildcard.data.tag == "issuewild" && cloudflare_dns_record.caa_no_wildcard.data.value == ";"
    error_message = "No CA may issue a wildcard."
  }
}

run "no_name_until_a_copy_answers_for_it" {
  command = plan

  assert {
    condition     = length(cloudflare_dns_record.copy) == 0
    error_message = "Without copies, the stack must make no name that points anywhere."
  }
}

run "each_copy_its_own_name_not_proxied" {
  command = plan

  variables {
    copies = {
      aws   = "d111111abcdef8.cloudfront.net"
      azure = "lively-sea-0a1b2c3d4.azurestaticapps.net"
      gcp   = "oplf-cloud-labs.web.app"
    }
  }

  assert {
    condition     = cloudflare_dns_record.copy["aws"].name == "aws.example.com" && cloudflare_dns_record.copy["aws"].type == "CNAME"
    error_message = "aws. is a CNAME to CloudFront."
  }
  assert {
    condition     = cloudflare_dns_record.copy["azure"].name == "azure.example.com" && cloudflare_dns_record.copy["azure"].type == "CNAME"
    error_message = "azure. is a CNAME to the static web app."
  }
  assert {
    condition     = cloudflare_dns_record.copy["gcp"].name == "gcp.example.com" && cloudflare_dns_record.copy["gcp"].type == "CNAME" && cloudflare_dns_record.copy["gcp"].content == "oplf-cloud-labs.web.app"
    error_message = "gcp. is a CNAME to the site's own web.app host, which is also Firebase's proof."
  }
  assert {
    condition     = alltrue([for record in cloudflare_dns_record.copy : record.proxied == false && record.ttl == 300])
    error_message = "No copy is proxied: each cloud serves its own certificate."
  }
}

run "a_copy_that_points_elsewhere_is_refused" {
  command = plan

  variables {
    copies = { aws = "victim.s3-website.eu-west-2.amazonaws.com" }
  }

  expect_failures = [var.copies]
}

run "an_address_for_a_cname_cloud_is_refused" {
  command = plan

  variables {
    copies = { azure = "192.0.2.10" }
  }

  expect_failures = [var.copies]
}

run "the_copy_on_google_points_only_at_its_own_host" {
  command = plan

  variables {
    copies = { gcp = "someone-else.web.app" }
  }

  expect_failures = [var.copies]
}

run "the_copy_on_google_is_never_an_address_again" {
  command = plan

  variables {
    copies = { gcp = "192.0.2.10" }
  }

  expect_failures = [var.copies]
}

run "a_cloud_that_is_not_ours_is_refused" {
  command = plan

  variables {
    copies = { oracle = "192.0.2.10" }
  }

  expect_failures = [var.copies]
}

run "a_domain_with_a_capital_or_a_trailing_dot_is_refused" {
  command = plan

  variables {
    domain = "Example.com."
  }

  expect_failures = [var.domain]
}

run "proofs_are_made_as_declared" {
  command = plan

  variables {
    proofs = {
      "_0123abcd.aws"       = { type = "CNAME", content = "_4567ef.example.acm-validations.aws" }
      "_acme-challenge.gcp" = { type = "TXT", content = "challenge-example" }
    }
  }

  assert {
    condition     = cloudflare_dns_record.proof["_0123abcd.aws"].name == "_0123abcd.aws.example.com" && cloudflare_dns_record.proof["_acme-challenge.gcp"].type == "TXT"
    error_message = "A proof stands at its name under the domain, as declared."
  }
  assert {
    condition     = alltrue([for record in cloudflare_dns_record.proof : record.proxied == false])
    error_message = "No proof is proxied."
  }
}

run "a_proof_of_another_type_is_refused" {
  command = plan

  variables {
    proofs = { "x" = { type = "A", content = "192.0.2.1" } }
  }

  expect_failures = [var.proofs]
}

run "a_proof_at_a_copys_own_name_is_refused" {
  command = plan

  variables {
    proofs = { "gcp" = { type = "TXT", content = "hosting-site=example" } }
  }

  expect_failures = [var.proofs]
}
