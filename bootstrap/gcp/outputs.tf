output "backend_tf" {
  description = "Backend block for this stack's own state. Write it to backend.tf, which git ignores."
  value       = <<-EOT
    terraform {
      backend "gcs" {
        bucket = "${google_storage_bucket.state.name}"
        prefix = "bootstrap"
      }
    }
  EOT
}

output "state_bucket" {
  description = "Bucket for every repo's state. Each repo uses a prefix with its own name."
  value       = google_storage_bucket.state.name
}

# The number shows up in logs, for example in Cloud Run addresses, so GitHub has to know it to hide it.
data "google_project" "deploy" {
  project_id = var.project_id
}

output "github_secrets" {
  description = "Input for scripts/load_secrets.py. The provider is the same for every identity: the token's subject decides the rights."
  sensitive   = true

  value = {
    cloud = "gcp"
    repos = {
      for repo in keys(local.subjects) : repo => merge({
        # cloud-labs' plan becomes live-look in the receiver's project, and the environment plan has only the repository's
        # secrets: so the receiver's project id is the repository's too, there.
        repository = merge({
          GCP_PROJECT_ID                 = var.project_id
          GCP_PROJECT_NUMBER             = data.google_project.deploy.number
          GCP_STATE_BUCKET               = google_storage_bucket.state.name
          GCP_WORKLOAD_IDENTITY_PROVIDER = google_iam_workload_identity_pool_provider.github.name
        }, repo == "cloud-labs" ? { GCP_LIVE_PROJECT_ID = var.live_project_id } : {})
        production = repo == "cloud-labs" ? { GCP_SITE_PROJECT_ID = var.site_project_id } : {}
        # The night of cloud-labs checks that it is refused there.
        nightly-destroy = repo == "cloud-labs" ? { GCP_SHOWCASE_PROJECT_ID = var.live_project_id } : {}
      }, { for name, secrets in merge(local.cost_secrets, local.live_secrets, local.site_secrets) : name => secrets if repo == "cloud-labs" })
    }
  }
}

output "trusted_subjects" {
  description = "Every subject the pool trusts."
  value       = sort(concat([for id in local.identities : id.subject], [local.cost_subject, local.live_subject, local.site_subject]))
}
