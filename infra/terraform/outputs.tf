output "url" {
  description = "Custom domain URL"
  value       = "https://${var.domain}"
}

output "run_app_url" {
  description = "Default Cloud Run URL (works before DNS/cert are ready)"
  value       = google_cloud_run_v2_service.web.uri
}

output "image_tag" {
  description = "Image tag currently deployed (used by the Makefile for infra-only plans)"
  value       = var.image_tag
}

output "dns_records" {
  description = "DNS record(s) to create at the DNS host (Porkbun) for the domain mapping"
  value       = [
    for r in try(google_cloud_run_domain_mapping.web.status[0].resource_records, []) :
    "${r.type} ${r.name} -> ${r.rrdata}"
  ]
}
