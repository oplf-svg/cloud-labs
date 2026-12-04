# GitHub's webhook and the site need it. Cloud Run's address with a random part, not the one with the project's number.
output "address" {
  description = "The receiver's address, once there is a service."
  value       = one([for service in google_cloud_run_v2_service.receiver : service.uri])
}
