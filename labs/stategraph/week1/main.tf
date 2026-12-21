terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}

resource "random_pet" "core" {
  prefix = "core"
  length = 2
}

# Renamed safely with a moved block during Week 2 preparation.
moved {
  from = random_pet.db
  to   = random_pet.database
}

resource "random_pet" "database" {
  prefix = "db"
  length = 2
}

resource "random_pet" "app" {
  prefix = "app"
  length = 3
}

resource "random_pet" "cache" {
  prefix = "cache"
  length = 2
}

resource "random_pet" "queue" {
  prefix = "queue"
  length = 2
}

resource "terraform_data" "release" {
  input            = "v2"
  triggers_replace = [random_pet.core.id]
}

resource "terraform_data" "config" {
  input = {
    core = random_pet.core.id
    app  = random_pet.app.id
  }
}

output "core_id" {
  value = random_pet.core.id
}
