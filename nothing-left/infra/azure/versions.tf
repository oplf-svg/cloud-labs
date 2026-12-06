terraform {
  required_version = ">= 1.17.0, < 2.0.0"

  required_providers {
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.14"
    }
  }

  # The storage account comes from the script that runs Terraform, and so does the key: the night destroys the state it found.
  backend "azurerm" {
    container_name   = "cloud-labs"
    key              = "nothing-left/terraform.tfstate"
    use_azuread_auth = true
    use_oidc         = true
  }
}

provider "azapi" {
  subscription_id            = var.subscription_id
  use_oidc                   = true
  skip_provider_registration = true
}
