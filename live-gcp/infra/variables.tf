variable "project_id" {
  type        = string
  description = "showcase-live, the receiver's own project. From a secret of the environment live-gcp, never from a file."

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "project_id must be a project id, not a name or a number."
  }
}

variable "settings_file" {
  type        = string
  description = "Only for the tests. A deploy always reads live-gcp/live-gcp.json."
  default     = null
}
