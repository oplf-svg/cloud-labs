# The live feed (live/ in cloud-labs) is the one stack that stays through the night. So it lies in a resource group of its own,
# its state in a container of its own, and it has an identity of its own, which only a job of cloud-labs in the environment live
# on main can use, after a person has approved it. The identities of the night have no right to any of it. No lock on the group:
# a lock that forbids deleting would also stop Azure's own work inside it. That identity cannot delete the group, and the deploy
# refuses any plan that deletes or replaces anything.

locals {
  live_subject = jsondecode(file("${path.module}/../live.json"))["cloud-labs"]["live"]
  live_group   = "rg-cloud-labs-live"

  # For the environment of the same name in cloud-labs.
  live_secrets = { live = { AZURE_CLIENT_ID = azurerm_user_assigned_identity.live.client_id } }
}

resource "azurerm_resource_group" "live" {
  name     = local.live_group
  location = var.region
  tags     = merge(local.tags, { stack = "live" })
}

resource "azurerm_user_assigned_identity" "live" {
  name                = "id-gha-cloud-labs-live"
  resource_group_name = azurerm_resource_group.bootstrap.name
  location            = var.region
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "live" {
  name                      = "github-actions"
  user_assigned_identity_id = azurerm_user_assigned_identity.live.id
  issuer                    = local.issuer
  audience                  = [local.audience]
  subject                   = local.live_subject

  lifecycle {
    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:live:ref:refs/heads/main$", local.live_subject))
      error_message = "The subject in live.json is not the exact immutable form expected for the live identity."
    }
  }
}

# What the apply identities have on their own group, here on this group only.
resource "azurerm_role_assignment" "live" {
  scope              = azurerm_resource_group.live.id
  role_definition_id = azurerm_role_definition.apply.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.live.principal_id
  principal_type     = "ServicePrincipal"
}

resource "azurerm_role_assignment" "live_grants" {
  scope                = azurerm_resource_group.live.id
  role_definition_name = "Role Based Access Control Administrator"
  principal_id         = azurerm_user_assigned_identity.live.principal_id
  principal_type       = "ServicePrincipal"
  condition_version    = "2.0"
  condition            = "${local.only_grantable.write} AND ${local.only_grantable.delete}"
}

resource "azurerm_role_assignment" "live_register" {
  scope              = local.subscription
  role_definition_id = azurerm_role_definition.register.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.live.principal_id
  principal_type     = "ServicePrincipal"
}

resource "azurerm_role_assignment" "live_state" {
  scope                = local.container_scope["cloud-labs-live"]
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.live.principal_id
  principal_type       = "ServicePrincipal"

  depends_on = [azurerm_storage_container.state]
}

# cloud-labs' plan identity looks at it before each deploy, as at the site: it reads the configuration, not the data.
resource "azurerm_role_assignment" "live_look" {
  scope              = azurerm_resource_group.live.id
  role_definition_id = azurerm_role_definition.plan.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.ci["cloud-labs/plan"].principal_id
  principal_type     = "ServicePrincipal"
}

resource "azurerm_role_assignment" "live_look_state" {
  scope                = local.container_scope["cloud-labs-live"]
  role_definition_name = "Storage Blob Data Reader"
  principal_id         = azurerm_user_assigned_identity.ci["cloud-labs/plan"].principal_id
  principal_type       = "ServicePrincipal"

  depends_on = [azurerm_storage_container.state]
}

# live/infra makes a Postgres role for cloud-labs' plan identity, so that the look before each deploy can read the inbox. It finds
# that identity's object id by its name when it plans, so that no id is in the repo. So both identities that plan live/infra, the
# live feed's own and cloud-labs' plan, may read that one identity: not the other identities in this group, not its credentials.
# A role of its own rather than Reader, which would also read the identity's federated credentials.
# The group's lock (state.tf) holds these two assignments too: to remove them, the lock comes off first, as for the state's.
resource "azurerm_role_definition" "live_see_look" {
  name              = "Live feed: see the look identity"
  description       = "Reads one user-assigned identity, to learn its object id. Nothing else."
  scope             = azurerm_resource_group.bootstrap.id
  assignable_scopes = [azurerm_resource_group.bootstrap.id]

  permissions {
    actions     = ["Microsoft.ManagedIdentity/userAssignedIdentities/read"]
    not_actions = []
  }
}

resource "azurerm_role_assignment" "live_see_look" {
  for_each = {
    live = azurerm_user_assigned_identity.live.principal_id
    look = azurerm_user_assigned_identity.ci["cloud-labs/plan"].principal_id
  }

  scope              = azurerm_user_assigned_identity.ci["cloud-labs/plan"].id
  role_definition_id = azurerm_role_definition.live_see_look.role_definition_resource_id
  principal_id       = each.value
  principal_type     = "ServicePrincipal"
}

# The automatic stop. An alert starts a Logic App in the group, which acts as this identity. It can read container apps and
# change them, in this group only. The pipelines cannot give such a role, so it is given here.
resource "azurerm_user_assigned_identity" "live_stop" {
  name                = "id-live-stop"
  resource_group_name = azurerm_resource_group.live.name
  location            = var.region
  tags                = merge(local.tags, { stack = "live" })
}

resource "azurerm_role_definition" "live_stop" {
  name              = "Live feed stop"
  description       = "Reads and changes the container apps of the live feed, so that an alert can take them off the internet."
  scope             = azurerm_resource_group.live.id
  assignable_scopes = [azurerm_resource_group.live.id]

  permissions {
    # A change of an app may also be checked against its environment.
    actions     = ["Microsoft.App/containerApps/read", "Microsoft.App/containerApps/write", "Microsoft.App/managedEnvironments/join/action"]
    not_actions = []
  }
}

resource "azurerm_role_assignment" "live_stop" {
  scope              = azurerm_resource_group.live.id
  role_definition_id = azurerm_role_definition.live_stop.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.live_stop.principal_id
  principal_type     = "ServicePrincipal"
}

# The second net: costs reach Azure hours late, so this mails the owners of the subscription, and stops nothing. 6 to 8 a month
# are expected while the database is free, and up to 2 more for each page kept open (live/README.md), so 12. When the free
# year ends, about 26: then 30.
resource "azurerm_consumption_budget_resource_group" "live" {
  name              = "live-monthly"
  resource_group_id = azurerm_resource_group.live.id
  amount            = 12
  time_grain        = "Monthly"

  # Azure takes the first day of a month, and the date cannot change after that.
  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", plantimestamp())
  }

  lifecycle {
    ignore_changes = [time_period]
  }

  notification {
    enabled        = true
    threshold      = 80
    threshold_type = "Actual"
    operator       = "GreaterThan"
    contact_roles  = ["Owner"]
  }

  notification {
    enabled        = true
    threshold      = 100
    threshold_type = "Forecasted"
    operator       = "GreaterThan"
    contact_roles  = ["Owner"]
  }
}
