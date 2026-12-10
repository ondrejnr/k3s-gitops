# Terraform

Terraform manages what Flux cannot: objects **outside** the Kubernetes cluster. Flux stays the only applier inside it, so the two never fight over the same object.

| What | Who |
| --- | --- |
| Applications, HelmReleases and CRs in the cluster | Flux, from `clusters/` |
| Gitea repositories and their settings | Terraform, from `infra/terraform/` |
| Host settings (sysctl, systemd, SELinux) | cloud-init and the scripts in `scripts/` |
| Terraform state | Terrakube, organization `testnr` |

## Layout

```
infra/terraform/main.tf            # cloud block, Gitea provider, one resource per object
infra/terraform/.terraform.lock.hcl # pinned provider versions, committed on purpose
.gitea/workflows/terraform.yml      # backend-free validation on pull requests
```

## Terrakube settings

- The single Terrakube UI is at `https://192.168.93.10:30443`, with the API at `192.168.93.10:30444` and Authentik sign-in.
- Organization `testnr` has separate workspaces `lab-gitops` (Gitea), `lab-gcp-iam` (GCP IAM), and `lab-ucenie` (learning exercise). Sharing a state between configurations would cause each to plan destruction of the other's resources.
- The Gitea and GCP workspaces use **local execution**: Terraform runs on the operator's machine with local provider credentials, while state and locking are in Terrakube. This preserves the former local-execution workflow without uploading long-lived provider credentials. The learning workspace uses the Terrakube executor.
- The Gitea and GCP states were reconstructed from live resources, not recovered from HCP; their state lineages differ from the reconstruction files. Review each plan before applying, and do not operate the old HCP workspaces in parallel.
- The state never touches this repository; [.gitignore](../.gitignore) keeps `.terraform/`, `tfplan` and any local state out of Git.

## Tokens

| Credential | Purpose |
| --- | --- |
| Terrakube CLI token | Authenticates Terraform to the Terrakube state API |
| `TF_VAR_gitea_token` | Gitea token used locally by the Gitea provider |
| Google Application Default Credentials | Authorize local GCP IAM plans and applies |

The old HCP Actions token is no longer used. Provider credentials are not stored
in Terraform configuration or passed to the Terrakube executor.

## The workflow

`.gitea/workflows/terraform.yml`:

- Pull requests validate both configurations without connecting to a state backend.
- The previous HCP plan and manual apply are disabled. Plans and applies for
  Gitea and GCP run locally against their respective Terrakube states.

The job downloads the Terraform binary because the runner image does not ship one.

## Run it locally

```powershell
terraform login 192.168.93.10:30444 # Authentik sign-in; stores a Terrakube CLI token
$env:TF_VAR_gitea_token = (Get-Content "$env:USERPROFILE\Documents\K3sLab\secrets\terraform-gitea-token.txt" -Raw).Trim()
cd infra\terraform
terraform init
terraform plan
```

## Objects

Two private repositories in the `ondrej-group` organization: `terraform-demo` and `terraform-demo-2`. `terraform destroy` removes both. Provider v0.16 does not refresh several repository settings but sends them when updating a repository. Check the live Gitea settings as well as the plan before applying updates.

## Gotchas

- The Gitea provider verifies TLS. Local operators must trust the lab CA or set
  `SSL_CERT_FILE` to `clusters/k3s-lab/authentik-ca.crt`; the Terrakube
  executor includes the lab CA in its trust bundle.
- One workspace per module. Sharing a workspace makes one module plan the destruction of the other module's objects.
- Terraform must not manage anything that Flux reconciles from `clusters/`. Add new external objects to `infra/terraform/main.tf` instead of a Kustomization.
- `gitea_org` and `gitea_team` **do not work with Gitea 28** and provider v0.16.0: the provider reads an organization through `/organizations/{id}` and `/admin/orgs/{name}`, and Gitea 28 answers both with 404, so `terraform plan` reports `gitea_org.lab has been deleted` and wants to create a duplicate. `gitea_team` additionally shows a permanent diff on `permission` (`"none" -> "write"`) because Gitea reports the unit map instead of the old field. Repositories are unaffected. Create organizations and teams in the Gitea UI until the provider catches up.
