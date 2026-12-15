# Terraform

Terraform manages what Flux cannot: objects **outside** the Kubernetes cluster. Flux stays the only applier inside it, so the two never fight over the same object.

| What | Who |
| --- | --- |
| Applications, HelmReleases and CRs in the cluster | Flux, from `clusters/` |
| Gitea repositories and their settings | Terraform, from `infra/terraform/` |
| Host settings (sysctl, systemd, SELinux) | cloud-init and the scripts in `scripts/` |
| Terraform state | Local backend on the Gitea Actions runner PVC (`/data/terraform/*.tfstate`) |

## Layout

```
infra/terraform/main.tf            # local backend and Gitea provider
infra/terraform-cvicenie/main.tf   # isolated terraform_data exercise
infra/terraform/cluster.tf         # external Gitea resources, when declared
infra/terraform/.terraform.lock.hcl # pinned provider versions, committed on purpose
.gitea/workflows/terraform.yml      # backend-free validation on pull requests
```

## Gitea Actions settings

- Open [Terraform](https://192.168.93.10/terraform) and sign in to Gitea. The old
  `https://192.168.93.10:30443/` bookmark redirects here on the lab network.
  This opens Gitea Actions, not the retired Terrakube API or state browser.
- Pull requests validate both configurations without contacting a backend.
- Select **Run workflow** on `main`, choose `lab-gitops` or `cvicenie-lifecycle`,
  and leave `apply` at `false` for a plan. Only set `apply = true` for an
  intentional change; that run creates a fresh plan and applies it if needed.
- The runner and DinD share only the `terraform` subdirectory of the runner
  PVC with Terraform jobs. The local backends use `/data/terraform/lab-gitops.tfstate`
  and `/data/terraform/cvicenie-lifecycle.tfstate`. The latter is created on
  first exercise apply. Validation does not request the state mount.
- The state never touches this repository; [.gitignore](../.gitignore) keeps `.terraform/`, `tfplan` and any local state out of Git.

## Tokens

| Credential | Purpose |
| --- | --- |
| `GITEA_TOKEN` | Gitea Actions secret used as `TF_VAR_gitea_token` for the Gitea provider |

The provider bot is a restricted Gitea account. It cannot create new organization
repositories, so new resources require separately provisioning access. Rotate
the token in Gitea and update the Actions secret when needed.

## The workflow

`.gitea/workflows/terraform.yml`:

- Pull requests validate the Gitea and exercise configurations without connecting to a state backend.
- Daily drift detection runs `terraform plan` for `lab-gitops`. Changes fail
  the scheduled check without applying them. Manual plans report changes
  without treating exit code 2 as a Terraform error.
- Both plans and applies stop if the restored `lab-gitops` state is missing.
  Verify the PVC and DinD mount before retrying; do not create an empty file.
- State is stored on the runner PVC; keep the runner pod and its `data-runner-gitea-actions-runner-0` PVC intact.

The job downloads the Terraform binary because the runner image does not ship one.

## Objects

No Gitea repositories are currently managed by Terraform. The test repositories `terraform-demo` and `terraform-demo-2` were removed on 2026-12-13; `ondrej-group/k3s-gitops` remains outside Terraform management. Declare any future external Gitea resources in `infra/terraform/cluster.tf`. Provider v0.16 does not refresh several repository settings but sends them when updating a repository. Check the live Gitea settings as well as the plan before applying updates.

## Gotchas

- The Gitea provider verifies TLS. Local operators must trust the lab CA in
  their system trust store; the Actions jobs trust the lab CA through the runner configuration.
- One state file per module. Sharing a state file makes one module plan the destruction of the other module's objects.
- Terraform must not manage anything that Flux reconciles from `clusters/`. Add new external objects to `infra/terraform/main.tf` instead of a Kustomization.
- `gitea_org` and `gitea_team` **do not work with Gitea 28** and provider v0.16.0: the provider reads an organization through `/organizations/{id}` and `/admin/orgs/{name}`, and Gitea 28 answers both with 404, so `terraform plan` reports `gitea_org.lab has been deleted` and wants to create a duplicate. `gitea_team` additionally shows a permanent diff on `permission` (`"none" -> "write"`) because Gitea reports the unit map instead of the old field. Repositories are unaffected. Create organizations and teams in the Gitea UI until the provider catches up.
