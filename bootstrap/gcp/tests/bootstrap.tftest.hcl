# Runs against mocked providers: no credentials, nothing is created.

mock_provider "google" {
  mock_data "google_project" {
    defaults = { number = "210987654321", billing_account = "000000-111111-222222" }
  }

  mock_resource "google_iam_workload_identity_pool" {
    defaults = { name = "projects/123456789012/locations/global/workloadIdentityPools/github-actions" }
  }

  # A sample of what Google offers, with dangerous names that must never be picked up.
  mock_data "google_iam_testable_permissions" {
    defaults = {
      permissions = [
        { name = "run.services.get", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "run.services.list", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "run.services.getIamPolicy", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "run.services.setIamPolicy", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "run.services.create", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "run.services.delete", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "storage.buckets.get", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "storage.buckets.delete", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "storage.objects.get", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "storage.objects.delete", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "storage.objects.list", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "secretmanager.versions.access", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "secretmanager.versions.destroy", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "logging.logEntries.list", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "datastore.entities.get", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "container.secrets.get", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "bigquery.tables.getData", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "iam.serviceAccounts.create", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "iam.serviceAccounts.delete", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "iam.serviceAccounts.actAs", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "iam.serviceAccounts.setIamPolicy", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "iam.serviceAccountKeys.create", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "iam.roles.delete", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "iam.roles.update", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "iam.googleapis.com/workloadIdentityPools.delete", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "iam.googleapis.com/workloadIdentityPoolProviders.update", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "resourcemanager.projects.get", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "resourcemanager.projects.getIamPolicy", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "resourcemanager.projects.setIamPolicy", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
        { name = "resourcemanager.projects.delete", title = "", stage = "GA", api_disabled = false, custom_support_level = "SUPPORTED" },
      ]
    }
  }
}

mock_provider "random" {
  mock_resource "random_id" {
    defaults = { hex = "0a1b2c3d" }
  }
}

variables {
  project_id           = "example-project-1"
  bootstrap_project_id = "example-bootstrap-1"
  site_project_id      = "example-site-1"
  live_project_id      = "example-live-1"
  alert_mail           = "someone@example.com"
  live_budget          = 18000
  live_budget_currency = "COP"

  # Written out again here on purpose, so that a change to subjects.json fails the test.
  repo_ids = {
    webhook-platform   = 1469384538
    k8s-platform-lab   = 1469385215
    ai-ops-agent       = 1469385344
    event-pipeline-lab = 1469385472
    cloud-labs         = 1469385611
  }
  suffixes = {
    plan    = "environment:plan:ref:refs/heads/main"
    apply   = "environment:production:ref:refs/heads/main"
    destroy = "environment:nightly-destroy:ref:refs/heads/main"
  }
  cost_subject = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:cost:ref:refs/heads/main"
  live_subject = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:live-gcp:ref:refs/heads/main"
  site_subject = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:site:ref:refs/heads/main"
}

run "trust" {
  command = apply

  assert {
    condition = toset(flatten(regexall("\"(repo:[^\"]+)\"", google_iam_workload_identity_pool_provider.github.attribute_condition))) == toset(concat([var.cost_subject, var.live_subject, var.site_subject], flatten([
      for repo, id in var.repo_ids : [for suffix in values(var.suffixes) : "repo:oplf-svg@228823995/${repo}@${id}:${suffix}"]
    ])))
    error_message = "The provider must accept exactly the 18 literal subjects."
  }

  assert {
    condition = google_iam_workload_identity_pool_provider.github.attribute_mapping == tomap({
      "google.subject" = "assertion.sub"
      "attribute.tier" = join(" : ", concat(
        [for tier in ["apply", "destroy", "plan"] : "assertion.sub in ${jsonencode(sort([for repo, id in var.repo_ids : "repo:oplf-svg@228823995/${repo}@${id}:${var.suffixes[tier]}"]))} ? \"${tier}\""],
        ["\"none\""],
      ))
    })
    error_message = "A token's tier must come from an exact match on its subject."
  }

  # The cost identity has no tier, and nothing is ever given to those that have none.
  assert {
    condition = (
      !strcontains(google_iam_workload_identity_pool_provider.github.attribute_mapping["attribute.tier"], "environment:cost")
      && !strcontains(google_iam_workload_identity_pool_provider.github.attribute_mapping["attribute.tier"], "environment:live-gcp")
      && !strcontains(google_iam_workload_identity_pool_provider.github.attribute_mapping["attribute.tier"], "environment:site")
      && toset(keys(local.tier_principals)) == toset(["plan", "apply", "destroy"])
      && alltrue([
        for m in concat(
          [for m in concat(values(google_project_iam_member.apply), values(google_project_iam_member.read), [google_project_iam_member.delete, google_project_iam_member.apply_service_accounts, google_project_iam_member.apply_grants, google_project_iam_member.apply_more_grants, google_project_iam_member.apply_services, google_project_iam_member.census]) : m.member],
          [google_bigquery_dataset_iam_member.cost.member], [for m in values(google_logging_log_view_iam_member.apply) : m.member],
          flatten([for b in jsondecode(google_storage_bucket_iam_policy.state.policy_data).bindings : b.members]),
        ) : !strcontains(m, "/*") && !strcontains(m, "attribute.tier/none") && (!strcontains(m, "/attribute.") || can(regex("/attribute[.]tier/(plan|apply|destroy)$", m)))
      ])
    )
    error_message = "Nothing may be given to a token without a tier, and the cost identity must be none."
  }

  assert {
    condition = google_iam_workload_identity_pool_provider.github.attribute_condition == join(" && ", [
      "assertion.sub in ${jsonencode(sort(concat([var.cost_subject, var.live_subject, var.site_subject], flatten([
        for repo, id in var.repo_ids : [for suffix in values(var.suffixes) : "repo:oplf-svg@228823995/${repo}@${id}:${suffix}"]
      ]))))}",
      "assertion.ref == \"refs/heads/main\"",
    ])
    error_message = "Every subject must also require the main branch."
  }

  assert {
    condition = alltrue([
      for s in flatten(regexall("\"(repo:[^\"]+)\"", google_iam_workload_identity_pool_provider.github.attribute_condition)) : can(regex(":environment:(plan|production|nightly-destroy|cost|live-gcp|site):ref:refs/heads/main$", s))
    ])
    error_message = "Only jobs in one of the six environments and on main may be trusted, so never a pull request."
  }

  assert {
    condition = (
      !can(regex("\\*|startsWith|endsWith|contains|matches", google_iam_workload_identity_pool_provider.github.attribute_condition))
      && length(google_iam_workload_identity_pool_provider.github.attribute_condition) <= 4096
      && alltrue([for e in values(google_iam_workload_identity_pool_provider.github.attribute_mapping) : length(e) <= 2048])
      && alltrue([for s in output.trusted_subjects : length(s) <= 127])
    )
    error_message = "No pattern matching, and within Google's length limits."
  }

  assert {
    condition = (
      google_iam_workload_identity_pool_provider.github.oidc[0].issuer_uri == "https://token.actions.githubusercontent.com"
      && google_iam_workload_identity_pool_provider.github.oidc[0].allowed_audiences == null
    )
    error_message = "Only GitHub's issuer, and only tokens made for this provider."
  }
}

