# The programs. They exist only once live.json names an image: webhook-platform's, by its fingerprint, which the deploy has
# checked against GitHub's signature of how it was built.

locals {
  apps     = local.image == null ? {} : { one = "ghcr.io/oplf-svg/webhook-platform@${local.image.digest}" }
  postgres = "docker.io/library/postgres@sha256:e742a2668255221388004f3a42b6150a2103f5054ab3a4a93ae9e4f01e551c35" # 18-bookworm, 1 Dec 2026
  vault_at = "https://${local.vault}.vault.azure.net/secrets"

  # Where each program finds the identity whose token signs it in. The token itself comes from Container Apps at run time.
  signs_in = { for name in keys(local.logins) : name => [
    { name = "PLATFORM_DATABASE", value = local.connection[name] },
    { name = "PLATFORM_DATABASE_IDENTITY", value = azapi_resource.identity[name].output.client },
  ] }

  # Only the site's copy on Azure may read /live.json. The owner's rule: no process goes from one cloud to another, so the
  # site's other copy never asks this receiver.
  live_origins = "https://ashy-bush-02adbbb10.8.azurestaticapps.net"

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
        secrets = [{ name = "feeds-json", keyVaultUrl = "${local.vault_at}/feeds-json", identity = azapi_resource.identity["app"].id }]
      }
      template = {
        containers = [
          {
            name      = "api"
            image     = local.apps.one
            resources = local.half
            env = concat(local.signs_in.app, [
              { name = "PLATFORM_FEEDS", value = "/feeds/feeds.json" },
              { name = "PLATFORM_LIVE_REPOSITORY", value = "oplf-svg/cloud-labs" },
              { name = "PLATFORM_LIVE_ORIGINS", value = local.live_origins },
            ])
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
            env       = concat(local.signs_in.app, local.worker_settings)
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
      }
      template = {
        containers = [{
          name      = "migrate"
          image     = local.apps.one
          command   = ["/usr/bin/dotnet"]
          args      = ["/app/worker/Platform.Worker.dll", "migrate"]
          resources = local.size
          env       = local.signs_in.migrate
        }]
      }
    }
  }

  # It signs in as the owner of the database, which the job roles makes first.
  depends_on = [azapi_resource.administrator]
}

# Started by hand: before the first migrate, and after each migrate that brings a table. First as the server's Entra
# administrator, it makes the roles of the migration and the app and the database, and lets the migration make tables
# (live/roles-admin.sql); then as the migration, it gives the app what it may do on them (live/roles.sql). webhook-platform's image has no psql, so this is
# PostgreSQL's own image, by its fingerprint; live/roles.sh asks for the tokens and brings the roots for verify-full.
resource "azapi_resource" "roles" {
  count = length(local.apps)

  type      = "Microsoft.App/jobs@2024-03-01"
  name      = "job-live-roles"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azapi_resource.identity["admin"].id, azapi_resource.identity["migrate"].id]
  }

  body = {
    properties = {
      environmentId = azapi_resource.environment.id
      configuration = {
        triggerType         = "Manual"
        replicaTimeout      = 300
        replicaRetryLimit   = 0
        manualTriggerConfig = { parallelism = 1, replicaCompletionCount = 1 }
      }
      template = {
        containers = [{
          name      = "roles"
          image     = local.postgres
          command   = ["bash", "-c", file("${path.module}/../roles.sh")]
          resources = local.size
          env = [
            { name = "PGHOST", value = local.host },
            { name = "PGPORT", value = "5432" },
            { name = "PGCONNECT_TIMEOUT", value = "15" },
            { name = "AUDIENCE", value = urlencode(local.audience) },
            { name = "ADMIN_CLIENT_ID", value = azapi_resource.identity["admin"].output.client },
            { name = "MIGRATE_CLIENT_ID", value = azapi_resource.identity["migrate"].output.client },
            { name = "MIGRATE_OBJECT_ID", value = azapi_resource.identity["migrate"].output.principal },
            { name = "APP_OBJECT_ID", value = azapi_resource.identity["app"].output.principal },
            { name = "ADMIN_SQL", value = file("${path.module}/../roles-admin.sql") },
            { name = "OWNER_SQL", value = file("${path.module}/../roles.sql") },
            { name = "ROOTS", value = file("${path.module}/../postgres-roots.pem") },
          ]
        }]
      }
    }
  }

  depends_on = [azapi_resource.administrator]
}
