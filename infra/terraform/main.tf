# Terraform pre lab: spravuje iba objekty MIMO Kubernetes klastra.
# Vsetko v klastri (aplikacie, HelmRelease, namespaces) spravuje vyhradne Flux
# z clusters/ - Terraform tu nesmie vytvarat ani menit ziadne in-cluster objekty.
#
# Po vyradeni Gitea a odchode z Terrakube tu momentalne nie su ziadne externe
# objekty. GitLab sa nespravuje Terraformom. Ak pribudne externy objekt (napr.
# GitLab skupina alebo projekt), pouzi oficialny provider gitlabhq/gitlab s
# tokenom z CI premennej a lock subor vygeneruj cez `terraform init`.
#
# Terraform bezi v Stategraph GitLab CI runneri, preto tu nesmie byt ziadna
# zavislost na ~/.kube/config ani na kontexte lokalneho operatora.

terraform {
  required_version = ">= 1.5.0"
}