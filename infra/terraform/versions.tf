terraform {
  required_version = ">= 1.5.0"

  # Own state prefix: never share it with another stack (e.g. smart-build-ai's reports-client).
  # Auth: Application Default Credentials (`gcloud auth application-default login`).
  backend "gcs" {
    bucket = "sbai-398819-terraform-state"
    prefix = "project-mentat"
  }

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
