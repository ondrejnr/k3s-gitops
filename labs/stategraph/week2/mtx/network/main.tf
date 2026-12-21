terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}

resource "random_pet" "network" {
  prefix = "net"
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
