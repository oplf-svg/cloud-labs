variable "subscription_id" {
  type        = string
  description = "The subscription to deploy into."

  validation {
    condition     = can(regex("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", var.subscription_id))
    error_message = "A subscription id is a GUID."
  }
}

variable "domain" {
  type        = string
  default     = null
  description = "The site's own name (azure. under the domain of dns/names.json). deploy.py gives it only once DNS points it at this site."

  validation {
    condition     = var.domain == null || can(regex("^[a-z0-9-]+(\\.[a-z0-9-]+)+$", var.domain))
    error_message = "The name is a host name in lower case, nothing else."
  }
}
