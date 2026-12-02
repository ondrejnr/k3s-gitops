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
| `secrets\garage-s3-credentials` | S3 key for the `lab-backup` VM written by `scripts\New-LabBackupVm.ps1`; the same values are encrypted in `clusters\k3s-lab\secrets\postgres-lab-garage-s3.sops.yaml` |
| `secrets\garage-webui-credentials` | Login for the Garage web UI on `http://192.168.93.20:3909`, written by `scripts\New-LabBackupVm.ps1` |
| `secrets\terraform-gitea-token.txt` | Gitea token used by the Terraform layer and to push to the in-cluster Gitea |
| `backups\gitea\` | Gitea backups from `scripts\Backup-Gitea.ps1`; they contain the Gitea database and keys (see [gitea.md](gitea.md#backup)) |
| `tools\sops.exe`, `tools\age.exe` | SOPS 3.13.3 and age 1.3.2 for Windows |

## Edit a Secret

Encrypting a new file needs only the public key from `.sops.yaml`. Decrypting or editing needs the private key:

```powershell
$env:SOPS_AGE_KEY_FILE = "$env:USERPROFILE\Documents\K3sLab\secrets\age.agekey"
& "$env:USERPROFILE\Documents\K3sLab\tools\sops.exe" edit clusters/k3s-lab/secrets/lab-tls.sops.yaml
```

Values under `data` are base64-encoded, as in a normal Secret manifest. Commit the changed file through a pull request; Flux applies it after the merge. Pods read most of these values only at startup, so restart the affected workload when a credential changes.

The Gitea tokens are rotated by scripts that create a new token for `flux-bot` in the running Gitea and rewrite the SOPS files without printing it:

- `scripts\Set-RegistryCredential.ps1`: registry pull token (`read:package`) in `gitea-registry.sops.yaml` for the `demo`, `labops`, `telemetry`, and `preview` namespaces.
- `scripts\Set-FluxGiteaToken.ps1`: Flux token in `flux-system-gitea-git.sops.yaml` and `preview-gitea-token.sops.yaml`.

Merge the changed files, wait until Flux applies them, then run the same script with `-RemoveOldTokens` to delete the older tokens. See [gitea.md](gitea.md#sign-in-and-accounts).

## Install the Key in a Cluster

A new cluster needs the age key before Flux can decrypt anything. `scripts\Initialize-LabFlux.ps1` creates the Secret during the Flux install (see [centos10-rebuild.md](centos10-rebuild.md)). To create it manually on the server node:

```bash
sudo /usr/local/bin/k3s kubectl -n flux-system create secret generic sops-age --from-file=age.agekey=/dev/stdin < age.agekey
```
