# Terraform

Terraform manages what Flux cannot: objects **outside** the Kubernetes cluster. Flux stays the only applier inside it, so the two never fight over the same object.

| What | Who |
| --- | --- |
| Applications, HelmReleases and CRs in the cluster | Flux, from `clusters/` |
| Gitea repositories and their settings | Terraform, from `infra/terraform/` |
| GCP backup bucket IAM membership | Terraform, from `infra/terraform-gcp/` |
| Host settings (sysctl, systemd, SELinux) | cloud-init and the scripts in `scripts/` |
| Terraform state | Terrakube, organization `testnr` |

## Layout

```
infra/terraform/main.tf            # cloud block and Gitea provider
infra/terraform/cluster.tf         # external Gitea resources, when declared
infra/terraform/.terraform.lock.hcl # pinned provider versions, committed on purpose
infra/terraform-gcp/main.tf        # GCP bucket IAM membership
.gitea/workflows/terraform.yml      # backend-free validation on pull requests
```

## Terrakube settings

- The single Terrakube UI is at `https://192.168.93.10:30443`, with the API at `192.168.93.10:30444` and Authentik sign-in.
- Organization `testnr` has separate workspaces `lab-gitops` (Gitea), `lab-gcp-iam` (GCP IAM), and `lab-ucenie` (learning exercise). Sharing a state between configurations would cause each to plan destruction of the other's resources.
- `lab-gitops` and `lab-gcp-iam` run remotely from the `main` branch.
  GCP uses a separate executor and federated identity; see
  [GCP identity](terrakube-gcp-identity.md). The learning workspace uses the
  shared Terrakube executor.
- The Gitea and GCP states were reconstructed from live resources, not recovered from HCP; their state lineages differ from the reconstruction files. Review each plan before applying, and do not operate the old HCP workspaces in parallel.
- The state never touches this repository; [.gitignore](../.gitignore) keeps `.terraform/`, `tfplan` and any local state out of Git.

## Tokens

| Credential | Purpose |
| --- | --- |
| Terrakube CLI token | Authenticates Terraform CLI to the Terrakube API |
| `terrakube-source` | Read-only access to the private GitOps source repository |
| `TF_VAR_gitea_token` | Sensitive workspace variable for `lab-gitops`, used for any Gitea repositories declared in Terraform |
| GCP federated external-account credentials | Authorize the isolated GCP executor without a service-account key |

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
- Open `lab-gitops` or `lab-gcp-iam` in Terrakube and select **Run now**. Choose
  **Plan** for a review-only run, or the default **Plan and apply (approval)**
  to plan, approve as `labops-sso-admins`, and apply. A no-change plan skips
  the approval and apply steps. Apply is restricted to `main`. Review the
  plan before approving; the workspace permission setting alone does not add
  an approval step to a template.
- The built-in **Plan and apply** and **Destroy** templates also require
  approval; destroy first creates a destroy plan. Templates are shared by the
  `testnr` organization, and organization administrators can edit them.

The job downloads the Terraform binary because the runner image does not ship one.

## Objects

No Gitea repositories are currently managed by Terraform. The test repositories `terraform-demo` and `terraform-demo-2` were removed on 2026-12-13; `ondrej-group/k3s-gitops` remains outside Terraform management. Declare any future external Gitea resources in `infra/terraform/cluster.tf`. Provider v0.16 does not refresh several repository settings but sends them when updating a repository. Check the live Gitea settings as well as the plan before applying updates.

The GCP workspace manages one bucket IAM membership. Its federated executor
can change the whole bucket IAM policy, not only that membership; restrict
workspace and executor access accordingly.

## Gotchas

- The Gitea provider verifies TLS. Local operators must trust the lab CA in
  their system trust store; the Terrakube executor includes it in its trust
  bundle.
- One workspace per module. Sharing a workspace makes one module plan the destruction of the other module's objects.
- Terraform must not manage anything that Flux reconciles from `clusters/`. Add new external objects to `infra/terraform/main.tf` instead of a Kustomization.
- `gitea_org` and `gitea_team` **do not work with Gitea 28** and provider v0.16.0: the provider reads an organization through `/organizations/{id}` and `/admin/orgs/{name}`, and Gitea 28 answers both with 404, so `terraform plan` reports `gitea_org.lab has been deleted` and wants to create a duplicate. `gitea_team` additionally shows a permanent diff on `permission` (`"none" -> "write"`) because Gitea reports the unit map instead of the old field. Repositories are unaffected. Create organizations and teams in the Gitea UI until the provider catches up.
