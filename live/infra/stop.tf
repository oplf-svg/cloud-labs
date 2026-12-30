# The automatic stop. Azure bills every request, also with one replica, and its costs arrive hours late. So more than
# stop_after_requests_in_5_minutes or stop_after_requests_in_a_day (live.json) takes the API off the internet within minutes
# or within the hour, without a person: an alert calls
# a Logic App, which acts as id-live-stop (made by the bootstrap, it may only read and change the container apps of this group)
# and makes the app's ingress internal and lets it scale to 0, the worker with it. The owners of the subscription get a mail. On again by the
# workflow live, started by hand (step "start" or "deploy"), or, while the variable RESTART is on, by itself once it is quiet
# (the workflow live-restart).

locals {
  # The same change as `deploy.py stop` makes. A request merges it into what is there.
  off = {
    properties = {
      configuration = { ingress = { external = false } }
      template      = { scale = { minReplicas = 0, maxReplicas = 1 } }
    }
  }
  owner_role = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635"
}

resource "azapi_resource" "stop" {
  count = length(local.apps)

  type      = "Microsoft.Logic/workflows@2019-05-01"
  name      = "logic-live-stop"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [local.stop_id]
  }

  body = {
    properties = {
      state = "Enabled"
      definition = {
        "$schema"      = "https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#"
        contentVersion = "1.0.0.0"
        triggers = {
          alert = { type = "Request", kind = "Http", inputs = { schema = {} } }
        }
        # Anything but the news that the alert is over switches the API off, also a call that is not an alert at all.
        actions = {
          fired = {
            type       = "If"
            runAfter   = {}
            expression = { and = [{ not = { equals = ["@triggerBody()?['data']?['essentials']?['monitorCondition']", "Resolved"] } }] }
            actions = {
              off = {
                type     = "Http"
                runAfter = {}
                # A change that hangs fails the run, and so mails (alert-live-stop-failed below), instead of waiting for days.
                limit = { timeout = "PT5M" }
                inputs = {
                  method         = "PATCH"
                  uri            = "https://management.azure.com${azapi_resource.app[0].id}?api-version=2024-03-01"
                  headers        = { "Content-Type" = "application/json" }
                  body           = local.off
                  authentication = { type = "ManagedServiceIdentity", identity = local.stop_id, audience = "https://management.azure.com/" }
                }
              }
              # A stop that Azure accepted is not yet a stop that holds: read the app back until Azure has finished the change,
              # at most ten minutes, a look every 15 seconds. A failed read is tried again in the next look.
              check = {
                type       = "Until"
                runAfter   = { off = ["Succeeded"] }
                limit      = { count = 40, timeout = "PT10M" }
                expression = "@or(equals(body('look')?['properties']?['provisioningState'], 'Succeeded'), equals(body('look')?['properties']?['provisioningState'], 'Failed'), equals(body('look')?['properties']?['provisioningState'], 'Canceled'))"
                actions = {
                  look = {
                    type     = "Http"
                    runAfter = {}
                    limit    = { timeout = "PT1M" }
                    inputs = {
                      method         = "GET"
                      uri            = "https://management.azure.com${azapi_resource.app[0].id}?api-version=2024-03-01"
                      authentication = { type = "ManagedServiceIdentity", identity = local.stop_id, audience = "https://management.azure.com/" }
                    }
                  }
                  pause = {
                    type     = "Wait"
                    runAfter = { look = ["Succeeded", "Failed", "TimedOut"] }
                    inputs   = { interval = { count = 15, unit = "Second" } }
                  }
                }
              }
              # Only an app that Azure has changed and that is no longer on the internet counts as off. Anything else, also a
              # read that never worked, fails the run, and so mails (alert-live-stop-failed below).
              verdict = {
                type     = "If"
                runAfter = { check = ["Succeeded", "Failed", "TimedOut"] }
                expression = {
                  and = [
                    { equals = ["@body('look')?['properties']?['provisioningState']", "Succeeded"] },
                    { equals = ["@body('look')?['properties']?['configuration']?['ingress']?['external']", false] },
                  ]
                }
                actions = {}
                else = {
                  actions = {
                    still_on = {
                      type     = "Terminate"
                      runAfter = {}
                      inputs = {
                        runStatus = "Failed"
                        runError  = { code = "StillOn", message = "Azure took the change, but the API is still on the internet, or Azure did not finish the change." }
                      }
                    }
                  }
                }
              }
            }
            else = { actions = {} }
          }
        }
        outputs = {}
      }
    }
  }
}

