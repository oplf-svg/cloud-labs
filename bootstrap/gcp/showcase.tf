# The Google showcase: the site's third copy in showcase-site, and the receiver in showcase-live. No tier of the night has any
# role in either project, so no night and no other repo can reach them. Each project is deleted by the owner on its end date
# (stacks.json, "until").
#
# Cloud Run takes no token of a federated identity directly (Google's list of services that support federation's direct
# access, Cloud Run's row). So in showcase-live GitHub's identities act through two service accounts of their own, and have no
# other right there: the live feed's deploy (live-gcp) becomes live-deploy, and cloud-labs' plan becomes live-look, which can
# only read. live-deploy may manage the receiver's parts, and may hand each of three service accounts to its one part. What
# the three may do is decided here, where the owner reads it in the plan. Firebase Hosting is not on that list either: in
# showcase-site the site's deploy (cloud-labs' environment site; the binding of its production identity remains, though no
# workflow uses it) becomes site-deploy, which may publish to Firebase Hosting, and nothing else.

locals {
  live_principal = "principal://${local.principals}/subject/${local.live_subject}"
  site_principal = local.principal["cloud-labs/apply"]
  # For the environment site in cloud-labs. The provider is the repository's secret.
  site_secrets   = { site = { GCP_SITE_PROJECT_ID = var.site_project_id } }
  plan_principal = local.principal["cloud-labs/plan"]

  # The two accounts that GitHub's identities become in showcase-live, each from exactly one subject.
  github_accounts = {
    deploy = { subject = "live-gcp", description = "What the live feed's deploy (environment live-gcp) acts as. Manages the receiver." }
    look   = { subject = "plan", description = "What cloud-labs' plan acts as. Reads the receiver's configuration and state; changes nothing." }
  }
  github_emails  = { for key in keys(local.github_accounts) : key => "live-${key}@${var.live_project_id}.iam.gserviceaccount.com" }
  github_members = { for key, email in local.github_emails : key => "serviceAccount:${email}" }
  deploy_member  = local.github_members["deploy"]
  look_member    = local.github_members["look"]

  # What live-look may read: the configuration of what live-deploy makes, never logs or the secret's value. Of the data, only
  # Firestore's documents, to read and count them: the check before each deploy that every delivery the receiver stored was
  # worked on once (seen == stored per run). Google asks for get and list for a query and for a count alike. Narrower than
  # roles/datastore.viewer, which also reads statistics, namespaces and schemas.
  look_roles = ["roles/eventarc.viewer", "roles/monitoring.viewer", "roles/run.viewer", "roles/workflows.viewer"]
  look_permissions = [
    "datastore.databases.get",
    "datastore.databases.getMetadata",
    "datastore.databases.list",
    "datastore.entities.get",
    "datastore.entities.list",
    "datastore.indexes.get",
    "datastore.indexes.list",
    "secretmanager.secrets.get",
  ]

  region_live = var.region

  # Where the receiver lives. The service is made by the live feed's deploy; the names here are what it has to use.
  live_service  = "live-receiver"
  live_secret   = "live-receiver-github-secret"
  live_topic    = "live-stop"
  live_workflow = "live-stop"

  # live-deploy's rights in showcase-live, by Google's predefined roles. None of them can set an IAM policy, make a
  # role, make a key or turn a service on or off. The secret's value is not among them.
  live_roles = [
    "roles/datastore.owner",
    "roles/eventarc.developer",
    "roles/monitoring.alertPolicyEditor",
    "roles/monitoring.viewer",
    "roles/pubsub.editor",
    "roles/run.developer",
    "roles/workflows.editor",
  ]

  # The secret's metadata: it is made here, empty, and its one version is typed in by the owner. Never its value.
  live_secret_permissions = [
    "secretmanager.secrets.get",
    "secretmanager.secrets.getIamPolicy",
    "secretmanager.secrets.list",
    "secretmanager.secrets.update",
    "secretmanager.versions.get",
    "secretmanager.versions.list",
  ]

  # The three service accounts, each for one part, and what each may do.
  live_accounts = {
    receiver = "The receiver on Cloud Run. Reads its one secret and uses the database."
    stop     = "The automatic stop. Closes the one service to the internet."
    trigger  = "Eventarc's trigger. Starts the stop's workflow."
  }

  # The site's copy: one account, with one role, on the site's project only.
  site_role   = "roles/firebasehosting.admin"
  site_email  = "site-deploy@${var.site_project_id}.iam.gserviceaccount.com"
  site_member = "serviceAccount:${local.site_email}"

  # Written out from the ids, so that a plan shows each name in full.
  live_emails  = { for key in keys(local.live_accounts) : key => "live-${key}@${var.live_project_id}.iam.gserviceaccount.com" }
  live_members = { for key, email in local.live_emails : key => "serviceAccount:${email}" }

  live_services = jsondecode(file("${path.module}/services.json"))["live"]
  site_services = jsondecode(file("${path.module}/services.json"))["site"]
}

