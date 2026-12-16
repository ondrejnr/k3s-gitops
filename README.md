# k3s-gitops

GitOps configuration for a K3s lab with a VMware control plane and a [private cloud worker link](docs/k3s-network-recovery.md). Flux CD applies everything under `clusters/k3s-lab` from this repository.

- Source of truth: Gitea in the cluster, `https://192.168.93.10/git/ondrej-group/k3s-gitops`. Changes to `main` go through pull requests with the required `manifests` check.
- CI: Gitea Actions (`.gitea/workflows/`) builds the images and pushes them to the Gitea registry (`192.168.93.10/ondrej-group/<image>`). Flux image automation updates the pins through auto-merged pull requests.
- GitLab (`gitlab.com/ondrej-group/k3s-gitops`) is only a read-only mirror and the disaster-recovery source. Do not push there.

## Services

| Service | URL |
| --- | --- |
| Gitea | `https://192.168.93.10/git/` |
| Authentik (SSO) | `https://192.168.93.10/auth/` |
| Headlamp | `https://192.168.93.10/headlamp/` |
| Grafana | `https://192.168.93.10/grafana/` |
| Semaphore | `https://192.168.93.10/ansible` |
| Terrakube | `https://192.168.93.10:30443` |
| Demo app | `http://192.168.93.10/demo` |
| PR previews | `http://192.168.93.10/preview/mr-<number>/` |

## Layout

| Path | Content |
| --- | --- |
| `clusters/k3s-lab/` | Production cluster: Flux, Authentik, CloudNativePG, Gitea, monitoring, apps, previews |
| `clusters/k3s-lab/secrets/` | SOPS-encrypted Secrets |
| `clusters/ephemeral/` | Overlays for the disposable VMware test cluster |
| `deploy/preview/` | Manifests rendered per pull request preview |
| `app/` | Demo app (`server.mjs`), telemetry |
| `ansible/` | Playbooks run by Semaphore |
| `scripts/` | Node builds, Flux bootstrap, token rotation, Gitea backup, VMware test |
| `infra/terraform/` | Terraform for objects outside the cluster (Gitea) |
| `.gitea/workflows/` | Gitea Actions workflows |

## Documentation

- [docs/gitea.md](docs/gitea.md): Gitea, tokens, GitLab mirror, backup, restore, disaster recovery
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
