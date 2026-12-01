# The programs. They exist only once live.json names an image: webhook-platform's, by its fingerprint, which the deploy has
# checked against GitHub's signature of how it was built.

locals {
  apps     = local.image == null ? {} : { one = "ghcr.io/oplf-svg/webhook-platform@${local.image.digest}" }
  postgres = "docker.io/library/postgres@sha256:e742a2668255221388004f3a42b6150a2103f5054ab3a4a93ae9e4f01e551c35" # 18-bookworm, 1 Dec 2026
  vault_at = "https://${local.vault}.vault.azure.net/secrets"

  # Only what the image reads. The worker gets no feeds file: it knows a run by the name of its feed.
  live_origins = "https://ashy-bush-02adbbb10.8.azurestaticapps.net,https://d1uid3ba1puocj.cloudfront.net"
  size         = { cpu = 0.25, memory = "0.5Gi" }
}

resource "azapi_resource" "api" {
  count = length(local.apps)

  type      = "Microsoft.App/containerApps@2024-03-01"
  name      = "ca-live-api"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azapi_resource.identity["api"].id]
  }

  body = {
    properties = {
      managedEnvironmentId = azapi_resource.environment.id
      configuration = {
        activeRevisionsMode = "Single"
        # The automatic stop and the switch change only these two, and scale below.
        ingress = {
          external      = true
          targetPort    = 8080
          transport     = "http"
          allowInsecure = false
          traffic       = [{ latestRevision = true, weight = 100 }]
        }
        secrets = [
          { name = "database", keyVaultUrl = "${local.vault_at}/api-database", identity = azapi_resource.identity["api"].id },
          { name = "feeds", keyVaultUrl = "${local.vault_at}/feeds-json", identity = azapi_resource.identity["api"].id },
        ]
      }
      template = {
        containers = [{
          name      = "api"
          image     = local.apps.one
          resources = local.size
          env = [
            { name = "PLATFORM_DATABASE", secretRef = "database" },
            { name = "PLATFORM_FEEDS", value = "/feeds/feeds.json" },
            { name = "PLATFORM_LIVE_REPOSITORY", value = "oplf-svg/cloud-labs" },
            { name = "PLATFORM_LIVE_ORIGINS", value = local.live_origins },
          ]
          volumeMounts = [{ volumeName = "feeds", mountPath = "/feeds" }]
          probes = [
            { type = "Liveness", httpGet = { path = "/health/live", port = 8080 }, periodSeconds = 10, failureThreshold = 3 },
            { type = "Readiness", httpGet = { path = "/health/ready", port = 8080 }, periodSeconds = 10, failureThreshold = 3 },
          ]
        }]
        volumes = [{ name = "feeds", storageType = "Secret", secrets = [{ secretRef = "feeds", path = "feeds.json" }] }]
        scale   = { minReplicas = 1, maxReplicas = 1 }
      }
    }
  }

  response_export_values = { host = "properties.configuration.ingress.fqdn" }

  depends_on = [azapi_resource.reads]
}

resource "azapi_resource" "worker" {
  count = length(local.apps)

  type      = "Microsoft.App/containerApps@2024-03-01"
  name      = "ca-live-worker"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azapi_resource.identity["worker"].id]
  }

  body = {
    properties = {
      managedEnvironmentId = azapi_resource.environment.id
      configuration = {
        activeRevisionsMode = "Single"
        secrets             = [{ name = "database", keyVaultUrl = "${local.vault_at}/worker-database", identity = azapi_resource.identity["worker"].id }]
      }
      template = {
        containers = [{
          name      = "worker"
          image     = local.apps.one
          command   = ["/usr/bin/dotnet"]
          args      = ["/app/worker/Platform.Worker.dll"]
          resources = local.size
          env       = [{ name = "PLATFORM_DATABASE", secretRef = "database" }]
        }]
        scale = { minReplicas = 1, maxReplicas = 1 }
      }
    }
  }

  depends_on = [azapi_resource.reads]
}

# Started by hand: before the first start of the programs, and after each image that brings a new file in db/.
resource "azapi_resource" "migrate" {
  count = length(local.apps)

  type      = "Microsoft.App/jobs@2024-03-01"
  name      = "job-live-migrate"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azapi_resource.identity["migrate"].id]
  }

  body = {
    properties = {
      environmentId = azapi_resource.environment.id
      configuration = {
        triggerType         = "Manual"
        replicaTimeout      = 600
        replicaRetryLimit   = 0
        manualTriggerConfig = { parallelism = 1, replicaCompletionCount = 1 }
        secrets             = [{ name = "database", keyVaultUrl = "${local.vault_at}/migrate-database", identity = azapi_resource.identity["migrate"].id }]
      }
      template = {
        containers = [{
          name      = "migrate"
          image     = local.apps.one
          command   = ["/usr/bin/dotnet"]
          args      = ["/app/worker/Platform.Worker.dll", "migrate"]
          resources = local.size
          env       = [{ name = "PLATFORM_DATABASE", secretRef = "database" }]
        }]
      }
    }
  }

  depends_on = [azapi_resource.reads]
}

# Started by hand after each migrate: makes the roles of the API and the worker and gives each what live/roles.sql says.
# webhook-platform's image has no psql, so this is PostgreSQL's own image, by its fingerprint.
resource "azapi_resource" "roles" {
  count = length(local.apps)

  type      = "Microsoft.App/jobs@2024-03-01"
  name      = "job-live-roles"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azapi_resource.identity["migrate"].id]
  }

  body = {
    properties = {
      environmentId = azapi_resource.environment.id
      configuration = {
        triggerType         = "Manual"
        replicaTimeout      = 300
        replicaRetryLimit   = 0
        manualTriggerConfig = { parallelism = 1, replicaCompletionCount = 1 }
        secrets = [
          for name in ["owner-password", "api-password", "worker-password"] :
          { name = name, keyVaultUrl = "${local.vault_at}/${name}", identity = azapi_resource.identity["migrate"].id }
        ]
      }
      template = {
        containers = [{
          name      = "roles"
          image     = local.postgres
          command   = ["sh", "-c", "printf '%s\\n' \"$ROLES\" | psql --no-psqlrc --set=ON_ERROR_STOP=1 --set=api=\"$API_PASSWORD\" --set=worker=\"$WORKER_PASSWORD\" --file=-"]
          resources = local.size
          env = [
            { name = "PGHOST", value = local.host },
            { name = "PGPORT", value = "5432" },
            { name = "PGDATABASE", value = local.database },
            { name = "PGUSER", value = local.logins.migrate.user },
            { name = "PGPASSWORD", secretRef = "owner-password" },
            { name = "PGSSLMODE", value = "verify-full" },
            { name = "PGSSLROOTCERT", value = "system" },
            { name = "PGCONNECT_TIMEOUT", value = "15" },
            { name = "API_PASSWORD", secretRef = "api-password" },
            { name = "WORKER_PASSWORD", secretRef = "worker-password" },
            { name = "ROLES", value = file("${path.module}/../roles.sql") },
          ]
        }]
      }
    }
  }

  depends_on = [azapi_resource.reads]
}
