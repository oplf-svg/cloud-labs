# Its name has to be unique in all of Google. Random, so that it says nothing about the project.
resource "random_id" "nothing_left" {
  byte_length = 6
}

# An empty bucket. It costs nothing while nothing is in it, and it is there only to be destroyed by the night.
resource "google_storage_bucket" "nothing_left" {
  name     = "cloud-labs-nothing-left-${random_id.nothing_left.hex}"
  location = "europe-west2"

  # The night may only delete what is empty: nothing is ever written into it.
  force_destroy = false

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  # Nothing deleted is kept and paid for.
  soft_delete_policy {
    retention_duration_seconds = 0
  }
}
