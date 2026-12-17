locals {
  service_name = "mentat-web"
  image        = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}/${local.service_name}:${var.image_tag}"
}

# Docker images for the Cloud Run frontend. Old images are cleaned up so storage stays ~free.
resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = "mentat-images"
  description   = "Project Mentat frontend images"
  format        = "DOCKER"

  cleanup_policy_dry_run = false

  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 5
    }
  }

  cleanup_policies {
    id     = "delete-old"
    action = "DELETE"
    condition {
      older_than = "2592000s" # 30 days
    }
  }
}

# Frontend: nginx serving the SPA behind basic auth and proxying /api to the home server
# through the shared ngrok router (/mentat/ -> Mentat's gate on :8081).
resource "google_cloud_run_v2_service" "web" {
  name     = local.service_name
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    scaling {
      min_instance_count = 0 # nothing runs (or bills) when idle
      max_instance_count = 1 # single user; caps the worst-case bill
    }

    containers {
      image = local.image

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "256Mi"
        }
        # Request-based billing: CPU is only allocated (and billed) while handling requests
        cpu_idle = true
      }

      env {
        name  = "API_UPSTREAM_HOST"
        value = var.api_upstream_host
      }
      env {
        name  = "MENTAT_GATE_SECRET"
        value = var.gate_secret
      }
      env {
        name  = "HTPASSWD"
        value = var.htpasswd
      }
    }
  }
}

# Public invoker, like ReportNote: access control is nginx basic auth inside the container.
resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  project  = var.project_id
  location = google_cloud_run_v2_service.web.location
  name     = google_cloud_run_v2_service.web.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_domain_mapping" "web" {
  location = var.region
  name     = var.domain

  metadata {
    namespace = var.project_id
  }

  spec {
    route_name = google_cloud_run_v2_service.web.name
  }
}