locals {
  # For the environment live-gcp of cloud-labs. The number shows up in addresses and logs, so GitHub has to know it to hide it.
  live_secrets = { live-gcp = { GCP_LIVE_PROJECT_ID = var.live_project_id, GCP_LIVE_PROJECT_NUMBER = data.google_project.live.number } }
}

data "google_project" "live" {
  project_id = var.live_project_id
}

resource "google_service_account" "live" {
  for_each = local.live_accounts

  project      = var.live_project_id
  account_id   = "live-${each.key}"
  display_name = "live-${each.key}"
  description  = each.value
}

resource "google_service_account" "github" {
  for_each = local.github_accounts

  project      = var.live_project_id
  account_id   = "live-${each.key}"
  display_name = "live-${each.key}"
  description  = each.value.description
}

# The only right of a GitHub identity in showcase-live: to become its one account. Nothing of the night, and no other subject.
resource "google_service_account_iam_member" "federated" {
  for_each = local.github_accounts

  service_account_id = "projects/${var.live_project_id}/serviceAccounts/${local.github_emails[each.key]}"
  role               = "roles/iam.workloadIdentityUser"
  member             = each.value.subject == "plan" ? local.plan_principal : local.live_principal

  depends_on = [google_service_account.github, google_iam_workload_identity_pool_provider.github]
}

# live-look: configuration, and Firestore's documents to count them (look_permissions).
resource "google_project_iam_member" "look" {
  for_each = toset(local.look_roles)

  project = var.live_project_id
  role    = each.key
  member  = local.look_member

  depends_on = [google_service_account.github]
}

resource "google_project_iam_custom_role" "look" {
  project     = var.live_project_id
  role_id     = "liveLook"
  title       = "Live feed: look"
  description = "Sees Firestore's databases, indexes and documents and the secret's metadata. Changes nothing; no secret value."
  permissions = local.look_permissions
}

resource "google_project_iam_member" "look_custom" {
  project = var.live_project_id
  role    = google_project_iam_custom_role.look.id
  member  = local.look_member

  depends_on = [google_service_account.github]
}

# live-deploy may give each account to its part, and that is all it may do with them.
resource "google_service_account_iam_member" "live_uses" {
  for_each = google_service_account.live

  service_account_id = "projects/${var.live_project_id}/serviceAccounts/${local.live_emails[each.key]}"
  role               = "roles/iam.serviceAccountUser"
  member             = local.deploy_member

  depends_on = [google_service_account.github]
}

resource "google_project_iam_member" "live" {
  for_each = toset(local.live_roles)

  project = var.live_project_id
  role    = each.key
  member  = local.deploy_member

  depends_on = [google_service_account.github]
}

resource "google_project_iam_custom_role" "live_secret" {
  project     = var.live_project_id
  role_id     = "liveSecretMetadata"
  title       = "Live feed: the secret's metadata"
  description = "Sees and labels the receiver's secret. Never reads its value."
  permissions = local.live_secret_permissions
}

