terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}

resource "random_pet" "demo" {
  prefix = "lab-demo"
  length = 2
}

output "demo_pet" {
  value = random_pet.demo.id
}
