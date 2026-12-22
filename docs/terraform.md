# Terraform

Terraform manages only objects **outside** the Kubernetes cluster. Flux stays the only applier inside it, so the two never fight over the same object.

| What | Who |
| --- | --- |
| Applications, HelmReleases, namespaces and other in-cluster objects | Flux, from `clusters/` (self-managed GitLab `ondrej-group/k3s-gitops`) |
| External objects | Terraform, from `infra/terraform/` |
| Host settings (sysctl, systemd, SELinux) | cloud-init and the scripts in `scripts/` |
| Terraform validation | GitLab CI `terraform` job (`scripts/ci/validate-terraform.sh`) on merge requests; Stategraph Orchestration plans Terraform roots on MRs |

Gitea was retired in December 2026 and Terraform no longer uses Terrakube.
`infra/terraform/` currently declares no external resources.

## Layout

```
infra/terraform/main.tf                    # external-only Terraform root, no provider today
infra/terraform/cluster.tf                 # future external resources
infra/terraform-cvicenie/main.tf           # learning exercise: terraform_data only
scripts/ci/validate-terraform.sh           # backend-free init + validate
```

Terraform runs in a fresh CI container, so neither root may depend on a
developer's `~/.kube/config` or on a local Kubernetes context. Do not add the
`kubernetes` or `helm` provider here: `clusters/` is the only place that
changes the cluster.

## CI validation

`scripts/ci/validate-terraform.sh` runs `terraform init -backend=false` and
`terraform validate` in both roots with Terraform `1.17.2`. It runs as the
GitLab CI `terraform` job on every merge request and as `manifests`-adjacent
checks on `main` (see [gitops-delivery.md](gitops-delivery.md)).

Stategraph Orchestration runs the `terrateam_job` on the `lab-validation`
runner for merge requests (API pipelines triggered by Stategraph via
`WORK_TOKEN`/`API_BASE_URL`/`RUNS_ON` inputs). Apply changes from a
workstation with real credentials when needed.

## Directories

- `infra/terraform/` - empty required-provider set today. When a real external
  object is needed, declare the official provider in `main.tf` or `cluster.tf`,
  regenerate `.terraform.lock.hcl` with `terraform init`, and keep credentials
  in GitLab CI/CD variables or environment variables.
- `infra/terraform-cvicenie/` - a `terraform_data` resource with no provider
  and no external object.

## State and backends

No state backend is configured while the roots declare no real resources.
A future external root must configure a shared remote backend before its first
apply; local state in a CI container is not kept between runs.

## Gotchas

- Terraform must not manage anything that Flux reconciles from `clusters/`.
  Add new external objects to `infra/terraform/main.tf` or `cluster.tf`
  instead of a Kustomization.
- The Kubernetes and Helm providers do not read `KUBECONFIG` by default; they
  use the `config_path` attribute or `KUBE_CONFIG_PATH`, or credentials
  supplied explicitly.
- One module, one state. Never point two directories at the same state.
- [.gitignore](../.gitignore) keeps `.terraform/`, `tfplan` and any local
  state out of Git.