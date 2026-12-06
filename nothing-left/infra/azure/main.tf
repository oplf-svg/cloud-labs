# A network security group without rules and without a network. Azure charges nothing for one, and it is there only to
# be destroyed by the night. In the resource group of this repo: the identities have rights there and nowhere else, and the
# night's identity may delete in it but not the group itself.
resource "azapi_resource" "nothing_left" {
  type      = "Microsoft.Network/networkSecurityGroups@2024-05-01"
  name      = "nsg-cloud-labs-nothing-left"
  parent_id = "/subscriptions/${var.subscription_id}/resourceGroups/rg-cloud-labs"
  location  = "uksouth"

  body = {
    properties = {
      securityRules = []
    }
  }

  tags = {
    managed-by = "terraform"
    stack      = "nothing-left"
  }

  # Nothing is read back, so nothing else ends up in the state.
  response_export_values = []
}