run "permissions" {
  command = apply

  assert {
    condition     = google_project_iam_custom_role.read.permissions == toset(["resourcemanager.projects.get", "resourcemanager.projects.getIamPolicy", "run.services.get", "run.services.getIamPolicy", "run.services.list", "storage.buckets.get"])
    error_message = "The read role may only read configuration."
  }

  assert {
    condition     = google_project_iam_custom_role.delete.permissions == toset(["iam.serviceAccounts.delete", "run.services.delete", "secretmanager.versions.destroy", "storage.buckets.delete", "storage.objects.delete", "storage.objects.list"])
    error_message = "The delete role may only delete, and never the trust, roles or the project."
  }

  # Only the night run of cloud-labs, and no list of offered names decides about it.
  assert {
    condition = (
      google_project_iam_custom_role.census.permissions == toset(["cloudasset.assets.searchAllResources"])
      && google_project_iam_custom_role.census.project == "example-project-1"
      && google_project_iam_member.census.role == google_project_iam_custom_role.census.id
      && google_project_iam_member.census.member == "principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github-actions/subject/repo:oplf-svg@228823995/cloud-labs@1469385611:environment:nightly-destroy:ref:refs/heads/main"
    )
    error_message = "Only the destroy identity of cloud-labs may search the project, and it may do nothing else by that."
  }

  assert {
    condition     = google_project_iam_custom_role.service_accounts.permissions == toset(["iam.serviceAccounts.create", "iam.serviceAccounts.delete"])
    error_message = "Apply may manage service accounts, but not their keys or who may use them."
  }

  assert {
    condition     = google_project_iam_custom_role.project_grants.permissions == toset(["resourcemanager.projects.get", "resourcemanager.projects.getIamPolicy", "resourcemanager.projects.setIamPolicy"])
    error_message = "The conditional role may only read and change project access."
  }

  # Google refuses a longer list.
  assert {
    condition     = length(local.grantable_roles) <= 10 && length(local.grantable_roles) == length(toset(local.grantable_roles))
    error_message = "At most ten roles can be grantable in one list."
  }

  assert {
    condition     = local.more_grantable_roles == ["roles/cloudsql.instanceUser"] && length(setintersection(toset(local.more_grantable_roles), toset(local.grantable_roles))) == 0
    error_message = "The second list holds one role, which is not in the first."
  }

  # setIamPolicy appears in one role only, and that role is granted only under the condition.
  assert {
    condition = (
      length([for r in [google_project_iam_custom_role.read, google_project_iam_custom_role.delete, google_project_iam_custom_role.service_accounts] : r if length([for p in r.permissions : p if can(regex("(?i)setIamPolicy|actAs", p))]) > 0]) == 0
      && length(google_project_iam_member.apply_grants.condition) == 1
      && length(google_project_iam_member.apply_more_grants.condition) == 1
    )
    error_message = "Changing access must always be limited by the condition."
  }

  # Apply may make these, so destroy has to see them and be able to delete them.
  assert {
    condition = alltrue([
      for type in ["cloudsql.backupRuns", "cloudsql.instances", "container.clusters", "run.instances", "run.jobs", "run.services", "run.workerpools"] :
      contains(local.read_permissions, "${type}.get") && contains(local.read_permissions, "${type}.list") && contains(local.delete_permissions, "${type}.delete")
    ])
    error_message = "What apply may make and what costs, destroy must see and delete."
  }

  # The delete role may also hold the three helper permissions named here, and nothing else.
  assert {
    condition = alltrue([
      for p in local.delete_permissions :
      can(regex("\\.(delete[A-Za-z]*|destroy|detachSubscription|removePeering|undeploy)$", p)) || contains(["compute.networks.updatePolicy", "dns.changes.create", "storage.objects.list"], p)
    ])
    error_message = "Every delete permission must remove something."
  }

  assert {
    condition     = alltrue([for p in local.read_permissions : can(regex("\\.(get|getIamPolicy|getMetadata|list|use)$", p))])
    error_message = "Every read permission must be a read."
  }

  assert {
    condition = alltrue([
      for m in concat(values(google_project_iam_member.apply), [google_project_iam_member.apply_service_accounts, google_project_iam_member.apply_grants, google_project_iam_member.apply_more_grants, google_project_iam_member.apply_services]) :
      m.member == "principalSet://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github-actions/attribute.tier/apply"
    ])
    error_message = "Deploy rights belong to the apply tier only."
  }

  assert {
    condition = length(setintersection(
      toset(concat(local.apply_roles, local.grantable_roles, local.more_grantable_roles)),
      toset(["roles/owner", "roles/editor", "roles/viewer", "roles/admin", "roles/writer", "roles/compute.admin", "roles/bigquery.admin", "roles/aiplatform.admin", "roles/iam.admin", "roles/iam.securityAdmin", "roles/iam.serviceAccountAdmin", "roles/iam.serviceAccountKeyAdmin", "roles/iam.serviceAccountTokenCreator", "roles/iam.workloadIdentityPoolAdmin", "roles/resourcemanager.projectIamAdmin"]),
    )) == 0
    error_message = "Roles that administer access must be neither held nor grantable."
  }

  assert {
    condition = (
      startswith(google_project_iam_member.apply_grants.condition[0].expression, "api.getAttribute(\"iam.googleapis.com/modifiedGrantsByRole\", []).hasOnly([")
      && google_project_iam_member.apply_more_grants.condition[0].expression == "api.getAttribute(\"iam.googleapis.com/modifiedGrantsByRole\", []).hasOnly([\"roles/cloudsql.instanceUser\"])"
      && google_project_iam_member.apply_more_grants.role == google_project_iam_custom_role.project_grants.id
    )
    error_message = "Apply may change project access only under a condition."
  }

  assert {
    condition = alltrue([
      for m in concat(values(google_project_iam_member.apply), values(google_project_iam_member.read), [google_project_iam_member.delete, google_project_iam_member.apply_service_accounts, google_project_iam_member.apply_grants, google_project_iam_member.apply_more_grants, google_project_iam_member.apply_services, google_project_iam_member.census]) :
      m.project == "example-project-1"
    ])
    error_message = "No pipeline may have a project role in the bootstrap project."
  }
}

