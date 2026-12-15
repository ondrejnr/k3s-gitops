# Cvicenie: zivotny cyklus terraform_data zdroja vo vlastnom Terrakube workspace.
# terraform_data nevytvara ziadny externy objekt - existuje iba v Terraform state.
# Aplikacie v klastri spravuje Flux; tento adresar spravuje vyhradne Terrakube.

terraform {
  # State lives on the Gitea Actions runner PVC (/data). Terrakube is retired.
  backend "local" {
    path = "/data/terraform/cvicenie-lifecycle.tfstate"
  }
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
