# The undo of the Azure receiver (live/deploy/undo.py) takes a bad release back without a person. So Azure itself has to hold it to
# that: this role may read the app and its versions and switch an earlier version on, and nothing else. It has no right to an image, a
# setting, a secret or a permission, so whoever got hold of it could bring nothing new: only switch on what approved deploys have left
# there. It may not switch a version off either: with that right it could leave nobody answering (tried on 28 December 2026).
# Azure has no condition for which version: that is the script's part.
# Only a job of cloud-labs in the environment undo on main can use it, the one that the undo on AWS has too. It has no reviewer, on
# purpose. The identity lies in the bootstrap's group, where the deploy's identity cannot give it to anybody else.

locals {
  undo_subject = jsondecode(file("${path.module}/../undo.json"))["cloud-labs"]["undo"]

  # For the environment of the same name in cloud-labs.
  undo_secrets = { undo = { AZURE_CLIENT_ID = azurerm_user_assigned_identity.undo.client_id } }
}

resource "azurerm_user_assigned_identity" "undo" {
  name                = "id-gha-cloud-labs-undo"
  resource_group_name = azurerm_resource_group.bootstrap.name
  location            = var.region
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "undo" {
  name                      = "github-actions"
  user_assigned_identity_id = azurerm_user_assigned_identity.undo.id
  issuer                    = local.issuer
  audience                  = [local.audience]
  subject                   = local.undo_subject

  lifecycle {
    precondition {
      condition     = can(regex("^repo:oplf-svg@228823995/cloud-labs@[0-9]+:environment:undo:ref:refs/heads/main$", local.undo_subject))
      error_message = "The subject in undo.json is not the exact immutable form expected for the undo identity."
    }
  }
}

resource "azurerm_role_definition" "undo" {
  name              = "Live feed undo"
  description       = "Reads the live feed's container app and its versions, and switches an earlier version on."
  scope             = azurerm_resource_group.live.id
  assignable_scopes = [azurerm_resource_group.live.id]

  permissions {
    actions = [
      "Microsoft.App/containerApps/read",
      "Microsoft.App/containerApps/revisions/read",
      "Microsoft.App/containerApps/revisions/activate/action",
    ]
    not_actions = []
  }
}

resource "azurerm_role_assignment" "undo" {
  scope              = azurerm_resource_group.live.id
  role_definition_id = azurerm_role_definition.undo.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.undo.principal_id
  principal_type     = "ServicePrincipal"
}
