output "names" {
  description = "Each copy's name, for the looks."
  value       = { for cloud, record in cloudflare_dns_record.copy : cloud => record.name }
}
