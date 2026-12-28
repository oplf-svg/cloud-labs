# The programs. They exist only once live.json names an image: webhook-platform's, by its fingerprint, which the deploy has
# checked against GitHub's signature of how it was built.
# Since 3 December one container runs the API and the worker together (PLATFORM_WORKER=inside).

locals {
  apps     = local.image == null ? {} : { one = "ghcr.io/oplf-svg/webhook-platform@${local.image.digest}" }
  vault_at = "https://${local.vault}.vault.azure.net/secrets"

  # Where each program finds the identity whose token signs it in. The token itself comes from Container Apps at run time.
  signs_in = { for name in keys(local.logins) : name => [
    { name = "PLATFORM_DATABASE", value = local.connection[name] },
    { name = "PLATFORM_DATABASE_IDENTITY", value = azapi_resource.identity[name].output.client },
  ] }

  # Only the site's copy on Azure, under both its names, and the front door https://oplf.dev (Cloudflare before every copy,
  # which reads the receiver of the copy that answered), may read /live.json. The owner's rule: no process goes from one
  # cloud to another, so the site's other copies never ask this receiver.
  live_origins = "https://ashy-bush-02adbbb10.8.azurestaticapps.net,https://oplf.dev,https://azure.oplf.dev"

  # Azure bills a replica, not a container, and refuses less than 0.25 vCPU for a container (HTTP 400, at the first deploy on
  # 2 December 2026). One container is the smallest replica Azure takes: 0.25 vCPU and 0.5 GiB (README, "What it costs").
  size = { cpu = 0.25, memory = "0.5Gi" }

  # A replica costs the idle rate only while it receives less than 1,000 bytes a second and uses less than 0.01 vCPU (Microsoft's
  # billing page). The worker's defaults ask the database about 16 times a second; one loop that rests 5 seconds asks once in 5.
  # The page asks every 10 seconds, so a run is shown at most 5 seconds later.
  worker_settings = [
    { name = "PLATFORM_LOOPS", value = "1" },
    { name = "PLATFORM_PAUSE_MS", value = "5000" },
  ]
}

# One app, one replica, one container: the API runs the worker (PLATFORM_WORKER=inside). A worker that breaks stops the whole
# process, with exit 1, and Container Apps starts it again. A stop takes at most 25 seconds, under Azure's default of 30, so the
# template sets no terminationGracePeriodSeconds. Going back to two containers needs only this file: the image still runs both.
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
        # transport is in Azure's own spelling, which it gives back: "http" would show as a change in every look.
        ingress = {
          external      = local.live.on
          targetPort    = 8080
          transport     = "Http"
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
            resources = local.size
            env = concat(local.signs_in.app, [
              { name = "PLATFORM_FEEDS", value = "/feeds/feeds.json" },
              { name = "PLATFORM_LIVE_REPOSITORY", value = "oplf-svg/cloud-labs" },
              { name = "PLATFORM_LIVE_ORIGINS", value = local.live_origins },
              ], local.worker_settings, [
              { name = "PLATFORM_WORKER", value = "inside" },
              # Only for a rehearsal of the undo: a setting that the code does not read, so that Azure makes a new version of the same
              # program. Last, so that no other setting moves (only_a_rehearsal in deploy/deploy.py).
            ], try([{ name = "REHEARSAL", value = tostring(local.live.rehearsal.number) }], []))
            volumeMounts = [{ volumeName = "feeds", mountPath = "/feeds" }]
            probes = [
              { type = "Liveness", httpGet = { path = "/health/live", port = 8080 }, periodSeconds = 60, failureThreshold = 3 },
              { type = "Readiness", httpGet = { path = "/health/ready", port = 8080 }, periodSeconds = 60, failureThreshold = 3 },
            ]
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

# Started by hand: before the first migrate, and after each migrate that brings a table. webhook-platform's own program roles,
# from the same image: as the server's Entra administrator it makes the roles of the migration and the app and the database,
# and lets the migration make tables and the app use the schema; then as the migration it gives the app its rights on the
# tables. Each part signs in with a token of its own identity. This job alone may act as id-live-admin.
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
          image     = local.apps.one
          command   = ["/usr/bin/dotnet"]
          args      = ["/app/worker/Platform.Worker.dll", "roles"]
          resources = local.size
          env = concat(local.signs_in.migrate, [
            { name = "PLATFORM_ROLES_ADMIN", value = "id-live-admin" },
            { name = "PLATFORM_ROLES_ADMIN_IDENTITY", value = azapi_resource.identity["admin"].output.client },
            { name = "PLATFORM_ROLES_MIGRATION_OBJECT_ID", value = azapi_resource.identity["migrate"].output.principal },
            { name = "PLATFORM_ROLES_APP", value = "id-live-app" },
            { name = "PLATFORM_ROLES_APP_OBJECT_ID", value = azapi_resource.identity["app"].output.principal },
            { name = "PLATFORM_ROLES_LOOK", value = "id-live-look" },
            { name = "PLATFORM_ROLES_LOOK_OBJECT_ID", value = azapi_resource.identity["look"].output.principal },
          ])
        }]
      }
    }
  }

  depends_on = [azapi_resource.administrator]
}

