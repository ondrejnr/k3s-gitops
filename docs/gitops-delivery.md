# GitOps Delivery

Commits to `main` reach the cluster without hand-edited image pins, and GitLab shows whether each sync worked. Merge requests labelled `preview` get a temporary copy of the demo app.

```text
commit on main --> CI builds image --> registry tag main-<pipeline IID>-<short SHA>
                                              |
     Flux image-reflector-controller scans the tag (every 3 min)
                                              |
     image-automation-controller pushes flux/image-updates + opens MR "chore(images): ..."
                                              |
     MR pipeline passes --> GitLab auto-merges --> Flux applies main --> commit status in GitLab
```

## Components

| Piece | Where | Purpose |
| --- | --- | --- |
| notification-controller | `flux-system/gotk-components.yaml` | Sends Flux events to GitLab |
| image-reflector-controller, image-automation-controller | `flux-system/gotk-components.yaml` | Scan registry tags and update image references in Git |
| Provider/Alert `gitlab-status` | `clusters/k3s-lab/flux-notifications.yaml` | Commit status on the applied `main` commit for every Kustomization |
| ImageRepository, ImagePolicy, ImageUpdateAutomation | `clusters/k3s-lab/image-automation.yaml` | Pick the newest `main-*` tag per app and open the update MR |
| Flux Operator 0.64.0 | `clusters/k3s-lab/flux-operator/` | Only the ResourceSet APIs; it does not manage Flux itself (there is no FluxInstance) |
| Preview ResourceSet | `clusters/k3s-lab/previews/` | One GitRepository + Kustomization per labelled MR |
| Preview manifests | `deploy/preview/demo/` | Deployment, Service, and Ingress with `${MR_ID}` and `${COMMIT_SHA}` |

The cluster sits behind the laptop NAT, so GitLab webhooks cannot reach it. Everything polls instead.

## Image Updates

CI pushes two tags for every default-branch image: the full commit SHA (used by previews and existing pins) and `main-<pipeline IID>-<short SHA>`. The ImagePolicies sort the `main-*` tags by pipeline IID, and the 40-character SHA tags are excluded from scanning.

The image lines carry setter markers such as `# {"$imagepolicy": "flux-system:demo"}` in `demo.yaml`, `labops.yaml`, and `telemetry/deployment.yaml`. The automation rewrites them to `image:tag@sha256:digest`, the same digest-pinned format used before.

Every run force-pushes `flux/image-updates` from the latest `main` plus the new pins, then creates or updates the MR with auto-merge enabled. The MR changes only `clusters/**`, so it builds no images and cannot loop. Three apps can finish building at different times, so one release may update the branch up to three times before GitLab merges it.

- Check: `kubectl -n flux-system get imagepolicies,imageupdateautomations` and `kubectl get imagerepositories -A`
- Run now: `flux -n flux-system reconcile image update k3s-lab`
- Pause: `flux -n flux-system suspend image update k3s-lab`. Pins then stay as they are until you resume it or edit them by hand.

## Commit Status

The `gitlab-status` Alert reports every Kustomization result on the commit it applied (GitLab → Code → Commits, or the pipeline widget of the merged MR). Each Kustomization appears as a separate status, for example `kustomization/demo/...`.

## Merge Request Previews

1. Add the label `preview` to a merge request that changes the demo app. If the MR pipeline already ran, run it again so `build-image` pushes `demo:<commit SHA>`.
2. Within about three minutes Flux Operator creates `preview/demo-mr-<id>`. It retries every two minutes until the image exists.
3. Open `http://192.168.93.10/preview/mr-<id>/`. Flux posts a comment on the MR and a commit status on its head commit.
4. New commits redeploy the preview. Removing the label, closing, or merging the MR deletes it.

Limits: at most five previews (`filter.limit`), and the `preview` namespace has a ResourceQuota of six pods, 300m CPU, and 256Mi memory in requests. The preview pulls with the `preview/gitlab-registry` Secret, a copy of the demo pull secret. The footer links of the demo page are absolute, so they point to the production `/demo` app.

- Check: `kubectl -n preview get resourcesetinputproviders,resourcesets,kustomizations,pods`
- Inputs: `kubectl -n preview get resourcesetinputprovider demo-merge-requests -o jsonpath='{.status.exportedInputs}'`

## GitLab Token

Commit statuses, MR comments, and the MR list use a GitLab personal access token with the `api` scope (`secrets\gitlab-flux-token.txt`, off Git). `scripts\Set-FluxGitLabToken.ps1` checks the token against the GitLab API and writes two SOPS files: `flux-system-gitlab-flux-token.sops.yaml` and `preview-gitlab-token.sops.yaml`. Rerun it before the token expires and commit the result through a merge request.

The token acts as its owner: GitLab shows statuses and comments under that account. A dedicated bot account or project access token with the `api` scope limits the impact if the token leaks. Image update MRs do not use this token; Flux pushes with its SSH deploy key, and GitLab merges them as the key owner.

## Risks and Recovery

- If an image update breaks an app, revert the `chore(images)` merge commit in GitLab and suspend the automation until a fixed image is built.
- Auto-merge depends on the MR pipeline. A failed pipeline leaves the MR open; the next push from Flux retries it.
- Every default-branch build adds tags to the registry. Configure a registry cleanup policy that keeps the newest `main-*` tags and the SHA tags still pinned in Git.
- The ephemeral VM (`scripts\Invoke-EphemeralK3s.ps1`) also applies `gotk-components.yaml`, so it starts the three extra controllers as well.
