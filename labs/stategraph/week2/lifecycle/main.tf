terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}

resource "random_pet" "trigger" {
  prefix = "trigger2"
  length = 1
}

resource "terraform_data" "primary" {
  input            = "primary-v1"
  triggers_replace = [random_pet.trigger.id]
}

resource "terraform_data" "dependent" {
  input = "dependent"

  lifecycle {
    replace_triggered_by = [terraform_data.primary]
  }
}

removed {
  from = terraform_data.temporary

  lifecycle {
    destroy = false
  }
}