# The address that starts the Logic App holds a signature. Whoever has it can only switch the API off. It is asked for once, when
# the Logic App is made, and is in the state and in the action group, which only the pipelines of cloud-labs can read.
resource "azapi_resource_action" "callback" {
  count = length(local.apps)

  type                             = "Microsoft.Logic/workflows/triggers@2019-05-01"
  resource_id                      = "${azapi_resource.stop[0].id}/triggers/alert"
  action                           = "listCallbackUrl"
  method                           = "POST"
  sensitive_response_export_values = { url = "value" }
}

resource "azapi_resource" "action_group" {
  count = length(local.apps)

  type      = "Microsoft.Insights/actionGroups@2023-01-01"
  name      = "ag-live-stop"
  parent_id = local.group
  location  = "global"
  tags      = local.tags

  body = {
    properties = {
      groupShortName    = "live-stop"
      enabled           = true
      logicAppReceivers = [{ name = "stop", resourceId = azapi_resource.stop[0].id, callbackUrl = azapi_resource_action.callback[0].sensitive_output.url, useCommonAlertSchema = true }]
      # A mail to whoever owns the subscription, without an address in this repo.
      armRoleReceivers = [{ name = "owners", roleId = local.owner_role, useCommonAlertSchema = true }]
    }
  }
}

# Two limits: a burst within minutes, and a steady flood that keeps under the first all day long. Under both, a month of
# requests costs a few dollars at most.
locals {
  limits = local.image == null ? {} : {
    five-minutes = { window = "PT5M", every = "PT1M", most = local.live.stop_after_requests_in_5_minutes }
    # Azure takes a window only from PT1M, PT5M, PT10M, PT15M, PT30M, PT1H, PT6H, PT12H and P1D: a day is P1D, never PT24H.
    day = { window = "P1D", every = "PT1H", most = local.live.stop_after_requests_in_a_day }
  }
}

resource "azapi_resource" "alert" {
  for_each = local.limits

  type      = "Microsoft.Insights/metricAlerts@2018-03-01"
  name      = "alert-live-requests-${each.key}"
  parent_id = local.group
  location  = "global"
  tags      = local.tags

  body = {
    properties = {
      description          = "Too many requests: the API is taken off the internet."
      severity             = 1
      enabled              = true
      scopes               = [azapi_resource.app[0].id]
      targetResourceType   = "Microsoft.App/containerApps"
      targetResourceRegion = local.region
      evaluationFrequency  = each.value.every
      windowSize           = each.value.window
      # Fires once, and says so again when it is over, which the Logic App passes over.
      autoMitigate = true
      criteria = {
        "odata.type" = "Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria"
        allOf = [{
          criterionType   = "StaticThresholdCriterion"
          name            = "requests"
          metricNamespace = "Microsoft.App/containerApps"
          metricName      = "Requests"
          operator        = "GreaterThan"
          threshold       = each.value.most
          timeAggregation = "Total"
        }]
      }
      actions = [{ actionGroupId = azapi_resource.action_group[0].id }]
    }
  }
}

# Not a stop, a mail: the app answers with errors. That is how it shows that it cannot reach the database, for example when
# someone has changed the firewall. GitHub does not send again what it could not deliver, so a person has to know within the
# hour: run the workflow live, step start, which puts the firewall right again (README.md: what when it refuses).
resource "azapi_resource" "mail" {
  count = length(local.apps)

  type      = "Microsoft.Insights/actionGroups@2023-01-01"
  name      = "ag-live-mail"
  parent_id = local.group
  location  = "global"
  tags      = local.tags

  body = {
    properties = {
      groupShortName   = "live-mail"
      enabled          = true
      armRoleReceivers = [{ name = "owners", roleId = local.owner_role, useCommonAlertSchema = true }]
    }
  }
}

