# k3s-gitops

GitOps configuration for a K3s lab with a VMware control plane and a [private cloud worker link](docs/k3s-network-recovery.md). Flux CD applies everything under `clusters/k3s-lab` from this repository.

- Source of truth: the self-managed GitLab on `cloud-worker` at `https://192.168.93.10/gitlab/ondrej-group/k3s-gitops` (restored 2026-12-22; every Secret is SOPS-encrypted). Flux reads `main` with the SOPS-managed `flux-system-gitlab` Secret and receives GitLab push webhooks. GitHub `github.com/ondrejnr/k3s-gitops` (public) and `gitlab.com/ondrej-group/k3s-gitops` (private) are synced read-only copies (`mirror:github` and `mirror:gitlabcom` CI jobs), kept for evidence and viewing; GitHub Actions stays blocked by the account billing lock.
- CI: GitLab CI (`.gitlab-ci.yml`) on the project runner tagged `lab-validation`: manifest/Terraform/telemetry checks, Kaniko builds of `demo` and `telemetry` into the in-cluster registry `192.168.93.10:30500/ondrej-group/k3s-gitops/<image>`, an `image-updates` MR auto-merge for Flux image pins, Stategraph Orchestration (`terrateam_job`) on merge requests, and the one-way GitHub mirror. The GitHub-polling `lab-ci` service on `cloud-worker` is stopped and disabled. See [docs/gitops-delivery.md](docs/gitops-delivery.md).
- Gitea is retired; its backups remain in `C:\Users\ondre\Documents\K3sLab\backups\`.

## Services

| Service | URL |
| --- | --- |
| Authentik (SSO) | `https://192.168.93.10/auth/` |
| Headlamp | `https://192.168.93.10/headlamp/` |
| Grafana | `https://192.168.93.10/grafana/` |
| Semaphore | `https://192.168.93.10/ansible` |
| Terrakube | `https://192.168.93.10:30443` (`/terraform` redirects here) |
| Demo app | `http://192.168.93.10/demo` |
| MR previews | `http://192.168.93.10/preview/mr-<number>/` |

## Layout

| Path | Content |
| --- | --- |
| `clusters/k3s-lab/` | Production cluster: Flux, in-cluster OCI registry, Authentik, CloudNativePG, monitoring, apps, previews |
| `clusters/k3s-lab/secrets/` | SOPS-encrypted Secrets |
| `clusters/ephemeral/` | Overlays for the disposable VMware test cluster |
| `deploy/preview/` | Manifests rendered per merge request preview |
| `app/` | Demo app (`server.mjs`), telemetry |
| `ansible/` | Playbooks run by Semaphore |
| `scripts/` | Node builds, Flux bootstrap, CI helpers, VMware ephemeral test |
| `infra/terraform/` | Archived Terraform definitions |
| `lab-ci/` | Retired GitHub-polling CI runner (stopped and disabled on `cloud-worker` 2026-12-22) |
| `.github/workflows/` | Dormant GitHub Actions pipelines (validation, GHCR builds, image-update auto-merge); GitHub is a mirror only |

## Documentation

- [docs/gitea.md](docs/gitea.md): retired Gitea - final backup location, archive contents, abandoned mirrors
- [docs/gitops-delivery.md](docs/gitops-delivery.md): GitLab CI, image automation, commit statuses, MR previews, GitHub mirror
- [docs/runbooks.md](docs/runbooks.md): checks and fixes for each component
- [docs/secrets-sops.md](docs/secrets-sops.md): encrypted Secrets and off-Git files
- [docs/authentik-sso.md](docs/authentik-sso.md): single sign-on
- [docs/monitoring.md](docs/monitoring.md): metrics, Grafana dashboards, alerts
- [docs/logging.md](docs/logging.md): container and node-journal logs in Loki
- [docs/centos10-rebuild.md](docs/centos10-rebuild.md): rebuild the lab nodes and the cluster
- [docs/vmware-ephemeral-k3s.md](docs/vmware-ephemeral-k3s.md): disposable VMware K3s test
- [docs/terraform.md](docs/terraform.md): Terraform for objects outside the cluster, run from Terrakube
- [docs/terrakube.md](docs/terrakube.md): local Terraform UI and its independent state
- [docs/backup-vm.md](docs/backup-vm.md): what is (and is not) backed up after the GCS retirement, and the retired Garage VM
