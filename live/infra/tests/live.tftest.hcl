# Against a stand-in for Azure. Nothing real is called. There is no password to make: the database takes Entra tokens only.
mock_provider "azapi" {
  mock_resource "azapi_resource" {
    defaults = {
      output = {
        principal = "00000000-0000-0000-0000-00000000000c"
        client    = "00000000-0000-0000-0000-0000000000cc"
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
      client    = "00000000-0000-0000-0000-0000000000cc"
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
      client    = "00000000-0000-0000-0000-0000000000cc"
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
      client    = "00000000-0000-0000-0000-0000000000cc"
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
      client    = "00000000-0000-0000-0000-0000000000cc"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

# Each identity has ids of its own, so that a test notices when one is put in another's place.
override_resource {
  target = azapi_resource.identity["app"]
  values = {
    id     = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-app"
    output = { principal = "00000000-0000-0000-0000-0000000000aa", client = "00000000-0000-0000-0000-00000000aaaaaa" }
  }
}

override_resource {
  target = azapi_resource.identity["migrate"]
  values = {
    id     = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-migrate"
    output = { principal = "00000000-0000-0000-0000-0000000000bb", client = "00000000-0000-0000-0000-00000000bbbbbb" }
  }
}

override_resource {
  target = azapi_resource.identity["look"]
  values = {
    id     = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-look"
    output = { principal = "00000000-0000-0000-0000-0000000000ee", client = "00000000-0000-0000-0000-00000000eeeeee" }
  }
}

override_resource {
  target = azapi_resource.identity["admin"]
  values = {
    id     = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-admin"
    output = { principal = "00000000-0000-0000-0000-0000000000dd", client = "00000000-0000-0000-0000-00000000dddddd" }
  }
}

override_resource {
  target = azapi_resource.app
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.App/containerApps/ca-live"
    output = {
      principal = "00000000-0000-0000-0000-00000000000c"
      client    = "00000000-0000-0000-0000-0000000000cc"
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
      client    = "00000000-0000-0000-0000-0000000000cc"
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
      client    = "00000000-0000-0000-0000-0000000000cc"
      host      = "ca-live.example.uksouth.azurecontainerapps.io"
      domain    = "example.uksouth.azurecontainerapps.io"
    }
  }
}

variables {
  subscription_id = "11111111-2222-3333-4444-555555555555"
  tenant_id       = "66666666-7777-8888-9999-000000000000"
  # The runs' own settings, never the repo's live file, which names the image and then on from release day.
  settings_file = "samples/no-image.json"
}

run "before_there_is_an_image" {
  command = apply

  assert {
    condition = (
      length(azapi_resource.app) + length(azapi_resource.migrate) + length(azapi_resource.roles) + length(azapi_resource.once) + length(azapi_resource.lost)
      + length(azapi_resource.stop) + length(azapi_resource_action.callback) + length(azapi_resource.action_group) + length(azapi_resource.alert)
      + length(azapi_resource.mail) + length(azapi_resource.errors) + length(azapi_resource.stop_failed) + length(azapi_resource.stop_gone)
    ) == 0
    error_message = "Without an image there are no programs, and nothing to stop."
  }

  assert {
    condition     = keys(azapi_resource.reads) == ["app/feeds-json"]
    error_message = "The one right to read is made before there is any program, so that Azure has made it effective when the app comes."
  }

  assert {
    condition     = azapi_resource.feeds.sensitive_body == null && azapi_resource.server.sensitive_body == null
    error_message = "The feeds file is never kept in the state, and the server is given nothing secret at all."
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
    error_message = "No network of our own, which would cost a load balancer and two addresses; the firewall, kept by deploy.py, holds Azure's services only."
  }

  assert {
    condition = (
      azapi_resource.server.body.properties.authConfig == { activeDirectoryAuth = "Enabled", passwordAuth = "Disabled", tenantId = "66666666-7777-8888-9999-000000000000" }
      && !can(azapi_resource.server.body.properties.administratorLogin)
      && !can(azapi_resource.server.body.properties.administratorLoginPassword)
      && azapi_resource.server.sensitive_body == null
    )
    error_message = "Microsoft Entra ID only: no password is taken, and there is no administrator login with one."
  }

  assert {
    condition = (
      azapi_resource.administrator.parent_id == azapi_resource.server.id
      && azapi_resource.administrator.name == "00000000-0000-0000-0000-0000000000dd"
      && azapi_resource.administrator.body.properties == { principalType = "ServicePrincipal", principalName = "id-live-admin", tenantId = "66666666-7777-8888-9999-000000000000" }
    )
    error_message = "An identity of its own, id-live-admin, is the server's Entra administrator, named by its object id; the migration makes its own database."
  }
}

run "nothing_holds_a_key" {
  command = plan

  assert {
    condition     = azapi_resource.vault.body.properties.enableRbacAuthorization == true && azapi_resource.vault.body.properties.sku.name == "standard"
    error_message = "The vault is used by roles, and nobody holds a key to it."
  }

  assert {
    condition = (
      azapi_resource.feeds.name == "feeds-json"
      && azapi_resource.feeds.body == { properties = { contentType = "application/json" } }
      && azapi_resource.feeds.sensitive_body_version == tomap({ "properties.value" = "1" })
    )
    error_message = "The vault holds the feeds file and nothing else; it is written once, empty, and never over the owner's."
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

  # Azure gives these back in its own form; anything else shows as a change in every look, and the morning look turns red.
  assert {
    condition = (
      azapi_resource.app[0].body.properties.configuration.ingress.transport == "Http"
      && azapi_resource.environment_logs.body.properties.logs == [
        { categoryGroup = "allLogs", enabled = true, retentionPolicy = { days = 0, enabled = false } },
        { categoryGroup = "audit", enabled = false, retentionPolicy = { days = 0, enabled = false } },
      ]
    )
    error_message = "The ingress transport and the log setting are not written as Azure gives them back."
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
      && [for container in azapi_resource.app[0].body.properties.template.containers : container.name] == ["api"]
      && azapi_resource.app[0].body.properties.template.containers[0].resources == { cpu = 0.25, memory = "0.5Gi" }
      && !can(azapi_resource.app[0].body.properties.template.terminationGracePeriodSeconds)
    )
    error_message = "One app, one replica, one container at the smallest size Azure takes: 0.25 vCPU and 0.5 GiB. Its stop fits Azure's default 30 seconds."
  }

  # Azure refuses a container below 0.25 vCPU, and a replica whose containers do not add up to 0.25 vCPU steps with 2 GiB per vCPU.
  assert {
    condition = alltrue([
      for containers in [azapi_resource.app[0].body.properties.template.containers, azapi_resource.migrate[0].body.properties.template.containers, azapi_resource.roles[0].body.properties.template.containers] :
      alltrue([for c in containers : c.resources.cpu >= 0.25 && floor(c.resources.cpu * 4) == c.resources.cpu * 4])
      && sum([for c in containers : tonumber(trimsuffix(c.resources.memory, "Gi"))]) == 2 * sum([for c in containers : c.resources.cpu])
    ])
    error_message = "A container below 0.25 vCPU, or a replica that is not one of the sizes that Azure takes."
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
      [for setting in azapi_resource.app[0].body.properties.template.containers[0].env : setting.name] == ["PLATFORM_DATABASE", "PLATFORM_DATABASE_IDENTITY", "PLATFORM_FEEDS", "PLATFORM_LIVE_REPOSITORY", "PLATFORM_LIVE_ORIGINS", "PLATFORM_LOOPS", "PLATFORM_PAUSE_MS", "PLATFORM_WORKER"]
      && slice(azapi_resource.app[0].body.properties.template.containers[0].env, 5, 8) == [{ name = "PLATFORM_LOOPS", value = "1" }, { name = "PLATFORM_PAUSE_MS", value = "5000" }, { name = "PLATFORM_WORKER", value = "inside" }]
    )
    error_message = "The API gets the settings that it reads, runs the worker inside, and the worker asks the database seldom enough to be billed as idle."
  }

  assert {
    condition     = contains(azapi_resource.app[0].body.properties.template.containers[0].env, { name = "PLATFORM_LIVE_ORIGINS", value = "https://ashy-bush-02adbbb10.8.azurestaticapps.net,https://oplf.dev,https://azure.oplf.dev" })
    error_message = "Only the site's copy on Azure and the front door may read /live.json: no process goes from one cloud to another."
  }

  assert {
    condition = alltrue([
      for container in concat(azapi_resource.app[0].body.properties.template.containers, azapi_resource.migrate[0].body.properties.template.containers) :
      container.env[0].name == "PLATFORM_DATABASE" && !can(container.env[0].secretRef)
      && strcontains(container.env[0].value, "SSL Mode=VerifyFull") && !strcontains(lower(container.env[0].value), "password")
      && container.env[1].name == "PLATFORM_DATABASE_IDENTITY"
      ]) && [
      for container in concat(azapi_resource.app[0].body.properties.template.containers, azapi_resource.migrate[0].body.properties.template.containers) : container.env[1].value
    ] == ["00000000-0000-0000-0000-00000000aaaaaa", "00000000-0000-0000-0000-00000000bbbbbb"]
    error_message = "Each program reaches the database with TLS and without any password: its token comes from the identity that it names."
  }

  assert {
    condition = (
      strcontains(azapi_resource.app[0].body.properties.template.containers[0].env[0].value, "Username=id-live-app;")
      && strcontains(azapi_resource.migrate[0].body.properties.template.containers[0].env[0].value, "Username=id-live-migrate;")
    )
    error_message = "The role is the identity's name: the app as id-live-app, the migration as id-live-migrate, the owner of its database."
  }

  assert {
    condition = (
      azapi_resource.app[0].identity[0].identity_ids == tolist(["/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-app"])
      && azapi_resource.migrate[0].identity[0].identity_ids == tolist(["/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-migrate"])
    )
    error_message = "The app acts as id-live-app and the migration as id-live-migrate; neither can act as the administrator."
  }

  assert {
    condition = (
      !can(azapi_resource.app[0].body.properties.template.containers[0].command)
      && !can(azapi_resource.app[0].body.properties.template.containers[0].args)
      && azapi_resource.migrate[0].body.properties.template.containers[0].args == ["/app/worker/Platform.Worker.dll", "migrate"]
      && azapi_resource.migrate[0].body.properties.configuration.triggerType == "Manual"
      && azapi_resource.roles[0].body.properties.configuration.triggerType == "Manual"
    )
    error_message = "The app runs the image's own program, the API; the migration and the roles run only by hand, as the worker's program."
  }

  assert {
    condition = (
      [for secret in azapi_resource.app[0].body.properties.configuration.secrets : secret.keyVaultUrl] == ["https://kv-live-${substr(sha256(var.subscription_id), 0, 8)}.vault.azure.net/secrets/feeds-json"]
      && !can(azapi_resource.migrate[0].body.properties.configuration.secrets)
      && !can(azapi_resource.roles[0].body.properties.configuration.secrets)
    )
    error_message = "The app reads the feeds from the vault, and nothing else; the jobs read nothing from it."
  }

  assert {
    condition = (
      keys(azapi_resource.reads) == ["app/feeds-json"]
      && alltrue([for read in azapi_resource.reads : endswith(read.body.properties.roleDefinitionId, "/4633458b-17de-408a-b874-0445c86b69e6")])
    )
    error_message = "Each identity may read its own secrets, each one by itself, and do nothing else."
  }

  assert {
    condition = (
      azapi_resource.roles[0].body.properties.template.containers[0].image == "ghcr.io/oplf-svg/webhook-platform@sha256:1111111111111111111111111111111111111111111111111111111111111111"
      && jsonencode(azapi_resource.roles[0].body.properties.template.containers[0].command) == jsonencode(["/usr/bin/dotnet"])
      && jsonencode(azapi_resource.roles[0].body.properties.template.containers[0].args) == jsonencode(["/app/worker/Platform.Worker.dll", "roles"])
      && azapi_resource.roles[0].identity[0].identity_ids == tolist(["/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-admin", "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-migrate"])
      && jsonencode({ for setting in azapi_resource.roles[0].body.properties.template.containers[0].env : setting.name => setting.value }) == jsonencode({
        PLATFORM_DATABASE                  = "Host=psql-live-${substr(sha256(var.subscription_id), 0, 8)}.postgres.database.azure.com;Port=5432;Database=platform;Username=id-live-migrate;SSL Mode=VerifyFull;Maximum Pool Size=2"
        PLATFORM_DATABASE_IDENTITY         = "00000000-0000-0000-0000-00000000bbbbbb"
        PLATFORM_ROLES_ADMIN               = "id-live-admin"
        PLATFORM_ROLES_ADMIN_IDENTITY      = "00000000-0000-0000-0000-00000000dddddd"
        PLATFORM_ROLES_MIGRATION_OBJECT_ID = "00000000-0000-0000-0000-0000000000bb"
        PLATFORM_ROLES_APP                 = "id-live-app"
        PLATFORM_ROLES_APP_OBJECT_ID       = "00000000-0000-0000-0000-0000000000aa"
        PLATFORM_ROLES_LOOK                = "id-live-look"
        PLATFORM_ROLES_LOOK_OBJECT_ID      = "00000000-0000-0000-0000-0000000000ee"
      })
    )
    error_message = "The job roles is webhook-platform's own program from the same image: as id-live-admin it makes the roles and the database, as id-live-migrate the grants, each with a token of its own identity, and no password; and the look's role for id-live-look."
  }

  assert {
    condition = (
      azapi_resource.once[0].name == "job-live-once"
      && azapi_resource.once[0].body.properties.template.containers[0].image == "ghcr.io/oplf-svg/webhook-platform@sha256:1111111111111111111111111111111111111111111111111111111111111111"
      && jsonencode(azapi_resource.once[0].body.properties.template.containers[0].command) == jsonencode(["/usr/bin/dotnet"])
      && jsonencode(azapi_resource.once[0].body.properties.template.containers[0].args) == jsonencode(["/app/worker/Platform.Worker.dll", "once"])
      && azapi_resource.once[0].identity[0].identity_ids == tolist(["/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-look"])
      && jsonencode({ for setting in azapi_resource.once[0].body.properties.template.containers[0].env : setting.name => setting.value }) == jsonencode({
        PLATFORM_DATABASE          = "Host=psql-live-${substr(sha256(var.subscription_id), 0, 8)}.postgres.database.azure.com;Port=5432;Database=platform;Username=id-live-look;SSL Mode=VerifyFull;Maximum Pool Size=1"
        PLATFORM_DATABASE_IDENTITY = "00000000-0000-0000-0000-00000000eeeeee"
      })
      && azapi_resource.once[0].body.properties.configuration.triggerType == "Schedule"
      && azapi_resource.once[0].body.properties.configuration.scheduleTriggerConfig.cronExpression == "8 7 * * *"
      && !can(azapi_resource.once[0].body.properties.configuration.secrets)
    )
    error_message = "The job once counts every morning before the look, as id-live-look alone, with its token and no password, and reads nothing from the vault."
  }

  assert {
    condition = (
      azapi_resource.lost[0].name == "job-live-lost"
      && azapi_resource.lost[0].body.properties.template.containers[0].image == azapi_resource.once[0].body.properties.template.containers[0].image
      && jsonencode(azapi_resource.lost[0].body.properties.template.containers[0].command) == jsonencode(["/usr/bin/dotnet"])
      && jsonencode(azapi_resource.lost[0].body.properties.template.containers[0].args) == jsonencode(["/app/worker/Platform.Worker.dll", "lost"])
      && azapi_resource.lost[0].identity[0].identity_ids == azapi_resource.once[0].identity[0].identity_ids
      && jsonencode({ for setting in azapi_resource.lost[0].body.properties.template.containers[0].env : setting.name => setting.value }) == jsonencode({
        PLATFORM_DATABASE          = "Host=psql-live-${substr(sha256(var.subscription_id), 0, 8)}.postgres.database.azure.com;Port=5432;Database=platform;Username=id-live-look;SSL Mode=VerifyFull;Maximum Pool Size=1"
        PLATFORM_DATABASE_IDENTITY = "00000000-0000-0000-0000-00000000eeeeee"
        PLATFORM_LIVE_REPOSITORY   = "oplf-svg/cloud-labs"
        PLATFORM_LOST_ACCEPTED     = "https://raw.githubusercontent.com/oplf-svg/cloud-labs/main/bootstrap/accepted-losses.json"
      })
      && azapi_resource.lost[0].body.properties.configuration.triggerType == "Schedule"
      && azapi_resource.lost[0].body.properties.configuration.scheduleTriggerConfig.cronExpression == "12 7 * * *"
      && azapi_resource.lost[0].body.properties.configuration.replicaTimeout == 300
      && !can(azapi_resource.lost[0].body.properties.configuration.secrets)
    )
    error_message = "The job lost compares every morning before the look, as id-live-look alone, with its token and no password, and reads nothing from the vault."
  }

  assert {
    condition = alltrue([
      for one in [azapi_resource.app[0], azapi_resource.migrate[0], azapi_resource.once[0], azapi_resource.lost[0]] : !contains(one.identity[0].identity_ids, "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs-live/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-admin")
    ])
    error_message = "Only the job roles may act as the server's Entra administrator."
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
      && [for key in ["five-minutes", "day"] : [azapi_resource.alert[key].body.properties.windowSize, azapi_resource.alert[key].body.properties.evaluationFrequency, azapi_resource.alert[key].body.properties.criteria.allOf[0].threshold]] == [["PT5M", "PT1M", 50000], ["P1D", "PT1H", 300000]]
    )
    error_message = "More requests to the API than live.json allows in five minutes, or in a day, start the stop."
  }

  # Azure refuses any other time span for a metric alert (BadRequest "Invalid time span" at the first deploy, 2 December 2026).
  assert {
    condition = alltrue([
      for alert in concat(values(azapi_resource.alert), azapi_resource.errors, azapi_resource.stop_failed) :
      contains(["PT1M", "PT5M", "PT10M", "PT15M", "PT30M", "PT1H", "PT6H", "PT12H", "P1D"], alert.body.properties.windowSize)
      && contains(["PT1M", "PT5M", "PT15M", "PT30M", "PT1H"], alert.body.properties.evaluationFrequency)
    ])
    error_message = "A metric alert's window or frequency is not one that Azure takes."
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

  # A stop that ran and failed mails the owners, through the action group that only mails.
  assert {
    condition = (
      azapi_resource.stop_failed[0].name == "alert-live-stop-failed"
      && azapi_resource.stop_failed[0].body.properties.enabled == true
      && azapi_resource.stop_failed[0].body.properties.scopes == [azapi_resource.stop[0].id]
      && azapi_resource.stop_failed[0].body.properties.targetResourceType == "Microsoft.Logic/workflows"
      && azapi_resource.stop_failed[0].body.properties.criteria.allOf == [{
        criterionType   = "StaticThresholdCriterion"
        name            = "failed"
        metricNamespace = "Microsoft.Logic/workflows"
        metricName      = "RunsFailed"
        operator        = "GreaterThan"
        threshold       = 0
        timeAggregation = "Total"
      }]
      && [azapi_resource.stop_failed[0].body.properties.windowSize, azapi_resource.stop_failed[0].body.properties.evaluationFrequency] == ["PT5M", "PT1M"]
      && azapi_resource.stop_failed[0].body.properties.actions == [{ actionGroupId = azapi_resource.mail[0].id }]
      && !can(azapi_resource.mail[0].body.properties.logicAppReceivers)
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.off.limit == { timeout = "PT5M" }
    )
    error_message = "A stop that ran and failed, or hung for five minutes, mails the owners, and never starts the stop again."
  }

  # A stop that Azure took but that left the API on the internet fails the run, and so mails through alert-live-stop-failed.
  assert {
    condition = (
      azapi_resource.stop[0].body.properties.definition.actions.fired.actions.check.runAfter == { off = ["Succeeded"] }
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.check.limit == { count = 40, timeout = "PT10M" }
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.check.expression == "@or(equals(body('look')?['properties']?['provisioningState'], 'Succeeded'), equals(body('look')?['properties']?['provisioningState'], 'Failed'), equals(body('look')?['properties']?['provisioningState'], 'Canceled'))"
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.check.actions.look.limit == { timeout = "PT1M" }
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.check.actions.pause == {
        type     = "Wait"
        runAfter = { look = ["Succeeded", "Failed", "TimedOut"] }
        inputs   = { interval = { count = 15, unit = "Second" } }
      }
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.check.actions.look.inputs.method == "GET"
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.check.actions.look.inputs.uri == azapi_resource.stop[0].body.properties.definition.actions.fired.actions.off.inputs.uri
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.check.actions.look.inputs.authentication == azapi_resource.stop[0].body.properties.definition.actions.fired.actions.off.inputs.authentication
      && !can(azapi_resource.stop[0].body.properties.definition.actions.fired.actions.check.actions.look.inputs.body)
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.verdict.runAfter == { check = ["Succeeded", "Failed", "TimedOut"] }
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.verdict.expression == {
        and = [
          { equals = ["@body('look')?['properties']?['provisioningState']", "Succeeded"] },
          { equals = ["@body('look')?['properties']?['configuration']?['ingress']?['external']", false] },
        ]
      }
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.verdict.actions == {}
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.verdict.else.actions.still_on.type == "Terminate"
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.verdict.else.actions.still_on.inputs.runStatus == "Failed"
      && azapi_resource.stop[0].body.properties.definition.actions.fired.actions.verdict.else.actions.still_on.runAfter == {}
    )
    error_message = "After the change, the stop reads the app back, and a run fails unless Azure finished the change and the API is off the internet."
  }

  # The stop switched off or deleted mails the owners, and a deploy that only changes it does not.
  assert {
    condition = (
      azapi_resource.stop_gone[0].name == "alert-live-stop-gone"
      && azapi_resource.stop_gone[0].type == "Microsoft.Insights/activityLogAlerts@2020-10-01"
      && azapi_resource.stop_gone[0].body.properties.enabled == true
      && azapi_resource.stop_gone[0].body.properties.condition.allOf == [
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
      && azapi_resource.stop_gone[0].body.properties.actions == { actionGroups = [{ actionGroupId = azapi_resource.mail[0].id }] }
    )
    error_message = "Switching the stop off or deleting it mails the owners within minutes; a write, as every deploy makes, never does."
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

# One more setting makes a new version with the same program, and nothing else.
run "the_rehearsal_of_the_undo" {
  command = plan

  variables {
    settings_file = "samples/rehearsal-of-the-undo.json"
  }

  assert {
    condition = (
      [for setting in azapi_resource.app[0].body.properties.template.containers[0].env : setting.name] == ["PLATFORM_DATABASE", "PLATFORM_DATABASE_IDENTITY", "PLATFORM_FEEDS", "PLATFORM_LIVE_REPOSITORY", "PLATFORM_LIVE_ORIGINS", "PLATFORM_LOOPS", "PLATFORM_PAUSE_MS", "PLATFORM_WORKER", "REHEARSAL"]
      && azapi_resource.app[0].body.properties.template.containers[0].env[8] == { name = "REHEARSAL", value = "1" }
    )
    error_message = "A rehearsal adds its number at the end of the app's settings, and changes none of them."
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
