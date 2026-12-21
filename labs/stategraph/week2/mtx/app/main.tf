terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}

data "terraform_remote_state" "network" {
  backend = "local"
  config = {
    path = "../network/terraform.tfstate"
  }
}

resource "random_pet" "app" {
  prefix = "app"
  length = 2
}

resource "terraform_data" "app_config" {
  input = {
    network_id = data.terraform_remote_state.network.outputs.network_id
    app_id     = random_pet.app.id
  }
}

output "app_id" {
  value = random_pet.app.id
}

output "network_id_from_remote" {
  value = data.terraform_remote_state.network.outputs.network_id
}
