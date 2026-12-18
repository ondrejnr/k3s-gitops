# GitOps Delivery

Commits to `main` reach the cluster without hand-edited image pins, and Gitea shows whether each sync worked. Pull requests labelled `preview` get a temporary copy of the demo app. Gitea itself is described in [gitea.md](gitea.md).

```text
commit on main --> Gitea Actions builds image --> registry tag main-<UTC timestamp>-<short SHA>
                                              |
     Flux image-reflector-controller scans the tag (every 3 min)
                                              |
     image-automation-controller pushes flux/image-updates
                                              |
     image-updates workflow opens PR "chore(images): ..." and schedules the merge
                                              |
     manifests check passes --> Gitea merges --> webhook --> Flux applies main --> commit status in Gitea
```

## Components

| Piece | Where | Purpose |
| --- | --- | --- |
| notification-controller | `flux-system/gotk-components.yaml` | Sends Flux events to Gitea and receives its webhook |
| image-reflector-controller, image-automation-controller | `flux-system/gotk-components.yaml` | Scan registry tags and update image references in Git |
| Receiver `gitea` | `clusters/k3s-lab/flux-receiver.yaml` | Gitea push webhook; Flux fetches `main` at once instead of waiting for the 1-minute poll |
| Provider/Alert `gitea-status` | `clusters/k3s-lab/flux-notifications.yaml` | Commit status on the applied `main` commit for every Kustomization |
| ImageRepository, ImagePolicy, ImageUpdateAutomation | `clusters/k3s-lab/image-automation.yaml` | Pick the newest `main-*` tag per app and push the update branch |
| Workflow `image-updates` | `.gitea/workflows/image-updates.yml` | Opens the update PR as `ci-bot` and merges it when checks pass |
| Flux Operator 0.64.0 | `clusters/k3s-lab/flux-operator/` | ResourceSet APIs and the Flux Web UI at `https://192.168.93.10/`; it does not manage Flux itself (there is no FluxInstance) |
| Preview ResourceSet | `clusters/k3s-lab/previews/` | One GitRepository + Kustomization per labelled PR, with a PR comment and a commit status |
| Preview manifests | `deploy/preview/demo/` | Deployment, Service, and Ingress with `${MR_ID}` (the PR number) and `${COMMIT_SHA}` |

## GitLab validation during migration

The internal GitLab instance is at `https://192.168.93.10/gitlab/` and uses the same lab CA as Gitea. Its validation pipeline requires a project runner tagged `lab-validation`. It renders and checks the full manifest set and validates both Terraform configurations on merge requests without a backend, plan, or apply. The validation jobs do not need cluster credentials or registry write access.

The GitLab pipeline builds the same two application images on merge requests that change them, using the pinned daemonless Kaniko executor on the private runner without privileged mode or a Docker socket. `test:telemetry` runs the Python unit tests before its build. Merge-request builds publish only the full commit SHA tag to GitLab's registry. A push to the GitLab default branch would also publish `main-<UTC timestamp>-<short SHA>`, matching the ImagePolicy pattern; the live Flux sources still read Gitea, so this is staged behavior, not a deployment switch.

The internal registry endpoint is `192.168.93.10:30500` and uses the lab CA. The private control-plane proxy serves only `/v2/` and `/gitlab/jwt/auth`; the latter must be on the registry origin for registry clients to trust the authentication challenge. The expected image prefix is `192.168.93.10:30500/ondrej-group/k3s-gitops`. The manifests in `clusters/k3s-lab/gitlab-registry/` manage the proxy, not the GitLab VM or the registry storage. The migration merge request checks both live Gitea digests through the actual runner. This endpoint coexists with Gitea on port 443; it does not switch any live workload or Flux image policy.

The GitLab image-update coordinator runs only on pushes to the protected `flux/image-updates` branch, which allows Maintainer pushes and force-push while `main` still has no direct-push access. Its project access token is stored only as the protected, masked CI variable `LAB_AUTOMATION_TOKEN`. It creates or reuses the merge request, ensures an actual `merge_request_event` pipeline exists (not only the branch pipeline), waits for its result, and merges as a squash only if validation succeeds. If the merge-request pipeline fails, the MR remains open and `main` is unchanged. The coordinator is staged on the migration branch and not active on GitLab `main` yet. Preview deployment, Flux's live source, Gitea statuses and notifications, and Gitea's two-way GitHub synchronization are still to be migrated; do not retire Gitea or run both mirror writers.

