# Terraform pre lab: spravuje veci MIMO klastra (Gitea).
# Aplikacie v klastri spravuje Flux - tu sa nic z klastra nemeni.
# State je na lokalnom PVC runnera, nie v repozitari.

terraform {
  # State lives on the Gitea Actions runner PVC (/data). Terrakube is retired.
  backend "local" {
    path = "/data/terraform/lab-gitops.tfstate"
  }

  required_providers {
    gitea = {
      source  = "lerentis/gitea"
      version = "~> 0.16"
    }
  }
}

provider "gitea" {
  base_url = "https://192.168.93.10/git"
  token    = var.gitea_token
}

# Token sa NIKDY nepise do kodu - ide z TF_VAR_gitea_token.
variable "gitea_token" {
  type        = string
  sensitive   = true
  description = "Gitea API token, ktorym Terraform vytvara repozitare"
}
