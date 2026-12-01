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

  # Each program signs in as its own role. live/roles.sql says what each may do.
  logins = {
    migrate = { user = "live_owner", pool = 2 }
    api     = { user = "live_api", pool = 10 }
    worker  = { user = "live_worker", pool = 10 }
  }

  identities = toset(["app", "migrate"])

  # Which secrets of the vault each identity may read, and nothing else. The API and the worker are two containers of one app,
  # and any container of an app can act as any identity of it, so they share one: each container is given only its own
  # connection, but cannot be kept from the other's. feeds-json is made empty here, so that the rights are there long before
  # any program asks; the owner writes the real one over it.
  reads = {
    app     = ["api-database", "worker-database", "feeds-json"]
    migrate = ["migrate-database", "owner-password", "api-password", "worker-password"]
  }

  secret_user = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/4633458b-17de-408a-b874-0445c86b69e6"
  stop_id     = "${local.group}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-live-stop"
}

# No network of our own: in one, Azure bills a load balancer and an address for the environment, about 22 USD a month
# (Microsoft's price list, UK South, 1 December 2026). The database is reached over the internet instead, with TLS, and its
# firewall lets in only the addresses that the app goes out from (deploy.py keeps that list exact), never "all of Azure".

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
      logs        = [{ categoryGroup = "allLogs", enabled = true }]
    }
  }
}

# Identities: one per program, with the right to read its own secrets and nothing else.

resource "azapi_resource" "identity" {
  for_each = local.identities

  type      = "Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31"
  name      = "id-live-${each.key}"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  response_export_values = { principal = "properties.principalId" }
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

# Passwords for the database. They exist only while a run lasts: Azure gets them, the state and the plan never do. They are sent
# when a secret is made, and again when "passwords" in live.json goes up; after that the job roles has to run once.
ephemeral "random_password" "login" {
  for_each = local.logins

  length  = 40
  special = false
}

locals {
  connection = {
    for name, login in local.logins : "${name}-database" => join(";", [
      "Host=${local.host}",
      "Port=5432",
      "Database=${local.database}",
      "Username=${login.user}",
      "Password=${ephemeral.random_password.login[name].result}",
      "SSL Mode=VerifyFull",
      "Maximum Pool Size=${login.pool}",
      "Timeout=15",
    ])
  }

  # roles.sql takes the bare passwords of the two roles that it makes, and signs in as the owner.
  bare = {
    owner-password  = ephemeral.random_password.login["migrate"].result
    api-password    = ephemeral.random_password.login["api"].result
    worker-password = ephemeral.random_password.login["worker"].result
  }

  secrets = merge(local.connection, local.bare, { feeds-json = jsonencode({ feeds = [] }) })

  # The same names, written out: what comes from an ephemeral value cannot decide how many resources there are.
  secret_names = toset(concat([for name in keys(local.logins) : "${name}-database"], ["owner-password", "api-password", "worker-password", "feeds-json"]))
}

resource "azapi_resource" "secret" {
  for_each = local.secret_names

  type      = "Microsoft.KeyVault/vaults/secrets@2023-07-01"
  name      = each.key
  parent_id = azapi_resource.vault.id

  # Never change this body: Azure would want the value again, and it is gone. feeds-json is written once, and never over the owner's.
  body                   = { properties = { contentType = "text/plain" } }
  sensitive_body         = { properties = { value = local.secrets[each.key] } }
  sensitive_body_version = { "properties.value" = each.key == "feeds-json" ? "1" : tostring(local.live.passwords) }
}

# Made before there is any program, so that Azure has made them effective when the programs come.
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

  depends_on = [azapi_resource.secret]
}

# The database: PostgreSQL 18, because db/store.sql reads old and new rows in RETURNING. The size of Azure's free year:
# B1ms and 32 GB. Its firewall starts closed: no address may reach it until deploy.py adds the app's own.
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
      version            = "18"
      administratorLogin = local.logins.migrate.user
      authConfig         = { activeDirectoryAuth = "Disabled", passwordAuth = "Enabled" }
      storage            = { storageSizeGB = 32, autoGrow = "Disabled" }
      backup             = { backupRetentionDays = 7, geoRedundantBackup = "Disabled" }
      highAvailability   = { mode = "Disabled" }
      network            = { publicNetworkAccess = "Enabled" }
    }
  }

  sensitive_body         = { properties = { administratorLoginPassword = ephemeral.random_password.login["migrate"].result } }
  sensitive_body_version = { "properties.administratorLoginPassword" = tostring(local.live.passwords) }
}

resource "azapi_resource" "database" {
  type      = "Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01"
  name      = local.database
  parent_id = azapi_resource.server.id

  body = {
    properties = { charset = "UTF8", collation = "en_US.utf8" }
  }
}

output "address" {
  description = "Where GitHub sends its news, and where the site asks."
  value       = local.image == null ? null : "https://${azapi_resource.app[0].output.host}"
}
