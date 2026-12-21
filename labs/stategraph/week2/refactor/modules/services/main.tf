variable "prefix" {
  type = string
}

variable "length" {
  type = number
}

variable "release" {
  type = string
}

resource "random_pet" "primary" {
  prefix = var.prefix
  length = var.length
}

resource "terraform_data" "release" {
  input = var.release
}

output "pet_id" {
  value = random_pet.primary.id
}
