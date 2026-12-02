variable "account_id" {
  type        = string
  description = "The AWS account to deploy into."

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "An account id is twelve digits."
  }
}

variable "package" {
  type        = string
  description = "The function's zip, which deploy.py makes from the files in webhook-platform's signed image. Null before there is an image."
  default     = null
}

variable "settings_file" {
  type        = string
  description = "Only for the tests. A deploy always reads live-aws/live-aws.json."
  default     = null
}