run "logs" {
  command = apply

  # Two logs and no more, each in a view of its own.
  assert {
    condition = { for name, view in google_logging_log_view.containers : name => view.filter } == {
      stderr = "SOURCE(\"projects/example-project-1\") AND LOG_ID(\"run.googleapis.com/stderr\")"
      stdout = "SOURCE(\"projects/example-project-1\") AND LOG_ID(\"run.googleapis.com/stdout\")"
    }
    error_message = "Only what the containers on Cloud Run print may be shown."
  }

  # No test with a pretended provider would notice: with a long name, the real one stops in the middle of an apply.
  assert {
    condition = alltrue([
      for view in values(google_logging_log_view.containers) : view.bucket == "_Default" && view.location == "global" && view.parent == "projects/example-project-1"
    ])
    error_message = "A view is named by its short names."
  }

  assert {
    condition = { for name, member in google_logging_log_view_iam_member.apply : name => [member.parent, member.location, member.bucket, member.name, member.role, member.member] } == {
      for name in ["stderr", "stdout"] : name => ["projects/example-project-1", "global", "_Default", "containers-${name}", "roles/logging.viewAccessor", "principalSet://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github-actions/attribute.tier/apply"]
    }
    error_message = "Apply, and nobody else, may read the two views."
  }

  # On the project, these would open the audit log or every view.
  assert {
    condition = length(setintersection(
      toset(concat(local.apply_roles, local.grantable_roles, local.more_grantable_roles)),
      toset(["roles/logging.admin", "roles/logging.fieldAccessor", "roles/logging.linkViewer", "roles/logging.privateLogViewer", "roles/logging.viewAccessor", "roles/logging.viewer"]),
    )) == 0
    error_message = "No role on the project may read logs."
  }
}

run "services" {
  command = apply

  # Apply turns no service on or off. These are all of Google's roles that could, by its own page of 24 November 2026.
  assert {
    condition = length(setintersection(
      toset(concat(local.apply_roles, local.grantable_roles, local.more_grantable_roles)),
      toset(["roles/admin", "roles/assuredoss.admin", "roles/assuredoss.projectAdmin", "roles/commercebusinessenablement.admin", "roles/consumerprocurement.entitlementManager", "roles/consumerprocurement.procurementAdmin", "roles/editor", "roles/iam.dataScientist", "roles/iam.databasesAdmin", "roles/iam.devOps", "roles/iam.infrastructureAdmin", "roles/iam.networkAdmin", "roles/iam.siteReliabilityEngineer", "roles/monitoring.admin", "roles/monitoring.editor", "roles/owner", "roles/securitycenter.admin", "roles/servicemanagement.quotaAdmin", "roles/serviceusage.serviceUsageAdmin", "roles/stackdriver.accounts.editor", "roles/telcoautomation.admin", "roles/writer"]),
    )) == 0
    error_message = "A role of apply can turn services on or off."
  }

  assert {
    condition = (
      google_project_iam_custom_role.services.permissions == toset(["serviceusage.services.get", "serviceusage.services.list", "serviceusage.services.use"])
      && google_project_iam_custom_role.services.project == "example-project-1"
      && google_project_iam_member.apply_services.role == google_project_iam_custom_role.services.id
    )
    error_message = "Apply may see which services are on, and nothing more."
  }

  # No pipeline may turn one on or off in any other way either.
  assert {
    condition = alltrue([
      for p in concat(tolist(local.read_permissions), tolist(local.delete_permissions), tolist(local.service_account_permissions)) : !can(regex("^serviceusage[.](services[.](enable|disable)|consumerpolicy[.]update|quotas[.]update|mcppolicy[.]update)$|^cloudquotas[.]quotas[.]update$", p))
    ])
    error_message = "A custom role can turn services on or off."
  }

  # What a stack may use. A model service, a key service or a network that is paid by the hour is not among them.
  assert {
    condition     = local.services == ["bigquery", "cloudasset", "cloudresourcemanager", "cloudscheduler", "compute", "container", "iam", "logging", "monitoring", "pubsub", "run", "secretmanager", "serviceusage", "sqladmin", "storage"]
    error_message = "The list of services is not the agreed one."
  }
}

