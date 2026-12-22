# GitOps Delivery

`gitlab.com/ondrej-group/k3s-gitops` (private) is the single source of truth since 2026-12-22. Flux applies everything in `clusters/k3s-lab` from it over SSH with the SOPS-managed write-enabled deploy key; GitHub `github.com/ondrejnr/k3s-gitops` (`mirror:github`) is the read-only evidence mirror. The former self-managed GitLab on `cloud-worker` is frozen and kept only for API-token-dependent features until a gitlab.com personal access token is created. Gitea and the GitHub-polling `lab-ci` service are retired. Every Secret in the repository is SOPS-encrypted; see [secrets-sops.md](secrets-sops.md).

```text
commit on main --> gitlab.com CI builds image --> registry tag main-<UTC timestamp>-<short SHA>
                                              |
     Flux image-reflector-controller scans the tag (every 3 min)
                                              |
     image-automation-controller pushes flux/image-updates to gitlab.com
                                              |
     manifests validates the branch, then merge:image-updates merges it to main and deletes the branch
                                              |
     gitlab.com poll/webhook --> Flux applies main --> GitHub status + GitHub mirror
```

## Components

| Piece | Where | Purpose |
| --- | --- | --- |
| notification-controller | `flux-system/gotk-components.yaml` | Sends Flux events to the GitHub mirror status provider |
| image-reflector-controller, image-automation-controller | `flux-system/gotk-components.yaml` | Scan registry tags (`192.168.93.10:30500`) and push `flux/image-updates` to gitlab.com |
| GitRepository `flux-system` | `clusters/k3s-lab/flux-system/gotk-sync.yaml` | Reads `ssh://git@gitlab.com/ondrej-group/k3s-gitops.git` every minute with Secret `flux-system-gitlab` (SSH deploy key `gitlabcom-flux-key`) |
| Provider/Alert `github-status` | `clusters/k3s-lab/flux-notifications.yaml` | Sync result on the GitHub mirror; mirrored commits keep the same SHAs |
| In-cluster registry | `clusters/k3s-lab/lab-registry/` (kube-system) | `registry:2` on NodePort `30500`, TLS from the lab CA, anonymous pulls in the lab network, 10Gi local-path PVC |
| CI job `terrateam_job` | `.gitlab-ci.yml`, Stategraph `terrateam-template` include | Stategraph Orchestration plan/apply on merge requests; pinned to the `lab-validation` runner tag (needs gitlab.com PAT/app configuration to trigger on gitlab.com) |
| ImageRepository, ImagePolicy, ImageUpdateAutomation | `clusters/k3s-lab/image-automation.yaml` | Pick the newest `main-*` tag per app and push `flux/image-updates` |
| CI job `merge:image-updates` | `.gitlab-ci.yml`, `scripts/ci/gitlabcom_merge_image_updates.sh` | gitlab.com auto-merge: after `manifests` passes on `flux/image-updates`, merges to `main` with the write-enabled deploy key `gitlabcom-ci-key` (`GITLABCOM_DEPLOY_SSH_KEY_B64`) and deletes the branch |
| CI job `image-updates` | `.gitlab-ci.yml`, `scripts/ci/gitlab_image_updates.py` | Legacy API-driven MR auto-merge on the self-hosted GitLab only (gated by `LAB_AUTOMATION_TOKEN`) |
| CI job `mirror:github` | `.gitlab-ci.yml`, `scripts/ci/mirror_github.sh` | One-way force mirror from gitlab.com `main` and tags to GitHub using `GH_MIRROR_TOKEN` (push + 5-minute schedule) |
| CI job `mirror:gitlabcom` | `.gitlab-ci.yml`, `scripts/ci/mirror_gitlabcom.sh` | Legacy internal mirror job, gated by `GITLABCOM_MIRROR_SSH_KEY_B64` (absent on gitlab.com, so skipped there) |
| Flux Operator 0.64.0 | `clusters/k3s-lab/flux-operator/` | ResourceSet APIs and the Flux Web UI at `https://192.168.93.10/` |
| Preview ResourceSet | `clusters/k3s-lab/previews/` | One GitRepository + Kustomization per labelled MR, with an MR note and a commit status |
| Preview manifests | `deploy/preview/demo/` | Deployment, Service, and Ingress with `${MR_ID}` and `${COMMIT_SHA}` |

