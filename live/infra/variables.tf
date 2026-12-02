variable "subscription_id" {
  type        = string
  description = "The subscription to deploy into."

  validation {
    condition     = can(regex("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", var.subscription_id))
    error_message = "A subscription id is a GUID."
  }
}

variable "tenant_id" {
  type        = string
  description = "The tenant whose identities may read the key vault."

  validation {
    condition     = can(regex("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", var.tenant_id))
    error_message = "A tenant id is a GUID."
  }
}

variable "settings_file" {
  type        = string
  description = "Only for the tests. A deploy always reads live/live.json."
  default     = null
}