resource "google_project_iam_member" "live_secret" {
  project = var.live_project_id
  role    = google_project_iam_custom_role.live_secret.id
  member  = local.deploy_member

  depends_on = [google_service_account.github]
}

# The receiver answers GitHub, which cannot sign in to Google: so Cloud Run's own check of who may call it is switched off,
# and GitHub's signature is the wall. Google asks run.services.setIamPolicy for that (and for any other way of making a
# service public). It is the one right of the live feed that could grant something: on Cloud Run services of this project,
# which holds the receiver only. Granted by the owner's word.
resource "google_project_iam_custom_role" "live_public" {
  project     = var.live_project_id
  role_id     = "livePublic"
  title       = "Live feed: a public receiver"
  description = "Switches Cloud Run's invoker check off for the project's one service. Nothing else."
  permissions = ["run.services.setIamPolicy"]
}

resource "google_project_iam_member" "live_public" {
  project = var.live_project_id
  role    = google_project_iam_custom_role.live_public.id
  member  = local.deploy_member

  depends_on = [google_service_account.github]
}

# Sees which services are on, and has its calls counted against the project. Turns none on or off.
resource "google_project_iam_custom_role" "live_services" {
  project     = var.live_project_id
  role_id     = "liveServices"
  title       = "Live feed: services"
  description = "Sees which services are on. Turns none on or off."
  permissions = ["serviceusage.services.get", "serviceusage.services.list", "serviceusage.services.use"]
}

resource "google_project_iam_member" "live_services" {
  project = var.live_project_id
  role    = google_project_iam_custom_role.live_services.id
  member  = local.deploy_member

  depends_on = [google_service_account.github]
}

# The secret, without a value. The owner adds its one version by hand; no deploy and no state holds it.
resource "google_secret_manager_secret" "live" {
  project   = var.live_project_id
  secret_id = local.live_secret

  replication {
    user_managed {
      replicas {
        location = local.region_live
      }
    }
  }
}

resource "google_secret_manager_secret_iam_member" "receiver" {
  project   = var.live_project_id
  secret_id = google_secret_manager_secret.live.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = local.live_members["receiver"]

  depends_on = [google_service_account.live]
}

resource "google_project_iam_member" "receiver_database" {
  project = var.live_project_id
  role    = "roles/datastore.user"
  member  = local.live_members["receiver"]

  depends_on = [google_service_account.live]
}

# The stop may change Cloud Run services, and see them and their operations. On the project: Cloud Run's permissions take no
# condition on a resource's name (Google's page on IAM conditions does not list it), and a condition that is not honoured
# would leave the stop without its right exactly when it is needed. The project holds one service, the receiver.
resource "google_project_iam_custom_role" "live_stop" {
  project     = var.live_project_id
  role_id     = "liveStop"
  title       = "Live feed: the automatic stop"
  description = "Changes the project's one Cloud Run service, the receiver."
  permissions = ["run.operations.get", "run.services.get", "run.services.update"]
}

resource "google_project_iam_member" "stop" {
  project = var.live_project_id
  role    = google_project_iam_custom_role.live_stop.id
  member  = local.live_members["stop"]

  depends_on = [google_service_account.live]
}

# Cloud Run asks the one who updates a service to be allowed to act as its account. The stop could change the service in any
# way anyway (run.services.update), so this gives it nothing more.
resource "google_service_account_iam_member" "stop_as_receiver" {
  service_account_id = "projects/${var.live_project_id}/serviceAccounts/${local.live_emails["receiver"]}"
  role               = "roles/iam.serviceAccountUser"
  member             = local.live_members["stop"]

  depends_on = [google_service_account.live]
}

# The trigger may start workflows and take Eventarc's events.
resource "google_project_iam_member" "trigger" {
  for_each = toset(["roles/eventarc.eventReceiver", "roles/workflows.invoker"])

  project = var.live_project_id
  role    = each.key
  member  = local.live_members["trigger"]

  depends_on = [google_service_account.live]
}

