# Cvicenie: zivotny cyklus terraform_data zdroja bez akehokolvek providera.
# terraform_data nevytvara ziadny externy objekt - existuje iba v Terraform state,
# takze init/plan prejde aj v GitLab CI runneri bez kubeconfigu a bez pristupu
# do klastra. Stav je lokalny v pracovnom adresari runnera.

terraform {
  required_version = ">= 1.5.0"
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