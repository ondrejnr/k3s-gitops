# Gitea (retired)

Gitea was the lab's Git server, CI system and container registry until it was
retired in December 2026. A private self-managed GitLab replaced it for a
short time and was retired on 2026-12-20 (briefly restored on 2026-12-22 and
now kept running only for Stategraph Orchestration); `github.com/ondrejnr/k3s-gitops`
is the single source of truth. The delivery architecture is described in
[gitops-delivery.md](gitops-delivery.md).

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
`ondrejgulkas`). It was briefly used as a staging mirror on 2026-12-22, then
**archived and turned off** the same day because a gitlab.com API token/OAuth
app is not available on the free plan. Nothing updates that repository
automatically any more; treat it as a read-only historical snapshot.

The self-managed GitLab and GitLab Runner VMs on `cloud-worker` (`lab-gitlab`,
`lab-gitlab-ci`) were shut down briefly on 2026-12-22 and then started again
with autostart enabled as the Stategraph Orchestration backend and its
`lab-validation` runner (project frozen at the pre-revert commit). The
`lab-gitlab` cluster routing (`clusters/k3s-lab/lab-gitlab.yaml`) and Stategraph
GitLab ingress were restored; `legacy-gitlab-redirect` was removed.
`github.com/ondrejnr/k3s-gitops` remains the single source of truth for Flux
and lab-ci (see [gitops-delivery.md](gitops-delivery.md)).