variable "account_id" {
  type        = string
  description = "The account to deploy into."

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "An AWS account id has 12 digits."
  }
}
