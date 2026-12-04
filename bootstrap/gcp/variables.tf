variable "project_id" {
  description = "Project that the repos deploy into. Supplied at run time, never committed."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "project_id must be a project id, not a name or a number."
  }
}

# Several of Google's own service agents can read every bucket in their project, and some of them
# run code for whoever asks. A bucket cannot refuse them, so state lives where they do not exist.
variable "bootstrap_project_id" {
  description = "A second project that holds only the trust and the state. Supplied at run time, never committed."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.bootstrap_project_id))
    error_message = "bootstrap_project_id must be a project id, not a name or a number."
  }

  validation {
    condition     = var.bootstrap_project_id != var.project_id
    error_message = "The trust and the state need a project of their own, different from project_id."
  }
}

# The Google showcase: two projects of its own, made by the owner by hand, in which no tier of the night has any role.
# showcase-site has no billing account, so Firebase's free plan is all it can ever use; showcase-live holds the receiver.
variable "site_project_id" {
  description = "Project of the site's copy on Firebase Hosting, without billing. Supplied at run time, never committed."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.site_project_id))
    error_message = "site_project_id must be a project id, not a name or a number."
  }

  validation {
    condition     = length(toset([var.site_project_id, var.live_project_id, var.project_id, var.bootstrap_project_id])) == 4
    error_message = "The site's project, the receiver's, the stacks' and the bootstrap's have to be four different projects."
  }
}

variable "live_project_id" {
  description = "Project of the receiver on Cloud Run, with billing. Supplied at run time, never committed."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.live_project_id))
    error_message = "live_project_id must be a project id, not a name or a number."
  }
}

variable "alert_mail" {
  description = "Where the receiver's alerts are mailed. Asked at run time, never written into a file."
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[^@\\s\"]+@[^@\\s\"]+\\.[a-z]{2,}$", var.alert_mail))
    error_message = "alert_mail must be one mail address."
  }
}

# Google's budgets are in the billing account's own currency, which is not always USD (it was COP when the showcase began).
# So the amount has no default: run.sh reads the currency from the billing account, shows it, and asks for the amount in it.
variable "live_budget" {
  description = "Monthly budget of the receiver's project, a whole amount in the billing account's own currency (live_budget_currency). Mails at half and at all."
  type        = number

  validation {
    condition     = var.live_budget > 0 && floor(var.live_budget) == var.live_budget
    error_message = "live_budget is a whole amount above 0, in the billing account's currency."
  }
}

variable "live_budget_currency" {
  description = "The billing account's currency, as Google names it (for example USD or COP). run.sh reads it from the account; Google refuses a budget in any other."
  type        = string

  validation {
    condition     = can(regex("^[A-Z]{3}$", var.live_budget_currency))
    error_message = "live_budget_currency is a currency code of three capital letters."
  }
}

variable "region" {
  description = "Region for the state bucket. IAM is global."
  type        = string
  default     = "europe-west2"
}

variable "pool_id" {
  description = "Workload identity pool id. A deleted pool keeps its id for 30 days, so pass a new one if you rebuild within that time."
  type        = string
  default     = "github-actions"
}

variable "plan_extra" {
  description = "Extra read permissions for the plan and destroy identities, for example [\"spanner.instances.get\"]."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for p in var.plan_extra : can(regex("^[a-z]+\\.[A-Za-z]+\\.(get|list)[A-Za-z]*$", p))])
    error_message = "plan_extra accepts single get or list permissions only."
  }
}

variable "apply_extra" {
  description = "Extra predefined roles for the apply identities."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for r in var.apply_extra : startswith(r, "roles/") && !contains(["roles/owner", "roles/editor", "roles/admin", "roles/writer"], r)])
    error_message = "apply_extra accepts predefined roles, but not the basic roles."
  }
}

variable "destroy_extra" {
  description = "Extra permissions for the destroy identities, for resource types that Google Cloud cannot remove with a delete permission alone."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for p in var.destroy_extra : can(regex("^[a-z]+\\.[A-Za-z]+\\.[A-Za-z]+$", p)) && !can(regex("(?i)(setIamPolicy|actAs|getAccessToken|create)", p))])
    error_message = "destroy_extra accepts single permissions, without creating, impersonating or changing access."
  }
}

variable "allow_state_deletion" {
  description = "Set to true only when undoing the bootstrap. Lets Terraform empty the state bucket."
  type        = bool
  default     = false
}
