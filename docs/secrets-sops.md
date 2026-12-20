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
| `secrets\flux-deploy-key\` | Read-only SSH deploy key for the GitLab mirror (`identity`, `identity.pub`, `known_hosts`); `Initialize-LabFlux.ps1` uses it to start Flux on a rebuilt cluster |
| `secrets\admin-passwords.txt` | Initial Semaphore admin passwords |
| `secrets\k3s-token` | K3s cluster join token; `scripts\New-LabNode.ps1` creates it with the first server |
| `secrets\terraform-gitea-token.txt` | Obsolete: token for the retired Gitea; delete when convenient |
| `backups\gitea\` | Final archives of the retired Gitea (database, repos, registry, keys); see [gitea.md](gitea.md#final-backups) |
| `tools\sops.exe`, `tools\age.exe` | SOPS 3.13.3 and age 1.3.2 for Windows |

## Edit a Secret

Encrypting a new file needs only the public key from `.sops.yaml`. Decrypting or editing needs the private key:

```powershell
$env:SOPS_AGE_KEY_FILE = "$env:USERPROFILE\Documents\K3sLab\secrets\age.agekey"
& "$env:USERPROFILE\Documents\K3sLab\tools\sops.exe" edit clusters/k3s-lab/secrets/lab-tls.sops.yaml
```

Values under `data` are base64-encoded, as in a normal Secret manifest. Commit the changed file through a pull request; Flux applies it after the merge. Pods read most of these values only at startup, so restart the affected workload when a credential changes.

The old Gitea token-rotation scripts (`Set-FluxGiteaToken.ps1`, `Set-RegistryCredential.ps1`) were removed with Gitea. The GitLab credentials live in `clusters/k3s-lab/secrets/gitlab.sops.yaml` (`flux-system-gitlab`, `flux-system-gitlab-private`, `gitlab-webhook-token`, the registry pull Secrets and `preview/gitlab-token`) and in the project runner tokens in the GitLab UI; rotate them there and update the SOPS files in the same way (decrypt, edit, re-encrypt, commit through a merge request).

## Install the Key in a Cluster

A new cluster needs the age key before Flux can decrypt anything. `scripts\Initialize-LabFlux.ps1` creates the Secret during the Flux install (see [centos10-rebuild.md](centos10-rebuild.md)). To create it manually on the server node:

```bash
sudo /usr/local/bin/k3s kubectl -n flux-system create secret generic sops-age --from-file=age.agekey=/dev/stdin < age.agekey
```
