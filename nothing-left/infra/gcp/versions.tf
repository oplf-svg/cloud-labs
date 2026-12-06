terraform {
  required_version = ">= 1.17.0, < 2.0.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }

  # The bucket comes from the script that runs Terraform, and so does the prefix: the night destroys the state it found.
  backend "gcs" {
    prefix = "cloud-labs/nothing-left"
  }
}

provider "google" {
  project = var.project_id
  region  = "europe-west2"

  default_labels = {
    managed-by = "terraform"
    stack      = "nothing-left"
  }
}