# The alert's way out. Made here, so that Monitoring's own account may publish to it without the live feed setting any policy.
resource "google_pubsub_topic" "live_stop" {
  project = var.live_project_id
  name    = local.live_topic
}

# The alert's Pub/Sub channel. Google makes Monitoring's own account when the first Pub/Sub channel is made, so it comes
# before the grant below. The live feed's stack only reads both channels (monitoring.viewer); it makes none.
resource "google_monitoring_notification_channel" "stop" {
  project      = var.live_project_id
  display_name = "live-stop"
  type         = "pubsub"
  labels = {
    topic = google_pubsub_topic.live_stop.id
  }
}

# If Google is slower to make its account than this grant, the first run stops here, and run.sh run again carries on.
resource "google_pubsub_topic_iam_member" "monitoring" {
  project = var.live_project_id
  topic   = google_pubsub_topic.live_stop.name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:service-${data.google_project.live.number}@gcp-sa-monitoring-notification.iam.gserviceaccount.com"

  depends_on = [google_monitoring_notification_channel.stop]
}

# A mail at half and at all of the amount, to the billing account's administrators. Google's budgets only tell; the
# automatic stop is what limits.
resource "google_billing_budget" "live" {
  billing_account = data.google_project.live.billing_account

  lifecycle {
    # The provider reads a project's billing account through the Cloud Billing API of the project that its calls are counted
    # against (the bootstrap project), and leaves it empty, with only a warning, when that API is off.
    precondition {
      condition     = try(data.google_project.live.billing_account, "") != ""
      error_message = "Google gave no billing account for the receiver's project: cloudbilling.googleapis.com is off in the bootstrap project (run.sh turns it on), or the project is not linked to billing."
    }
  }
  display_name = "live-gcp-monthly"

  budget_filter {
    projects        = ["projects/${data.google_project.live.number}"]
    calendar_period = "MONTH"
  }

  amount {
    specified_amount {
      # Google refuses the budget if this is not the billing account's own currency, so a wrong one never passes silently.
      currency_code = var.live_budget_currency
      units         = tostring(var.live_budget)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 1.0
  }
}

# Where the receiver's alerts are mailed. The live feed's stack refers to it by name; the address is in no file.
resource "google_monitoring_notification_channel" "mail" {
  project      = var.live_project_id
  display_name = "live-mail"
  type         = "email"
  labels = {
    email_address = var.alert_mail
  }
}

# The site's deploy publishes to Firebase Hosting in a project without billing, as site-deploy: one role, and only there.
# Hosting's role has no serviceusage permission; whether a deploy needs one is tried first on a preview channel, and only
# added if Google says so.
resource "google_service_account" "site" {
  project      = var.site_project_id
  account_id   = "site-deploy"
  display_name = "site-deploy"
  description  = "What cloud-labs' site deploy acts as. Publishes to Firebase Hosting."
}

# The only rights of a GitHub identity in showcase-site: two subjects of cloud-labs may become site-deploy. The production
# one remains, though no workflow uses it now.
resource "google_service_account_iam_member" "site_federated" {
  service_account_id = "projects/${var.site_project_id}/serviceAccounts/${local.site_email}"
  role               = "roles/iam.workloadIdentityUser"
  member             = local.site_principal

  depends_on = [google_service_account.site, google_iam_workload_identity_pool_provider.github]
}

# The environment site, in which nobody approves a job. It has no tier (tier_expression in identities.tf), so no grant of a
# tier reaches it.
resource "google_service_account_iam_member" "site_environment" {
  service_account_id = "projects/${var.site_project_id}/serviceAccounts/${local.site_email}"
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://${local.principals}/subject/${local.site_subject}"

  depends_on = [google_service_account.site, google_iam_workload_identity_pool_provider.github]
}

resource "google_project_iam_member" "site" {
  project = var.site_project_id
  role    = local.site_role
  member  = local.site_member

  depends_on = [google_service_account.site]
}
