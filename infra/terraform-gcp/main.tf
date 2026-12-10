terraform {
  cloud {
    hostname     = "192.168.93.10:30444"
    organization = "testnr"
    workspaces {
      name = "lab-gcp-iam"
    }
  }

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = "tough-cider-288916"
}

resource "google_storage_bucket_iam_member" "cnpg_backup_bucket_viewer" {
  bucket = "k3s-lab-backups-907165679331"
  role   = "roles/storage.bucketViewer"
  member = "serviceAccount:cnpg-backup-writer@tough-cider-288916.iam.gserviceaccount.com"
}

output "backup_bucket_name" {
  description = "Bucket whose backup viewer membership is managed by this workspace."
  value       = basename(google_storage_bucket_iam_member.cnpg_backup_bucket_viewer.bucket)
}
