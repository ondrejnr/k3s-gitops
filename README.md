# k3s-gitops

GitOps configuration for a K3s lab with a VMware control plane and a [private cloud worker link](docs/k3s-network-recovery.md). Flux CD applies everything under `clusters/k3s-lab` from this repository.

- Source of truth: GitHub `github.com/ondrejnr/k3s-gitops` (public since 2026-12-21; every Secret is SOPS-encrypted). Flux reads `main` with the SOPS-managed `flux-system-github` Secret; pushes go directly to `main` over SSH (`~/.ssh/id_ed25519_github`) or the stored GitHub token.
- CI: GitHub Actions is blocked by a billing lock on the GitHub account: private-repo runs ended in `startup_failure`, and after the repository became public the jobs are created but not started with the annotation "The job was not started because your account is locked due to a billing issue." Public visibility does not lift the lock. The workflows in `.github/workflows` are disabled manually; the active pipeline is **lab-ci** (`lab-ci/lab_ci.py`, systemd service on `cloud-worker`). It polls GitHub every 45 s, posts `lab-ci/manifests`, `lab-ci/terraform`, `lab-ci/test-telemetry` and `lab-ci/images` commit statuses, builds `demo` and `telemetry` with podman when `app/**` changes and pushes `<SHA>` plus `main-<UTC timestamp>-<short SHA>` tags to the in-cluster registry `192.168.93.10:30500/ondrej-group/k3s-gitops/<image>`. Flux image automation commits pin updates directly to `main`. See [docs/gitops-delivery.md](docs/gitops-delivery.md).
- Gitea is retired; Gitea backups remain in `C:\Users\ondre\Documents\K3sLab\backups\`. The self-managed GitLab and its runner VM on `cloud-worker` are running again only as the Stategraph Orchestration backend and `lab-validation` runner (routing `clusters/k3s-lab/lab-gitlab.yaml`); they are not a GitOps source of truth.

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
| `lab-ci/` | Active GitHub-polling CI runner (checks, podman builds to the in-cluster registry, commit statuses) |
| `.github/workflows/` | Dormant GitHub Actions pipelines (validation, GHCR builds, image-update auto-merge) |

## Documentation

- [docs/gitea.md](docs/gitea.md): retired Gitea - final backup location, archive contents, abandoned mirrors
- [docs/gitops-delivery.md](docs/gitops-delivery.md): image automation, commit statuses, PR previews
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
