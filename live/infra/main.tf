# The live feed: webhook-platform's image takes GitHub's news of cloud-labs' runs and gives the site /live.json. It stays through
# the night, in a group of its own that the bootstrap made (bootstrap/azure/live.tf). What a deploy may change stands in
# live/deploy/deploy.py, and what it costs in live/README.md.

locals {
  live   = jsondecode(file(coalesce(var.settings_file, "${path.module}/../live.json")))
  image  = local.live.image
  region = "uksouth"
  group  = "/subscriptions/${var.subscription_id}/resourceGroups/rg-cloud-labs-live"

  # Names that have to be unique in all of Azure. The hash says nothing about the subscription.
  unique   = substr(sha256(var.subscription_id), 0, 8)
  vault    = "kv-live-${local.unique}"
  server   = "psql-live-${local.unique}"
  host     = "${local.server}.postgres.database.azure.com"
  database = "platform"

  tags = {
    managed-by = "terraform"
    stack      = "live"
  }

  # Nobody signs in to the database with a password: the server takes only tokens of Microsoft Entra ID (authConfig below).
  # Each program signs in as the identity that it runs as, with the identity's name as the database role. id-live-admin is the
  # server's Entra administrator and is used by the job roles alone, to make the other roles. id-live-migrate owns the
  # database platform and its tables. id-live-app is the app's role, which live/roles.sql gives what it may do. The API runs the
  # worker in its own process, so they share one. id-live-look is the job once's: it may only read what the count needs.
  logins = {
    app     = { pool = 10 }
    migrate = { pool = 2 }
    look    = { pool = 1 }
  }
  identities = toset(concat(keys(local.logins), ["admin"]))

  # How each program reaches the database: no password in it, the token comes from the identity at run time.
  connection = {
    for name, login in local.logins : name => join(";", [
      "Host=${local.host}",
      "Port=5432",
      "Database=${local.database}",
      "Username=id-live-${name}",
      "SSL Mode=VerifyFull",
      "Maximum Pool Size=${login.pool}",
    ])
  }

  # The vault holds the feeds file and nothing else. It is made empty here, so that the right to read it is there long before
  # the app asks; the owner writes the real one over it.
  reads = { app = ["feeds-json"] }

  secret_user = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/4633458b-17de-408a-b874-0445c86b69e6"
  stop_id     = "${local.group}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-stop"
}

# No network of our own: in one, Azure bills a load balancer and an address for the environment, about 22 USD a month
# (Microsoft's price list, UK South, 1 December 2026). The database is reached over the internet instead, with TLS, and its
# firewall holds one rule, Azure's for "any Azure service" (deploy.py keeps it so; README: what that opens and what guards it).

# Logs: at most about 1 GB a month, kept 30 days. The 5 GB a month that are free are for the whole billing account, so even if
# others use them up, these cost at most about 2.60 a month.

resource "azapi_resource" "logs" {
  type      = "Microsoft.OperationalInsights/workspaces@2023-09-01"
  name      = "log-live"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  body = {
    properties = {
      sku              = { name = "PerGB2018" }
      retentionInDays  = 30
      workspaceCapping = { dailyQuotaGb = 0.03 }
    }
  }
}

# Container Apps without workload profiles and without a network of its own, so no fee for the environment. Its logs go to
# the workspace through a diagnostic setting, so that the workspace's key is never asked for.
resource "azapi_resource" "environment" {
  type      = "Microsoft.App/managedEnvironments@2024-03-01"
  name      = "cae-live"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  body = {
    properties = {
      appLogsConfiguration = { destination = "azure-monitor" }
      zoneRedundant        = false
    }
  }

  response_export_values = { domain = "properties.defaultDomain" }
}

resource "azapi_resource" "environment_logs" {
  type      = "Microsoft.Insights/diagnosticSettings@2021-05-01-preview"
  name      = "to-log-live"
  parent_id = azapi_resource.environment.id

  body = {
    properties = {
      workspaceId = azapi_resource.logs.id
      # Written as Azure gives it back (read on 2 December 2026), so that every look shows no change: all logs, audit off (a part of
      # all logs anyway), and Azure's own "no retention" (the workspace keeps them 30 days).
      logs = [
        { categoryGroup = "allLogs", enabled = true, retentionPolicy = { days = 0, enabled = false } },
        { categoryGroup = "audit", enabled = false, retentionPolicy = { days = 0, enabled = false } },
      ]
    }
  }
}

