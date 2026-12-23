terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
    local = {
      source  = "hashicorp/local"
      version = "2.5.2"
    }
  }
}

variable "lab_revision" {
  type    = string
  default = "v1"
}

resource "random_pet" "network" {
  prefix = "lab-network"
  length = 2
}

resource "random_pet" "app" {
  prefix = "lab-app"
  length = 2
}

resource "terraform_data" "app_config" {
  input = {
    network_id = random_pet.network.id
    app_id     = random_pet.app.id
    revision   = var.lab_revision
  }
}

resource "local_file" "managed" {
  filename        = "${path.module}/managed.txt"
  content         = "Managed by Oxid/Stategraph sandbox: ${var.lab_revision}\n"
  file_permission = "0644"
}

output "sandbox_inventory" {
  value = {
    network = random_pet.network.id
    app     = random_pet.app.id
    config  = terraform_data.app_config.output
  }
}
