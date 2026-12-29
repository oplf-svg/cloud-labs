# The dns stack against a mocked Cloudflare: nothing real is called. example.com is a name kept for examples (RFC 2606).

mock_provider "cloudflare" {
  mock_data "cloudflare_zone" {
    defaults = { id = "0123456789abcdef0123456789abcdef", account = { id = "fedcba9876543210fedcba9876543210" } }
  }
  mock_resource "cloudflare_load_balancer_monitor" {
    defaults = { id = "monitor-of-the-test" }
  }
  mock_resource "cloudflare_load_balancer_pool" {
    defaults = { id = "pool-of-the-test" }
  }
}

# Without the balancer unless a run says otherwise, whatever names.json says: the runs that want it set it.
variables {
  domain   = "example.com"
  balancer = false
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
  assert {
    condition     = cloudflare_zone_setting.ssl.setting_id == "ssl" && cloudflare_zone_setting.ssl.value == "strict"
    error_message = "Cloudflare must reach a copy only over HTTPS, to a certificate valid for the name: Full (strict)."
  }
}

run "only_the_clouds_cas_may_issue_and_no_wildcard" {
  command = plan

  assert {
    condition     = cloudflare_universal_ssl_setting.edge.enabled == false && cloudflare_universal_ssl_setting.edge.zone_id == "0123456789abcdef0123456789abcdef"
    error_message = "Without a front door Cloudflare's own certificate is off, so that it adds no CAA records of its CAs."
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

run "no_front_door_until_a_person_names_one" {
  command = plan

  variables {
    copies = { aws = "d111111abcdef8.cloudfront.net", azure = "lively-sea-0a1b2c3d4.azurestaticapps.net" }
  }

  assert {
    condition     = length(cloudflare_dns_record.front) == 0 && length(cloudflare_load_balancer.front) == 0 && length(cloudflare_load_balancer_pool.front) == 0
    error_message = "Without front, nothing stands at the apex."
  }
  assert {
    condition     = length(cloudflare_dns_record.www) == 0 && length(cloudflare_ruleset.www) == 0
    error_message = "Without a front door there is no www: nothing to send it to."
  }
}

run "the_front_door_is_the_apex_proxied_to_the_front_copy" {
  command = plan

  variables {
    copies = { aws = "d111111abcdef8.cloudfront.net", azure = "lively-sea-0a1b2c3d4.azurestaticapps.net" }
    front  = "aws"
  }

  assert {
    condition     = cloudflare_dns_record.front[0].name == "example.com" && cloudflare_dns_record.front[0].type == "CNAME" && cloudflare_dns_record.front[0].content == "d111111abcdef8.cloudfront.net"
    error_message = "The apex is a CNAME to the front copy's own host."
  }
  assert {
    condition     = cloudflare_dns_record.front[0].proxied == true && cloudflare_dns_record.copy["azure"].proxied == false && cloudflare_dns_record.copy["aws"].proxied == false
    error_message = "Only the apex is proxied; each copy's own name keeps its cloud's certificate."
  }
  assert {
    condition     = length(cloudflare_load_balancer.front) == 0 && length(cloudflare_workers_route.front) == 0 && keys(cloudflare_workers_script.front) == ["azure"]
    error_message = "No balancer until names.json takes it; the Worker of Azure stands, for a flip, but has no route while the front answers for the apex itself."
  }
  assert {
    condition     = cloudflare_universal_ssl_setting.edge.enabled == true
    error_message = "With a front door, Cloudflare's own certificate is on, for the proxied apex."
  }
}

run "the_front_doors_rules_are_the_free_plans" {
  command = plan

  assert {
    condition     = cloudflare_bot_management.fight.fight_mode == false && cloudflare_bot_management.fight.zone_id == "0123456789abcdef0123456789abcdef"
    error_message = "Bot Fight Mode stays off until a reviewed change of names.json: it sets a cookie and challenges our looks. The stack sets no other bot setting."
  }
  assert {
    condition     = cloudflare_ruleset.rate.phase == "http_ratelimit" && length(cloudflare_ruleset.rate.rules) == 1 && cloudflare_ruleset.rate.rules[0].action == "block"
    error_message = "One rate rule, which is all the free plan has."
  }
  assert {
    condition     = cloudflare_ruleset.rate.rules[0].ratelimit.period == 10 && cloudflare_ruleset.rate.rules[0].ratelimit.mitigation_timeout == 10 && cloudflare_ruleset.rate.rules[0].ratelimit.characteristics == tolist(["cf.colo.id", "ip.src"])
    error_message = "The free plan counts by address over 10 seconds and blocks for 10."
  }
  assert {
    condition     = cloudflare_ruleset.cache.phase == "http_request_cache_settings" && length(cloudflare_ruleset.cache.rules) == 2 && cloudflare_ruleset.cache.rules[0].action_parameters.cache == false
    error_message = "The first rule keeps nothing: the free plan keeps an answer 2 hours at least, which would hide a deploy."
  }
  assert {
    condition     = cloudflare_ruleset.cache.rules[0].expression == "(http.host eq \"example.com\" and not starts_with(http.request.uri.path, \"/_astro/\"))"
    error_message = "Only the build's hashed files under /_astro/ are left to Cloudflare's own caching."
  }
  assert {
    condition     = cloudflare_ruleset.cache.rules[1].expression == "(http.host eq \"example.com\" and starts_with(http.request.uri.path, \"/_astro/\"))" && cloudflare_ruleset.cache.rules[1].action_parameters.browser_ttl.mode == "respect_origin" && cloudflare_ruleset.cache.rules[1].action_parameters.cache == null && cloudflare_ruleset.cache.rules[1].action_parameters.edge_ttl == null
    error_message = "For the hashed files, only how long browsers keep them is said: as the copy says."
  }
}

run "google_is_a_front_by_its_worker" {
  command = plan

  variables {
    copies = { aws = "d111111abcdef8.cloudfront.net", azure = "lively-sea-0a1b2c3d4.azurestaticapps.net", gcp = "oplf-cloud-labs.web.app" }
    front  = "gcp"
  }

  assert {
    condition     = cloudflare_workers_route.front[0].script == "front-door-gcp" && one(cloudflare_workers_script.front["gcp"].bindings).text == "https://gcp.example.com"
    error_message = "The apex goes to Google's Worker, which asks the copy at gcp."
  }
  assert {
    condition     = toset(keys(cloudflare_workers_script.front)) == toset(["azure", "gcp"]) && cloudflare_dns_record.front[0].content == "d111111abcdef8.cloudfront.net"
    error_message = "Both Workers stand, for a flip by the route alone; the record stays at the copy that answers for the apex."
  }
}

run "a_front_that_is_not_ours_is_refused" {
  command = plan

  variables {
    copies = { aws = "d111111abcdef8.cloudfront.net" }
    front  = "oracle"
  }

  expect_failures = [var.front]
}

run "the_front_must_be_a_copy_that_answers" {
  command = plan

  variables {
    copies = { aws = "d111111abcdef8.cloudfront.net" }
    front  = "azure"
  }

  expect_failures = [var.front]
}

run "the_balancer_tries_the_front_first_and_fails_over_to_the_other" {
  command = plan

  variables {
    copies   = { aws = "d111111abcdef8.cloudfront.net", azure = "lively-sea-0a1b2c3d4.azurestaticapps.net", gcp = "oplf-cloud-labs.web.app" }
    front    = "aws"
    balancer = true
  }

  assert {
    condition     = cloudflare_load_balancer_pool.front["gcp"].origins[0].address == "gcp.example.com" && cloudflare_load_balancer_pool.front["gcp"].origins[0].header.host == tolist(["gcp.example.com"])
    error_message = "Google's pool at its own name, as address and Host."
  }
  assert {
    condition     = toset(keys(cloudflare_workers_script.front)) == toset(["azure", "gcp"]) && length(cloudflare_workers_route.front) == 0
    error_message = "With the balancer the Workers stand, for a flip by hand, and none has a route."
  }
  assert {
    condition     = cloudflare_load_balancer.front[0].enabled == true && alltrue([for pool in cloudflare_load_balancer_pool.front : pool.enabled == true])
    error_message = "The balancer and its pools are said to be on, so that turning one off shows as drift."
  }
  assert {
    condition     = cloudflare_load_balancer.front[0].adaptive_routing.failover_across_pools == true
    error_message = "A copy that cannot be reached is tried at the next pool at once: each pool has one endpoint."
  }

  assert {
    condition     = cloudflare_load_balancer.front[0].name == "example.com" && cloudflare_load_balancer.front[0].proxied == true && cloudflare_load_balancer.front[0].steering_policy == "off"
    error_message = "The balancer takes the apex, proxied, and keeps to the order of its pools."
  }
  assert {
    condition     = cloudflare_load_balancer_pool.front["aws"].origins[0].address == "d111111abcdef8.cloudfront.net" && cloudflare_load_balancer_pool.front["azure"].origins[0].address == "azure.example.com"
    error_message = "AWS's pool at its copy's own host; Azure's at its own name under the domain."
  }
  assert {
    condition     = cloudflare_load_balancer_pool.front["aws"].origins[0].header == null && cloudflare_load_balancer_pool.front["azure"].origins[0].header.host == tolist(["azure.example.com"])
    error_message = "Only Azure's endpoint sets Host, to its own name: AWS answers for the apex itself."
  }
  assert {
    condition     = alltrue([for pool in cloudflare_load_balancer_pool.front : pool.account_id == "fedcba9876543210fedcba9876543210" && pool.check_regions == tolist(["WEU"])])
    error_message = "The pools are in the zone's account, checked from the one region of names.json."
  }
  assert {
    condition     = cloudflare_load_balancer_monitor.files[0].path == "/files.txt" && cloudflare_load_balancer_monitor.files[0].type == "https" && cloudflare_load_balancer_monitor.files[0].header["Host"] == tolist(["example.com"]) && cloudflare_load_balancer_monitor.files[0].allow_insecure == false && cloudflare_load_balancer_monitor.files[0].expected_body == "index.html"
    error_message = "The monitor asks each copy for /files.txt as a visitor of the apex would, and checks its certificate."
  }
}

run "the_balancer_needs_both_copies" {
  command = plan

  variables {
    copies   = { aws = "d111111abcdef8.cloudfront.net" }
    front    = "aws"
    balancer = true
  }

  expect_failures = [var.front]
}

run "azure_without_the_balancer_is_a_worker_at_its_own_name" {
  command = plan

  variables {
    copies = { aws = "d111111abcdef8.cloudfront.net", azure = "lively-sea-0a1b2c3d4.azurestaticapps.net" }
    front  = "azure"
  }

  assert {
    condition     = cloudflare_dns_record.front[0].content == "d111111abcdef8.cloudfront.net" && cloudflare_dns_record.front[0].proxied == true
    error_message = "The record stays a proxied CNAME to the copy that answers for the apex; the Worker takes the requests."
  }
  assert {
    condition     = cloudflare_workers_route.front[0].pattern == "example.com/*" && cloudflare_workers_route.front[0].script == "front-door-azure"
    error_message = "The Worker takes every request to the apex, and nothing else."
  }
  assert {
    condition     = one(cloudflare_workers_script.front["azure"].bindings).name == "ORIGIN" && one(cloudflare_workers_script.front["azure"].bindings).text == "https://azure.example.com"
    error_message = "The Worker asks the copy on Azure at its own name."
  }
  assert {
    condition     = alltrue([for script in cloudflare_workers_script.front : script.account_id == "fedcba9876543210fedcba9876543210" && script.logpush == false && script.observability.enabled == false])
    error_message = "The Worker logs nothing."
  }
  assert {
    condition     = length(cloudflare_workers_script_subdomain.front) == 1 && alltrue([for one in cloudflare_workers_script_subdomain.front : one.enabled == false && one.previews_enabled == false])
    error_message = "The Worker is not also at the account's workers.dev name."
  }
}

run "with_the_balancer_azure_comes_first_and_the_record_stays_at_aws" {
  command = plan

  variables {
    copies   = { aws = "d111111abcdef8.cloudfront.net", azure = "lively-sea-0a1b2c3d4.azurestaticapps.net", gcp = "oplf-cloud-labs.web.app" }
    front    = "azure"
    balancer = true
  }

  override_resource {
    target          = cloudflare_load_balancer_pool.front["aws"]
    override_during = plan
    values          = { id = "pool-aws" }
  }
  override_resource {
    target          = cloudflare_load_balancer_pool.front["azure"]
    override_during = plan
    values          = { id = "pool-azure" }
  }
  override_resource {
    target          = cloudflare_load_balancer_pool.front["gcp"]
    override_during = plan
    values          = { id = "pool-gcp" }
  }

  assert {
    condition     = cloudflare_dns_record.front[0].content == "d111111abcdef8.cloudfront.net" && length(cloudflare_workers_route.front) == 0
    error_message = "The record, which answers when the balancer is off, points only at a copy that answers for the apex, and with the balancer no Worker has a route."
  }
  assert {
    condition     = cloudflare_load_balancer.front[0].default_pools == tolist(["pool-azure", "pool-aws", "pool-gcp"]) && cloudflare_load_balancer.front[0].fallback_pool == "pool-aws"
    error_message = "Azure first, as front says, then AWS and Google; AWS the fallback."
  }
}

run "azure_alone_cannot_be_the_front" {
  command = plan

  variables {
    copies = { azure = "lively-sea-0a1b2c3d4.azurestaticapps.net" }
    front  = "azure"
  }

  expect_failures = [var.front]
}

run "the_balancer_needs_all_three_copies" {
  command = plan

  variables {
    copies   = { aws = "d111111abcdef8.cloudfront.net", azure = "lively-sea-0a1b2c3d4.azurestaticapps.net" }
    front    = "aws"
    balancer = true
  }

  expect_failures = [var.front]
}

run "www_goes_to_the_apex_with_the_same_path_and_query" {
  command = plan

  variables {
    copies = { aws = "d111111abcdef8.cloudfront.net", azure = "lively-sea-0a1b2c3d4.azurestaticapps.net" }
    front  = "azure"
  }

  assert {
    condition     = cloudflare_dns_record.www[0].name == "www.example.com" && cloudflare_dns_record.www[0].type == "AAAA" && cloudflare_dns_record.www[0].content == "100::" && cloudflare_dns_record.www[0].proxied == true
    error_message = "www is proxied, at an address that leads nowhere."
  }
  assert {
    condition     = cloudflare_ruleset.www[0].phase == "http_request_dynamic_redirect" && length(cloudflare_ruleset.www[0].rules) == 1 && cloudflare_ruleset.www[0].rules[0].action == "redirect" && cloudflare_ruleset.www[0].rules[0].expression == "(http.host eq \"www.example.com\")"
    error_message = "One redirect rule, for www alone."
  }
  assert {
    condition     = cloudflare_ruleset.www[0].rules[0].action_parameters.from_value.status_code == 301 && cloudflare_ruleset.www[0].rules[0].action_parameters.from_value.preserve_query_string == true && cloudflare_ruleset.www[0].rules[0].action_parameters.from_value.target_url.expression == "concat(\"https://example.com\", http.request.uri.path)"
    error_message = "For good, to the same path and query on the apex."
  }
}

run "a_proof_at_www_is_refused" {
  command = plan

  variables {
    proofs = { "www" = { type = "TXT", content = "example" } }
  }

  expect_failures = [var.proofs]
}

run "the_fallback_is_the_copy_that_answers_for_the_apex" {
  command = plan

  variables {
    copies   = { aws = "d111111abcdef8.cloudfront.net", azure = "lively-sea-0a1b2c3d4.azurestaticapps.net", gcp = "oplf-cloud-labs.web.app" }
    front    = "aws"
    balancer = true
  }

  override_resource {
    target          = cloudflare_load_balancer_pool.front["aws"]
    override_during = plan
    values          = { id = "pool-aws" }
  }
  override_resource {
    target          = cloudflare_load_balancer_pool.front["azure"]
    override_during = plan
    values          = { id = "pool-azure" }
  }
  override_resource {
    target          = cloudflare_load_balancer_pool.front["gcp"]
    override_during = plan
    values          = { id = "pool-gcp" }
  }

  assert {
    condition     = cloudflare_load_balancer.front[0].default_pools == tolist(["pool-aws", "pool-azure", "pool-gcp"]) && cloudflare_load_balancer.front[0].fallback_pool == "pool-aws"
    error_message = "With AWS first, the fallback is AWS too, not the second pool."
  }
}