## GitLab Delivery Architecture

The primary GitLab is `https://gitlab.com/ondrej-group/k3s-gitops` (private, project id 87985976). CI runs on the self-hosted project runner `lab-validation-gitlabcom` (runner id 61999547, tag `lab-validation`) in the `lab-validation-gitlabcom` container on the `lab-gitlab-ci` VM (`cloud-worker`). `manifests`, `terraform`, `test:telemetry` and the Kaniko builds need no GitLab API token; git access uses the write-enabled project deploy keys `gitlabcom-flux-key` (Flux read/push `flux/image-updates`) and `gitlabcom-ci-key` (`merge:image-updates` pushes `main`).

The container registry is the in-cluster `lab-registry` (`registry:2` in kube-system, NodePort `192.168.93.10:30500`, TLS from the lab CA, data on a 10Gi local-path PVC). Because gitlab.com's built-in registry coordinates point to `registry.gitlab.com`, the gitlab.com project defines `LAB_REGISTRY=192.168.93.10:30500`, `LAB_REGISTRY_IMAGE=192.168.93.10:30500/ondrej-group/k3s-gitops`, `LAB_REGISTRY_CA=/lab-ca.crt` (lab CA mounted into job containers by the runner), `LAB_REGISTRY_USER` and `LAB_REGISTRY_PASSWORD` (registry is anonymous push); `scripts/ci/build-image.sh` falls back to `CI_REGISTRY_*` on the self-hosted GitLab. Kaniko builds without privileged mode or a Docker socket: merge-request builds push only the head SHA tag, while `main` builds publish both the commit SHA and `main-<UTC timestamp>-<short SHA>`.

The legacy self-hosted GitLab at `https://192.168.93.10/gitlab/` still holds the old runner registration (`lab-validation` container, stopped 2026-12-22) and the Stategraph/previews tokens. Its runner is stopped and it is no longer a source of truth; do not push there. Features needing a gitlab.com API token (Flux `gitlab-status` commit statuses, MR previews, Stategraph GitLab Orchestration) remain on the internal instance until a gitlab.com PAT is created in the UI and stored in SOPS.

## Image Updates

The `demo` and `telemetry` CI jobs push two tags for every `main` image: the full commit SHA (used by previews) and `main-<UTC timestamp>-<short SHA>`. The ImagePolicies sort the `main-*` tags by the timestamp, and the 40-character SHA tags are excluded from scanning. The ImageRepositories access the anonymous registry from the `flux-system` namespace and trust the `lab-ca` Secret.

The image lines carry setter markers such as `# {"$imagepolicy": "flux-system:demo"}` in `demo.yaml` and `telemetry/deployment.yaml`. The automation rewrites them to `image:tag@sha256:digest`.

Flux pushes `flux/image-updates` to gitlab.com. On that branch the `manifests` job runs in the `validate` stage; when it passes, `merge:image-updates` (stage `publish`) merges the branch into `main` with the write-enabled deploy key `gitlabcom-ci-key` and deletes `flux/image-updates` so Flux recreates it from the new `main`. Any stale pipeline for a branch commit that was already merged/deleted fails at checkout (`couldn't find remote ref refs/heads/flux/image-updates`), which is harmless. On the old self-hosted GitLab the legacy `image-updates` job still exists behind `$LAB_AUTOMATION_TOKEN` and is not run on gitlab.com.

`flux/image-updates` must stay unprotected. Flux bases each push on the existing remote branch, so after the merge that branch has to disappear; otherwise the next Flux commit would start from the pre-merge base.

- Check: `kubectl -n flux-system get imagepolicies,imageupdateautomations` and `kubectl get imagerepositories -A`
- Run now: `flux -n flux-system reconcile image update k3s-lab`
- Pause: `flux -n flux-system suspend image update k3s-lab`

