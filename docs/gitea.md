# Gitea (retired)

Gitea was the lab's Git server, CI system and container registry until it was
retired in December 2026. A private self-managed GitLab replaced it, was
retired on 2026-12-20 and restored on 2026-12-22 as the single source of
truth; `github.com/ondrejnr/k3s-gitops` is an outbound mirror only. The
delivery architecture is described in [gitops-delivery.md](gitops-delivery.md).

## What was removed

- The `gitea` namespace (server and Actions runner), the `/git` and `/v2`
  ingress routes, the CNPG `gitea` database, the SOPS secrets and the token
  rotation scripts are gone from the repository and the cluster.
- 2026-12-20 the two leftover `Released` local-path volumes
  (`gitea/gitea-shared-storage-local`, 10Gi, and the Actions runner volume,
  1Gi) and their data directories on `k3s-cp` were deleted after verifying
  the final backup below. The cluster keeps no Gitea data.

## Final backups

`%USERPROFILE%\Documents\K3sLab\backups\gitea\` holds the last `gitea dump`
archives (newest: `gitea-20261218-170502.tar.gz`, about 240 MB, taken before
the retirement). Each archive contains:

- `gitea-db.sql`: the whole Gitea database (users, tokens, PRs, settings, Actions secrets).
- `repos/`: the bare repositories.
- `data/`: registry packages, avatars, Actions logs, JWT keys.
- `app.ini`: configuration including `SECRET_KEY` and `INTERNAL_TOKEN`.

The archives contain secrets: keep them as private as `secrets\`. There is no
off-site copy. To read old Gitea data, unpack an archive locally; there is no
Gitea to restore into.

## Abandoned mirrors

The old Gitea Actions `mirror` workflow also pushed a copy to
`gitlab.com/ondrej-group/k3s-gitops` (project id 87985976, private, owned by
`ondrejgulkas`). Nothing updates that repository automatically any more. On
2026-12-20 `main` there was fast-forwarded by hand and its 50 stale branches
were deleted, so it stopped at the old Gitea-era history (`9b37ac27`).

On 2026-12-22 the gitlab.com project was **archived** and its description now
points to the active self-hosted GitLab
(`https://192.168.93.10/gitlab/ondrej-group/k3s-gitops`), which is the single
source of truth. Do not confuse `gitlab.com/ondrej-group/k3s-gitops` with the
lab GitLab: the lab one is self-hosted on `cloud-worker` at
`https://192.168.93.10/gitlab/ondrej-group/k3s-gitops`. The gitlab.com
archived project can be deleted in its UI when no longer needed.