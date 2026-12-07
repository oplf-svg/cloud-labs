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
  description = "Where each copy of the site answers, by cloud: the host of a CloudFront distribution or of a static web app, or Firebase's address. Only a copy that already answers for its name belongs here: no-dangling-names fails on any other."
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
    error_message = "Each copy must point where its cloud serves sites: a host ending in .cloudfront.net for aws, in .azurestaticapps.net for azure, and an IPv4 address for gcp."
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
}
