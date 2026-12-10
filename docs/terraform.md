# Terraform

Terraform manages what Flux cannot: objects **outside** the Kubernetes cluster. Flux stays the only applier inside it, so the two never fight over the same object.

| What | Who |
| --- | --- |
| Applications, HelmReleases and CRs in the cluster | Flux, from `clusters/` |
| Gitea repositories and their settings | Terraform, from `infra/terraform/` |
| Host settings (sysctl, systemd, SELinux) | cloud-init and the scripts in `scripts/` |
| Terraform state | HCP Terraform, organization `testnr` |

## Layout

```
infra/terraform/main.tf            # cloud block, Gitea provider, one resource per object
infra/terraform/.terraform.lock.hcl # pinned provider versions, committed on purpose
.gitea/workflows/terraform.yml      # plan on pull request, apply on a manual run
```

## HCP Terraform settings

- Organization `testnr`, workspace **`lab-gitops`**. The learning exercises use a separate workspace `lab-ucenie`: two modules in one workspace would destroy each other's objects.
- **Execution mode `local`.** The HCP runners cannot reach `192.168.93.10`, so `plan` and `apply` run in the Gitea runner and only the state is stored on HCP. A fresh workspace defaults to `remote` and fails with `dial tcp 192.168.93.10:443: connect: network is unreachable`.
- The state never touches this repository; [.gitignore](../.gitignore) keeps `.terraform/`, `tfplan` and any local state out of Git.

## Tokens

| Secret | Purpose |
| --- | --- |
| `TF_API_TOKEN` | HCP Terraform token, lets the workflow read and write the state |
| `TF_GITEA_TOKEN` | Gitea token that creates the repositories |

Both live as repository Actions secrets. Gitea rejects secret names that start with `GITEA_` or `GITHUB_`, which is why the second one is not called `GITEA_TF_TOKEN`. The provider token is passed as the `TF_VAR_gitea_token` variable, never written into the configuration.

## The workflow

`.gitea/workflows/terraform.yml`:

- During the Terrakube migration, pull requests validate both configurations
  without connecting to a state backend.
- The previous HCP plan and manual apply are disabled to prevent concurrent
  management when HCP becomes available again. Do not apply either configuration
  until the replacement state and executor have been verified.

The job downloads the Terraform binary because the runner image does not ship one.

## Run it locally

```powershell
terraform login                     # once: stores the token in %APPDATA%\terraform.d
$env:TF_VAR_gitea_token = (Get-Content "$env:USERPROFILE\Documents\K3sLab\secrets\terraform-gitea-token.txt" -Raw).Trim()
cd infra\terraform
terraform init
terraform plan
```

## Objects

Two private repositories in the `ondrej-group` organization: `terraform-demo` (created locally) and `terraform-demo-2` (created by the workflow). `terraform destroy` removes both; the workflow only ever adds or changes.

## Gotchas

- The lab certificate is self-signed, so the provider uses `insecure = true`. A real environment would pass a CA instead.
- One workspace per module. Sharing a workspace makes one module plan the destruction of the other module's objects.
- Terraform must not manage anything that Flux reconciles from `clusters/`. Add new external objects to `infra/terraform/main.tf` instead of a Kustomization.
- `gitea_org` and `gitea_team` **do not work with Gitea 28** and provider v0.16.0: the provider reads an organization through `/organizations/{id}` and `/admin/orgs/{name}`, and Gitea 28 answers both with 404, so `terraform plan` reports `gitea_org.lab has been deleted` and wants to create a duplicate. `gitea_team` additionally shows a permanent diff on `permission` (`"none" -> "write"`) because Gitea reports the unit map instead of the old field. Repositories are unaffected. Create organizations and teams in the Gitea UI until the provider catches up.