# Identities: one per program. Their names are their database roles.

resource "azapi_resource" "identity" {
  for_each = local.identities

  type      = "Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31"
  name      = "id-live-${each.key}"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  response_export_values = { principal = "properties.principalId", client = "properties.clientId" }
}

# The vault: access by roles only, nobody holds a key to it.
resource "azapi_resource" "vault" {
  type      = "Microsoft.KeyVault/vaults@2023-07-01"
  name      = local.vault
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  body = {
    properties = {
      tenantId                  = var.tenant_id
      sku                       = { family = "A", name = "standard" }
      enableRbacAuthorization   = true
      enableSoftDelete          = true
      softDeleteRetentionInDays = 7
    }
  }
}

# The feeds file, with GitHub's secret in it, which the owner types in. Written once, empty, and never over the owner's.
resource "azapi_resource" "feeds" {
  type      = "Microsoft.KeyVault/vaults/secrets@2023-07-01"
  name      = "feeds-json"
  parent_id = azapi_resource.vault.id

  # Never change this body: Azure would want the value again.
  body                   = { properties = { contentType = "application/json" } }
  sensitive_body         = { properties = { value = jsonencode({ feeds = [] }) } }
  sensitive_body_version = { "properties.value" = "1" }
}

# Made before there is any program, so that Azure has made it effective when the app comes.
resource "azapi_resource" "reads" {
  for_each = merge([for who, names in local.reads : { for name in names : "${who}/${name}" => { who = who, secret = name } }]...)

  type      = "Microsoft.Authorization/roleAssignments@2022-04-01"
  name      = uuidv5("url", "${azapi_resource.vault.id}/secrets/${each.value.secret}/${each.value.who}")
  parent_id = "${azapi_resource.vault.id}/secrets/${each.value.secret}"

  body = {
    properties = {
      roleDefinitionId = local.secret_user
      principalId      = azapi_resource.identity[each.value.who].output.principal
      principalType    = "ServicePrincipal"
    }
  }

  depends_on = [azapi_resource.feeds]
}

# The database: PostgreSQL 18, because db/store.sql reads old and new rows in RETURNING. The size of Azure's free year:
# B1ms and 32 GB. Microsoft Entra ID only: no password is taken, and there is no administrator login with one. Its firewall
# starts closed: nothing may reach it until deploy.py adds its one rule.
resource "azapi_resource" "server" {
  type      = "Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01"
  name      = local.server
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  # The schema that the provider knows lists versions up to before 18. Azure decides.
  schema_validation_enabled = false

  body = {
    sku = { name = "Standard_B1ms", tier = "Burstable" }
    properties = {
      version          = "18"
      authConfig       = { activeDirectoryAuth = "Enabled", passwordAuth = "Disabled", tenantId = var.tenant_id }
      storage          = { storageSizeGB = 32, autoGrow = "Disabled" }
      backup           = { backupRetentionDays = 7, geoRedundantBackup = "Disabled" }
      highAvailability = { mode = "Disabled" }
      network          = { publicNetworkAccess = "Enabled" }
    }
  }
}

# The server's Entra administrator: an identity of its own, which only the job roles uses, to make the roles of the migration and
# the app. Azure names it by the identity's object id. The database platform is made in that job too, where the migration is
# let make tables in it, so that they are its own.
resource "azapi_resource" "administrator" {
  type      = "Microsoft.DBforPostgreSQL/flexibleServers/administrators@2024-08-01"
  name      = azapi_resource.identity["admin"].output.principal
  parent_id = azapi_resource.server.id

  body = {
    properties = {
      principalType = "ServicePrincipal"
      principalName = "id-live-admin"
      tenantId      = var.tenant_id
    }
  }
}

output "address" {
  description = "Where GitHub sends its news, and where the site asks."
  value       = local.image == null ? null : "https://${azapi_resource.app[0].output.host}"
}
