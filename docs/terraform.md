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
- `lab-gitops` runs remotely in the Terrakube executor from the `main` branch.
  `lab-gcp-iam` still runs locally until its isolated GCP identity is ready.
  The learning workspace also uses the Terrakube executor.
- The Gitea and GCP states were reconstructed from live resources, not recovered from HCP; their state lineages differ from the reconstruction files. Review each plan before applying, and do not operate the old HCP workspaces in parallel.
- The state never touches this repository; [.gitignore](../.gitignore) keeps `.terraform/`, `tfplan` and any local state out of Git.

## Tokens

| Credential | Purpose |
| --- | --- |
| Terrakube CLI token | Authenticates Terraform CLI to the Terrakube API |
| `terrakube-source` | Read-only access to the private GitOps source repository |
| `TF_VAR_gitea_token` | Sensitive workspace variable for `terrakube-gitea`, which administers only the two managed repositories |
| Google Application Default Credentials | Authorize local GCP IAM plans and applies |

The source connection uses HTTPS with Gitea's token-as-user authentication,
through Terrakube's GitHub OAuth-compatible VCS mode; it is not a GitHub
connection. It does not configure Gitea webhooks. The source and provider bots
are separate, restricted accounts. They cannot create new organization
repositories, so new resources require separately provisioning access.

Terrakube masks sensitive variables in its API and UI, but stores workspace and
VCS credentials in its database. Treat the database and its backups as
credential-bearing data, restrict access, and rotate the bot tokens.
The old HCP Actions token is no longer used.

## The workflow

`.gitea/workflows/terraform.yml`:

- Pull requests validate both configurations without connecting to a state backend.
- The previous HCP plan and manual apply are disabled.
- For Gitea, open `lab-gitops` in Terrakube and select **Run now**. Choose
  **Plan** for a review-only run, or the default **Plan and apply (approval)**
  to plan, approve as `labops-sso-admins`, and apply. A no-change plan skips
  the approval and apply steps. Apply is restricted to `main`.
- The built-in **Plan and apply** and **Destroy** templates also require
  approval; destroy first creates a destroy plan. Templates are shared by the
  `testnr` organization, and organization administrators can edit them.
- GCP plans and applies currently run locally against their Terrakube state.

The job downloads the Terraform binary because the runner image does not ship one.

## Run GCP locally

```powershell
terraform login 192.168.93.10:30444 # Authentik sign-in; stores a Terrakube CLI token
cd infra\terraform-gcp
terraform init
terraform plan
```

## Objects

Two private repositories in the `ondrej-group` organization: `terraform-demo` and `terraform-demo-2`. `terraform destroy` removes both. Provider v0.16 does not refresh several repository settings but sends them when updating a repository. Check the live Gitea settings as well as the plan before applying updates.

## Gotchas

- The Gitea provider verifies TLS. Local operators must trust the lab CA in
  their system trust store; the Terrakube executor includes it in its trust
  bundle.
- One workspace per module. Sharing a workspace makes one module plan the destruction of the other module's objects.
- Terraform must not manage anything that Flux reconciles from `clusters/`. Add new external objects to `infra/terraform/main.tf` instead of a Kustomization.
- `gitea_org` and `gitea_team` **do not work with Gitea 28** and provider v0.16.0: the provider reads an organization through `/organizations/{id}` and `/admin/orgs/{name}`, and Gitea 28 answers both with 404, so `terraform plan` reports `gitea_org.lab has been deleted` and wants to create a duplicate. `gitea_team` additionally shows a permanent diff on `permission` (`"none" -> "write"`) because Gitea reports the unit map instead of the old field. Repositories are unaffected. Create organizations and teams in the Gitea UI until the provider catches up.
