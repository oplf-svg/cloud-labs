# www: sends every request to the same path and query on the apex, for good (dns/README.md, "www"). Cloudflare answers it
# itself, by a redirect rule of the free plan, so no copy is asked and it holds whichever copy is the front. The record only
# brings the request to Cloudflare: proxied, at an address that leads nowhere (names.json's www). Both stand only while there
# is a front door, because the apex they send to does, and only then is Cloudflare's certificate on, which covers www.

resource "cloudflare_dns_record" "www" {
  count   = var.front == "" ? 0 : 1
  zone_id = local.zone
  name    = "${local.names.www.name}.${var.domain}"
  type    = "AAAA"
  content = local.names.www.content
  proxied = true
  # Cloudflare's own for a proxied record.
  ttl = 1
  # The rule first: without it the name would ask its address, which leads nowhere.
  depends_on = [cloudflare_ruleset.www, cloudflare_universal_ssl_setting.edge]
}

resource "cloudflare_ruleset" "www" {
  count   = var.front == "" ? 0 : 1
  zone_id = local.zone
  name    = "www: to the apex"
  kind    = "zone"
  phase   = "http_request_dynamic_redirect"
  rules = [{
    ref         = "www_to_apex"
    description = "www, to the same path and query on the apex"
    expression  = "(http.host eq \"${local.names.www.name}.${var.domain}\")"
    action      = "redirect"
    action_parameters = {
      from_value = {
        status_code           = local.names.www.status
        preserve_query_string = true
        target_url = {
          expression = "concat(\"https://${var.domain}\", http.request.uri.path)"
        }
      }
    }
  }]
}
