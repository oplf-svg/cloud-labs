# The front door: the apex, proxied through Cloudflare (dns/README.md, "The front door").
#
# var.front names the copy that answers the apex, and only a person changes it (DNS_FRONT, then an approved run): the manual
# flip. The apex's record points only at a copy that answers for the apex itself (names.json's front.apex: AWS). Every other
# copy (Azure, Google) has a Worker that asks it at its own name, and the front's Worker has the apex's route. All of them
# stand, so that a flip, even one made by hand in the dashboard while AWS is down, moves only the route. Once the owner has
# taken Cloudflare's load balancer and names.json says balancer, the balancer takes the apex before the record and no Worker
# has a route: it sends visitors to the front copy first, and to the others in order while it fails its monitor. The Workers
# stand all the same, so that a person can still move the apex by hand if the balancer is wrong, gone or not paid for.

locals {
  front    = local.names.front
  balanced = (var.balancer == null ? local.front.balancer : var.balancer) && var.front != ""
  # The front copy first, then the other: the balancer's order.
  order = var.front == "" ? [] : concat([var.front], [for cloud in local.front.clouds : cloud if cloud != var.front])
  # The record's target: the front copy if it answers for the apex, else the first that does (only with the balancer).
  apex = var.front == "" ? "" : (contains(local.front.apex, var.front) ? var.front : local.front.apex[0])
  # A Worker for each copy that does not answer for the apex and has a name; without the balancer, the route for the front's.
  workers = var.front != "" ? toset([for cloud in keys(local.front.own_name) : cloud if contains(keys(var.copies), cloud)]) : toset([])
  route   = var.front != "" && !local.balanced && !contains(local.front.apex, var.front)
}

resource "cloudflare_dns_record" "front" {
  count   = var.front == "" ? 0 : 1
  zone_id = local.zone
  name    = var.domain
  type    = "CNAME"
  content = var.copies[local.apex]
  proxied = true
  # Cloudflare's own for a proxied record.
  ttl = 1
  # Never proxied before Cloudflare checks the copy's certificate, has its own, and keeps to its rules.
  depends_on = [cloudflare_zone_setting.ssl, cloudflare_universal_ssl_setting.edge, cloudflare_ruleset.cache, cloudflare_ruleset.rate]
}

# The Worker of each copy that does not answer for the apex (infra/worker.js): GET and HEAD only, no cookie either way, no log.
resource "cloudflare_workers_script" "front" {
  for_each    = local.workers
  account_id  = data.cloudflare_zone.domain.account.id
  script_name = "front-door-${each.key}"
  main_module = "worker.js"
  content     = file("${path.module}/worker.js")
  bindings = [{
    name = "ORIGIN"
    type = "plain_text"
    text = "https://${local.front.own_name[each.key]}.${var.domain}"
  }]
  compatibility_date = "2026-12-01"
  logpush            = false
  observability      = { enabled = false }
}

# Only on the apex: not at the account's workers.dev name, where it would be a door of its own.
resource "cloudflare_workers_script_subdomain" "front" {
  for_each         = local.workers
  account_id       = data.cloudflare_zone.domain.account.id
  script_name      = cloudflare_workers_script.front[each.key].script_name
  enabled          = false
  previews_enabled = false
}

resource "cloudflare_workers_route" "front" {
  count   = local.route ? 1 : 0
  zone_id = local.zone
  pattern = "${var.domain}/*"
  script  = cloudflare_workers_script.front[var.front].script_name
  # The apex goes to the Worker only once it is there, and not also at workers.dev.
  depends_on = [cloudflare_workers_script_subdomain.front, cloudflare_dns_record.front]
}