run "cost" {
  command = apply

  assert {
    condition = (
      google_bigquery_dataset_iam_member.cost.member == "iamMember:principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github-actions/subject/${var.cost_subject}"
      && google_bigquery_dataset_iam_member.cost.project == "example-bootstrap-1"
      && google_bigquery_dataset_iam_member.cost.dataset_id == "billing_export"
      && google_bigquery_dataset_iam_member.cost.role == google_project_iam_custom_role.cost.id
      && length(google_bigquery_dataset_iam_member.cost.condition) == 0
    )
    error_message = "One literal subject may read one dataset."
  }

  assert {
    condition = (
      google_project_iam_custom_role.cost.permissions == toset(["bigquery.tables.get", "bigquery.tables.getData", "bigquery.tables.list"])
      && google_project_iam_custom_role.cost.project == "example-bootstrap-1"
    )
    error_message = "The cost role may list and read tables, and nothing else. It may not run a query."
  }

  assert {
    condition = (
      google_bigquery_dataset.billing_export.project == "example-bootstrap-1"
      && google_bigquery_dataset.billing_export.location == "europe-west2"
      && !google_bigquery_dataset.billing_export.delete_contents_on_destroy
      && google_bigquery_dataset.billing_export.default_table_expiration_ms == null
      && google_bigquery_dataset.billing_export.default_partition_expiration_ms == null
      && length(google_bigquery_dataset.billing_export.default_encryption_configuration) == 0
    )
    error_message = "The costs must lie where no pipeline has a project role, and stay."
  }

  # Google's export account becomes an owner that Terraform does not know. Whatever sets the whole access list takes that
  # away, and the export stops without a word.
  assert {
    condition = google_bigquery_dataset.billing_export.dataset_id == "billing_export" && alltrue([
      for file in fileset(".", "*.tf") : !can(regex("(?m)^[^#]*(google_bigquery_dataset_(access|iam_policy|iam_binding)|\\baccess\\s*[{=])", file(file)))
    ])
    error_message = "Nothing may set the whole access list of the dataset."
  }

  # No role in any project, no tier, no state.
  assert {
    condition = alltrue([
      for m in concat(
        [for m in concat(values(google_project_iam_member.apply), values(google_project_iam_member.read), [google_project_iam_member.delete, google_project_iam_member.apply_service_accounts, google_project_iam_member.apply_grants, google_project_iam_member.apply_more_grants, google_project_iam_member.apply_services, google_project_iam_member.census]) : m.member],
        [for m in values(google_logging_log_view_iam_member.apply) : m.member],
        flatten([for b in jsondecode(google_storage_bucket_iam_policy.state.policy_data).bindings : b.members]),
      ) : !strcontains(m, "environment:cost")
    ])
    error_message = "The cost identity must have no role in a project and no right to any state."
  }

  assert {
    condition     = jsondecode(file("../cost.json")) == { cloud-labs = { cost = var.cost_subject } } && contains(output.trusted_subjects, var.cost_subject) && length(output.trusted_subjects) == 18
    error_message = "cost.json holds one subject, and the pool trusts that one, the live feed's and the 15."
  }
}

