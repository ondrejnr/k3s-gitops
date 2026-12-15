# Terrakube (retired)

Terrakube was removed from the cluster on 2026-12-15.

Both Terraform workspaces were verified before removal:

- `lab-gitops`: state serial 4, no managed resources.
- `cvicenie-lifecycle`: empty state after restoring the soft-deleted workspace.

Terraform now runs from **Gitea Actions** with the `local` backend on the
Gitea Actions runner PVC (`/data/terraform/*.tfstate`). See
[terraform.md](terraform.md) for the current workflow.

No Terrakube services, UI, API, registry, Dex, PostgreSQL, MinIO or Valkey are
running anymore. The old Terrakube namespaces and manifests were removed from
GitOps.