# What Cloudflare keeps at the apex: only the build's hashed files under /_astro/, whose name changes with their content, as long
# as the copy says. Nothing else, pages and /files.txt included: the free plan keeps an answer for 2 hours at least, and the copy
# on AWS asks shared caches to keep pages a year, so a page kept at the edge would hide a deploy. Browsers keep to the copy's
# own Cache-Control: without the second rule, Cloudflare's four hours for the whole zone would take the place of the zero with which
# a copy answers for a file that it does not have, or not yet.
resource "cloudflare_ruleset" "cache" {
  zone_id = local.zone
  name    = "front door: cache"
  kind    = "zone"
  phase   = "http_request_cache_settings"
  rules = [{
    ref         = "only_hashed_files"
    description = "Only the build's hashed files are kept"
    expression  = "(http.host eq \"${var.domain}\" and not starts_with(http.request.uri.path, \"${local.front.kept}\"))"
    action      = "set_cache_settings"
    action_parameters = {
      cache = false
    }
    }, {
    ref         = "browsers_as_the_copy_says"
    description = "Browsers keep a hashed file as long as the copy says"
    expression  = "(http.host eq \"${var.domain}\" and starts_with(http.request.uri.path, \"${local.front.kept}\"))"
    action      = "set_cache_settings"
    action_parameters = {
      browser_ttl = { mode = "respect_origin" }
    }
  }]
}

# The free plan's one rate rule: by address, in each data centre, as names.json says.
resource "cloudflare_ruleset" "rate" {
  zone_id = local.zone
  name    = "front door: rate"
  kind    = "zone"
  phase   = "http_ratelimit"
  rules = [{
    ref         = "one_address_too_fast"
    description = "One address, too many requests"
    expression  = "(http.request.uri.path contains \"/\")"
    action      = "block"
    ratelimit = {
      characteristics     = ["cf.colo.id", "ip.src"]
      period              = local.front.rate.period
      requests_per_period = local.front.rate.requests
      mitigation_timeout  = local.front.rate.timeout
    }
  }]
}

# Bot Fight Mode as names.json says (off until the owner decides: it sets a cookie, and challenges our looks), and nothing else
# of the bot settings: the block of AI crawlers waits for the owner's word too.
resource "cloudflare_bot_management" "fight" {
  zone_id    = local.zone
  fight_mode = local.front.bot_fight_mode
}

# The balancer: only once names.json says the owner took it. It checks each copy at /files.txt with its certificate, and that the
# list names index.html: a copy that answers for the apex as the apex, the other at its own name (names.json's own_name), which
# its endpoint sets as Host.
resource "cloudflare_load_balancer_monitor" "files" {
  count          = local.balanced ? 1 : 0
  account_id     = data.cloudflare_zone.domain.account.id
  description    = "front door: /files.txt"
  type           = "https"
  method         = "GET"
  path           = "/files.txt"
  header         = { Host = [var.domain] }
  expected_codes = "200"
  expected_body  = "index.html"
  interval       = 60
  timeout        = 5
  retries        = 2
  allow_insecure = false
}

resource "cloudflare_load_balancer_pool" "front" {
  for_each      = local.balanced ? toset(local.front.clouds) : toset([])
  account_id    = data.cloudflare_zone.domain.account.id
  name          = "front-${each.key}"
  monitor       = cloudflare_load_balancer_monitor.files[0].id
  check_regions = local.front.check_regions
  # Said, so that a pool turned off in the dashboard shows as drift.
  enabled = true
  origins = [{
    name    = each.key
    address = contains(local.front.apex, each.key) ? var.copies[each.key] : "${local.front.own_name[each.key]}.${var.domain}"
    header  = contains(local.front.apex, each.key) ? null : { host = ["${local.front.own_name[each.key]}.${var.domain}"] }
    enabled = true
  }]
  # A pool that goes (a cloud taken out of front.clouds) goes only after the balancer no longer names it.
  lifecycle {
    create_before_destroy = true
  }
}

resource "cloudflare_load_balancer" "front" {
  count   = local.balanced ? 1 : 0
  zone_id = local.zone
  name    = var.domain
  proxied = true
  # Said, so that a balancer turned off in the dashboard shows as drift.
  enabled         = true
  steering_policy = "off"
  default_pools   = [for cloud in local.order : cloudflare_load_balancer_pool.front[cloud].id]
  # Used when every pool counts as down, whatever its health: the copy that answers for the apex itself, which needs no other
  # Host or name than the visitor's.
  fallback_pool = cloudflare_load_balancer_pool.front[local.apex].id
  # A request that cannot reach a copy at all (Cloudflare's 521, 522, 523, 525 or 526) is tried once at the next pool, without
  # waiting for the monitor.
  adaptive_routing = {
    failover_across_pools = true
  }
}