resource "azapi_resource" "errors" {
  count = length(local.apps)

  type      = "Microsoft.Insights/metricAlerts@2018-03-01"
  name      = "alert-live-errors"
  parent_id = local.group
  location  = "global"
  tags      = local.tags

  body = {
    properties = {
      description          = "The app answers with errors: it may not reach its database."
      severity             = 2
      enabled              = true
      scopes               = [azapi_resource.app[0].id]
      targetResourceType   = "Microsoft.App/containerApps"
      targetResourceRegion = local.region
      evaluationFrequency  = "PT5M"
      windowSize           = "PT15M"
      autoMitigate         = true
      criteria = {
        "odata.type" = "Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria"
        allOf = [{
          criterionType   = "StaticThresholdCriterion"
          name            = "errors"
          metricNamespace = "Microsoft.App/containerApps"
          metricName      = "Requests"
          operator        = "GreaterThan"
          threshold       = 2
          timeAggregation = "Total"
          dimensions      = [{ name = "statusCodeCategory", operator = "Include", values = ["5xx"] }]
        }]
      }
      actions = [{ actionGroupId = azapi_resource.mail[0].id }]
    }
  }
}

# A stop that did not stop must not be silent: the mail of the alert above says only that the stop was started. Here the Logic
# App ran and failed, for example because id-live-stop may no longer change the app, the app is locked, or Azure refused the
# change: then the API is NOT off, and the owners get a mail within minutes. Its HTTP action tries again only on 408, 429 and 5xx,
# at most four times, 5 to 45 seconds apart (Azure's default), within five minutes in all: a refusal fails the run at once, a stop
# that keeps failing or hangs within five minutes.
# What this does not see: an action group that cannot reach the Logic App at all (disabled, deleted, a stale address). Azure
# keeps no count of that. The morning look sees the first two as a change against main and turns red.
resource "azapi_resource" "stop_failed" {
  count = length(local.apps)

  type      = "Microsoft.Insights/metricAlerts@2018-03-01"
  name      = "alert-live-stop-failed"
  parent_id = local.group
  location  = "global"
  tags      = local.tags

  body = {
    properties = {
      description          = "The stop of the API ran and failed: the API is NOT off. Run the workflow live, step stop."
      severity             = 1
      enabled              = true
      scopes               = [azapi_resource.stop[0].id]
      targetResourceType   = "Microsoft.Logic/workflows"
      targetResourceRegion = local.region
      evaluationFrequency  = "PT1M"
      windowSize           = "PT5M"
      autoMitigate         = true
      criteria = {
        "odata.type" = "Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria"
        allOf = [{
          criterionType   = "StaticThresholdCriterion"
          name            = "failed"
          metricNamespace = "Microsoft.Logic/workflows"
          metricName      = "RunsFailed"
          operator        = "GreaterThan"
          threshold       = 0
          timeAggregation = "Total"
        }]
      }
      actions = [{ actionGroupId = azapi_resource.mail[0].id }]
    }
  }
}

# The stop itself switched off or deleted: then no alert above can stop the API any more, and RunsFailed stays at 0. Azure writes
# both in the activity log within minutes, and an activity log alert is free. Only disable and delete, never write: every deploy
# that changes the Logic App writes it, and must not mail. A write that sets it to Disabled is not seen here (the activity log does
# not say what a write changed); the morning look sees it as a change against main.
# Our own deploys: Terraform changes the Logic App in place. Only a deploy that has to make it again (deploy.py, REMADE) deletes it
# first, and then mails once, which is right: for those minutes there is no stop.
resource "azapi_resource" "stop_gone" {
  count = length(local.apps)

  type      = "Microsoft.Insights/activityLogAlerts@2020-10-01"
  name      = "alert-live-stop-gone"
  parent_id = local.group
  location  = "global"
  tags      = local.tags

  body = {
    properties = {
      description = "The stop of the API was switched off or deleted: nothing takes the API off the internet any more. Run the workflow live, step look, then deploy."
      enabled     = true
      scopes      = [local.group]
      condition = {
        allOf = [
          { field = "category", equals = "Administrative" },
          { field = "resourceId", equals = azapi_resource.stop[0].id },
          { field = "status", equals = "Succeeded" },
          {
            anyOf = [
              { field = "operationName", equals = "Microsoft.Logic/workflows/disable/action" },
              { field = "operationName", equals = "Microsoft.Logic/workflows/delete" },
            ]
          },
        ]
      }
      actions = { actionGroups = [{ actionGroupId = azapi_resource.mail[0].id }] }
    }
  }
}
