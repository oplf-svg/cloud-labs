# The live feed's receiver on Google Cloud, London: webhook-platform's service takes GitHub's news of cloud-labs' runs and gives
# the Google copy of the site /live.json. It lives in a project of its own (showcase-live), where no tier of the pipelines has
# any role, so no night can reach it. It stays until the date in stacks.json (14 February 2027) and is then destroyed.
#
# This stack grants nothing and makes no account. The bootstrap makes, where the owner reads them in its plan: the three service
# accounts and what they may do, the secret and who may read it, the topic of the stop and who may publish to it, and the mail
# channel. Here they are named only.

locals {
  live   = jsondecode(file(coalesce(var.settings_file, "${path.module}/../live-gcp.json")))
  region = "europe-west2"
  # The front door: exactly this origin, as a browser sends it.
  front_door = "https://oplf.dev"
  # The Google copy's own name under it.
  own_name = "https://gcp.oplf.dev"
  account  = { for key in ["live-receiver", "live-stop", "live-trigger"] : key => "${key}@${var.project_id}.iam.gserviceaccount.com" }

  # The service exists only once live-gcp.json names webhook-platform's signed image.
  service = local.live.image == null ? {} : { one = "live-receiver" }

  # As webhook-platform's Platform.Google reads them (orders, branch gcp-receiver, 4 December 2026). A wrong one ends its start
  # with exit code 2.
  settings = {
    PLATFORM_GOOGLE_PROJECT     = var.project_id
    PLATFORM_GITHUB_FEED        = "github-cloud-labs"
    PLATFORM_GITHUB_SECRET_NAME = "live-receiver-github-secret"
    PLATFORM_LIVE_REPOSITORY    = "oplf-svg/cloud-labs"
    # Only the site's copy on Google, under both its names, and the front door (Cloudflare before every copy, which reads the
    # receiver of the copy that answered), may read /live.json. The service accepts only https://*.web.app, *.firebaseapp.com,
    # and exactly the front door and gcp.oplf.dev.
    PLATFORM_LIVE_ORIGINS = local.live.origin == null ? "" : "${local.live.origin},${local.front_door},${local.own_name}"
  }
}

# The free database: one per project, 50,000 reads, 20,000 writes and 1 GiB a day at no cost. Nothing expires. Delete protection
# stays on until live-gcp.json says tearing_down, and the provider would only forget it without deletion_policy DELETE.
resource "google_firestore_database" "live" {
  name                    = "(default)"
  location_id             = local.region
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = local.live.tearing_down ? "DELETE_PROTECTION_DISABLED" : "DELETE_PROTECTION_ENABLED"
  deletion_policy         = "DELETE"
}

# /live.json asks for the newest runs of one repository: one query, one index.
resource "google_firestore_index" "newest" {
  database   = google_firestore_database.live.name
  collection = "runs"

  fields {
    field_path = "shown_repository"
    order      = "ASCENDING"
  }

  fields {
    field_path = "shown_key"
    order      = "DESCENDING"
  }
}

# webhook-platform's signed image (its entry: /usr/bin/dotnet /app/google/Platform.Google.dll, on $PORT). The service reads the
# secret itself through Secret Manager's REST API as its own account, so no deploy, state or plan holds it. The image comes
# straight from GitHub's registry by its fingerprint. At most one copy: a flood is billed by the
# request, and one copy bounds the time. Public, because GitHub cannot sign in to Google: GitHub's signature is the wall.
resource "google_cloud_run_v2_service" "receiver" {
  for_each = local.service

  name                 = each.value
  location             = local.region
  ingress              = local.live.on ? "INGRESS_TRAFFIC_ALL" : "INGRESS_TRAFFIC_INTERNAL_ONLY"
  invoker_iam_disabled = true
  deletion_protection  = !local.live.tearing_down

  lifecycle {
    precondition {
      condition     = local.live.origin != null && can(regex("^https://[a-z0-9-]+\\.(web\\.app|firebaseapp\\.com)$", local.live.origin))
      error_message = "origin in live-gcp.json must be the site's https://<name>.web.app (or .firebaseapp.com); the service refuses anything else."
    }
  }

  template {
    service_account                  = local.account["live-receiver"]
    max_instance_request_concurrency = 80
    timeout                          = "10s"

    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }

    containers {
      image = "ghcr.io/oplf-svg/webhook-platform@${local.live.image.digest}"
      # The image's entry point is /usr/bin/dotnet; which program it runs is named here (orders, PR 10).
      args = ["/app/google/Platform.Google.dll"]

      resources {
        limits   = { cpu = "1", memory = "512Mi" }
        cpu_idle = true
      }

      dynamic "env" {
        for_each = local.settings
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }
}