# The claim once, counted beside the database, because the database takes only Azure's own addresses and the look runs on
# GitHub. Every morning at 07:08 UTC, 15 minutes before the look (live/deploy/workflow.yml), on its own: the look's identity only
# reads its runs, and starts nothing. webhook-platform's own program, as id-live-look, which may only read inbox (feed, state,
# body) and runs (repository, run_id, seen). It writes three numbers to its log and fails on a mismatch (live/deploy/once.py).
# Seconds a day, so it costs nothing worth counting. It counts also while the app is stopped: it only reads.
resource "azapi_resource" "once" {
  count = length(local.apps)

  type      = "Microsoft.App/jobs@2024-03-01"
  name      = "job-live-once"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azapi_resource.identity["look"].id]
  }

  body = {
    properties = {
      environmentId = azapi_resource.environment.id
      configuration = {
        triggerType           = "Schedule"
        replicaTimeout        = 120
        replicaRetryLimit     = 0
        scheduleTriggerConfig = { cronExpression = "8 7 * * *", parallelism = 1, replicaCompletionCount = 1 }
      }
      template = {
        containers = [{
          name      = "once"
          image     = local.apps.one
          command   = ["/usr/bin/dotnet"]
          args      = ["/app/worker/Platform.Worker.dll", "once"]
          resources = local.size
          env       = local.signs_in.look
        }]
      }
    }
  }

  depends_on = [azapi_resource.administrator]
}

# Lost events, which once cannot see: a delivery that never got into the database. webhook-platform's program lost asks GitHub's
# public list, without a token, which runs of this repo finished, and looks for each in the database, as id-live-look, which may
# only read a few columns. It fails when one is missing and also when it could not tell. Every morning at 07:12 UTC: at most five
# minutes, so it has ended before the look (live/deploy/workflow.yml), which only reads its runs. A job of its own: a lost event
# must not turn once red, because the look before a deploy reads once. The accepted losses are read from main at each run, so
# accepting one needs no deploy. Seconds a day, so it costs nothing worth counting.
resource "azapi_resource" "lost" {
  count = length(local.apps)

  type      = "Microsoft.App/jobs@2024-03-01"
  name      = "job-live-lost"
  parent_id = local.group
  location  = local.region
  tags      = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azapi_resource.identity["look"].id]
  }

  body = {
    properties = {
      environmentId = azapi_resource.environment.id
      configuration = {
        triggerType           = "Schedule"
        replicaTimeout        = 300
        replicaRetryLimit     = 0
        scheduleTriggerConfig = { cronExpression = "12 7 * * *", parallelism = 1, replicaCompletionCount = 1 }
      }
      template = {
        containers = [{
          name      = "lost"
          image     = local.apps.one
          command   = ["/usr/bin/dotnet"]
          args      = ["/app/worker/Platform.Worker.dll", "lost"]
          resources = local.size
          env = concat(local.signs_in.look, [
            { name = "PLATFORM_LIVE_REPOSITORY", value = "oplf-svg/cloud-labs" },
            { name = "PLATFORM_LOST_ACCEPTED", value = "https://raw.githubusercontent.com/oplf-svg/cloud-labs/main/bootstrap/accepted-losses.json" },
          ])
        }]
      }
    }
  }

  depends_on = [azapi_resource.administrator]
}
