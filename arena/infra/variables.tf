variable "account_id" {
  type        = string
  description = "The AWS account to deploy into."

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "An account id is twelve digits."
  }
}

variable "results_bucket" {
  type        = string
  description = "The bucket of results, which the bootstrap makes. deploy.py says its name."

  validation {
    condition     = can(regex("^arena-results-[0-9a-f]+$", var.results_bucket))
    error_message = "The bucket of results is the bootstrap's: arena-results- and its digits."
  }
}

variable "target_package" {
  type        = string
  description = "The receiver's zip, which deploy.py makes from /app/lambda of webhook-platform's signed image. Null before there is an image."
  default     = null
}

variable "healer_package" {
  type        = string
  description = "The healer's zip, from /app/healer of the same image."
  default     = null
}

variable "parts_package" {
  type        = string
  description = "The zip of arena/parts, which deploy.py makes. The door, the round, the judge and the reset run from it."
  default     = null
}

variable "release" {
  type        = string
  description = "good, or broken: the same program with a table that is not there. Only deploy.py asks for broken, to publish it before the good one."
  default     = "good"

  validation {
    condition     = contains(["good", "broken"], var.release)
    error_message = "release is good or broken."
  }
}

# "0" is no version, and every part refuses it (arena/parts/common.py): so a deploy that forgot to say the number stops the arena and
# does not attack with something else.
variable "broken_version" {
  type        = string
  description = "The number of the published version that is broken. deploy.py finds or makes it."
  default     = "0"
}

variable "settings_file" {
  type        = string
  description = "Only for the tests. A deploy always reads arena/arena.json."
  default     = null
}
