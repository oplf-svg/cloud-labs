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
  severity     = "ERROR"

  conditions {
    display_name = "more than ${each.value.most} requests in ${each.value.window}"
    condition_prometheus_query_language {
      query               = "sum by (service_name) (increase(${local.requests}[${each.value.window}])) > ${each.value.most}"
      duration            = "0s"
      evaluation_interval = "60s"
    }
  }

  notification_channels = [data.google_monitoring_notification_channel.stop.id, data.google_monitoring_notification_channel.mail.id]

  documentation {
    subject = "live-requests-${each.key}: too many calls of the receiver, the stop was started"
    content = "Too many calls of the receiver: the stop was started. Its ingress is internal unless the workflow live-stop failed."
  }
}

# Not a stop, a mail: the service fails, for example because it cannot reach its database or its secret.
resource "google_monitoring_alert_policy" "errors" {
  for_each = local.service

  display_name = "live-errors"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "more than 2 answers of 5xx in 15 minutes"
    condition_prometheus_query_language {
      query               = "sum by (service_name) (increase(run_googleapis_com:request_count{monitored_resource=\"cloud_run_revision\",service_name=\"live-receiver\",response_code_class=\"5xx\"}[15m])) > 2"
      duration            = "0s"
      evaluation_interval = "60s"
    }
  }

  notification_channels = [data.google_monitoring_notification_channel.mail.id]

  documentation {
    subject = "live-errors: the receiver answers 5xx"
    content = "The receiver fails: it may not reach its database or its secret."
  }
}

# Not a stop, mails: calls turned away below the stop's limits, through the mail channel only, never the stop's. The first one
# is what a wrong secret looks like: calls refused as wrongly signed in six hours and not one delivery stored (202) in twelve,
# which takes the right secret, so no stranger can set it off or hide it while events arrive. Scheduled workflows are due every
# four hours, and often late. The longer look for a 202 is for a flood that the cost stop then ends: its refusals are gone from the six hours
# before the last real event is gone from the twelve. Held for 12 hours (a day of looking back in all), so that it opens twice a
# day at most. Google charges nothing for alerting before 1 September 2027; this stack ends before that.
resource "google_monitoring_alert_policy" "refused_all" {
  for_each = local.service

  display_name = "live-refused-all"
  combiner     = "OR"
  severity     = "ERROR"

  conditions {
    display_name = "calls refused as wrongly signed and none stored in 12 hours"
    condition_prometheus_query_language {
      query               = "max_over_time((sum by (service_name) (increase(run_googleapis_com:request_count{monitored_resource=\"cloud_run_revision\",service_name=\"live-receiver\",response_code=\"401\"}[6h])) > 2 unless sum by (service_name) (increase(run_googleapis_com:request_count{monitored_resource=\"cloud_run_revision\",service_name=\"live-receiver\",response_code=\"202\"}[12h])) > 0)[12h:5m]) > 0"
      duration            = "0s"
      evaluation_interval = "60s"
    }
  }

  notification_channels = [data.google_monitoring_notification_channel.mail.id]

  # No mail when it closes.
  alert_strategy {
    notification_prompts = ["OPENED"]
  }

  documentation {
    subject = "live-refused-all: please look today, calls refused and none stored, the secret may be wrong"
    content = "Calls were refused as wrongly signed and no delivery was stored in twelve hours. Look at the webhook's recent deliveries in GitHub: refused there means a wrong secret. This stops nothing."
  }
}

# Strangers knock. Held for 23 hours after the last time it was over, so that it opens, and mails, once a day at most.
resource "google_monitoring_alert_policy" "refused_many" {
  for_each = local.service

  display_name = "live-refused-many"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "many calls turned away within an hour"
    condition_prometheus_query_language {
      query               = "max_over_time((sum by (service_name) (increase(run_googleapis_com:request_count{monitored_resource=\"cloud_run_revision\",service_name=\"live-receiver\",response_code_class=\"4xx\"}[1h])))[23h:5m]) > 500"
      duration            = "0s"
      evaluation_interval = "60s"
    }
  }

  notification_channels = [data.google_monitoring_notification_channel.mail.id]

  # No mail when it closes.
  alert_strategy {
    notification_prompts = ["OPENED"]
  }

  documentation {
    subject = "live-refused-many: no hurry, many calls were turned away"
    content = "Many calls of the receiver were turned away within an hour. If live-refused-all came too, that one counts. This stops nothing."
  }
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

# A stop that did not stop must not be silent: the alert's mail alone says only that it was started. Two ways it can fail, and
# each mails the owners through the mail channel only, never the stop's channel.
#
# Eventarc could not start the workflow (for example, live-trigger may no longer invoke it): Pub/Sub keeps the message and tries
# again, so its age grows. Older than ten minutes counts as not started.
resource "google_monitoring_alert_policy" "stop_not_started" {
  for_each = local.service

  display_name = "live-stop-not-started"
  combiner     = "OR"
  severity     = "CRITICAL"

  conditions {
    display_name = "the stop's message waits more than 10 minutes"
    condition_prometheus_query_language {
      query               = "max by (subscription_id) (pubsub_googleapis_com:subscription_oldest_unacked_message_age{monitored_resource=\"pubsub_subscription\",subscription_id=\"${regex("[^/]+$", google_eventarc_trigger.stop[each.key].transport[0].pubsub[0].subscription)}\"}) > 600"
      duration            = "0s"
      evaluation_interval = "60s"
    }
  }

  notification_channels = [data.google_monitoring_notification_channel.mail.id]

  documentation {
    subject = "live-stop-not-started: the receiver is NOT off"
    content = "Eventarc could not start the stop of the receiver: it is NOT off. Run the workflow live-gcp, step stop."
  }
}

# The workflow ran and did not end well (for example, live-stop may no longer update the service): the ingress may still be
# public.
resource "google_monitoring_alert_policy" "stop_failed" {
  for_each = local.service

  display_name = "live-stop-failed"
  combiner     = "OR"
  severity     = "CRITICAL"

  conditions {
    display_name = "an execution of live-stop ended other than SUCCEEDED"
    condition_prometheus_query_language {
      query               = "sum by (workflow_id) (increase(workflows_googleapis_com:finished_execution_count{monitored_resource=\"workflows.googleapis.com/Workflow\",workflow_id=\"${google_workflows_workflow.stop[each.key].name}\",status!=\"SUCCEEDED\"}[10m])) > 0"
      duration            = "0s"
      evaluation_interval = "60s"
    }
  }

  notification_channels = [data.google_monitoring_notification_channel.mail.id]

  documentation {
    subject = "live-stop-failed: the receiver may NOT be off"
    content = "The workflow live-stop did not end well: the receiver may NOT be off. Run the workflow live-gcp, step stop."
  }
}
