# Terraform

Terraform manages only objects **outside** the Kubernetes cluster. Flux stays the only applier inside it, so the two never fight over the same object.

| What | Who |
| --- | --- |
| Applications, HelmReleases, namespaces and other in-cluster objects | Flux, from `clusters/` |
| External objects (for example GitLab resources, once declared) | Terraform, from `infra/terraform/` |
| Host settings (sysctl, systemd, SELinux) | cloud-init and the scripts in `scripts/` |
| Terraform plans and state | Stategraph Orchestration on the `lab-validation` GitLab runner |

Gitea was retired and replaced by the private GitLab instance, and Terraform no
longer uses Terrakube. `infra/terraform/` currently declares no external
resources: the Gitea provider and its `lerentis/gitea` lock entry were removed,
and the repository `ondrej-group/k3s-gitops` stays outside Terraform
management.

## Layout

```
infra/terraform/main.tf                    # external-only Terraform root, no provider today
infra/terraform/cluster.tf                 # future external GitLab resources
infra/terraform-cvicenie/main.tf           # learning exercise: terraform_data only
.stategraph/config.yml                     # dirs, workflows, engine and runner tag
scripts/ci/validate-terraform.sh           # backend-free validate on merge requests
```

Terraform runs in a fresh GitLab CI container, so neither root may depend on a
developer's `~/.kube/config` or on a local Kubernetes context. Do not add the
`kubernetes` or `helm` provider here: `clusters/` is the only place that
changes the cluster.

## The Stategraph workflow

1. Stategraph Orchestration detects a merge request that changes a `.tf` file
   in `infra/terraform` or `infra/terraform-cvicenie`.
2. It starts a GitLab API pipeline on the merge request source branch with the
   `TERRATEAM_TRIGGER`, `WORK_TOKEN`, `API_BASE_URL` and `RUNS_ON` inputs.
3. `.gitlab-ci.yml` includes the internal mirror of
   `terrateam-io/terrateam-template` (`terrateam-template.yml`) and runs
   `terrateam_job`, which executes the runner image and reads the work token
   back from Stategraph.
4. `.stategraph/config.yml` selects the project runner with
   `runs_on: [lab-validation]` (the runner is project-locked and does not
   accept untagged jobs) and pins Terraform `1.17.2` with `engine.version`.
5. The workflow runs `init` and `plan` for each matching dirspace; Stategraph
   posts the plan on the merge request and comments where the apply can be
   requested.

`scripts/ci/validate-terraform.sh` also runs `terraform init -backend=false`
and `terraform validate` in both roots on ordinary merge request pipelines and
uses the same Terraform `1.17.2`.

## Directories

- `infra/terraform/` — empty required-provider set today. When a real external
  object is needed, declare the official provider (for example
  `gitlabhq/gitlab`) in `main.tf` or `cluster.tf`, regenerate
  `.terraform.lock.hcl` with `terraform init`, and keep credentials in CI/CD
  variables. Never declare Kubernetes or Helm resources here.
- `infra/terraform-cvicenie/` — a `terraform_data` resource with no provider
  and no external object. Its state is local to the runner working directory,
  so a plan is safe and always shows the exercise resource as new. Drift
  detection therefore targets only the `terraform` tag
  (`drift.tag_query: "terraform"`), not this ephemeral learning directory.

## State and backends

No state backend is configured while the roots declare no real resources.
A future external root must configure a shared remote backend before its
first apply, because a GitLab job container does not keep local state between
pipelines. Do not restore the retired Terrakube `cloud` block.

## Tokens and variables

No Terraform credentials are needed today. If a provider is added, store its
secret in a masked GitLab CI/CD variable on the project and leave **Protect
variable** cleared: Stategraph plans run on merge request source branches,
and GitLab does not give protected variables to those pipelines. Terraform
variables can be supplied with `TF_VAR_<name>` variables; Stategraph maps the
uppercase names to lowercase Terraform names.

## Gotchas

- Terraform must not manage anything that Flux reconciles from `clusters/`.
  Add new external objects to `infra/terraform/main.tf` or `cluster.tf`
  instead of a Kustomization.
- The Kubernetes and Helm providers do not read `KUBECONFIG` by default; they
  use the `config_path` attribute or `KUBE_CONFIG_PATH`, or credentials
  supplied explicitly. That is another reason to keep them out of this CI
  runner: Stategraph's job container has no kubeconfig.
- One module, one state. Never point two directories at the same state.
- [.gitignore](../.gitignore) keeps `.terraform/`, `tfplan` and any local
  state out of Git.

