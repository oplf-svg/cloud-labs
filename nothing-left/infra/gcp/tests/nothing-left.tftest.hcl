# Against a stand-in for Google. Nothing real is called.
mock_provider "google" {}

variables {
  project_id = "example-project-1"
}

# Applied against the stand-in, so that the random part of the name is known.
run "is_one_empty_bucket_in_london" {

  assert {
    condition     = google_storage_bucket.nothing_left.force_destroy == false && google_storage_bucket.nothing_left.location == "europe-west2"
    error_message = "The night may delete an empty bucket only, in London."
  }

  assert {
    condition     = can(regex("^cloud-labs-nothing-left-[0-9a-f]{12}$", google_storage_bucket.nothing_left.name)) && !strcontains(google_storage_bucket.nothing_left.name, var.project_id)
    error_message = "The name says what it is for, and nothing about the project."
  }
}

run "is_not_public_and_keeps_nothing_deleted" {
  command = plan

  assert {
    condition     = google_storage_bucket.nothing_left.public_access_prevention == "enforced" && google_storage_bucket.nothing_left.uniform_bucket_level_access
    error_message = "Nobody outside may read or write it."
  }

  assert {
    condition     = google_storage_bucket.nothing_left.soft_delete_policy[0].retention_duration_seconds == 0
    error_message = "What is deleted is not kept, so nothing is paid for."
  }
}
