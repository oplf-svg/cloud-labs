terraform {
  required_version = ">= 1.17.0, < 2.0.0"

  required_providers {
    # Not azurerm: it keeps keys in the state. Here the one secret, the feeds file, is written once and never read back.
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.14"
    }
  }

  # The name of the storage account comes from the deploy script. Not cloud-labs' container: the night reaches that one.
  backend "azurerm" {
    container_name   = "cloud-labs-live"
    key              = "live/terraform.tfstate"
    use_azuread_auth = true
    use_oidc         = true
  }
}

provider "azapi" {
  subscription_id            = var.subscription_id
  use_oidc                   = true
  skip_provider_registration = true
  # Else each job's read-only answers are in the plan, among them over a hundred addresses that Azure shares and changes by
  # itself: the plan after the approval then differs from the one that was looked at, and the deploy stops. What the stack needs
  # it names itself (response_export_values).
  disable_default_output = true
}
