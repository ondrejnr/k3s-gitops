# Encrypted Secrets (SOPS + age)

All Kubernetes Secrets the lab needs live in Git under `clusters/k3s-lab/secrets/`. They are encrypted with [SOPS](https://github.com/getsops/sops) and an age key, so a freshly installed cluster gets every credential from GitOps.

- `.sops.yaml` in the repository root selects the files and the age public key. Only the `data` and `stringData` values are encrypted; names, namespaces, and types stay readable.
- The Flux Kustomization `flux-system/secrets` (`clusters/k3s-lab/secrets.yaml`) decrypts them with the age private key stored in the cluster Secret `flux-system/sops-age`. It retries every minute, so on a new cluster it applies each Secret as soon as its namespace exists.
- The `secrets/` directory is not part of the root kustomization, so the CI kustomize build and kubeconform validation never see encrypted values.
- Flux does not prune these Secrets. Removing a file from Git leaves the Secret in the cluster until you delete it manually.

## Off-Git Files

These files are on the lab PC only. Back them up somewhere safe outside the PC. Without the age key, the encrypted files cannot be read and the secrets would have to be recreated.

| File under `%USERPROFILE%\Documents\K3sLab\` | Purpose |
| --- | --- |
| `secrets\age.agekey` | age private key for SOPS and the `sops-age` cluster Secret |
| `secrets\flux-deploy-key\` | Obsolete read-only SSH deploy key from the retired GitLab mirror era; not used by the GitHub bootstrap |
| `secrets\admin-passwords.txt` | Initial Semaphore admin passwords |
| `secrets\k3s-token` | K3s cluster join token; `scripts\New-LabNode.ps1` creates it with the first server |
| `backups\gitea\` | Final archives of the retired Gitea (database, repos, registry, keys); see [gitea.md](gitea.md#final-backups) |
| `tools\sops.exe`, `tools\age.exe` | SOPS 3.13.3 and age 1.3.2 for Windows |

## Edit a Secret

Encrypting a new file needs only the public key from `.sops.yaml`. Decrypting or editing needs the private key:

```powershell
$env:SOPS_AGE_KEY_FILE = "$env:USERPROFILE\Documents\K3sLab\secrets\age.agekey"
& "$env:USERPROFILE\Documents\K3sLab\tools\sops.exe" edit clusters/k3s-lab/secrets/lab-tls.sops.yaml
```

Values under `data` are base64-encoded, as in a normal Secret manifest. Commit the changed file through a pull request; Flux applies it after the merge. Pods read most of these values only at startup, so restart the affected workload when a credential changes.

The primary GitLab is `gitlab.com/ondrej-group/k3s-gitops`. Its Flux SSH deploy key (`gitlabcom-flux-key`, keys `identity`, `identity.pub`, `known_hosts`) lives in `clusters/k3s-lab/secrets/gitlab.sops.yaml` as `flux-system-gitlab`. The same file still holds legacy self-hosted credentials (`flux-system-gitlab-private`, `gitlab-webhook-token`, `preview/gitlab-token`, unused `*/gitlab-registry`) used only by the frozen internal GitLab VM and previews. Stategraph Orchestration uses `stategraph-gitlab.sops.yaml` (`gitlab-app-id`, `gitlab-app-secret`, `gitlab-access-token` of the `stategraph-bot` user) and still points to the internal GitLab. The GitHub token in `github.sops.yaml` (`flux-system-github`, `preview/github-token`) is used for the outbound mirror status notifications; `lab-ci` is retired and GitHub Actions stays billing-locked. CI uses gitlab.com project variables rather than SOPS: `GITLABCOM_DEPLOY_SSH_KEY_B64` (private key of `gitlabcom-ci-key`), `GH_MIRROR_TOKEN` and `LAB_REGISTRY*` (see [gitops-delivery.md](gitops-delivery.md)). To rotate SOPS secrets, decrypt, edit, re-encrypt and merge to `main`; restart `source-controller`, `notification-controller` and the preview controller afterwards.

The GitHub mirror is public since 2026-12-21, so every Secret must stay SOPS-encrypted: the age private key lives only on the Windows lab host (`secrets\age.agekey`) and in the in-cluster `sops-age` Secret. Never commit plaintext Secrets, tokens or keys; GitHub secret scanning and push protection are enabled to catch accidental commits.

## Install the Key in a Cluster

A new cluster needs the age key before Flux can decrypt anything. `scripts\Initialize-LabFlux.ps1` creates the Secret during the Flux install (see [centos10-rebuild.md](centos10-rebuild.md)). To create it manually on the server node:

```bash
sudo /usr/local/bin/k3s kubectl -n flux-system create secret generic sops-age --from-file=age.agekey=/dev/stdin < age.agekey
```
