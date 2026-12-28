variable "domain" {
  description = "The owner's domain. The same as in names.json, which a test of the looks holds it to."
  type        = string
  default     = "oplf.dev"
  nullable    = false

  validation {
    condition     = can(regex("^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$", var.domain))
    error_message = "domain must be a lower-case name such as example.com, without a dot at the end."
  }
}

variable "copies" {
  description = "Where each copy of the site answers, by cloud: the host of a CloudFront distribution or of a static web app, or the site's own web.app host. Only a copy that already answers for its name belongs here, but for one whose record is also its cloud's proof (a home in names.json): no-dangling-names allows that for proving_hours, and fails on any other."
  type        = map(string)
  default     = {}
  nullable    = false

  validation {
    condition     = alltrue([for cloud in keys(var.copies) : contains(keys(local.names.copies), cloud)])
    error_message = "copies may name only the clouds of names.json."
  }
  validation {
    condition = alltrue([for cloud, target in var.copies : (
      local.names.copies[cloud].type == "A"
      ? can(cidrnetmask("${target}/32"))
      : can(regex("^[a-z0-9-]+(\\.[a-z0-9-]+)*${replace(local.names.copies[cloud].ends, ".", "\\.")}$", target))
    ) if contains(keys(local.names.copies), cloud)])
    error_message = "Each copy must point where its cloud serves sites: a host ending in .cloudfront.net for aws, in .azurestaticapps.net for azure, in .web.app for gcp."
  }
  validation {
    condition     = alltrue([for cloud, target in var.copies : target == local.names.copies[cloud].home if contains(keys(local.names.copies), cloud) && try(local.names.copies[cloud].home, null) != null])
    error_message = "A copy with a home in names.json (gcp) may point only there: its record is the cloud's proof, so it may stand before the copy answers, and only at the site's own host."
  }
}

variable "proofs" {
  description = "Records that a cloud asks for to prove the name is the owner's, by their name under the domain (such as _abc.aws): a CNAME of ACM or a TXT of Firebase. The looks get the same as DNS_PROOFS."
  type = map(object({
    type    = string
    content = string
  }))
  default  = {}
  nullable = false

  validation {
    condition     = alltrue([for name, proof in var.proofs : contains(["CNAME", "TXT"], proof.type) && can(regex("^[a-z0-9_]([a-z0-9_.-]*[a-z0-9])?$", name))])
    error_message = "A proof is a CNAME or a TXT, under a lower-case name below the domain."
  }
  validation {
    condition     = alltrue([for name, proof in var.proofs : !contains([for copy in values(local.names.copies) : copy.name], name)])
    error_message = "A proof may not stand at a copy's own name (aws, azure, gcp): only the copy's record may be there."
  }
  validation {
    condition     = !contains(keys(var.proofs), local.names.www.name)
    error_message = "A proof may not stand at www: only the record that sends it to the apex may be there."
  }
}

variable "front" {
  description = "Which copy answers the apex, through Cloudflare: aws (the apex's record), azure or gcp (its Worker, or with the balancer the first pool), or empty for no front door. Only a person changes it, as DNS_FRONT, and an approved run applies it: the manual flip (dns/README.md)."
  type        = string
  default     = ""
  nullable    = false

  validation {
    condition     = var.front == "" || contains(local.names.front.clouds, var.front)
    error_message = "front must be empty or one of names.json's front.clouds (aws, azure, gcp)."
  }
  validation {
    condition     = var.front == "" || contains(keys(var.copies), var.front)
    error_message = "The front must be a copy that already answers for its own name (in copies)."
  }
  validation {
    condition     = var.front == "" || contains(local.names.front.apex, var.front) || contains(keys(local.names.front.own_name), var.front)
    error_message = "A front that does not answer for the apex itself must have its own name in names.json (front.own_name)."
  }
  validation {
    condition     = var.front == "" || contains(keys(var.copies), contains(local.names.front.apex, var.front) ? var.front : local.names.front.apex[0])
    error_message = "The apex's record needs a copy in copies that answers for the apex itself (names.json's front.apex: aws)."
  }
  validation {
    condition     = var.front == "" || !(var.balancer == null ? local.names.front.balancer : var.balancer) || alltrue([for cloud in local.names.front.clouds : contains(keys(var.copies), cloud)])
    error_message = "With the balancer, every cloud of front.clouds must be in copies: each is a pool."
  }
}

variable "balancer" {
  description = "Only for the stack's tests: whether to make the load balancer, in place of names.json's front.balancer. The deploy never sets it, so on Cloudflare names.json alone decides, by a reviewed change."
  type        = bool
  default     = null
}
