# Offline: Google is pretended, nothing is called.
mock_provider "google" {
  mock_data "google_monitoring_notification_channel" {
    defaults = { id = "projects/example-live-1/notificationChannels/1" }
  }
}

variables {
  project_id = "example-live-1"
}

run "no_image_no_service" {
  command = plan
  variables { settings_file = "samples/none.json" }
  assert {
    condition     = length(google_cloud_run_v2_service.receiver) == 0 && length(google_workflows_workflow.stop) == 0 && length(google_monitoring_alert_policy.requests) == 0
    error_message = "Without an image there must be no service, no stop and no alert on it."
  }
  assert {
    condition     = google_firestore_database.live.delete_protection_state == "DELETE_PROTECTION_ENABLED"
    error_message = "The database must be protected."
  }
}

run "off_is_internal" {
  command = plan
  variables { settings_file = "samples/off.json" }
  assert {
    condition     = google_cloud_run_v2_service.receiver["one"].ingress == "INGRESS_TRAFFIC_INTERNAL_ONLY"
    error_message = "Off must mean internal ingress."
  }
}

run "on_is_bounded" {
  command = plan
  variables { settings_file = "samples/on.json" }
  assert {
    condition     = google_cloud_run_v2_service.receiver["one"].ingress == "INGRESS_TRAFFIC_ALL"
    error_message = "On must mean public ingress."
  }
  assert {
    condition     = google_cloud_run_v2_service.receiver["one"].template[0].scaling[0].max_instance_count == 1 && google_cloud_run_v2_service.receiver["one"].template[0].scaling[0].min_instance_count == 0
    error_message = "At most one copy, none when idle."
  }
  assert {
    condition     = google_cloud_run_v2_service.receiver["one"].template[0].containers[0].image == "ghcr.io/oplf-svg/webhook-platform@sha256:0000000000000000000000000000000000000000000000000000000000000000"
    error_message = "The image must be pinned by fingerprint."
  }
  assert {
    condition     = jsonencode(google_cloud_run_v2_service.receiver["one"].template[0].containers[0].args) == jsonencode(["/app/google/Platform.Google.dll"])
    error_message = "The container must run Platform.Google."
  }
  assert {
    condition     = google_cloud_run_v2_service.receiver["one"].deletion_protection
    error_message = "The service must be protected until tearing down."
  }
  assert {
    condition     = length(google_monitoring_alert_policy.requests) == 2 && length(google_eventarc_trigger.stop) == 1
    error_message = "Both limits and the trigger of the stop must exist."
  }
  assert {
    condition     = strcontains(google_monitoring_alert_policy.requests["five-minutes"].conditions[0].condition_prometheus_query_language[0].query, "[5m])) > 50000")
    error_message = "The five-minute limit must come from live-gcp.json."
  }
  assert {
    condition     = strcontains(google_workflows_workflow.stop["one"].source_contents, "ingress: INGRESS_TRAFFIC_INTERNAL_ONLY")
    error_message = "The stop must set the ingress to internal and do nothing else."
  }
}

run "settings_match_the_service" {
  command = plan
  variables { settings_file = "samples/on.json" }
  assert {
    condition = { for e in google_cloud_run_v2_service.receiver["one"].template[0].containers[0].env : e.name => e.value } == {
      PLATFORM_GOOGLE_PROJECT     = "example-live-1"
      PLATFORM_GITHUB_FEED        = "github-cloud-labs"
      PLATFORM_GITHUB_SECRET_NAME = "live-receiver-github-secret"
      PLATFORM_LIVE_REPOSITORY    = "oplf-svg/cloud-labs"
      PLATFORM_LIVE_ORIGINS       = "https://example.web.app,https://oplf.dev,https://gcp.oplf.dev"
    }
    error_message = "The settings must be exactly those Platform.Google reads, and no secret value."
  }
  assert {
    condition     = [for f in google_firestore_index.newest.fields : "${f.field_path} ${f.order}"] == ["shown_repository ASCENDING", "shown_key DESCENDING"]
    error_message = "The index must be the one Platform.Google queries."
  }
}

run "foreign_origin_refused" {
  command = plan
  variables { settings_file = "samples/foreign.json" }
  expect_failures = [google_cloud_run_v2_service.receiver]
}

run "tearing_down_unprotects" {
  command = plan
  variables { settings_file = "samples/down.json" }
  assert {
    condition     = google_firestore_database.live.delete_protection_state == "DELETE_PROTECTION_DISABLED" && !google_cloud_run_v2_service.receiver["one"].deletion_protection
    error_message = "Tearing down must lift both protections."
  }
}

run "bad_project_id" {
  command = plan
  variables { project_id = "My Project" }
  expect_failures = [var.project_id]
}

