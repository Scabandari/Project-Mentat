variable "project_id" {
  type        = string
  description = "GCP project ID"
}

variable "region" {
  type        = string
  description = "Region for Cloud Run and Artifact Registry (must support Cloud Run domain mappings)"
}

variable "domain" {
  type        = string
  description = "Custom domain mapped to the service (CNAME to ghs.googlehosted.com at the DNS host)"
}

variable "image_tag" {
  type        = string
  description = "Image tag to deploy (git SHA; set by the Makefile)"
}

variable "api_upstream_host" {
  type        = string
  description = "Hostname of the home-server ngrok router (NGROK_PERMANENT_DOMAIN), without scheme or path"

  validation {
    condition     = can(regex("^[A-Za-z0-9.-]+$", var.api_upstream_host))
    error_message = "api_upstream_host must be a bare hostname, e.g. example.ngrok.app (no https://, no path)."
  }
}

variable "gate_secret" {
  type        = string
  description = "Shared secret sent as X-Mentat-Gate; must match MENTAT_GATE_SECRET on the home server"
  sensitive   = true

  validation {
    condition     = length(var.gate_secret) >= 32
    error_message = "gate_secret must be at least 32 characters (openssl rand -hex 32)."
  }
}

variable "htpasswd" {
  type        = string
  description = "Basic-auth line for nginx, e.g. ryan:$apr1$... (make cloud-password)"
  sensitive   = true

  validation {
    condition     = can(regex("^[^:]+:.+$", var.htpasswd))
    error_message = "htpasswd must look like user:hash (make cloud-password)."
  }
}