## Commit Status

The `github-status` Alert publishes every main-repository Kustomization result on the GitHub mirror; mirrored commits keep the same SHAs. GitLab.com commit statuses (`gitlab-status` Alert/Provider) are currently not configured because the Flux GitLab Secret now holds the SSH deploy key; add a separate API token Secret when a gitlab.com personal access token is created.

## Merge Request Previews

> Previews still use the legacy self-hosted GitLab API token (`preview/gitlab-token`); MR previews for gitlab.com require a gitlab.com personal access token and updating `clusters/k3s-lab/previews/`.

1. Add the label `preview` to a merge request that changes `app/**`. `build:demo` builds and pushes `demo:<head SHA>`.
2. Within about three minutes Flux Operator creates `preview/demo-mr-<iid>`. It retries every two minutes until the image exists.
3. Open `http://192.168.93.10/preview/mr-<iid>/`. Flux posts a comment on the MR and a commit status on its head commit.
4. New commits redeploy the preview. Removing the label, closing, or merging the MR deletes it.

Limits: at most five previews (`filter.limit`), and the `preview` namespace has a ResourceQuota of six pods, 300m CPU, and 256Mi memory in requests. The preview pulls from the anonymous registry (node trust via `lab-ca`) and clones with `preview/gitlab-token` (`ca.crt` included).

- Check: `kubectl -n preview get resourcesetinputproviders,resourcesets,kustomizations,pods`
- Inputs: `kubectl -n preview get resourcesetinputprovider demo-merge-requests -o jsonpath='{.status.exportedInputs}'`

## Tokens

Flux uses the SOPS-encrypted SSH deploy key in `clusters/k3s-lab/secrets/gitlab.sops.yaml` (`flux-system-gitlab`: `identity`, `identity.pub`, `known_hosts` for deploy key `gitlabcom-flux-key`, can_push). The same file still holds legacy self-hosted credentials (`flux-system-gitlab-private`, `gitlab-webhook-token`, `preview/gitlab-token`, unused `*/gitlab-registry` entries) for the internal VM; Stategraph Orchestration credentials are in `clusters/k3s-lab/secrets/stategraph-gitlab.sops.yaml` and still point to the internal GitLab.

gitlab.com project CI variables: `GITLABCOM_DEPLOY_SSH_KEY_B64` (base64 private key of `gitlabcom-ci-key`, unprotected because it runs on `flux/image-updates`), `GH_MIRROR_TOKEN` (protected/masked), and `LAB_REGISTRY`, `LAB_REGISTRY_IMAGE`, `LAB_REGISTRY_CA`, `LAB_REGISTRY_USER`, `LAB_REGISTRY_PASSWORD`. The internal GitLab still has `LAB_AUTOMATION_TOKEN`, `GH_MIRROR_TOKEN` and `GITLABCOM_MIRROR_SSH_KEY_B64` (legacy `mirror:gitlabcom`). Creating a gitlab.com personal access token or OAuth app is not possible through the gitlab.com REST API on this free account; it must be created in the GitLab.com UI.

## Risks and Recovery

- If an image update breaks an app, revert the `chore(images)` commit through a merge request and suspend the automation until a fixed image is built.
- Auto-merge on gitlab.com depends on the `manifests` job on `flux/image-updates`; a failed check leaves the branch in place for inspection.
- Do not add `flux/*` or `flux/image-updates` to protected branches. If `merge:image-updates` reports a conflict, fetch `main`, rebase `flux/image-updates`, or delete the branch and annotate `ImageUpdateAutomation` `k3s-lab` with `reconcile.fluxcd.io/requestedAt` to run again immediately.
- The ephemeral VM (`scripts\Invoke-EphemeralK3s.ps1`) applies `gotk-components.yaml` and reconciles `clusters/ephemeral` from gitlab.com over `CI_JOB_TOKEN` or `GITLAB_TOKEN`.
