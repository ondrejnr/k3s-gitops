terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}

# Phase 1 of the Cafe Lab: the "network" state only owns a random name and a
# small config record. Everything else in the lab reads this state through
# terraform_remote_state, so the two workspaces stay separate.
resource "random_pet" "network" {
  prefix = "cafe-net"
  length = 2
}

resource "terraform_data" "network_config" {
  input = {
    network_id = random_pet.network.id
  }
}

output "network_id" {
  value = random_pet.network.id
}

output "network_config" {
  value = terraform_data.network_config.output
}
