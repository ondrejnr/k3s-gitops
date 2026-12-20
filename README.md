# k3s-gitops

GitOps configuration for a K3s lab with a VMware control plane and a [private cloud worker link](docs/k3s-network-recovery.md). Flux CD applies everything under `clusters/k3s-lab` from this repository.

- Source of truth: private self-managed GitLab (`https://192.168.93.10/gitlab/ondrej-group/k3s-gitops`). Changes to `main` go through merge requests with the required `manifests` check.
- CI: GitLab CI (`.gitlab-ci.yml`) validates manifests/Terraform, builds images with Kaniko into the private GitLab registry (`192.168.93.10:30500/ondrej-group/k3s-gitops/<image>`), and mirrors `main`/tags outbound to GitHub (`mirror:github`). Flux image automation updates image pins through auto-merged merge requests.
- GitHub (`github.com/ondrejnr/k3s-gitops`) is a one-way outbound mirror only. Gitea has been retired (verified backups remain in `C:\Users\ondre\Documents\K3sLab\backups\`).

## Services

| Service | URL |
| --- | --- |
| GitLab | `https://192.168.93.10/gitlab/` |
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
| `clusters/k3s-lab/` | Production cluster: Flux, Authentik, CloudNativePG, GitLab routing/registry, monitoring, apps, previews |
| `clusters/k3s-lab/secrets/` | SOPS-encrypted Secrets |
| `clusters/ephemeral/` | Overlays for the disposable VMware test cluster |
| `deploy/preview/` | Manifests rendered per merge request preview |
| `app/` | Demo app (`server.mjs`), telemetry |
| `ansible/` | Playbooks run by Semaphore |
| `scripts/` | Node builds, Flux bootstrap, CI helpers, VMware ephemeral test |
| `infra/terraform/` | Archived Terraform definitions |
| `.gitlab-ci.yml` | GitLab CI pipelines (validation, Kaniko builds, image updates, GitHub mirror, manual VMware smoke) |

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