run "state" {
  command = apply

  assert {
    condition = (
      google_storage_bucket.state.project == "example-bootstrap-1"
      && google_iam_workload_identity_pool.github.project == "example-bootstrap-1"
      && google_iam_workload_identity_pool_provider.github.project == "example-bootstrap-1"
    )
    error_message = "The trust and the state belong in the bootstrap project."
  }

  assert {
    condition = (
      google_storage_bucket.state.public_access_prevention == "enforced"
      && google_storage_bucket.state.uniform_bucket_level_access
      && google_storage_bucket.state.versioning[0].enabled
      && google_storage_bucket.state.soft_delete_policy[0].retention_duration_seconds == 2592000
    )
    error_message = "The state bucket must block public access, use uniform access and keep versions."
  }

  assert {
    condition = { for b in jsondecode(google_storage_bucket_iam_policy.state.policy_data).bindings : b.members[0] => "${b.role} ${b.condition.expression}" if can(b.condition) && !startswith(b.members[0], "serviceAccount:") } == merge([
      for repo, id in var.repo_ids : {
        for tier, suffix in var.suffixes :
        "principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github-actions/subject/repo:oplf-svg@228823995/${repo}@${id}:${suffix}" =>
        "${tier == "plan" ? "roles/storage.objectViewer" : "roles/storage.objectUser"} resource.type == \"storage.googleapis.com/Object\" && resource.name.startsWith(\"projects/_/buckets/tfstate-0a1b2c3d/objects/${repo}/\")"
      }
    ]...)
    error_message = "A subject may only reach its own repo's state, and plan may only read it."
  }

  assert {
    condition = { for b in jsondecode(google_storage_bucket_iam_policy.state.policy_data).bindings : join(",", b.members) => "${b.role} ${b.condition.expression}" if can(b.condition) && startswith(b.members[0], "serviceAccount:") } == {
      "serviceAccount:live-deploy@example-live-1.iam.gserviceaccount.com" = "roles/storage.objectUser resource.type == \"storage.googleapis.com/Object\" && resource.name.startsWith(\"projects/_/buckets/tfstate-0a1b2c3d/objects/cloud-labs-live-gcp/\")"
      "serviceAccount:live-look@example-live-1.iam.gserviceaccount.com"   = "roles/storage.objectViewer resource.type == \"storage.googleapis.com/Object\" && resource.name.startsWith(\"projects/_/buckets/tfstate-0a1b2c3d/objects/cloud-labs-live-gcp/\")"
    }
    error_message = "The live feed's state: live-deploy may change it and live-look read it, under a prefix no repo's own covers."
  }

  # The live feed's federated identity reaches the state only as live-deploy.
  assert {
    condition     = alltrue([for b in jsondecode(google_storage_bucket_iam_policy.state.policy_data).bindings : !anytrue([for m in b.members : strcontains(m, "live-gcp")])])
    error_message = "The live feed's own subject may not be on the state bucket."
  }

  assert {
    condition = alltrue([
      for b in jsondecode(google_storage_bucket_iam_policy.state.policy_data).bindings :
      length(setintersection(toset(b.members), toset(["allUsers", "allAuthenticatedUsers", "projectEditor:example-bootstrap-1", "projectViewer:example-bootstrap-1", "projectOwner:example-project-1"]))) == 0
    ])
    error_message = "No public access, and none for project Editors or Viewers."
  }

  # In the order of the bootstrap before the showcase, with the live feed's two last: a plan of the one made before them shows
  # them as added, and moves none of the others.
  assert {
    condition = (
      [for b in slice(jsondecode(google_storage_bucket_iam_policy.state.policy_data).bindings, 3, 18) : b.members[0]] == [for key in sort(keys(local.identities)) : local.principal[key]]
      && [for b in slice(jsondecode(google_storage_bucket_iam_policy.state.policy_data).bindings, 18, 20) : b.members[0]] == ["serviceAccount:live-deploy@example-live-1.iam.gserviceaccount.com", "serviceAccount:live-look@example-live-1.iam.gserviceaccount.com"]
    )
    error_message = "The repos' fifteen bindings keep their places; the live feed's two come last."
  }

  assert {
    condition     = length(jsondecode(google_storage_bucket_iam_policy.state.policy_data).bindings) == 20
    error_message = "Three shared bindings, one per subject, and two for the live feed on Google."
  }
}

run "github_secrets" {
  command = apply

  assert {
    # As JSON, so that an empty object and an empty map count as the same.
    condition = jsonencode(nonsensitive(output.github_secrets)) == jsonencode({
      cloud = "gcp"
      repos = {
        for repo, id in var.repo_ids : repo => merge({
          repository = merge({
            GCP_PROJECT_ID                 = "example-project-1"
            GCP_PROJECT_NUMBER             = "210987654321"
            GCP_STATE_BUCKET               = "tfstate-0a1b2c3d"
            GCP_WORKLOAD_IDENTITY_PROVIDER = google_iam_workload_identity_pool_provider.github.name
          }, repo == "cloud-labs" ? { GCP_LIVE_PROJECT_ID = "example-live-1" } : {})
          production      = repo == "cloud-labs" ? { GCP_SITE_PROJECT_ID = "example-site-1" } : {}
          nightly-destroy = repo == "cloud-labs" ? { GCP_SHOWCASE_PROJECT_ID = "example-live-1" } : {}
          }, repo == "cloud-labs" ? {
          cost     = { GCP_COST_PROJECT_ID = "example-bootstrap-1" }
          live-gcp = { GCP_LIVE_PROJECT_ID = "example-live-1", GCP_LIVE_PROJECT_NUMBER = "210987654321" }
          site     = { GCP_SITE_PROJECT_ID = "example-site-1" }
        } : {})
      }
    })
    error_message = "Every repo gets the provider, the project it deploys into and the state bucket; only cloud-labs the place of the costs, the site's project and the receiver's."
  }
}

