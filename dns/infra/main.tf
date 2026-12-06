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

# These two hold for what Cloudflare itself serves, that is, a record that is proxied. None is today: each copy serves its own
# certificate, so the TLS of a copy is its cloud's (dns/README.md).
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

# Cloudflare's own edge certificate is for proxied records, and there is none. While it is on, Cloudflare adds CAA records for its
# own CAs, wildcards too, to any zone that has CAA records, and they do not show in its API. So it is off: then the CAA below are
# all there is, which the daily look reads as any resolver does. A front door through Cloudflare would turn it on again.
resource "cloudflare_universal_ssl_setting" "off" {
  zone_id = local.zone
  enabled = false
}

# Only the CAs of the clouds' own certificates may issue for the domain and every name under it, and none may issue a wildcard.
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
