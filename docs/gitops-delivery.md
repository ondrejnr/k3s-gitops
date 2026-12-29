# GitOps Delivery

`github.com/ondrejnr/k3s-gitops` (public since 2026-12-21) is the single source of truth. Flux applies everything in `clusters/k3s-lab` from it; image pins are updated automatically. Pull requests labelled `preview` get a temporary copy of the demo app. GitLab and Gitea are retired. Every Secret in the repository is SOPS-encrypted; see [Repository visibility](#repository-visibility).

```text
commit on main / open PR --> lab-ci on cloud-worker (polls GitHub, every 45 s)
                              |-- manifests, terraform, test-telemetry checks
                              |-- podman build demo + telemetry (when app/** changed)
                              `--> in-cluster registry 192.168.93.10:30500
                                   (main-<UTC timestamp>-<short SHA> + <SHA> tags)
                                   and commit statuses lab-ci/* on GitHub
                  Flux image-reflector scans the registry (every 3 min)
                  Flux image-automation pushes the rewritten pins to main
                  Flux applies main --> commit status on GitHub (flux-system/github-status)
```

## GitHub Actions is blocked, lab-ci replaces it

GitHub Actions does not run on this account because of a billing lock.

- While the repository was private, every workflow ended in `startup_failure`
  before any runner was assigned, even a trivial `echo` workflow, a
  self-hosted runner job, and a fresh probe repository.
- The repository was made public on 2026-12-21 to test whether the free
  public-repository include would help. It does not: the dispatched `ci` run
  ([run 50731260583](https://github.com/ondrejnr/k3s-gitops/actions/runs/50731260583))
  created the `manifests`, `terraform` and `test-telemetry` jobs, but each one
  completed `failure` with no runner and the run summary reported:
  **"The job was not started because your account is locked due to a billing issue."**
  The lock is account-level, so public visibility does not lift it.
- The three workflows (`build`, `ci`, `image-updates`) are therefore disabled
  on GitHub (`disabled_manually`) so pushes do not create failing runs. Their
  files stay in `.github/workflows` for when billing is fixed; re-enable them
  in the Actions tab or with `gh workflow enable <file>` after resolving the
  lock in GitHub **Settings → Billing and plans** (payment method, spending
  limit) or with GitHub Support ("Billing and payments").

The active pipeline is **lab-ci**:

- `lab-ci/lab_ci.py` runs as `lab-ci.service` on `cloud-worker` (rootful
  podman is installed there). It polls GitHub every 45 seconds for new commits
  on `main` and new heads of open pull requests.
- For every new commit it posts `lab-ci/manifests`, `lab-ci/terraform` and
  `lab-ci/test-telemetry` commit statuses, then runs the same commands as
  `.github/workflows/ci.yml` (`scripts/ci/validate-manifests.sh`,
  `scripts/ci/validate-terraform.sh`, telemetry pytest in `python:3.12-slim`).
- When the commit changed `app/**` and all checks pass, it builds `demo` and
  `telemetry` with podman and pushes `<SHA>` and `main-<UTC timestamp>-<short SHA>`
  tags to the in-cluster registry, reported as `lab-ci/images`. On pull
  requests only the `<SHA>` tags are pushed, which is what previews pull.
- Flux image automation still pushes the rewritten pins to `main` directly
  (`ImageUpdateAutomation` `push.branch: main`); lab-ci validates that commit
  too and skips the image build because `app/**` did not change.

## Components

| Piece | Where | Purpose |
| --- | --- | --- |
| GitRepository `flux-system` | `clusters/k3s-lab/flux-system/gotk-sync.yaml` | `https://github.com/ondrejnr/k3s-gitops.git`, auth Secret `flux-system-github` (SOPS) |
| Provider/Alert `github-status` | `clusters/k3s-lab/flux-notifications.yaml` | Commit status on the applied GitHub commit for main-repo Kustomizations |
| `lab-ci/` | `lab_ci.py`, `lab-ci.service`, `install.sh`, `lab-ci.env.example` | Active CI: polls GitHub, runs checks, builds and pushes images, reports `lab-ci/*` commit statuses |
| `.github/workflows/ci.yml` | manifests / terraform / test-telemetry checks | Disabled on GitHub (`disabled_manually`); the same checks run in lab-ci |
| `.github/workflows/build.yml` | demo and telemetry image builds with buildx to GHCR | Disabled; lab-ci builds to the in-cluster registry instead |
| `.github/workflows/image-updates.yml` + `scripts/ci/github_image_updates.py` | opens/reuses the Flux update PR, waits for checks, squash-merges | Disabled; ImageUpdateAutomation pushes to `main` directly |
| In-cluster registry | `clusters/k3s-lab/lab-registry/` (kube-system) | `registry:2` on `k3s-cp`, reachable at `192.168.93.10:30500` through an ingress-nginx **TCP passthrough** (`tcp` values map `"30500": "kube-system/lab-registry:5000"`; the Service itself is a plain ClusterIP), TLS from `headlamp-tls` (lab CA), anonymous in the lab network, data on a 10Gi local-path PVC |
| ImageRepository / ImagePolicy / ImageUpdateAutomation | `clusters/k3s-lab/image-automation.yaml` | Scan `192.168.93.10:30500/ondrej-group/k3s-gitops/{demo,telemetry}`, push rewritten pins to `main` |
| Previews | `clusters/k3s-lab/previews/`, `deploy/preview/demo/` | ResourceSetInputProvider `GitHubPullRequest` (label `preview`), GitHub PR comments and commit statuses |
| Flux Operator Web UI | `clusters/k3s-lab/flux-operator/` | ResourceSets and the Flux Web UI at `https://192.168.93.10/` |
| GitOps Self-Service Portal | `app/gitops-portal/`, `clusters/k3s-lab/gitops-portal/` | Authentik OIDC (SSO) protected form at `https://192.168.93.10/portal` that creates a GitLab branch/commit/MR for `stategraph-lab`; SQLite audit on PVC; see `app/gitops-portal/README.md` |

## lab-ci installation and operation

Install or re-install from a checkout on the runner host (`cloud-worker`):

```bash
# fine-grained PAT: Contents read, Commit statuses write (same ondrejnr PAT as github.sops.yaml)
GITHUB_TOKEN=github_pat_... bash lab-ci/install.sh
```

The installer copies `lab_ci.py` to `/opt/lab-ci`, the unit to
`/etc/systemd/system/lab-ci.service`, the lab CA to
`/etc/containers/certs.d/192.168.93.10:30500/ca.crt` and system trust, writes
the environment (mode 0600) to `/etc/lab-ci/lab-ci.env`, installs `unzip` and
enables the service. Useful commands on `cloud-worker`:

```bash
systemctl status lab-ci
journalctl -u lab-ci -f
cat /var/lib/lab-ci/state.json          # last processed main SHA and PR heads
ls -l /var/lib/lab-ci/logs              # per-job logs, kept 14 days
echo main > /var/lib/lab-ci/rerun       # re-run main (write a PR number to re-run that PR)
```

A rerun of `main` validates and rebuilds both images with a fresh release tag.
Logs also identify the failing job in the commit status description
(`exit 1; log 20261220T...-deadbeef-manifests.log`).

## Manual image builds (fallback)

If `cloud-worker` or lab-ci is unavailable, build manually (podman, git,
skopeo and tar are installed there):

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
- GitHub Actions secret: `AUTOMATION_TOKEN` (same token, for the dormant
  image-updates workflow; unused while Actions is blocked).
- lab-ci reads the same fine-grained PAT from `/etc/lab-ci/lab-ci.env` on
  `cloud-worker` (root only, mode 0600). After rotating the PAT update
  `/etc/lab-ci/lab-ci.env`, run `systemctl restart lab-ci`, and refresh
  `github.sops.yaml` and `AUTOMATION_TOKEN` separately.
- Local git: `origin` is `git@github.com:ondrejnr/k3s-gitops.git` using the
  SSH key `~/.ssh/id_ed25519_github`; HTTPS pushes use the token stored in the
  Windows Credential Manager.

## Repository visibility

The repository is public since 2026-12-21. This was tested as a way around the
Actions billing lock (public repositories get free standard GitHub-hosted
runners) and did not help, because the lock is on the account itself. What
this means while it stays public:

- Every Secret is stored as a SOPS/age encrypted `*.sops.yaml` file; the age
  private key never enters the repository (it stays on the Windows lab host and
  in the in-cluster `sops-age` Secret). Plaintext credentials, tokens and
  private keys are not tracked and were not found in the git history.
- GitHub secret scanning and push protection are enabled for the repository.
- The manifests still expose internal topology (lab IPs, hostnames, service
  URLs). If free public runners are no longer the goal, switch it back to
  private once the billing lock is resolved.

## Risks and Recovery

- The in-cluster registry is a single local-path volume on `k3s-cp`; it is image
  storage, not a backup. Images can be rebuilt from the source on GitHub.
- lab-ci is a single poller on `cloud-worker`. If that host is down, commits
  get no `lab-ci/*` statuses and images are not rebuilt until it is back (the
  service polls and catches up on the latest `main` on start). Manual builds
  remain the fallback; Flux keeps running from the last good registry tags.
- If an image update breaks an app, revert the `chore(images)` commit on `main`
  and push a fixed image.
- Internal GitLab VMs (`lab-gitlab`, `lab-gitlab-ci`) on `cloud-worker` are
  running only for Stategraph Orchestration and its `lab-validation` runner
  (GitHub stays the Flux source of truth); see
  [runbooks.md](runbooks.md#gitea-retired-and-gitlab-vm). The gitlab.com project
  `ondrej-group/k3s-gitops` is archived.