terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.9.1"
    }
  }
}

variable "pet_length" {
  type    = number
  default = 2
}

resource "random_pet" "lab" {
  prefix = "lab"
  length = var.pet_length
}

output "lab_pet" {
  value = random_pet.lab.id
}
