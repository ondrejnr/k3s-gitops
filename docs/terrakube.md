# Terrakube (retired)

Terrakube was removed from the cluster on 2026-12-15.

Both Terraform workspaces were verified before removal:

- `lab-gitops`: state serial 4, no managed resources. Restored the raw
  `terraform.tfstate` from the verified local 2026-12-15 07:00 UTC archive.
- `cvicenie-lifecycle`: empty state after restoring the soft-deleted workspace.

Terraform now runs from **Gitea Actions** with the `local` backend on the
Gitea Actions runner PVC (`/data/terraform/*.tfstate`). See
[terraform.md](terraform.md) for the current workflow.

No Terrakube services, UI, API, registry, Dex, PostgreSQL, MinIO or Valkey are
running anymore. The old Terrakube namespaces and manifests were removed from
GitOps. The former UI port `30443` redirects to [Terraform in Gitea Actions](https://192.168.93.10/terraform).
This is a bookmark only; ports 30444 and 30445 remain closed.
