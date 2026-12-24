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

# Phase 1 applies this file with -var=lab_revision=v1; Phase 3 changes the
# default to v2 and applies again. The revision drives both the app record and
# the generated menu file, so the diff is visible in plans and in TerraViz.
variable "lab_revision" {
  type    = string
  default = "v2"
}

data "terraform_remote_state" "network" {
  backend = "local"
  config = {
    path = "../cafe-network/terraform.tfstate"
  }
}

resource "random_pet" "app" {
  prefix = "cafe-app"
  length = 2
}

resource "terraform_data" "release" {
  input = {
    app_id     = random_pet.app.id
    network_id = data.terraform_remote_state.network.outputs.network_id
    revision   = var.lab_revision
  }
  triggers_replace = [data.terraform_remote_state.network.outputs.network_id]
}

resource "local_file" "menu" {
  filename        = "${path.module}/menu.txt"
  content         = "Cafe Lab menu\nrevision: ${var.lab_revision}\napp: ${random_pet.app.id}\nnetwork: ${data.terraform_remote_state.network.outputs.network_id}\n"
  file_permission = "0644"
}

output "app_id" {
  value = random_pet.app.id
}

output "network_id_from_remote" {
  value = data.terraform_remote_state.network.outputs.network_id
}

output "menu_revision" {
  value = var.lab_revision
}
