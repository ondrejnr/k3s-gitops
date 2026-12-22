# GitOps Delivery

Commits to `main` reach the cluster without hand-edited image pins, and private GitLab shows whether each sync worked. Merge requests labelled `preview` get a temporary copy of the demo app. The self-managed GitLab on `cloud-worker` (restored 2026-12-22) is the single source of truth; GitHub `github.com/ondrejnr/k3s-gitops` (`mirror:github`) and `gitlab.com/ondrej-group/k3s-gitops` (`mirror:gitlabcom`) are outbound mirrors only, kept for evidence and viewing. Gitea and the GitHub-polling `lab-ci` service are retired. Every Secret in the repository is SOPS-encrypted; see [secrets-sops.md](secrets-sops.md).

```text
commit on main --> GitLab CI builds image --> registry tag main-<UTC timestamp>-<short SHA>
                                              |
     Flux image-reflector-controller scans the tag (every 3 min)
                                              |
     image-automation-controller pushes flux/image-updates
                                              |
     image-updates CI job opens MR "chore(images): ..." and waits for validation
                                              |
     merge_request_event passes --> GitLab merges --> webhook --> Flux applies main --> commit status in GitLab
```

## Components

| Piece | Where | Purpose |
| --- | --- | --- |
| notification-controller | `flux-system/gotk-components.yaml` | Sends Flux events to GitLab and receives its push/tag webhook |
| image-reflector-controller, image-automation-controller | `flux-system/gotk-components.yaml` | Scan registry tags (`192.168.93.10:30500`) and update image references in Git |
| Receiver `gitlab` | `clusters/k3s-lab/flux-receiver.yaml` | GitLab `Push Hook` / `Tag Push Hook` webhook; Flux fetches `main` immediately |
| Provider/Alert `gitlab-status` | `clusters/k3s-lab/flux-notifications.yaml` | Commit status on the applied `main` commit for main-repo Kustomizations (`kustomize.toolkit.fluxcd.io/name: flux-system`) |
| Provider/Alert `github-status` | `clusters/k3s-lab/flux-notifications.yaml` | The same sync result on the GitHub mirror; mirrored commits keep the same SHAs |
| In-cluster registry | `clusters/k3s-lab/lab-registry/` (kube-system) | `registry:2` on NodePort `30500`, TLS from the lab CA, anonymous pulls in the lab network, 10Gi local-path PVC |
| CI job `terrateam_job` | `.gitlab-ci.yml`, Stategraph `terrateam-template` include | Stategraph Orchestration plan/apply on merge requests; pinned to the `lab-validation` runner tag |
| ImageRepository, ImagePolicy, ImageUpdateAutomation | `clusters/k3s-lab/image-automation.yaml` | Pick the newest `main-*` tag per app and push `flux/image-updates` |
| CI job `image-updates` | `.gitlab-ci.yml`, `scripts/ci/gitlab_image_updates.py` | Opens/reuses the MR using `LAB_AUTOMATION_TOKEN` and squash-merges once the `merge_request_event` pipeline succeeds |
| CI job `mirror:github` | `.gitlab-ci.yml`, `scripts/ci/mirror_github.sh` | One-way force mirror from GitLab `main` and tags to GitHub using `GH_MIRROR_TOKEN` (push + 5-minute schedule) |
| CI job `mirror:gitlabcom` | `.gitlab-ci.yml`, `scripts/ci/mirror_gitlabcom.sh` | One-way force mirror from self-hosted GitLab `main` and tags to `gitlab.com/ondrej-group/k3s-gitops` using the write-enabled deploy key `lab-ci-mirror` (`GITLABCOM_MIRROR_SSH_KEY_B64`) (push + 5-minute schedule) |
| Flux Operator 0.64.0 | `clusters/k3s-lab/flux-operator/` | ResourceSet APIs and the Flux Web UI at `https://192.168.93.10/` |
| Preview ResourceSet | `clusters/k3s-lab/previews/` | One GitRepository + Kustomization per labelled MR, with an MR note and a commit status |
| Preview manifests | `deploy/preview/demo/` | Deployment, Service, and Ingress with `${MR_ID}` and `${COMMIT_SHA}` |

## GitLab Delivery Architecture

The private GitLab instance lives at `https://192.168.93.10/gitlab/` (API root mapped at `https://192.168.93.10/api/v4/` via Traefik) and uses the lab CA (`clusters/k3s-lab/authentik-ca.crt`). Validation and Kaniko container builds run on the project runner tagged `lab-validation`. Manual host VM tests (`vmware:smoke`, `vmware:semaphore`) run only from `main` on the protected project runner tagged `vmware-workstation`.

