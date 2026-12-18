# Gitea

Gitea in the cluster is the Git server, CI system, and container registry of the lab. Flux reads `ondrej-group/k3s-gitops` from it, Gitea Actions builds the images, and the Gitea registry stores them. GitHub is a two-way mirror (see [GitHub Mirror](#github-mirror)); GitLab keeps only a read-only mirror (see [GitLab Mirror](#gitlab-mirror)).

| What | Address |
| --- | --- |
| Web UI | `https://192.168.93.10/git/` |
| Repository | `https://192.168.93.10/git/ondrej-group/k3s-gitops` |
| Registry | `192.168.93.10/ondrej-group/<image>` (OCI API on `/v2` at the host root) |
| In-cluster HTTP (Flux, Flux Operator) | `http://gitea-http.gitea.svc.cluster.local:3000/` |

The certificate is signed by the lab CA (`clusters/k3s-lab/authentik-ca.crt`). Windows on the lab PC trusts it; Linux clients need it as a CA file.

## Manifests

| File | Content |
| --- | --- |
| `clusters/k3s-lab/gitea.yaml` | Flux Kustomization. `prune: false`, because Gitea is the source of this cluster and a bad commit must never delete it |
| `clusters/k3s-lab/gitea/helmrelease.yaml` | Gitea chart 12.7.0 with Gitea 28.4.0 (`image.tag`; the chart default is 1.27.0): 10Gi `local-path` volume on `k3s-cp` (`gitea-shared-storage-local`), PostgreSQL database `gitea` in CloudNativePG, Authentik SSO, Actions and packages enabled |
| `clusters/k3s-lab/gitea/helmrelease-runner.yaml` | One Actions runner 6.2.0 (`ubuntu-latest`) with a retained `local-path` PVC, a Docker-in-Docker sidecar and the lab CA. |
| `clusters/k3s-lab/gitea/ingress.yaml` | `/git` sub-path and the registry on `/v2`. Tag lists are served without the `Link` pagination header, which Flux image scanning needs (see [GitOps delivery](gitops-delivery.md#image-updates)) |
| `clusters/k3s-lab/postgres-lab/gitea-db.yaml` | CNPG role and database `gitea` (retained, not pruned) |
| `clusters/k3s-lab/secrets/gitea.sops.yaml` | Database password, local admin, Authentik OIDC client |

## Sign-in and Accounts

- Users sign in with Authentik SSO. The lab admin `admin` arrives as `labops-admin` (Gitea reserves `admin`) and is a Gitea administrator through the `labops-sso-admins` group. The same group puts the user in the `Owners` team of `ondrej-group` at every sign-in (`groupTeamMap`); without it the private organization and its repository do not appear on the dashboard. Self-registration is limited to SSO, and every page requires sign-in.
- `ondrej` is the local break-glass administrator from the `gitea/gitea-admin` Secret. The chart sets its password only at the first start (`initialOnlyNoReset`).
- `flux-bot` and `ci-bot` are bot users in the `ondrej-group` organization. Their tokens never leave the cluster or the SOPS files:

| Token | Scopes | Used by | Rotate with |
| --- | --- | --- | --- |
| `flux-bot` `flux-git-*` | `write:repository`, `write:issue` | Flux source, image update pushes, commit statuses, PR previews | `scripts\Set-FluxGiteaToken.ps1` |
| `flux-bot` `registry-pull-*` | `read:package` | `gitea-registry` pull Secrets in `demo`, `telemetry`, `preview` | `scripts\Set-RegistryCredential.ps1` |
| `ci-bot` `ci` | `write:package`, `write:repository`, `write:issue` | Actions secret `CI_BOT_TOKEN`: registry push, image update PRs, mirror state branch and GitHub changes pushed back to Gitea | by hand in the repository settings |

Both scripts create the new token inside the Gitea pod, rewrite the SOPS files, and never print the value. Commit the files through a pull request; after Flux applies them, run the same script with `-RemoveOldTokens`. It deletes the bot's older tokens with that prefix only when every live Secret already uses the new one.

### Git from the lab PC

Gitea has SSH disabled, so Git uses HTTPS. To stop Git and VS Code from asking for a user and password on every fetch or push, the lab PC keeps a `labops-admin` token `workstation-git-<date>` (`write:repository`) in Windows Credential Manager (`git:https://labops-admin@192.168.93.10`). Two global Git settings make Git use it for this host only. Do not use the break-glass `ondrej` account for this.

```powershell
$pod = kubectl -n gitea get pods -l app.kubernetes.io/name=gitea -o jsonpath='{.items[0].metadata.name}'
$token = kubectl -n gitea exec $pod -c gitea -- gitea admin user generate-access-token --username labops-admin --token-name "workstation-git-$(Get-Date -Format yyyyMMdd)" --scopes write:repository --raw
git config --global credential.https://192.168.93.10.helper wincred
git config --global credential.https://192.168.93.10.username labops-admin
"protocol=https`nhost=192.168.93.10`nusername=labops-admin`npassword=$token`n" | git credential approve
Remove-Variable token
```

Check it with prompts switched off: `$env:GIT_TERMINAL_PROMPT=0; git ls-remote gitea`. A revoked token makes Git ask again; repeat the block with a new token name. Delete old tokens in Gitea under *labops-admin → Settings → Applications*.

## Repository Settings

These settings live in the Gitea database, not in Git, so the backup covers them:

- Branch protection on `main`: changes go through pull requests that need the `manifests / manifests*` check. Only `ondrej` may push directly.
- Actions variables `REGISTRY` and `IMAGE_PREFIX`; secrets `CI_BOT_TOKEN`, `GH_MIRROR_PAT`, and `GITLAB_MIRROR_SSH_KEY`.
- Webhook 1 sends every push to the Flux Receiver (`clusters/k3s-lab/flux-receiver.yaml`), so Flux syncs right away instead of waiting for its 1-minute poll. Webhooks may call only `10.43.0.0/16:80` (`[security] EGRESS_MODE = strict`, `ALLOWED_HOST_LIST`): since Gitea 28 a private target must match an IP or CIDR entry, a host name such as `webhook-receiver.flux-system.svc.cluster.local` is not enough. A leftover `[webhook] ALLOWED_HOST_LIST` would still override that list. Removing a section from the values does not remove it: Helm writes the sections to the `gitea-inline-config` Secret as `stringData`, which leaves removed keys in `data`, and the init container never deletes keys from `app.ini` on the volume. During the upgrade to 28 the `webhook` key was removed from the Secret (`kubectl -n gitea patch secret gitea-inline-config --type=json -p '[{"op":"remove","path":"/data/webhook"}]'`) and from `/data/gitea/conf/app.ini` by hand, then the pod was restarted. Do the same when you drop any other section or key.
- Label `preview` for pull request previews.

## Workflows

| Workflow | Runs on | Does |
| --- | --- | --- |
| `manifests` | every PR and `main` | Renders and validates all manifests; required check |
| `demo`, `telemetry` | changes to the app | Tests and builds the image; on `main` pushes `<SHA>` and `main-<UTC timestamp>-<short SHA>` |
| `image-updates` | push to `flux/image-updates` | Opens the `chore(images)` PR as `ci-bot` and merges it when checks pass |
| `preview` | PR labelled `preview` | Builds `demo:<head SHA>` for the preview |
| `mirror` | every push, tag, and branch deletion; every 5 minutes | Reconciles Gitea with GitHub in both directions and pushes all branches and tags to GitLab |
| `vmware` | manual, or `[run-vmware-semaphore]` on `main` | Disposable VMware K3s test; needs a host runner (see [vmware-ephemeral-k3s.md](vmware-ephemeral-k3s.md)) |

Delivery details are in [gitops-delivery.md](gitops-delivery.md).

## GitHub Mirror

`github.com/ondrejnr/k3s-gitops` is a two-way mirror of Gitea, kept by the `mirror` workflow in Gitea Actions. The `github` job runs on every push, tag, deletion, and manual start, and every 5 minutes for changes made on GitHub (GitHub cannot reach the lab directly, so those wait for the next scheduled run). Gitea remains the source of truth:

- a branch or tag that exists only on Gitea is pushed to GitHub;
- a branch or tag that exists only on GitHub is copied to Gitea;
- fast-forward changes go both ways: GitHub commits are pushed to a Gitea branch, or pushed to GitHub when Gitea is ahead;
- if the two sides diverged, Gitea wins and the GitHub ref is force-pushed over, so commits made only on GitHub on a diverged ref are lost;
- deletions go only from Gitea to GitHub; a ref deleted on GitHub reappears from Gitea.

The workflow keeps its last synced refs in `state.json` on the internal `mirror/state` branch; the record is what tells a new GitHub branch apart from a branch deleted in Gitea. GitHub changes to `main` cannot be pushed directly to Gitea because `main` is protected, so the workflow pushes them to the internal `mirror/github-main` branch and opens (or reuses) a pull request as `ci-bot` that merges when the required checks pass. A conflicting or failing GitHub change leaves the pull request open and `main` unchanged. Both `mirror/*` branches stay in Gitea and are excluded from the GitHub and GitLab mirrors.

## GitLab Mirror

`gitlab.com/ondrej-group/k3s-gitops` is a private, read-only copy. The `mirror` workflow pushes with the GitLab deploy key `gitea-push-mirror` (the private key is the `GITLAB_MIRROR_SSH_KEY` secret) and prunes refs that no longer exist in Gitea. A failed run is repaired by the next push, or start it by hand in Actions. GitLab CI, merge requests, issues, and the wiki are disabled there. Do not push to GitLab: the next mirror run overwrites it.

The mirror is also the disaster-recovery source: the read-only deploy key `flux-k3s-lab` (`secrets\flux-deploy-key\`) lets a new cluster start Flux before Gitea exists.

## Backup

`scripts\Backup-Gitea.ps1` runs `gitea dump` in the pod and copies the archive to `%USERPROFILE%\Documents\K3sLab\backups\gitea\gitea-<date>-<time>.tar.gz`. It checks the size and that the archive contains `gitea-db.sql`, keeps the newest 7 files and logs to `backup.log` in the same folder. There is no off-site copy: the GCS upload ended with the GCP retirement on 2026-12-14 ([backup-vm.md](backup-vm.md)), so the archives share the lab PC's disk with the VMs. Copy one to another disk yourself if you need protection against losing the PC. The archive (about 220 MB, mostly registry images) holds:

- `gitea-db.sql`: the whole database (users, tokens, PRs, settings, Actions secrets).
- `repos/`: the bare repositories.
- `data/`: registry packages, avatars, Actions logs, JWT keys.
- `app.ini`: configuration including `SECRET_KEY` and `INTERNAL_TOKEN`. Actions secrets in the database are encrypted with `SECRET_KEY`.

The archive contains secrets: keep it as private as `secrets\`.

The Scheduled Task `K3sLab Gitea backup` (registered with `-Register`) starts the script every hour while you are signed in. It takes a backup only when the newest one is older than 20 hours and skips quietly while the lab is off. Run a backup by hand before risky changes:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\Backup-Gitea.ps1
```

## Restore

Restore into a Gitea that Flux has installed, for example on a rebuilt cluster. Without a backup, see [Rebuild without a Backup](#rebuild-without-a-backup).

1. Wait until `kubectl -n flux-system get kustomization gitea` is Ready and the Gitea pod runs, then stop Helm from changing it during the restore:

   ```powershell
   kubectl -n gitea patch helmrelease gitea --type merge -p '{\"spec\":{\"suspend\":true}}'
   $pod = kubectl -n gitea get pod -l app.kubernetes.io/name=gitea,app.kubernetes.io/instance=gitea -o jsonpath='{.items[0].metadata.name}'
   ```

2. Copy the archive into the pod and unpack it. Run `kubectl cp` from the backup folder: a `C:\` path is read as `<pod>:<path>`.

   ```powershell
   Set-Location $env:USERPROFILE\Documents\K3sLab\backups\gitea
   kubectl -n gitea cp gitea-<date>-<time>.tar.gz "${pod}:/tmp/restore.tar.gz" -c gitea
   kubectl -n gitea exec $pod -c gitea -- sh -c 'mkdir -p /tmp/restore && tar -xzf /tmp/restore.tar.gz -C /tmp/restore'
   ```

3. Replace the data, repositories, and `app.ini`, then stop Gitea. The init container keeps `SECRET_KEY` and the other generated keys from an existing `app.ini` and overwrites only the values the chart sets, such as the database password:

   ```powershell
   kubectl -n gitea exec $pod -c gitea -- sh -c 'set -e; cd /tmp/restore; for d in data/*; do n=${d#data/}; case $n in gitea|queues|tmp) ;; *) rm -rf /data/$n; cp -a $d /data/;; esac; done; rm -rf /data/git/gitea-repositories; mkdir -p /data/git/gitea-repositories; cp -a repos/. /data/git/gitea-repositories/; cp app.ini /data/gitea/conf/app.ini; rm -rf /tmp/restore /tmp/restore.tar.gz'
   kubectl -n gitea scale deployment gitea --replicas=0
   ```

4. Replace the database. Running the dump under `SET ROLE gitea` keeps `gitea` as the owner of all tables:

   ```powershell
   tar.exe -xzf gitea-<date>-<time>.tar.gz gitea-db.sql
   $primary = kubectl -n postgres-lab get cluster pg-ha-lab -o jsonpath='{.status.currentPrimary}'
   kubectl -n postgres-lab exec $primary -c postgres -- psql -U postgres -d gitea -v ON_ERROR_STOP=1 -c 'SET ROLE gitea; DROP OWNED BY gitea;'
   cmd /c "(echo SET ROLE gitea;& type gitea-db.sql) | kubectl -n postgres-lab exec -i $primary -c postgres -- psql -U postgres -d gitea -v ON_ERROR_STOP=1 -q"
   Remove-Item gitea-db.sql
   ```

5. Start Gitea, regenerate the Git hooks, and resume Helm:

   ```powershell
   kubectl -n gitea scale deployment gitea --replicas=1
   kubectl -n gitea rollout status deployment gitea --timeout=10m
   kubectl -n gitea exec deploy/gitea -c gitea -- gitea admin regenerate hooks
   kubectl -n gitea patch helmrelease gitea --type merge -p '{\"spec\":{\"suspend\":false}}'
   ```

6. Check that `kubectl -n flux-system get gitrepository flux-system` becomes Ready and that the apps pull their images again. If the restored tokens are older than the SOPS files in Git, rotate them with the two scripts above.

Only the database part was tested (step 4 into a scratch database: all 116 tables and the row counts matched the live database). The full procedure has not been run against a live Gitea.

## Disaster Recovery

On a rebuilt cluster, `scripts\Initialize-LabFlux.ps1` (default `-Source GitLabMirror`) starts Flux from the GitLab mirror. The first sync switches the GitRepository to the in-cluster Gitea, which is still empty. Flux keeps applying the last revision it fetched from GitLab and installs CloudNativePG, Gitea, and everything else. Pods that pull from the Gitea registry stay in `ImagePullBackOff` until you [restore](#restore) the newest backup. After the restore, Flux reads Gitea again.

Use `-Source Gitea` only to reinstall Flux in a cluster where Gitea still runs and the Secret `flux-system/flux-system-gitea` exists.

### Rebuild without a Backup

Without a backup, Gitea starts empty. Push the mirror to a new `ondrej-group/k3s-gitops` repository, recreate the bot users, tokens, Actions variables and secrets, branch protection, webhook, and `preview` label, rotate the SOPS tokens with the two scripts, and let CI rebuild the images.

## Checks

- Pods: `kubectl -n gitea get pods,helmreleases`
- Logs: `kubectl -n gitea logs deployment/gitea -c gitea`
- Runner: Gitea → Site Administration → Actions → Runners, or `kubectl -n gitea logs gitea-actions-runner-0 -c runner`
- Disk: `kubectl -n gitea exec deploy/gitea -c gitea -- du -sh /data/packages /data/git` (the volume has 10Gi; registry packages use most of it)
