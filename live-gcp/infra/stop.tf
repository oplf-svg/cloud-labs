# The automatic stop. Google bills every request, and a public address has no limit per caller. So more than
# stop_after_requests_in_5_minutes or stop_after_requests_in_a_day requests (live-gcp.json) set off an alert, whose channel is
# the bootstrap's channel and topic live-stop. Eventarc starts the workflow live-stop, which makes one call: the service's ingress becomes
# internal. From the internet it then answers 404 at Google's front, and nothing of ours runs. No code of ours does it. On again
# only by the workflow live-gcp, with the owner's approval: start, or any deploy with on true.

locals {
  limits = length(local.service) == 0 ? {} : {
    five-minutes = { window = "5m", most = local.live.stop_after_requests_in_5_minutes }
    day          = { window = "1d", most = local.live.stop_after_requests_in_a_day }
  }
  requests = "run_googleapis_com:request_count{monitored_resource=\"cloud_run_revision\",service_name=\"live-receiver\"}"
}

data "google_monitoring_notification_channel" "mail" {
  display_name = "live-mail"
  type         = "email"
}

# Made by the bootstrap: Google makes Monitoring's notification agent only with the first Pub/Sub channel, and the topic's
# grant to that agent must come after it.
data "google_monitoring_notification_channel" "stop" {
  display_name = "live-stop"
  type         = "pubsub"
}

resource "google_monitoring_alert_policy" "requests" {
  for_each = local.limits

  display_name = "live-requests-${each.key}"
  combiner     = "OR"

  conditions {
    display_name = "more than ${each.value.most} requests in ${each.value.window}"
    condition_prometheus_query_language {
      query               = "sum(increase(${local.requests}[${each.value.window}])) > ${each.value.most}"
      duration            = "0s"
      evaluation_interval = "60s"
    }
  }

  notification_channels = [data.google_monitoring_notification_channel.stop.id, data.google_monitoring_notification_channel.mail.id]

  documentation {
    content = "Too many calls of the receiver: the stop was started. Its ingress is internal unless the workflow live-stop failed."
  }
}

# Not a stop, a mail: the service fails, for example because it cannot reach its database or its secret.
resource "google_monitoring_alert_policy" "errors" {
  for_each = local.service

  display_name = "live-errors"
  combiner     = "OR"

  conditions {
    display_name = "more than 2 answers of 5xx in 15 minutes"
    condition_prometheus_query_language {
      query               = "sum(increase(run_googleapis_com:request_count{monitored_resource=\"cloud_run_revision\",service_name=\"live-receiver\",response_code_class=\"5xx\"}[15m])) > 2"
      duration            = "0s"
      evaluation_interval = "60s"
    }
  }

  notification_channels = [data.google_monitoring_notification_channel.mail.id]
}

# The runbook: one call, the ingress to internal, and nothing else. Its account may update this one service only (bootstrap).
resource "google_workflows_workflow" "stop" {
  for_each = local.service

  name                = "live-stop"
  region              = local.region
  service_account     = local.account["live-stop"]
  deletion_protection = false
  source_contents     = <<-EOT
    main:
      steps:
        - close:
            call: googleapis.run.v2.projects.locations.services.patch
            args:
              name: projects/${var.project_id}/locations/${local.region}/services/live-receiver
              updateMask: ingress
              body:
                ingress: INGRESS_TRAFFIC_INTERNAL_ONLY
  EOT
}

resource "google_eventarc_trigger" "stop" {
  for_each = local.service

  name            = "live-stop"
  location        = local.region
  service_account = local.account["live-trigger"]

  matching_criteria {
    attribute = "type"
    value     = "google.cloud.pubsub.topic.v1.messagePublished"
  }

  transport {
    pubsub {
      topic = "projects/${var.project_id}/topics/live-stop"
    }
  }

  destination {
    workflow = google_workflows_workflow.stop["one"].id
  }
}
