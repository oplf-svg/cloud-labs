# The public site (site/ in cloud-labs). Prepared here: an identity of its own for deploying it, which only a job of cloud-labs
# in the environment site on main can use. Nothing uses it until site.yml names that environment; nobody approves those jobs
# then. So its rights lie on the one static web app that exists: it may read it, take and replace the key for uploads and add
# the copy's own name. It cannot write the app itself, so it cannot make another one or move this one to a paid plan. It may
# see the resource providers, and read and write one blob: the site's state. It gives no role and takes none. Creating the app,
# changing it and turning on its provider are cloud-labs' apply identity's, after a person's approval. A recreated app loses
# the assignment: the next run of this stack gives it again.

locals {
  site_subject = jsondecode(file("${path.module}/../site.json"))["cloud-labs"]["site"]

  # For the environment of the same name in cloud-labs.
  site_secrets = { site = { AZURE_CLIENT_ID = azurerm_user_assigned_identity.site.client_id } }

  # The app that site/infra/azure makes, by the name it has there.
  site_app = "${azurerm_resource_group.repo["cloud-labs"].id}/providers/Microsoft.Web/staticSites/cloud-labs-site"

  blobs = "Microsoft.Storage/storageAccounts/blobServices/containers/blobs"
}

resource "azurerm_user_assigned_identity" "site" {
  name                = "id-gha-cloud-labs-site"
  resource_group_name = azurerm_resource_group.bootstrap.name
  location            = var.region
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "site" {
  name                      = "github-actions"
  user_assigned_identity_id = azurerm_user_assigned_identity.site.id
  issuer                    = local.issuer
  audience                  = [local.audience]
  subject                   = local.site_subject

  lifecycle {
    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:site:ref:refs/heads/main$", local.site_subject))
      error_message = "The subject in site.json is not the exact immutable form expected for the site's identity."
    }
  }
}

# What a plan of site/infra/azure and a usual deploy do with the static web app. No write and no delete of the app.
resource "azurerm_role_definition" "site" {
  name              = "GitHub Actions site"
  description       = "Uploads to one static web app and adds its name. No write or delete of the app."
  scope             = azurerm_resource_group.repo["cloud-labs"].id
  assignable_scopes = [azurerm_resource_group.repo["cloud-labs"].id]

  permissions {
    actions = [
      "Microsoft.Web/staticSites/read",
      "Microsoft.Web/staticSites/listSecrets/action",
      "Microsoft.Web/staticSites/resetapikey/action",
      "Microsoft.Web/staticSites/customDomains/read",
      "Microsoft.Web/staticSites/customDomains/write",
    ]
    not_actions = []
  }
}

resource "azurerm_role_assignment" "site" {
  scope              = local.site_app
  role_definition_id = azurerm_role_definition.site.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.site.principal_id
  principal_type     = "ServicePrincipal"
}

# The deploy asks whether static sites are turned on. A setting of the subscription, so the role is held there: it may see the
# providers and turn none on.
resource "azurerm_role_definition" "site_register" {
  name              = "GitHub Actions site providers"
  description       = "Sees the resource providers."
  scope             = local.subscription
  assignable_scopes = [local.subscription]

  permissions {
    actions     = ["Microsoft.Resources/subscriptions/providers/read"]
    not_actions = []
  }
}

resource "azurerm_role_assignment" "site_register" {
  scope              = local.subscription
  role_definition_id = azurerm_role_definition.site_register.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.site.principal_id
  principal_type     = "ServicePrincipal"
}

# The state is one blob in cloud-labs' container, locked by a lease on it. Not Storage Blob Data Contributor: that role can
# also delete the container, which a condition on the blob's path does not limit. So data actions only, and no delete.
resource "azurerm_role_definition" "site_state" {
  name              = "GitHub Actions site state"
  description       = "Reads and writes blobs. No delete, nothing about containers."
  scope             = azurerm_resource_group.bootstrap.id
  assignable_scopes = [azurerm_resource_group.bootstrap.id]

  permissions {
    data_actions = ["${local.blobs}/read", "${local.blobs}/write", "${local.blobs}/add/action"]
  }
}

resource "azurerm_role_assignment" "site_state" {
  scope              = local.container_scope["cloud-labs"]
  role_definition_id = azurerm_role_definition.site_state.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.site.principal_id
  principal_type     = "ServicePrincipal"

  # Listing stays open, because Terraform's init lists the states next to its own: names, never their contents. Everything
  # else only on the site's own state.
  condition_version = "2.0"
  condition         = "((!(ActionMatches{'${local.blobs}/read'} AND NOT SubOperationMatches{'Blob.List'}) AND !(ActionMatches{'${local.blobs}/write'}) AND !(ActionMatches{'${local.blobs}/add/action'})) OR (@Resource[${local.blobs}:path] StringEquals 'site/terraform.tfstate'))"

  depends_on = [azurerm_storage_container.state]
}
