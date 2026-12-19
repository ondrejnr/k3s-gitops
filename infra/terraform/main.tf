# Terraform pre lab: spravuje K3s prostriedky cez Kubernetes provider.
# State je ulozeny lokalne (pre Stategraph) alebo v S3/MinIO ak nakonfigurovane.

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.30"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.10"
    }
  }

  # Lokalny backend pre Stategraph (state v .terraform/terraform.tfstate)
  # Pre zdielany stav pouzi S3/MinIO backend:
  # backend "s3" {
  #   endpoint = "http://minio:9000"
  #   bucket   = "terraform-state"
  #   key      = "lab-gitops/terraform.tfstate"
  #   region   = "us-east-1"
  # }
}

provider "kubernetes" {
  config_path    = "~/.kube/config"
  config_context = "k3s-lab"
}

provider "helm" {
  kubernetes {
    config_path    = "~/.kube/config"
    config_context = "k3s-lab"
  }
}

# Priklad: Kubernetes namespace
resource "kubernetes_namespace" "apps" {
  metadata {
    name = "apps"
  }
}

# Priklad: Helm release pre nginx
resource "helm_release" "nginx" {
  name       = "nginx"
  repository = "https://charts.bitnami.com/bitnami"
  chart      = "nginx"
  namespace  = "apps"
  version    = "15.0.0"
}