The container registry is the in-cluster `lab-registry` (`registry:2` in kube-system, NodePort `192.168.93.10:30500`, TLS from the lab CA, data on a 10Gi local-path PVC). Pulls are anonymous inside the lab network; CI pushes with GitLab's built-in `CI_REGISTRY_*` job credentials. Kaniko builds without privileged mode or a Docker socket: merge-request builds push only the head SHA tag, while `main` builds publish both the commit SHA and `main-<UTC timestamp>-<short SHA>`.

## Image Updates

The `demo` and `telemetry` CI jobs push two tags for every `main` image: the full commit SHA (used by previews) and `main-<UTC timestamp>-<short SHA>`. The ImagePolicies sort the `main-*` tags by the timestamp, and the 40-character SHA tags are excluded from scanning. The ImageRepositories access the anonymous registry from the `flux-system` namespace and trust the `lab-ca` Secret.

The image lines carry setter markers such as `# {"$imagepolicy": "flux-system:demo"}` in `demo.yaml` and `telemetry/deployment.yaml`. The automation rewrites them to `image:tag@sha256:digest`.

Flux pushes `flux/image-updates`, and the GitLab `image-updates` job creates or reuses the merge request, waits for a real `merge_request_event` pipeline, and squash-merges with branch deletion when validation succeeds.

`flux/image-updates` must stay unprotected. Flux bases each push on the existing remote branch, so after a squash merge that branch has to disappear. GitLab never auto-deletes a protected branch; the next Flux commit would then start from the pre-merge base and leave the MR in conflict with `main`. Because the `image-updates` job runs on this branch, `LAB_AUTOMATION_TOKEN` has to be masked with protected disabled.

- Check: `kubectl -n flux-system get imagepolicies,imageupdateautomations` and `kubectl get imagerepositories -A`
- Run now: `flux -n flux-system reconcile image update k3s-lab`
- Pause: `flux -n flux-system suspend image update k3s-lab`

## Commit Status

The `gitlab-status` Alert reports every main-repository Kustomization result on the commit it applied (filtered by `kustomize.toolkit.fluxcd.io/name: flux-system` so Kustomizations sourced from `stategraph-private` do not post against project 1).

## Merge Request Previews

1. Add the label `preview` to a merge request that changes `app/**`. `build:demo` builds and pushes `demo:<head SHA>`.
2. Within about three minutes Flux Operator creates `preview/demo-mr-<iid>`. It retries every two minutes until the image exists.
3. Open `http://192.168.93.10/preview/mr-<iid>/`. Flux posts a comment on the MR and a commit status on its head commit.
4. New commits redeploy the preview. Removing the label, closing, or merging the MR deletes it.

Limits: at most five previews (`filter.limit`), and the `preview` namespace has a ResourceQuota of six pods, 300m CPU, and 256Mi memory in requests. The preview pulls from the anonymous registry (node trust via `lab-ca`) and clones with `preview/gitlab-token` (`ca.crt` included).

- Check: `kubectl -n preview get resourcesetinputproviders,resourcesets,kustomizations,pods`
- Inputs: `kubectl -n preview get resourcesetinputprovider demo-merge-requests -o jsonpath='{.status.exportedInputs}'`

## Tokens

Flux and previews use SOPS-encrypted GitLab credentials in `clusters/k3s-lab/secrets/gitlab.sops.yaml` (`flux-system-gitlab`, `flux-system-gitlab-private`, `gitlab-webhook-token`, `preview/gitlab-token`; the legacy `*/gitlab-registry` entries are unused now that registry pulls are anonymous). Stategraph Orchestration uses `clusters/k3s-lab/secrets/stategraph-gitlab.sops.yaml` (`gitlab-app-id`, `gitlab-app-secret`, `gitlab-access-token` from the `stategraph-bot` user and the `Stategraph Orchestration` OAuth app). CI automation uses masked project variables: `LAB_AUTOMATION_TOKEN` (unprotected, so the job can run on `flux/image-updates`) and `GH_MIRROR_TOKEN` (protected, only used on `main`).

## Risks and Recovery

- If an image update breaks an app, revert the `chore(images)` commit through a merge request and suspend the automation until a fixed image is built.
- Auto-merge depends on the `merge_request_event` pipeline. A failed check leaves the MR open.
- Do not add `flux/*` or `flux/image-updates` to protected branches. If an image MR reports `has_conflicts=true`, the stale branch survived a squash merge: close the MR, delete `flux/image-updates`, and let Flux recreate it from `main` (annotate `ImageUpdateAutomation` `k3s-lab` with `reconcile.fluxcd.io/requestedAt` to run immediately).
- The ephemeral VM (`scripts\Invoke-EphemeralK3s.ps1`) also applies `gotk-components.yaml` and reconciles from GitLab over `CI_JOB_TOKEN` or `GITLAB_TOKEN`.
