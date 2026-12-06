terraform {
  required_version = ">= 1.17.0, < 2.0.0"

  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "~> 5.30"
    }
  }

  # The name of the bucket comes with the job, as for the live feed. Not cloud-labs/: the night reaches that one. Its own prefix,
  # so that the live feed's role does not reach it either.
  backend "s3" {
    key          = "cloud-labs-dns/dns/terraform.tfstate"
    region       = "eu-west-2"
    encrypt      = true
    use_lockfile = true
  }
}

# The token comes from the environment as CLOUDFLARE_API_TOKEN: never a variable, so it is in no plan and no state.
provider "cloudflare" {}
