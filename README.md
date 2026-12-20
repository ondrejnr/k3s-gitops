# k3s-gitops

GitOps configuration for a K3s lab with a VMware control plane and a [private cloud worker link](docs/k3s-network-recovery.md). Flux CD applies everything under `clusters/k3s-lab` from this repository.

- Source of truth: GitHub `github.com/ondrejnr/k3s-gitops` (private). Flux reads `main` with the SOPS-managed `flux-system-github` Secret; pushes go directly to `main` over SSH (`~/.ssh/id_ed25519_github`) or the stored GitHub token.
- CI: `.github/workflows` holds `ci.yml` (manifest, Terraform and telemetry checks), `build.yml` (image builds to GHCR) and `image-updates.yml` (auto-merge of the Flux image-update PR). GitHub Actions currently fails before any job starts on this account (account/billing restriction), so images are built manually on `cloud-worker` with podman and pushed to the in-cluster registry `192.168.93.10:30500/ondrej-group/k3s-gitops/<image>`; Flux image automation commits pin updates directly to `main`.
- GitLab (self-managed) and Gitea are retired; Gitea backups remain in `C:\Users\ondre\Documents\K3sLab\backups\`.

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
| `.github/workflows/` | GitHub Actions pipelines (validation, GHCR builds, image-update auto-merge) |

## Documentation

- [docs/gitea.md](docs/gitea.md): retired Gitea - final backup location, archive contents, abandoned mirrors
- [docs/gitops-delivery.md](docs/gitops-delivery.md): image automation, commit statuses, PR previews
- [docs/runbooks.md](docs/runbooks.md): checks and fixes for each component
- [docs/secrets-sops.md](docs/secrets-sops.md): encrypted Secrets and off-Git files
- [docs/authentik-sso.md](docs/authentik-sso.md): single sign-on
- [docs/monitoring.md](docs/monitoring.md): metrics, Grafana dashboards, alerts
- [docs/logging.md](docs/logging.md): container and node-journal logs in VictoriaLogs
- [docs/centos10-rebuild.md](docs/centos10-rebuild.md): rebuild the lab nodes and the cluster
- [docs/vmware-ephemeral-k3s.md](docs/vmware-ephemeral-k3s.md): disposable VMware K3s test
- [docs/terraform.md](docs/terraform.md): Terraform for objects outside the cluster, run from Terrakube
- [docs/terrakube.md](docs/terrakube.md): local Terraform UI and its independent state
- [docs/backup-vm.md](docs/backup-vm.md): what is (and is not) backed up after the GCS retirement, and the retired Garage VM
