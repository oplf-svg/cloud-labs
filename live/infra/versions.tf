terraform {
  required_version = ">= 1.17.0, < 2.0.0"

  required_providers {
    # Not azurerm: it keeps passwords and keys in the state. Here they are written once and never read back.
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.14"
    }
    # Only for passwords that exist while a run lasts (ephemeral), and so never in a plan or the state.
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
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
}
