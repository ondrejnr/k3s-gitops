# Cvicenie: zivotny cyklus terraform_data zdroja s vlastnym lokalnym stavom.
# terraform_data nevytvara ziadny externy objekt - existuje iba v Terraform state.
# State je ulozeny lokalne (pre Stategraph).

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.30"
    }
  }
}

provider "kubernetes" {
  config_path    = "~/.kube/config"
  config_context = "k3s-lab"
}

resource "terraform_data" "cvicenie" {
  input = {
    nazov      = "moje-prve-cvicenie"
    prostredie = "test"
    verzia     = 1
  }
}

output "udaje_cvicenia" {
  value       = terraform_data.cvicenie.output
  description = "Hodnoty ulozene v Terraform state"
}