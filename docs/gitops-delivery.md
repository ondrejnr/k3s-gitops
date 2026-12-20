# GitOps Delivery

`github.com/ondrejnr/k3s-gitops` (private) is the single source of truth. Flux applies everything in `clusters/k3s-lab` from it; image pins are updated automatically. Pull requests labelled `preview` get a temporary copy of the demo app. GitLab and Gitea are retired.

```text
commit on main --> GitHub Actions build.yml --> in-cluster registry 192.168.93.10:30500
                                                     (main-<UTC timestamp>-<short SHA> + <SHA> tags)
                  Flux image-reflector scans the registry (every 3 min)
                  Flux image-automation pushes the rewritten pins to main
                  Flux applies main --> commit status on GitHub (flux-system/github-status)
```

## Current status of GitHub Actions (important)

GitHub Actions does not run for this account: every workflow on a private
repository ends in `startup_failure` before any runner is assigned, and even a
public repository job fails with no runner. This is an account/billing
restriction on the GitHub side. The workflows in `.github/workflows` are kept
ready for when the account can run Actions; until then:

- `main` is updated directly (pushes, or the Flux image-update commit).
- Image builds are done manually on `cloud-worker` with podman and pushed to
  the in-cluster registry (see below).
- Flux image automation pushes to `main` directly (`ImageUpdateAutomation`
  `push.branch: main`), so it works without any CI.

## Components

| Piece | Where | Purpose |
| --- | --- | --- |
| GitRepository `flux-system` | `clusters/k3s-lab/flux-system/gotk-sync.yaml` | `https://github.com/ondrejnr/k3s-gitops.git`, auth Secret `flux-system-github` (SOPS) |
| Provider/Alert `github-status` | `clusters/k3s-lab/flux-notifications.yaml` | Commit status on the applied GitHub commit for main-repo Kustomizations |
| `.github/workflows/ci.yml` | manifests / terraform / test-telemetry checks | Runs on push and pull request (when Actions is usable) |
| `.github/workflows/build.yml` | demo and telemetry image builds with buildx to GHCR | Intended CI build (blocked until Actions works); tags `<sha>` and on main `main-<UTC timestamp>-<short SHA>` |
| `.github/workflows/image-updates.yml` + `scripts/ci/github_image_updates.py` | opens/reuses the Flux update PR, waits for checks, squash-merges | Intended auto-merge path (blocked until Actions works) |
| In-cluster registry | `clusters/k3s-lab/lab-registry/` (kube-system) | `registry:2` on `k3s-cp`, NodePort `30500`, TLS from `headlamp-tls` (lab CA), anonymous in the lab network, data on a 10Gi local-path PVC |
| ImageRepository / ImagePolicy / ImageUpdateAutomation | `clusters/k3s-lab/image-automation.yaml` | Scan `192.168.93.10:30500/ondrej-group/k3s-gitops/{demo,telemetry}`, push rewritten pins to `main` |
| Previews | `clusters/k3s-lab/previews/`, `deploy/preview/demo/` | ResourceSetInputProvider `GitHubPullRequest` (label `preview`), GitHub PR comments and commit statuses |
| Flux Operator Web UI | `clusters/k3s-lab/flux-operator/` | ResourceSets and the Flux Web UI at `https://192.168.93.10/` |

## Image builds (manual until Actions works)

Build on `cloud-worker` (podman, git, skopeo and tar are installed there):

```bash
# fetch the repo at a commit (PAT with contents:read)
curl -fsSL -H "Authorization: Bearer $GH_TOKEN" \
  https://api.github.com/repos/ondrejnr/k3s-gitops/tarball/main -o src.tar.gz
tar xzf src.tar.gz -C src --strip-components=1
SHORT=$(git rev-parse --short=8 HEAD)   # or take the commit SHA from the API
TS=$(date -u +%Y%m%d%H%M%S)
podman build --network host --build-arg APP_VERSION=1.1.0 --build-arg VCS_REF=$SHA \
  -t 192.168.93.10:30500/ondrej-group/k3s-gitops/demo:main-$TS-$SHORT \
  -t 192.168.93.10:30500/ondrej-group/k3s-gitops/demo:$SHA -f src/app/Dockerfile src/app
podman build --network host --build-arg VCS_REF=$SHA \
  -t 192.168.93.10:30500/ondrej-group/k3s-gitops/telemetry:main-$TS-$SHORT \
  -t 192.168.93.10:30500/ondrej-group/k3s-gitops/telemetry:$SHA -f src/app/telemetry/Dockerfile src/app/telemetry
podman push --tls-verify=false 192.168.93.10:30500/ondrej-group/k3s-gitops/demo:main-$TS-$SHORT
# ... same for the other tags
```

Flux then picks the new `main-*` tag, updates the pins on `main` and rolls the
workloads. The registry is anonymous; the TLS certificate is signed by the lab
CA (nodes and the image reflector trust it).

## Image policy

`ImagePolicy` filters `^main-(?P<build>[0-9]+)-[0-9a-f]+$`, numerical order,
`digestReflectionPolicy: IfNotPresent`. The 40-character commit-SHA tags are
excluded from scanning and only exist for pull request previews.

## Previews

1. Add the label `preview` to a pull request that changes `app/**`.
2. Flux Operator creates `preview/demo-mr-<number>` from the `GitHubPullRequest`
   input provider and clones the PR head commit with the `preview/github-token` Secret.
3. Open `http://192.168.93.10/preview/mr-<number>/`. Flux posts a comment and a
   commit status on the PR.
4. Removing the label, closing, or merging the PR deletes the preview.

Limits: at most five previews (`filter.limit`); `preview` namespace quota is
six pods, 300m CPU, 256Mi memory in requests. The preview pulls the demo image
from the in-cluster registry by commit SHA.

- Check: `kubectl -n preview get resourcesetinputproviders,resourcesets,kustomizations,pods`
- Inputs: `kubectl -n preview get resourcesetinputprovider demo-merge-requests -o jsonpath='{.status.exportedInputs}'`

## Tokens

- `clusters/k3s-lab/secrets/github.sops.yaml`: `flux-system-github` (Flux
  GitRepository + notifications) and `preview/github-token` (previews). Both
  hold the `ondrejnr` fine-grained GitHub token (`username`, `password`,
  `token`).
- GitHub Actions secrets: `AUTOMATION_TOKEN` (same token, for the
  image-updates workflow).
- Local git: remote `github` uses the SSH key `~/.ssh/id_ed25519_github`;
  `origin` is kept only for reference and points at the retired self-hosted GitLab.

## Risks and Recovery

- The in-cluster registry is a single local-path volume on `k3s-cp`; it is image
  storage, not a backup. Images can be rebuilt from the source on GitHub.
- If an image update breaks an app, revert the `chore(images)` commit on `main`
  and push a fixed image.
- GitLab cloud-worker VMs (`lab-gitlab`, `lab-gitlab-ci`, `stategraph-smoke-vm`)
  were shut down and undefined on 2026-12-20; their qcow2 disks remain in
  `/var/lib/libvirt/images` on `cloud-worker` until the space is reclaimed.