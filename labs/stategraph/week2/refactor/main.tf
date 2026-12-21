terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}

module "services" {
  source = "./modules/services"

  prefix  = "legacy"
  length  = 2
  release = "v2"
}

moved {
  from = random_pet.old
  to   = module.services.random_pet.primary
}

moved {
  from = terraform_data.release
  to   = module.services.terraform_data.release
}

output "old_id" {
  value = module.services.pet_id
}
