terraform {
  required_version = ">= 1.17.0, < 2.0.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
  }

  # The bucket comes from the deploy script. Not cloud-labs/: the night reaches that one. Only the live feed's account may write
  # under cloud-labs-live-gcp/ (bootstrap/gcp).
  backend "gcs" {
    prefix = "cloud-labs-live-gcp/live-gcp"
  }
}

provider "google" {
  project = var.project_id
  region  = "europe-west2"

  default_labels = {
    managed-by = "terraform"
    stack      = "live-gcp"
  }
}