# The real live-gcp.json: orders' signed image and the site's own address, on. So the service is planned open to the internet,
# from that one digest, with both request alerts that stop it.
run "the_real_file_plans" {
  command = plan
  assert {
    condition     = length(google_cloud_run_v2_service.receiver) == 1 && google_cloud_run_v2_service.receiver["one"].ingress == "INGRESS_TRAFFIC_ALL"
    error_message = "live-gcp.json makes the service, on."
  }
  assert {
    condition     = google_cloud_run_v2_service.receiver["one"].template[0].containers[0].image == "ghcr.io/oplf-svg/webhook-platform@sha256:47fbebd71fc2e2799f8bf0f0e9440c26cbe8d89950e9e1f70953545af63f629a"
    error_message = "The service runs orders' signed image, by its digest."
  }
  assert {
    condition     = length(google_monitoring_alert_policy.requests) == 2
    error_message = "Both request alerts stand with the service."
  }
}

# An image without the site's address: the service would refuse to start, so the plan stops first.
run "image_waits_for_the_site" {
  command = plan
  variables { settings_file = "samples/no-origin.json" }
  expect_failures = [google_cloud_run_v2_service.receiver]
}

# A stop that does not start, or does not end well, mails: never through the stop's own channel, which would only start it again.
run "a_stop_that_fails_mails" {
  command = plan
  variables { settings_file = "samples/on.json" }

  # The stop's channel told apart from the mail channel.
  override_data {
    target = data.google_monitoring_notification_channel.stop
    values = { id = "projects/example-live-1/notificationChannels/2" }
  }

  override_resource {
    target          = google_eventarc_trigger.stop
    override_during = plan
    values = {
      transport = { pubsub = { topic = "projects/example-live-1/topics/live-stop", subscription = "projects/example-live-1/subscriptions/eventarc-europe-west2-live-stop-sub-1" } }
    }
  }

  assert {
    condition     = google_monitoring_alert_policy.stop_not_started["one"].display_name == "live-stop-not-started" && google_monitoring_alert_policy.stop_failed["one"].display_name == "live-stop-failed"
    error_message = "Both alerts of a failed stop must stand with the service."
  }
  assert {
    condition     = google_monitoring_alert_policy.stop_not_started["one"].conditions[0].condition_prometheus_query_language[0].query == "max by (subscription_id) (pubsub_googleapis_com:subscription_oldest_unacked_message_age{monitored_resource=\"pubsub_subscription\",subscription_id=\"eventarc-europe-west2-live-stop-sub-1\"}) > 600"
    error_message = "Not started must be the trigger's own subscription holding a message longer than ten minutes."
  }
  assert {
    condition     = google_monitoring_alert_policy.stop_failed["one"].conditions[0].condition_prometheus_query_language[0].query == "sum by (workflow_id) (increase(workflows_googleapis_com:finished_execution_count{monitored_resource=\"workflows.googleapis.com/Workflow\",workflow_id=\"live-stop\",status!=\"SUCCEEDED\"}[10m])) > 0"
    error_message = "Failed must be any execution of live-stop that did not succeed."
  }
  assert {
    condition = alltrue([for policy in [google_monitoring_alert_policy.stop_not_started["one"], google_monitoring_alert_policy.stop_failed["one"]] :
    jsonencode(policy.notification_channels) == jsonencode(["projects/example-live-1/notificationChannels/1"])])
    error_message = "A failed stop must mail, and only mail."
  }
  assert {
    condition     = contains(google_monitoring_alert_policy.requests["day"].notification_channels, "projects/example-live-1/notificationChannels/2")
    error_message = "The test must tell the stop's channel apart from the mail channel."
  }
}

run "no_service_no_stop_alerts" {
  command = plan
  variables { settings_file = "samples/none.json" }
  assert {
    condition     = length(google_monitoring_alert_policy.stop_not_started) == 0 && length(google_monitoring_alert_policy.stop_failed) == 0
    error_message = "Without a service there is no stop to watch."
  }
}

# The mail says what fired: every query keeps the label that names its resource, and every alert has a subject and a severity.
run "every_alert_says_what_fired" {
  command = plan
  variables { settings_file = "samples/on.json" }

  override_resource {
    target          = google_eventarc_trigger.stop
    override_during = plan
    values = {
      transport = { pubsub = { topic = "projects/example-live-1/topics/live-stop", subscription = "projects/example-live-1/subscriptions/eventarc-europe-west2-live-stop-sub-1" } }
    }
  }

  assert {
    condition = alltrue([for policy in concat(values(google_monitoring_alert_policy.requests), values(google_monitoring_alert_policy.errors)) :
    startswith(policy.conditions[0].condition_prometheus_query_language[0].query, "sum by (service_name) (")])
    error_message = "The receiver's alerts must keep service_name, or the mail says __missing__."
  }
  assert {
    condition     = google_monitoring_alert_policy.stop_not_started["one"].severity == "CRITICAL" && google_monitoring_alert_policy.stop_failed["one"].severity == "CRITICAL"
    error_message = "A stop that did not stop is critical."
  }
  assert {
    condition = alltrue([for policy in concat(values(google_monitoring_alert_policy.requests), values(google_monitoring_alert_policy.errors), values(google_monitoring_alert_policy.stop_not_started), values(google_monitoring_alert_policy.stop_failed), values(google_monitoring_alert_policy.refused_all), values(google_monitoring_alert_policy.refused_many)) :
    policy.severity != null && startswith(policy.documentation[0].subject, policy.display_name)])
    error_message = "Every alert must have a severity and a subject that starts with its name."
  }
}