## Image Updates

The `demo` and `telemetry` workflows push two tags for every `main` image: the full commit SHA (used by previews and existing pins) and `main-<UTC timestamp>-<short SHA>`. The ImagePolicies sort the `main-*` tags by the timestamp, and the 40-character SHA tags are excluded from scanning. The ImageRepositories pull with the `gitea-registry` Secrets and trust the `lab-ca` Secret.

The scanner's registry client treats the private address `192.168.93.10` as a plain-HTTP registry, but it talks to the registry over HTTPS. It therefore rejects Gitea's tag pagination links with `pagination URL scheme "https" does not match registry scheme "http"`. The IngressRoute `gitea-registry-tags` in `gitea/ingress.yaml` drops the `Link` header from tag lists. That is safe because Gitea returns up to the requested number of tags on one page, and Flux asks for 1000. If a repository ever exceeds 1000 tags, delete old ones (or add a Gitea package cleanup rule), because Gitea lists tags in name order and Flux would miss the newest `main-*` tags.

The image lines carry setter markers such as `# {"$imagepolicy": "flux-system:demo"}` in `demo.yaml` and `telemetry/deployment.yaml`. The automation rewrites them to `image:tag@sha256:digest`.

Every run force-pushes `flux/image-updates` from the latest `main` plus the new pins as `flux-bot`. The `image-updates` workflow then opens the PR (or reuses the open one) and schedules a squash merge for the new head commit once the required `manifests` check passes. It uses the `ci-bot` token rather than the job token, because PRs opened with the job token do not start workflows. The PR changes only `clusters/**`, so it builds no images and cannot loop. Three apps can finish building at different times, so one release may update the branch up to three times before Gitea merges it.

- Check: `kubectl -n flux-system get imagepolicies,imageupdateautomations` and `kubectl get imagerepositories -A`
- Run now: `flux -n flux-system reconcile image update k3s-lab`
- Pause: `flux -n flux-system suspend image update k3s-lab`. Pins then stay as they are until you resume it or edit them by hand.

## Commit Status

The `gitea-status` Alert reports every Kustomization result on the commit it applied (Gitea → repository → Commits, or the checks list of the merged PR). Each Kustomization appears as a separate status, for example `kustomization/demo/...`.

## Pull Request Previews

1. Add the label `preview` to a pull request that changes the demo app. The `preview` workflow builds and pushes `demo:<head SHA>`. Adding the label later also starts it.
2. Within about three minutes Flux Operator creates `preview/demo-mr-<number>`. It retries every two minutes until the image exists.
3. Open `http://192.168.93.10/preview/mr-<number>/`. Flux posts a comment on the PR and a commit status on its head commit.
4. New commits redeploy the preview. Removing the label, closing, or merging the PR deletes it.

Limits: at most five previews (`filter.limit`), and the `preview` namespace has a ResourceQuota of six pods, 300m CPU, and 256Mi memory in requests. The preview pulls with `preview/gitea-registry`. The footer links of the demo page are absolute, so they point to the production `/demo` app.

- Check: `kubectl -n preview get resourcesetinputproviders,resourcesets,kustomizations,pods`
- Inputs: `kubectl -n preview get resourcesetinputprovider demo-merge-requests -o jsonpath='{.status.exportedInputs}'`

## Tokens

Flux uses one `flux-bot` token (`write:repository`, `write:issue`) for the source, the image update pushes, commit statuses, PR comments, and the PR list. It is stored in `flux-system-gitea-git.sops.yaml` and `preview-gitea-token.sops.yaml`; the registry pull token is in `gitea-registry.sops.yaml`. Rotate them with `scripts\Set-FluxGiteaToken.ps1` and `scripts\Set-RegistryCredential.ps1` (see [gitea.md](gitea.md#sign-in-and-accounts)). Statuses and comments appear under `flux-bot`.

## Risks and Recovery

- If an image update breaks an app, revert the `chore(images)` commit through a PR and suspend the automation until a fixed image is built.
- Auto-merge depends on the `manifests` check. A failed check leaves the PR open; the next push from Flux retries it.
- Every `main` build adds tags to the Gitea registry, which shares the 10Gi Gitea volume. Delete old `main-*` versions in Gitea → ondrej-group → Packages, but keep the SHA tags still pinned in Git.
- The ephemeral VM (`scripts\Invoke-EphemeralK3s.ps1`) also applies `gotk-components.yaml`, so it starts the extra controllers as well.
