# Terraform pre lab: spravuje veci MIMO klastra (Gitea).
# Aplikacie v klastri spravuje Flux - tu sa nic z klastra nemeni.
#
# Prihlasenie na HCP Terraform (web) je ulozene v %APPDATA%\terraform.d\credentials.tfrc.json.
# State je na webe, nie na disku.

terraform {
  cloud {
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
  # Lab ma self-signed certifikat, preto insecure. V produkcii by tu bolo CA.
  insecure = true
}

# Token sa NIKDY nepise do kodu - ide z TF_VAR_gitea_token (lokalne)
# alebo z Actions secretu GITEA_TF_TOKEN (v CI).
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
  username    = "ondrej-group"
  name        = var.repo_name
  description = "Repozitar vytvoreny Terraformom (GitOps demo)"
  private     = true
  auto_init   = true
  has_issues  = true
  has_wiki    = false
}

output "repo_url" {
  value       = gitea_repository.demo.html_url
  description = "Odkaz na repozitar v Gitei"
}
# Druhy objekt - ukazka, ze pridanim resource pribudne dalsi objekt.
# Vznikol v CI (workflow terraform -> Run workflow).
resource "gitea_repository" "second" {
  username    = "ondrej-group"
  name        = "terraform-demo-2"
  description = "Druhy repozitar, vytvoreny z Gitea Actions"
  private     = true
  auto_init   = true
  has_issues  = false
  has_wiki    = false
}
# Organizacia a tim - ukazka zavislosti: tim potrebuje organizaciu,
# Terraform to z poradia zapisania vyriesi sam (gitea_org.lab.name).
resource "gitea_org" "lab" {
  name        = "terraform-lab"
  description = "Organizacia vytvorena Terraformom"
  visibility  = "private"
}

resource "gitea_team" "devs" {
  organisation             = gitea_org.lab.name
  name                     = "devs"
  description              = "Vyvojari, ktori mozu zapisovat do repozitarov"
  permission               = "write"
  can_create_repos         = true
  include_all_repositories = true
}
