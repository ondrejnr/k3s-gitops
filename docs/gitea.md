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

## Mirrors

The old Gitea Actions `mirror` workflow also pushed a copy to
`gitlab.com/ondrej-group/k3s-gitops` (project id 87985976, private, owned by
`ondrejgulkas`). Since 2026-12-22 that project is kept current: the internal
GitLab CI job `mirror:gitlabcom` (`scripts/ci/mirror_gitlabcom.sh`) force-pushes
the self-hosted `main` and tags to gitlab.com after every push (and on the
5-minute schedule) using the write-enabled project deploy key `lab-ci-mirror`.
The private half of that key is the protected CI variable
`GITLABCOM_MIRROR_SSH_KEY_B64`; rotate both together.

The self-hosted GitLab at
`https://192.168.93.10/gitlab/ondrej-group/k3s-gitops` is the single source of
truth (CI runner, Flux, Stategraph Orchestration). `gitlab.com/ondrej-group/k3s-gitops`
and `github.com/ondrejnr/k3s-gitops` are synced read-only copies for viewing
and evidence; do not push to either mirror by hand.