run "showcase" {
  command = apply

  # In the two projects of the showcase, only the live feed, the site's deploy and the three service accounts have a role.
  assert {
    condition = alltrue([
      for m in concat(values(google_project_iam_member.live), [google_project_iam_member.live_secret, google_project_iam_member.live_services, google_project_iam_member.live_public, google_project_iam_member.receiver_database, google_project_iam_member.stop, google_project_iam_member.site, google_project_iam_member.look_custom], values(google_project_iam_member.trigger), values(google_project_iam_member.look)) :
      contains([
        "serviceAccount:live-deploy@example-live-1.iam.gserviceaccount.com",
        "serviceAccount:live-look@example-live-1.iam.gserviceaccount.com",
        "serviceAccount:site-deploy@example-site-1.iam.gserviceaccount.com",
        "serviceAccount:live-receiver@example-live-1.iam.gserviceaccount.com",
        "serviceAccount:live-stop@example-live-1.iam.gserviceaccount.com",
        "serviceAccount:live-trigger@example-live-1.iam.gserviceaccount.com",
      ], m.member) && contains(["example-live-1", "example-site-1"], m.project)
    ])
    error_message = "No tier of the night, and no other repo, may have a role in either project of the showcase."
  }

  # And nothing else of this stack grants anything there: every grant in those two projects is one of the above.
  assert {
    condition = alltrue([
      for m in concat(values(google_project_iam_member.apply), values(google_project_iam_member.read), [google_project_iam_member.delete, google_project_iam_member.apply_service_accounts, google_project_iam_member.apply_grants, google_project_iam_member.apply_more_grants, google_project_iam_member.apply_services, google_project_iam_member.census]) :
      m.project == "example-project-1" && !strcontains(m.member, "live-gcp")
    ])
    error_message = "The tiers' grants are in the stacks' project only, and the live feed has none there."
  }

  assert {
    condition = (
      [for m in values(google_project_iam_member.live) : m.role] == ["roles/datastore.owner", "roles/eventarc.developer", "roles/monitoring.alertPolicyEditor", "roles/monitoring.viewer", "roles/pubsub.editor", "roles/run.developer", "roles/workflows.editor"]
      && alltrue([for m in values(google_project_iam_member.live) : m.project == "example-live-1" && length(m.condition) == 0])
    )
    error_message = "The live feed manages the receiver's parts with these roles, none of which sets a policy, makes a key or turns a service on."
  }

  assert {
    condition = (
      google_project_iam_custom_role.live_secret.permissions == toset(["secretmanager.secrets.get", "secretmanager.secrets.getIamPolicy", "secretmanager.secrets.list", "secretmanager.secrets.update", "secretmanager.versions.get", "secretmanager.versions.list"])
      && google_project_iam_custom_role.live_services.permissions == toset(["serviceusage.services.get", "serviceusage.services.list", "serviceusage.services.use"])
      && alltrue([for p in concat(tolist(google_project_iam_custom_role.live_secret.permissions), tolist(google_project_iam_custom_role.live_services.permissions)) : !can(regex("(?i)access|setIamPolicy|enable|disable|create|delete|destroy", p))])
    )
    error_message = "The live feed sees the secret's metadata, never its value, and turns no service on or off."
  }

  assert {
    condition = (
      toset([for a in values(google_service_account.live) : a.account_id]) == toset(["live-receiver", "live-stop", "live-trigger"])
      && alltrue([for a in values(google_service_account.live) : a.project == "example-live-1"])
      && { for k, u in google_service_account_iam_member.live_uses : k => "${u.service_account_id} ${u.role} ${u.member}" } == {
        for k in ["receiver", "stop", "trigger"] : k => "projects/example-live-1/serviceAccounts/live-${k}@example-live-1.iam.gserviceaccount.com roles/iam.serviceAccountUser serviceAccount:live-deploy@example-live-1.iam.gserviceaccount.com"
      }
    )
    error_message = "Three service accounts, and live-deploy may only hand each to its part."
  }

  assert {
    condition = (
      google_secret_manager_secret.live.secret_id == "live-receiver-github-secret"
      && google_secret_manager_secret.live.project == "example-live-1"
      && google_secret_manager_secret_iam_member.receiver.role == "roles/secretmanager.secretAccessor"
      && google_secret_manager_secret_iam_member.receiver.member == "serviceAccount:live-receiver@example-live-1.iam.gserviceaccount.com"
      && google_project_iam_member.receiver_database.role == "roles/datastore.user"
      && alltrue([for file in fileset(".", "*.tf") : !can(regex("(?m)^[^#]*google_secret_manager_secret_version", file(file)))])
    )
    error_message = "The secret is made empty; only the receiver may read it, and the owner types its value in by hand."
  }

  assert {
    condition = (
      google_project_iam_custom_role.live_stop.permissions == toset(["run.operations.get", "run.services.get", "run.services.update"])
      # No condition: Cloud Run would not honour one on a name, and the stop would then have nothing.
      && length(google_project_iam_member.stop.condition) == 0
      && toset([for m in values(google_project_iam_member.trigger) : m.role]) == toset(["roles/eventarc.eventReceiver", "roles/workflows.invoker"])
      && google_service_account_iam_member.stop_as_receiver.service_account_id == "projects/example-live-1/serviceAccounts/live-receiver@example-live-1.iam.gserviceaccount.com"
      && google_service_account_iam_member.stop_as_receiver.member == "serviceAccount:live-stop@example-live-1.iam.gserviceaccount.com"
      && google_service_account_iam_member.stop_as_receiver.role == "roles/iam.serviceAccountUser"
    )
    error_message = "The stop may only see and change Cloud Run services, and the trigger may only start a workflow."
  }

  assert {
    condition = (
      google_pubsub_topic.live_stop.name == "live-stop"
      && google_pubsub_topic_iam_member.monitoring.role == "roles/pubsub.publisher"
      && google_pubsub_topic_iam_member.monitoring.member == "serviceAccount:service-210987654321@gcp-sa-monitoring-notification.iam.gserviceaccount.com"
      && google_monitoring_notification_channel.stop.type == "pubsub"
      && google_monitoring_notification_channel.stop.display_name == "live-stop"
      && google_monitoring_notification_channel.stop.project == "example-live-1"
      && google_monitoring_notification_channel.stop.labels == tomap({ topic = google_pubsub_topic.live_stop.id })
      # live-gcp's stack finds both channels by these names and types, and makes none.
      && { for c in [google_monitoring_notification_channel.stop, google_monitoring_notification_channel.mail] : c.display_name => c.type } == { "live-stop" = "pubsub", "live-mail" = "email" }
      # Google makes its account with the first Pub/Sub channel, so the grant waits for that channel.
      && strcontains(regex("(?s)resource \"google_pubsub_topic_iam_member\" \"monitoring\" \\{.*?\\n\\}\\n", file("showcase.tf")), "depends_on = [google_monitoring_notification_channel.stop]")
    )
    error_message = "Only Monitoring's own account may publish the alert."
  }

  assert {
    condition = (
      google_billing_budget.live.billing_account == "000000-111111-222222"
      && google_billing_budget.live.budget_filter[0].projects == toset(["projects/210987654321"])
      && google_billing_budget.live.amount[0].specified_amount[0].units == "18000"
      && google_billing_budget.live.amount[0].specified_amount[0].currency_code == "COP"
      && [for r in google_billing_budget.live.threshold_rules : r.threshold_percent] == [0.5, 1]
    )
    error_message = "The budget the owner typed, in the billing account's own currency, with mails at half and at all."
  }

  # No default amount or currency: a default of 5 was 5 COP once, which mailed at once and meant nothing.
  assert {
    condition = alltrue([
      for name in ["live_budget", "live_budget_currency"] :
      !strcontains(regex("(?s)variable \"${name}\" \\{.*?\\n\\}\\n", file("variables.tf")), "default")
    ]) && google_billing_budget.live.amount[0].specified_amount[0].currency_code == var.live_budget_currency
    error_message = "The budget's amount and currency have no default: run.sh asks for the amount and reads the currency."
  }

  assert {
    condition = (
      google_monitoring_notification_channel.mail.project == "example-live-1"
      && google_monitoring_notification_channel.mail.type == "email"
      && google_monitoring_notification_channel.mail.display_name == "live-mail"
      && alltrue([for file in fileset(".", "*.tf") : !can(regex("[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+[.][a-z]{2,}", file(file)))])
    )
    error_message = "The receiver's alerts go to one mail channel, whose address is a variable and in no file of the stack."
  }

  assert {
    condition = (
      google_project_iam_member.site.project == "example-site-1"
      && google_project_iam_member.site.role == "roles/firebasehosting.admin"
      && google_project_iam_member.site.member == "serviceAccount:site-deploy@example-site-1.iam.gserviceaccount.com"
      && google_service_account.site.project == "example-site-1"
      && google_service_account.site.account_id == "site-deploy"
      && google_service_account_iam_member.site_federated.service_account_id == "projects/example-site-1/serviceAccounts/site-deploy@example-site-1.iam.gserviceaccount.com"
      && google_service_account_iam_member.site_federated.role == "roles/iam.workloadIdentityUser"
      && google_service_account_iam_member.site_federated.member == "principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github-actions/subject/repo:oplf-svg@228823995/cloud-labs@1469385611:${var.suffixes.apply}"
      && length(google_project_iam_member.site.condition) == 0
    )
    error_message = "In the site's project, cloud-labs' deploy may become site-deploy, which may publish to Firebase Hosting, and nothing else."
  }

  # The environment site, whose jobs nobody approves: that one subject, to become site-deploy. It has no tier, and this is the
  # only thing anywhere that names it.
  assert {
    condition = (
      google_service_account_iam_member.site_environment.service_account_id == google_service_account_iam_member.site_federated.service_account_id
      && google_service_account_iam_member.site_environment.role == "roles/iam.workloadIdentityUser"
      && google_service_account_iam_member.site_environment.member == "principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github-actions/subject/${var.site_subject}"
      && sum([for f in fileset(".", "*.tf") : length(regexall("member += \"principal://[^\"]*local[.]site_subject", file(f)))]) == 1
      && !strcontains(google_storage_bucket_iam_policy.state.policy_data, "environment:site")
      && jsondecode(file("../site.json")) == { cloud-labs = { site = var.site_subject } }
      && contains(output.trusted_subjects, var.site_subject)
    )
    error_message = "The site's environment may become site-deploy and has nothing else."
  }

  # Nothing else of this stack is in the site's project: one grant, no role of its own.
  assert {
    condition = (
      google_project_iam_member.site.project == var.site_project_id
      && sum([for f in fileset(".", "*.tf") : length(regexall("project += var[.]site_project_id", file(f)))]) == 2
      # The production subject is named in one place: who may become site-deploy.
      && length(regexall("local[.]site_principal", file("showcase.tf"))) == 1
      && startswith(google_project_iam_member.site.member, "serviceAccount:")
    )
    error_message = "Only site-deploy and its one grant are in the site's project, and no GitHub identity holds anything there directly."
  }

  # The one right of the live feed that could grant something, and only that one.
  assert {
    condition = (
      google_project_iam_custom_role.live_public.permissions == toset(["run.services.setIamPolicy"])
      && google_project_iam_custom_role.live_public.project == "example-live-1"
      && google_project_iam_member.live_public.member == "serviceAccount:live-deploy@example-live-1.iam.gserviceaccount.com"
      && length(google_project_iam_member.live_public.condition) == 0
    )
    error_message = "The live feed may switch Cloud Run's invoker check off, and gets no other right to grant."
  }

  # Cloud Run takes no federated token directly, so GitHub's identities act through two accounts, each from exactly one subject.
  assert {
    condition = { for k, f in google_service_account_iam_member.federated : k => "${f.service_account_id} ${f.role} ${f.member}" } == {
      deploy = "projects/example-live-1/serviceAccounts/live-deploy@example-live-1.iam.gserviceaccount.com roles/iam.workloadIdentityUser principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github-actions/subject/${var.live_subject}"
      look   = "projects/example-live-1/serviceAccounts/live-look@example-live-1.iam.gserviceaccount.com roles/iam.workloadIdentityUser principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github-actions/subject/repo:oplf-svg@228823995/cloud-labs@1469385611:${var.suffixes.plan}"
    }
    error_message = "live-gcp may become live-deploy, and cloud-labs' plan live-look; no one else may become either."
  }

  # And no federated identity has any other right in showcase-live: every other grant there is to a service account.
  assert {
    condition = alltrue([
      for m in concat(
        [for m in concat(values(google_project_iam_member.live), values(google_project_iam_member.look), values(google_project_iam_member.trigger), [google_project_iam_member.live_secret, google_project_iam_member.live_services, google_project_iam_member.live_public, google_project_iam_member.look_custom, google_project_iam_member.receiver_database, google_project_iam_member.stop]) : m.member],
        [for m in concat(values(google_service_account_iam_member.live_uses), [google_service_account_iam_member.stop_as_receiver]) : m.member],
        [google_secret_manager_secret_iam_member.receiver.member, google_pubsub_topic_iam_member.monitoring.member],
      ) : startswith(m, "serviceAccount:") && endswith(m, ".iam.gserviceaccount.com")
    ])
    error_message = "In showcase-live a GitHub identity may only become its one account; it holds nothing directly."
  }

  # The same, for anything added later: the two federated subjects are named in one place only, the binding above.
  assert {
    condition = (
      length(google_service_account_iam_member.federated) == 2
      && length(regexall("local[.](live|plan)_principal", file("showcase.tf"))) == 2
      && length(regexall("local[.](live|plan)_principal", file("state.tf"))) == 0
    )
    error_message = "The live feed's and the plan's subjects may appear in showcase-live only as who may become live-deploy and live-look."
  }

  assert {
    condition = (
      toset([for a in values(google_service_account.github) : a.account_id]) == toset(["live-deploy", "live-look"])
      && alltrue([for a in values(google_service_account.github) : a.project == "example-live-1"])
      && toset([for m in values(google_project_iam_member.look) : m.role]) == toset(["roles/eventarc.viewer", "roles/monitoring.viewer", "roles/run.viewer", "roles/workflows.viewer"])
      && google_project_iam_custom_role.look.permissions == toset(["datastore.databases.get", "datastore.databases.getMetadata", "datastore.databases.list", "datastore.entities.get", "datastore.entities.list", "datastore.indexes.get", "datastore.indexes.list", "secretmanager.secrets.get"])
      && google_project_iam_member.look_custom.member == "serviceAccount:live-look@example-live-1.iam.gserviceaccount.com"
      && alltrue([for p in google_project_iam_custom_role.look.permissions : can(regex("[.](get|getMetadata|list)$", p))])
    )
    error_message = "live-look reads configuration and Firestore's documents only: no secret value, nothing it could change."
  }

  assert {
    condition = (
      jsondecode(file("../live-gcp.json")) == { cloud-labs = { live-gcp = var.live_subject } }
      && contains(output.trusted_subjects, var.live_subject)
    )
    error_message = "live-gcp.json holds one subject, and the pool trusts it without a tier."
  }

  assert {
    condition = (
      local.site_services == ["firebase", "firebasehosting", "iam", "iamcredentials"]
      && local.live_services == ["eventarc", "firestore", "iam", "iamcredentials", "logging", "monitoring", "pubsub", "run", "secretmanager", "workflowexecutions", "workflows"]
    )
    error_message = "The lists of services of the showcase are not the agreed ones."
  }
}

