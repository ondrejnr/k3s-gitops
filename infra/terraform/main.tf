# Terraform pre lab: spravuje veci MIMO klastra (Gitea).
# Aplikacie v klastri spravuje Flux - tu sa nic z klastra nemeni.
#
# State je v Terrakube, nie v repozitari.

terraform {
  cloud {
    hostname     = "192.168.93.10:30444"
    organization = "testnr"
    workspaces {
      name = "lab-gitops"
    }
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

variable "repo_name" {
  type        = string
  default     = "terraform-demo"
  description = "Nazov repozitara, ktory Terraform spravuje"
}

# Jeden realny objekt: repozitar v organizacii ondrej-group.
resource "gitea_repository" "demo" {
  username                    = "ondrej-group"
  name                        = var.repo_name
  description                 = "Repozitar vytvoreny Terraformom (GitOps demo)"
  private                     = true
  auto_init                   = true
  has_issues                  = true
  has_wiki                    = true
  ignore_whitespace_conflicts = false
  allow_manual_merge          = false
  autodetect_manual_merge     = false
}

output "repo_url" {
  value       = gitea_repository.demo.html_url
  description = "Odkaz na repozitar v Gitei"
}
# Druhy objekt - ukazka, ze pridanim resource pribudne dalsi objekt.
# Vznikol v CI (workflow terraform -> Run workflow).
resource "gitea_repository" "second" {
  username                    = "ondrej-group"
  name                        = "terraform-demo-2"
  description                 = "Druhy repozitar, vytvoreny z Gitea Actions"
  private                     = true
  auto_init                   = true
  has_issues                  = true
  has_wiki                    = true
  ignore_whitespace_conflicts = false
  allow_manual_merge          = false
  autodetect_manual_merge     = false
}

output "second_repo_url" {
  value       = gitea_repository.second.html_url
  description = "Odkaz na druhy repozitar v Gitei"
}
