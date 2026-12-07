# The domain's zone on Cloudflare (dns/README.md). The owner bought the name through Cloudflare's registrar, which made the zone;
# this stack only reads it, and changes its settings and records. It names nothing of any cloud's account.

locals {
  names = jsondecode(file("${path.module}/../names.json"))
  # Every CA that a cloud's own certificates come from, once.
  issuers = toset(flatten(values(local.names.caa)))
  # The data source gives the zone as id; zone_id is only an argument there.
  zone = data.cloudflare_zone.domain.id
}

data "cloudflare_zone" "domain" {
  filter = { name = var.domain }
}

# The registrar is Cloudflare's own, so it puts the DS record at the registry by itself once this is active.
resource "cloudflare_zone_dnssec" "domain" {
  zone_id = local.zone
  status  = "active"
}

# These hold for what Cloudflare itself serves, that is, the apex once it is proxied (the front door, below). The copies' own names
# are not proxied: each serves its own cloud's certificate and TLS (dns/README.md).
resource "cloudflare_zone_setting" "always_use_https" {
  zone_id    = local.zone
  setting_id = "always_use_https"
  value      = "on"
}

resource "cloudflare_zone_setting" "min_tls_version" {
  zone_id    = local.zone
  setting_id = "min_tls_version"
  value      = "1.2"
}

# From Cloudflare to a copy only over HTTPS, and only to a certificate that is valid for the apex: Full (strict). Without it a
# proxied name could reach its copy unchecked, or in plain HTTP.
resource "cloudflare_zone_setting" "ssl" {
  zone_id    = local.zone
  setting_id = "ssl"
  value      = "strict"
}

# Cloudflare's own edge certificate, for the proxied apex: on the free plan the only one there is, and it always covers *.domain
# too. While it is on, Cloudflare adds issue and issuewild records for its own CAs, that do not show in its API: names.json lists
# them as caa_cloudflare, and the daily look expects exactly those besides ours. So it is on only while there is a front door.
resource "cloudflare_universal_ssl_setting" "edge" {
  zone_id = local.zone
  enabled = var.front != ""
}

moved {
  from = cloudflare_universal_ssl_setting.off
  to   = cloudflare_universal_ssl_setting.edge
}

# Only the CAs of the clouds' own certificates may issue for the domain and every name under it, and none may issue a wildcard;
# while there is a front door, Cloudflare's own CAs may issue too, wildcards included (above).
resource "cloudflare_dns_record" "caa_issue" {
  for_each = local.issuers
  zone_id  = local.zone
  name     = var.domain
  type     = "CAA"
  ttl      = 3600
  data = {
    flags = 0
    tag   = "issue"
    value = each.value
  }
}

resource "cloudflare_dns_record" "caa_no_wildcard" {
  zone_id = local.zone
  name    = var.domain
  type    = "CAA"
  ttl     = 3600
  data = {
    flags = 0
    tag   = "issuewild"
    value = ";"
  }
}

# aws., azure. and gcp.: each at its copy of the site, not proxied, so that each cloud serves it with its own certificate.
resource "cloudflare_dns_record" "copy" {
  for_each = var.copies
  zone_id  = local.zone
  name     = "${local.names.copies[each.key].name}.${var.domain}"
  type     = local.names.copies[each.key].type
  content  = each.value
  proxied  = false
  ttl      = 300
}

# What a cloud asks to see in the zone before it gives a copy's name a certificate, and again at each renewal: ACM's CNAME under
# aws., Firebase's TXT. Declared here, so that no-dangling-names knows them; nothing else may be in the zone.
resource "cloudflare_dns_record" "proof" {
  for_each = var.proofs
  zone_id  = local.zone
  name     = "${each.key}.${var.domain}"
  type     = each.value.type
  content  = each.value.content
  proxied  = false
  ttl      = 300
}