run "rejects_the_showcase_in_a_project_of_the_night" {
  command         = plan
  expect_failures = [var.site_project_id]

  variables {
    live_project_id = "example-project-1"
  }
}

run "rejects_one_project_for_the_site_and_the_receiver" {
  command         = plan
  expect_failures = [var.site_project_id]

  variables {
    live_project_id = "example-site-1"
  }
}

run "stops_when_google_gives_no_billing_account" {
  command         = plan
  expect_failures = [google_billing_budget.live]

  override_data {
    target = data.google_project.live
    values = { number = "210987654321", billing_account = "" }
  }
}

run "rejects_a_budget_that_is_no_whole_amount_or_currency" {
  command         = plan
  expect_failures = [var.live_budget, var.live_budget_currency]

  variables {
    live_budget          = 4.5
    live_budget_currency = "usd"
  }
}

run "rejects_a_wrong_project_id" {
  command         = plan
  expect_failures = [var.project_id]

  variables {
    project_id = "My Project"
  }
}

run "rejects_one_project_for_both" {
  command         = plan
  expect_failures = [var.bootstrap_project_id]

  variables {
    bootstrap_project_id = "example-project-1"
  }
}

run "rejects_risky_extras" {
  command         = plan
  expect_failures = [var.plan_extra, var.apply_extra, var.destroy_extra]

  variables {
    plan_extra    = ["secretmanager.versions.access"]
    apply_extra   = ["roles/editor"]
    destroy_extra = ["run.services.setIamPolicy"]
  }
}
