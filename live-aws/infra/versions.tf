terraform {
  required_version = ">= 1.17.0, < 2.0.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.73"
    }
  }

  # The name of the bucket comes from the deploy script. Not cloud-labs/: the night reaches that one.
  backend "s3" {
    key          = "cloud-labs-live/live-aws/terraform.tfstate"
    region       = "eu-west-2"
    encrypt      = true
    use_lockfile = true
  }
}

# Every resource carries stack = live-aws, which the budget counts once the owner has turned the tag on for costs.
provider "aws" {
  region              = "eu-west-2"
  allowed_account_ids = [var.account_id]

  default_tags {
    tags = {
      managed-by = "terraform"
      stack      = "live-aws"
    }
  }
}
