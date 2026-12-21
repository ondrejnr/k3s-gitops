terraform {
  required_providers {
    local = {
      source  = "hashicorp/local"
      version = "2.5.3"
    }
  }
}

resource "local_file" "managed" {
  filename = "${path.module}/managed-drift.txt"
  content  = "managed by oxid v1\n"
}

output "managed_file" {
  value = local_file.managed.filename
}
