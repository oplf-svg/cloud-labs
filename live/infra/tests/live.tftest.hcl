# Against a stand-in for Azure. Nothing real is called. The passwords are made for real, and nobody sees them.
mock_provider "azapi" {
  mock_resource "azapi_resource" {
    defaults = {
      output = {
        principal = "00000000-0000-0000-0000-00000000000c"
        host      = "ca-live.example.uksouth.azurecontainerapps.io"
        domain    = "example.uksouth.azurecontainerapps.io"
      }
    }
  }
  mock_resource "azapi_resource_action" {
    defaults = {
      sensitive_output = { url = "https://example.invalid/workflows/mock/triggers/alert/paths/invoke?sig=mock" }
    }
  }
}

# Azure's ids are paths, and the stand-in would make up others.
override_resource {
  target = azapi_resource.logs
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.OperationalInsights/workspaces/log-live"
    output = {
      principal = "00000000-0000-0000-0000-00000000000c"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

override_resource {
  target = azapi_resource.environment
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.App/managedEnvironments/cae-live"
    output = {
      principal = "00000000-0000-0000-0000-00000000000c"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

override_resource {
  target = azapi_resource.vault
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.KeyVault/vaults/kv-live-mock"
    output = {
      principal = "00000000-0000-0000-0000-00000000000c"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

override_resource {
  target = azapi_resource.server
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.DBforPostgreSQL/flexibleServers/psql-live-mock"
    output = {
      principal = "00000000-0000-0000-0000-00000000000c"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

override_resource {
  target = azapi_resource.identity
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-mock"
    output = {
      principal = "00000000-0000-0000-0000-00000000000c"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

override_resource {
  target = azapi_resource.app
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.App/containerApps/ca-live"
    output = {
      principal = "00000000-0000-0000-0000-00000000000c"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

override_resource {
  target = azapi_resource.stop
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.Logic/workflows/logic-live-stop"
    output = {
      principal = "00000000-0000-0000-0000-00000000000c"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

override_resource {
  target = azapi_resource.action_group
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.Insights/actionGroups/ag-live-stop"
    output = {
      principal = "00000000-0000-0000-0000-00000000000c"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

variables {
  subscription_id = "11111111-2222-3333-4444-555555555555"
  tenant_id       = "66666666-7777-8888-9999-000000000000"
}

run "before_there_is_an_image" {
  command = apply

  assert {
    condition = (
      length(azapi_resource.app) + length(azapi_resource.migrate) + length(azapi_resource.roles)
      + length(azapi_resource.stop) + length(azapi_resource_action.callback) + length(azapi_resource.action_group) + length(azapi_resource.alert)
      + length(azapi_resource.mail) + length(azapi_resource.errors)
    ) == 0
    error_message = "Without an image there are no programs, and nothing to stop."
  }

  assert {
    condition     = contains(keys(azapi_resource.reads), "app/feeds-json") && length(azapi_resource.reads) == 7
    error_message = "Every right to read is made before there is any program, so that Azure has made it effective when they come."
  }

  assert {
    condition     = alltrue([for secret in concat([azapi_resource.server], values(azapi_resource.secret)) : secret.sensitive_body == null])
    error_message = "No password or connection is kept in the state."
  }

  assert {
    condition     = output.address == null
    error_message = "There is no address before there is an API."
  }
}

run "the_database_is_the_free_one_behind_its_firewall" {
  command = plan

  assert {
    condition = (
      azapi_resource.server.body.sku == { name = "Standard_B1ms", tier = "Burstable" }
      && azapi_resource.server.body.properties.version == "18"
      && azapi_resource.server.body.properties.storage == { storageSizeGB = 32, autoGrow = "Disabled" }
      && azapi_resource.server.body.properties.highAvailability == { mode = "Disabled" }
      && azapi_resource.server.body.properties.backup.geoRedundantBackup == "Disabled"
    )
    error_message = "PostgreSQL 18 (RETURNING old and new), B1ms and 32 GB: what Azure's free year covers, and nothing that costs more."
  }

  assert {
    condition = (
      azapi_resource.server.body.properties.network == { publicNetworkAccess = "Enabled" }
      && !can(azapi_resource.environment.body.properties.vnetConfiguration)
    )
    error_message = "No network of our own, which would cost a load balancer and an address; the firewall, kept by deploy.py, lets in only the app."
  }

  assert {
    condition     = !can(azapi_resource.server.body.properties.administratorLoginPassword)
    error_message = "The password is never part of what is planned or kept."
  }
}

run "nothing_holds_a_key" {
  command = plan

  assert {
    condition     = azapi_resource.vault.body.properties.enableRbacAuthorization == true && azapi_resource.vault.body.properties.sku.name == "standard"
    error_message = "The vault is used by roles, and nobody holds a key to it."
  }

  assert {
    condition     = alltrue([for secret in azapi_resource.secret : secret.body == { properties = { contentType = "text/plain" } }])
    error_message = "A secret's value is only ever written, never planned or kept."
  }

  assert {
    condition     = toset(keys(azapi_resource.secret)) == toset(["api-database", "worker-database", "migrate-database", "owner-password", "api-password", "worker-password", "feeds-json"])
    error_message = "One connection per program, the bare passwords for the job that makes the roles, and the feeds, empty until the owner writes them."
  }

  assert {
    condition     = azapi_resource.secret["feeds-json"].sensitive_body_version["properties.value"] == "1" && azapi_resource.secret["api-database"].sensitive_body_version["properties.value"] == "1"
    error_message = "The feeds are written once and never over the owner's; the passwords again when live.json says so."
  }

  assert {
    condition     = azapi_resource.environment.body.properties.appLogsConfiguration == { destination = "azure-monitor" }
    error_message = "The logs go through a diagnostic setting, so that the workspace's key is never asked for."
  }

  assert {
    condition     = !can(azapi_resource.environment.body.properties.workloadProfiles)
    error_message = "Consumption only: an environment with workload profiles has a fee of its own."
  }

  assert {
    condition     = azapi_resource.logs.body.properties.workspaceCapping.dailyQuotaGb <= 0.03 && azapi_resource.logs.body.properties.retentionInDays == 30
    error_message = "The logs stay inside what is free."
  }
}

run "stays_in_its_own_group" {
  command = plan

  assert {
    condition = alltrue([
      for resource in [azapi_resource.logs, azapi_resource.environment, azapi_resource.vault, azapi_resource.server] :
      resource.parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live"
    ])
    error_message = "The live feed's identity has rights in its own group only."
  }
}

run "with_an_image" {
  command = apply

  variables {
    settings_file = "samples/with-image.json"
  }

  assert {
    condition = alltrue([
      for container in concat(azapi_resource.app[0].body.properties.template.containers, azapi_resource.migrate[0].body.properties.template.containers) :
      container.image == "ghcr.io/oplf-svg/webhook-platform@sha256:1111111111111111111111111111111111111111111111111111111111111111"
    ])
    error_message = "Each program runs webhook-platform's image, by its fingerprint."
  }

  assert {
    condition = (
      azapi_resource.app[0].body.properties.template.scale == { minReplicas = 1, maxReplicas = 1 }
      && [for container in azapi_resource.app[0].body.properties.template.containers : container.name] == ["api", "worker"]
      && alltrue([for container in azapi_resource.app[0].body.properties.template.containers : container.resources == { cpu = 0.125, memory = "0.25Gi" }])
    )
    error_message = "One app, one replica, the smallest size Azure bills: the API and the worker share 0.25 vCPU and 0.5 GiB."
  }

  assert {
    condition = (
      azapi_resource.app[0].body.properties.configuration.ingress.external == true
      && azapi_resource.app[0].body.properties.configuration.ingress.allowInsecure == false
      && azapi_resource.app[0].body.properties.configuration.ingress.targetPort == 8080
    )
    error_message = "Only the API's port can be reached, and only over TLS."
  }

  assert {
    condition = (
      [for setting in azapi_resource.app[0].body.properties.template.containers[0].env : setting.name] == ["PLATFORM_DATABASE", "PLATFORM_FEEDS", "PLATFORM_LIVE_REPOSITORY", "PLATFORM_LIVE_ORIGINS"]
      && azapi_resource.app[0].body.properties.template.containers[1].env == [
        { name = "PLATFORM_DATABASE", secretRef = "worker-database" },
        { name = "PLATFORM_LOOPS", value = "1" },
        { name = "PLATFORM_PAUSE_MS", value = "5000" },
      ]
      && azapi_resource.app[0].body.properties.template.containers[0].env[0] == { name = "PLATFORM_DATABASE", secretRef = "api-database" }
      && !can(azapi_resource.app[0].body.properties.template.containers[1].volumeMounts)
    )
    error_message = "Each program gets the settings that it reads, its own connection only as a secret, and the worker asks the database seldom enough to be billed as idle."
  }

  assert {
    condition = (
      azapi_resource.app[0].body.properties.template.containers[1].args == ["/app/worker/Platform.Worker.dll"]
      && azapi_resource.migrate[0].body.properties.template.containers[0].args == ["/app/worker/Platform.Worker.dll", "migrate"]
      && azapi_resource.migrate[0].body.properties.configuration.triggerType == "Manual"
      && azapi_resource.roles[0].body.properties.configuration.triggerType == "Manual"
    )
    error_message = "One program per container; the migration and the roles run only by hand."
  }

  assert {
    condition = (
      [for secret in azapi_resource.app[0].body.properties.configuration.secrets : secret.keyVaultUrl] == ["https://kv-live-${substr(sha256(var.subscription_id), 0, 8)}.vault.azure.net/secrets/api-database", "https://kv-live-${substr(sha256(var.subscription_id), 0, 8)}.vault.azure.net/secrets/worker-database", "https://kv-live-${substr(sha256(var.subscription_id), 0, 8)}.vault.azure.net/secrets/feeds-json"]
    )
    error_message = "The app reads the two connections and the feeds from the vault, and nothing else."
  }

  assert {
    condition = (
      toset([for key, read in azapi_resource.reads : key if startswith(key, "app/")]) == toset(["app/api-database", "app/worker-database", "app/feeds-json"])
      && toset([for key, read in azapi_resource.reads : key if startswith(key, "migrate/")]) == toset(["migrate/migrate-database", "migrate/owner-password", "migrate/api-password", "migrate/worker-password"])
      && alltrue([for read in azapi_resource.reads : endswith(read.body.properties.roleDefinitionId, "/4633458b-17de-408a-b874-0445c86b69e6")])
    )
    error_message = "Each identity may read its own secrets, each one by itself, and do nothing else."
  }

  assert {
    condition     = azapi_resource.roles[0].body.properties.template.containers[0].env[10] == { name = "ROLES", value = file("../roles.sql") }
    error_message = "The roles are what live/roles.sql says."
  }

  assert {
    condition     = startswith(azapi_resource.roles[0].body.properties.template.containers[0].image, "docker.io/library/postgres@sha256:")
    error_message = "PostgreSQL's image, by its fingerprint."
  }

  assert {
    condition     = output.address == "https://ca-live.example.uksouth.azurecontainerapps.io"
    error_message = "The address is the API's."
  }
}

run "made_switched_off" {
  command = plan

  variables {
    settings_file = "samples/first-start.json"
  }

  assert {
    condition = (
      azapi_resource.app[0].body.properties.configuration.ingress.external == false
      && azapi_resource.app[0].body.properties.template.scale == { minReplicas = 0, maxReplicas = 1 }
    )
    error_message = "The app is made switched off, so that its firewall, tables and roles exist before it starts."
  }
}

run "the_automatic_stop" {
  command = apply

  variables {
    settings_file = "samples/with-image.json"
  }

  assert {
    condition = (
      keys(azapi_resource.alert) == ["day", "five-minutes"]
      && alltrue([
        for alert in azapi_resource.alert :
        alert.body.properties.scopes == [azapi_resource.app[0].id]
        && alert.body.properties.criteria.allOf[0].metricName == "Requests"
        && alert.body.properties.criteria.allOf[0].timeAggregation == "Total"
        && alert.body.properties.actions == [{ actionGroupId = azapi_resource.action_group[0].id }]
      ])
      && [for key in ["five-minutes", "day"] : [azapi_resource.alert[key].body.properties.windowSize, azapi_resource.alert[key].body.properties.evaluationFrequency, azapi_resource.alert[key].body.properties.criteria.allOf[0].threshold]] == [["PT5M", "PT1M", 50000], ["PT24H", "PT1H", 300000]]
    )
    error_message = "More requests to the API than live.json allows in five minutes, or in a day, start the stop."
  }

  assert {
    condition = (
      azapi_resource.action_group[0].body.properties.logicAppReceivers[0].resourceId == azapi_resource.stop[0].id
      && azapi_resource.action_group[0].body.properties.logicAppReceivers[0].callbackUrl == "https://example.invalid/workflows/mock/triggers/alert/paths/invoke?sig=mock"
      && azapi_resource.action_group[0].body.properties.armRoleReceivers == [{ name = "owners", roleId = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635", useCommonAlertSchema = true }]
    )
    error_message = "The alert starts the Logic App and mails the owners, without an address in this repo."
  }

  assert {
    condition = (
      azapi_resource.stop[0].body.properties.definition.actions.fired.actions.off.inputs.method == "PATCH"
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.off.inputs.uri == "https://management.azure.com${azapi_resource.app[0].id}?api-version=2024-03-01"
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.off.inputs.body == {
        properties = {
          configuration = { ingress = { external = false } }
          template      = { scale = { minReplicas = 0, maxReplicas = 1 } }
        }
      }
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.off.inputs.authentication.identity == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-stop"
    )
    error_message = "The Logic App takes the API off the internet and lets it scale to 0, as id-live-stop, and does nothing else."
  }
}

run "a_mail_when_the_app_answers_with_errors" {
  command = apply

  variables {
    settings_file = "samples/with-image.json"
  }

  assert {
    condition = (
      azapi_resource.errors[0].body.properties.scopes == [azapi_resource.app[0].id]
      && azapi_resource.errors[0].body.properties.criteria.allOf[0].dimensions == [{ name = "statusCodeCategory", operator = "Include", values = ["5xx"] }]
      && azapi_resource.errors[0].body.properties.windowSize == "PT15M"
      && azapi_resource.errors[0].body.properties.actions == [{ actionGroupId = azapi_resource.mail[0].id }]
      && azapi_resource.mail[0].body.properties.armRoleReceivers == [{ name = "owners", roleId = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635", useCommonAlertSchema = true }]
      && !can(azapi_resource.mail[0].body.properties.logicAppReceivers)
    )
    error_message = "Errors of the app mail the owners within the hour, and never switch it off."
  }
}

run "the_rehearsal" {
  command = plan

  variables {
    settings_file = "samples/rehearsal.json"
  }

  assert {
    condition     = azapi_resource.alert["five-minutes"].body.properties.criteria.allOf[0].threshold == 1
    error_message = "For the rehearsal one request is enough."
  }
}

run "new_passwords" {
  command = plan

  variables {
    settings_file = "samples/passwords-again.json"
  }

  assert {
    condition = (
      azapi_resource.server.sensitive_body_version["properties.administratorLoginPassword"] == "2"
      && alltrue([for name, secret in azapi_resource.secret : secret.sensitive_body_version["properties.value"] == (name == "feeds-json" ? "1" : "2")])
    )
    error_message = "New passwords for the server and every connection, and the owner's feeds left as they are."
  }
}

run "refuses_another_kind_of_id" {
  command         = plan
  expect_failures = [var.subscription_id, var.tenant_id]

  variables {
    subscription_id = "my subscription"
    tenant_id       = "my tenant"
  }
}
