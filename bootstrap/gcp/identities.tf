locals {
  # Which tier a token belongs to, decided by exact match against the literal subjects.
  tier_expression = join(" : ", concat(
    [for tier, subjects in local.tier_subjects : "assertion.sub in ${jsonencode(subjects)} ? \"${tier}\""],
    ["\"none\""],
  ))

  # Tokens with any other subject are refused before IAM looks at them.
  # They must also come from main, on top of the environment's own branch rule.
  # The cost identity's subject, the live feed's and the site's are accepted but have no tier, because nothing that belongs
  # to a tier is for them.
  trust_condition = "assertion.sub in ${jsonencode(sort(concat([for id in local.identities : id.subject], [local.cost_subject, local.live_subject, local.site_subject])))} && assertion.ref == \"refs/heads/main\""
}

resource "google_iam_workload_identity_pool" "github" {
  project                   = var.bootstrap_project_id
  workload_identity_pool_id = var.pool_id
  display_name              = "GitHub Actions"
  description               = "Short-lived access for GitHub Actions. No service accounts, no keys."

  lifecycle {
    precondition {
      condition = alltrue([
        for key, id in local.identities : can(regex(
          "^repo:oplf-svg@228823995/${id.repo}@[0-9]+:${local.subject_suffix[id.tier]}$",
          id.subject,
        ))
      ])
      error_message = "A subject is not the exact immutable form expected for its tier."
    }

    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:cost:ref:refs/heads/main$", local.cost_subject))
      error_message = "The subject in cost.json is not the exact immutable form expected for the cost identity."
    }

    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:live-gcp:ref:refs/heads/main$", local.live_subject))
      error_message = "The subject in live-gcp.json is not the exact immutable form expected for the live feed on Google."
    }

    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:site:ref:refs/heads/main$", local.site_subject))
      error_message = "The subject in site.json is not the exact immutable form expected for the site's identity."
    }
  }
}

resource "google_iam_workload_identity_pool_provider" "github" {
  project                            = var.bootstrap_project_id
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  display_name                       = "GitHub"
  description                        = "Accepts 18 exact subjects and nothing else."

  attribute_condition = local.trust_condition

  attribute_mapping = {
    "google.subject" = "assertion.sub"
    "attribute.tier" = local.tier_expression
  }

  # No allowed_audiences: only tokens made for this provider's own name are accepted.
  oidc {
    issuer_uri = local.issuer
  }
}
