# The programs. They exist only once live.json names an image: webhook-platform's, by its fingerprint, which the deploy has
# checked against GitHub's signature of how it was built.

locals {
  apps     = local.image == null ? {} : { one = "ghcr.io/oplf-svg/webhook-platform@${local.image.digest}" }
  postgres = "docker.io/library/postgres@sha256:e742a2668255221388004f3a42b6150a2103f5054ab3a4a93ae9e4f01e551c35" # 18-bookworm, 1 Dec 2026
  vault_at = "https://${local.vault}.vault.azure.net/secrets"

  live_origins = "https://ashy-bush-02adbbb10.8.azurestaticapps.net,https://d1uid3ba1puocj.cloudfront.net"

  # Azure bills a replica, not a container: the two containers together are its smallest size, 0.25 vCPU and 0.5 GiB.
  half = { cpu = 0.125, memory = "0.25Gi" }
  size = { cpu = 0.25, memory = "0.5Gi" }

  # A replica costs the idle rate only while it receives less than 1,000 bytes a second and uses less than 0.01 vCPU (Microsoft's
  # billing page). The worker's defaults ask the database about 16 times a second; one loop that rests 5 seconds asks once in 5.
  # The page asks every 10 seconds, so a run is shown at most 5 seconds later.
  worker_settings = [
    { name = "PLATFORM_LOOPS", value = "1" },
    { name = "PLATFORM_PAUSE_MS", value = "5000" },
  ]
}

# One app, one replica, two containers: the API and the worker. A container that breaks is started again alone, so a worker that
# dies does not take the API with it.
resource "azapi_resource" "app" {
  count = length(local.apps)

  type      = "Microsoft.App/containerApps@2024-03-01"
  name      = "ca-live"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azapi_resource.identity["app"].id]
  }

  body = {
    properties = {
      managedEnvironmentId = azapi_resource.environment.id
      configuration = {
        activeRevisionsMode = "Single"
        # The automatic stop and the switch change only these two, and scale below. It is made switched off ("on" in
        # live.json), so that its firewall, its tables and its roles can be made before it starts.
        ingress = {
          external      = local.live.on
          targetPort    = 8080
          transport     = "http"
          allowInsecure = false
          traffic       = [{ latestRevision = true, weight = 100 }]
        }
        secrets = [
          for name in ["api-database", "worker-database", "feeds-json"] :
          { name = name, keyVaultUrl = "${local.vault_at}/${name}", identity = azapi_resource.identity["app"].id }
        ]
      }
      template = {
        containers = [
          {
            name      = "api"
            image     = local.apps.one
            resources = local.half
            env = [
              { name = "PLATFORM_DATABASE", secretRef = "api-database" },
              { name = "PLATFORM_FEEDS", value = "/feeds/feeds.json" },
              { name = "PLATFORM_LIVE_REPOSITORY", value = "oplf-svg/cloud-labs" },
              { name = "PLATFORM_LIVE_ORIGINS", value = local.live_origins },
            ]
            volumeMounts = [{ volumeName = "feeds", mountPath = "/feeds" }]
            probes = [
              { type = "Liveness", httpGet = { path = "/health/live", port = 8080 }, periodSeconds = 60, failureThreshold = 3 },
              { type = "Readiness", httpGet = { path = "/health/ready", port = 8080 }, periodSeconds = 60, failureThreshold = 3 },
            ]
          },
          {
            name      = "worker"
            image     = local.apps.one
            command   = ["/usr/bin/dotnet"]
            args      = ["/app/worker/Platform.Worker.dll"]
            resources = local.half
            env       = concat([{ name = "PLATFORM_DATABASE", secretRef = "worker-database" }], local.worker_settings)
          },
        ]
        volumes = [{ name = "feeds", storageType = "Secret", secrets = [{ secretRef = "feeds-json", path = "feeds.json" }] }]
        scale   = { minReplicas = local.live.on ? 1 : 0, maxReplicas = 1 }
      }
    }
  }

  response_export_values = { host = "properties.configuration.ingress.fqdn" }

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
