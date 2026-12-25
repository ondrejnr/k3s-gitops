# Lab Runbooks

Operational notes for every service in the lab, grouped by component.

## Authentik

- Check: `kubectl -n authentik get pods,helmrelease`
- Logs: `kubectl -n authentik logs deployment/authentik-server`
- Worker liveness: `kubectl -n authentik exec deployment/authentik-worker -- ak healthcheck` checks that the worker responds, but not PostgreSQL.
- Worker readiness (including PostgreSQL): `kubectl -n authentik exec deployment/authentik-worker -- python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:9000/-/health/ready/', timeout=5).status)"`. Compare these live checks and restart counts with Event timestamps; old `Unhealthy` Events can remain after recovery.
- SSO blueprint: Authentik UI → Admin → Blueprints → `labops-sso-applications`.
- Restart: `kubectl -n authentik rollout restart deployment/authentik-server deployment/authentik-worker`

## CloudNativePG

- Check: `kubectl get clusters.postgresql.cnpg.io -A`
- Status detail: `kubectl -n postgres-lab get cluster pg-ha-lab -o wide`
- Databases: `authentik`, `semaphore`. Never delete PVCs while pods are Running.

## Demo website

- URL: `http://192.168.93.10/demo`
- Images are built by lab-ci on `cloud-worker` with podman whenever `app/**` changes on `main` (status `lab-ci/images`; see [gitops-delivery.md](gitops-delivery.md)) and pushed to the in-cluster registry at `192.168.93.10:30500/ondrej-group/k3s-gitops/demo`; Flux image automation picks the newest `main-*` tag and pushes the updated pin in `clusters/k3s-lab/demo.yaml` directly to `main`.
- Pull request previews: label the PR `preview`, then open `http://192.168.93.10/preview/mr-<number>/`.

## Stategraph

- Console: `https://164.5.250.37/` with Authentik OIDC sign-in (`https://164.5.250.37/auth/application/o/stategraph/`, Authentik application `Stategraph`, group `labops-sso-admins`).
- The standalone OSS server runs from `clusters/k3s-lab/stategraph` (namespace `stategraph`, HelmRelease chart `stategraph` 0.5.19, image `ghcr.io/stategraph/stategraph-server-oss:4.0.17`) on `cloud-worker`; the `stategraph` database and role live in `pg-ha-lab` (`clusters/k3s-lab/postgres-lab/stategraph-db.yaml`). The OSS edition runs Orchestration only; the Infrastructure-as-a-Database features (states, transactions, SQL, refactor, blast radius, gap analysis) are in the Enterprise image `ghcr.io/stategraph/stategraph-server` and need a `STATEGRAPH_LICENSE_KEY` (`stategraph.edition=enterprise`).
- GitLab Orchestration runs against the internal self-managed GitLab on `cloud-worker` (`https://192.168.93.10/gitlab/ondrej-group/k3s-gitops`, frozen at the 2026-12-22 pre-revert `main` because GitHub is the Flux source of truth): `clusters/k3s-lab/stategraph/helmrelease.yaml` sets `orchestration.gitlab` with SOPS secret `stategraph-gitlab` (`clusters/k3s-lab/secrets/stategraph-gitlab.sops.yaml`), `TERRAT_API_BASE=https://192.168.93.10/api`, and `clusters/k3s-lab/stategraph/gitlab-ingress.yaml` exposes `/api/v1/gitlab/events`, `/api/v1/work-manifests`, `/api/v1/compute-node` and `/api/gitlab/v1/...`. GitLab webhook id 3 posts project events to `https://192.168.93.10/api/v1/gitlab/events`. The `lab-validation` runner (in-cluster since 2026-12-25, tag `lab-validation`, Kubernetes executor) runs `terrateam_job` from the internal project's `.gitlab-ci.yml` (the template job needs the explicit `tags: [lab-validation]`). Terraform on GitHub is validated by lab-ci (`lab-ci/terraform` commit status); see [terraform.md](terraform.md).
- The console builds its "View on GitLab" links from a hardcoded `https://gitlab.com` root, so the HelmRelease postRenderer serves the static UI with the GitLab root rewritten to `https://192.168.93.10/gitlab`. The internal GitLab routing (`clusters/k3s-lab/lab-gitlab.yaml`) serves `/gitlab` and `/api/v4`; those links open the frozen internal project. Remove the workaround once the console honours the configured provider base URL.
- Check: `kubectl -n stategraph get helmrelease,pods,deploy`; health endpoints are `/health/live` and `/health/ready`.
- CLI on `cloud-worker`: `stategraph` 4.0.13 is installed from the Stategraph yum repository (`/usr/local/bin/stategraph`). The personal API key created in the console (`Get Started -> API Key -> Create API Key`, token name `UI-generated key`, id `8003bc2f-4a34-4eaa-b004-935e483a7750`) is stored only on `cloud-worker` in `/root/.stategraph/env` (mode 0600) with `STATEGRAPH_API_BASE=https://164.5.250.37`, `STATEGRAPH_TENANT_ID=6097b3d0-25e7-4dd5-8884-cf612373ed73`, `SSL_CERT_FILE` and `CURL_CA_BUNDLE=/etc/pki/tls/certs/ca-bundle.crt`; `/root/.bashrc` sources it. The `stategraph-web-ca` CA is installed in the `cloud-worker` system trust store (`/etc/pki/ca-trust/source/anchors/stategraph-web-ca.crt`) so the CLI can verify the console TLS certificate. A backup copy of the key is in `%USERPROFILE%\Documents\K3sLab\secrets\stategraph-api-key.txt`. Check: `. /root/.stategraph/env && stategraph user tenants list` and `stategraph user access-tokens list`.
- The console's `Get Started` wizard steps 1-2 (Create an API key, Configure CLI) work with the OSS server. Steps 3-5 (Import State via `stategraph import tf` / `stategraph states create`, Verify via `stategraph plan`, Orchestration with engine `stategraph`) require the Enterprise edition: the OSS server returns 404 for `/api/v1/tenants/<tenant>/states`, so state commands fail and Inventory/Insights/Analyze stay locked. Do not expect `stategraph.json` until a licence (`STATEGRAPH_LICENSE_KEY`) is available.
- GitHub Orchestration wiring (2026-12-21, OSS Orchestration, no licence needed): the GitHub App `stategraph-d0442877` (id 6332671) was created from the console (`Get Started -> Connect GitHub`; GitHub asks for sudo-mode verification first) and installed on account `ondrejnr` (installation id 195773276, repository `ondrejnr/k3s-gitops`). The installation is linked to the `Default` tenant in `tenant_vcs_installations` (provider `github`; equivalent to the console claim step, which needs a GitHub OAuth proof). The workflow file `.github/workflows/stategraph.yml` is on `main` at the repository root; when enabled, it uses the default workflow (`init`, `plan`) because the repo has no `.stategraph/config.yml` at the root (the OSS template with `conftest`/`checkov`/drift lives in `labs/stategraph/week4/gitops/.stategraph/config.oss.yml`). Test PR #2 and its `stategraph-demo` branch were closed/deleted on 2026-12-22, and the stuck work manifest `b5302c04-ab9b-48a4-9bef-f4e5999dce2a` was marked aborted (its job `failed`). The `Stategraph` Actions workflow is disabled manually while Actions billing is locked, so new PRs do not create stuck runs.
- GitHub needs a publicly trusted HTTPS endpoint for webhooks and runner callbacks, so `TERRAT_API_BASE` is `https://164-5-250-37.sslip.io/api` (sslip.io DNS resolves `164-5-250-37.sslip.io` to `164.5.250.37`; the GitHub App webhook URL is `https://164-5-250-37.sslip.io/api/github/v1/events`). The edge Caddy serves that hostname with a Let's Encrypt certificate (`auto_https` on; ACME data is an `emptyDir` at `/data`, so a recreated edge pod issues a fresh certificate; Let's Encrypt allows 5 duplicate certificates per week for the name). The console stays on `https://164.5.250.37` with the lab CA certificate; the Caddyfile sets `default_sni 164.5.250.37` so IP-literal clients (which send no SNI) still get the IP certificate. The IP site must be addressed as `https://164.5.250.37` (not the host-less `https://:443`), otherwise its manual certificate becomes a catch-all TLS policy and shadows the Let's Encrypt certificate. The GitHub App OAuth callback URLs still point at `https://164.5.250.37` (they are browsed by the user, whose browser trusts the Stategraph Web CA) because GitHub has no REST API to change them after creation, only the webhook URL can be patched (`PATCH /app/hook/config`).
- GitHub Actions is locked due to a billing issue on the `ondrejnr` account: the first `Stategraph` workflow run (dispatched by the App on `stategraph-demo`) had to be approved in the GitHub UI ("Approve and run") and the job then failed with "The job was not started because your account is locked due to a billing issue." Until billing is resolved at `https://github.com/settings/billing`, Orchestration plans cannot run; after that, re-enable the `Stategraph` workflow in GitHub Actions (`disabled_manually` since 2026-12-22) and open a fresh test PR (PR #2 and branch `stategraph-demo` no longer exist).
- Billing-free alternative (2026-12-22): `scripts/oxid-github-plan.sh` and `scripts/oxid-drift-issue.sh` call the GitHub REST API directly with the fine-grained PAT from the `flux-system-github` Secret (copied into the `stategraph` namespace as `oxid-github-token`), replacing GitHub Actions orchestration. `oxid-github-plan.sh <dir> <pr> <repo>` runs `oxid plan` and posts the result as a PR comment; `oxid-drift-issue.sh <repo>` scans every oxid workspace under `/root/oxid-lab` (recursively, only dirs with a `.oxid/` state) and opens one deduplicated GitHub issue per drifted workspace. The Kubernetes CronJob `stategraph/oxid-drift-issue` (`scripts/oxid-drift-cronjob.yaml`) runs the drift script on `cloud-worker` every 15 minutes; the pod needs `runAsUser: 0` plus `seLinuxOptions.type: spc_t` to read/write the hostPath mounts, and `/root/oxid-lab` must stay read-write because `oxid drift` writes to its SQLite state. Verified end-to-end: a simulated out-of-band change to `/root/oxid-lab/week4/drift/managed-drift.txt` produced issue "[Drift] week4/drift" with the real `oxid drift` output, and `oxid apply -auto-approve` cleared it. The lab workspaces were initialized with `oxid init && oxid apply -auto-approve` so drift checks are clean; the scripts are LF (Windows CRLF breaks the shebang) and run under `/bin/sh` (alpine has no bash).
- Edge and TLS: the `stategraph-edge` Deployment (Caddy, hostPorts 80/443 on the public node, `Recreate` strategy because the hostPorts block a rolling update) terminates TLS for `164.5.250.37` with the `stategraph-edge-tls` Secret issued by cert-manager from the dedicated `stategraph-web-ca` CA. Caddy serves the certificate on a host-less site (`https://:443`, matched by the IP SAN) because Caddy cannot serve TLS for a site addressed by a bare IP. It proxies `/auth/` and `/outpost.goauthentik.io/` to the in-cluster `authentik-server` service over HTTP (with `X-Forwarded-Proto https`) and sends everything else to `stategraph.stategraph.svc.cluster.local`. `lab-edge-firewall.service` on `cloud-worker` opens TCP 80/443 only.
- Trust the Stategraph CA in the current user's root store on each Windows client (it is dedicated to `164.5.250.37`; do not bypass Chrome's certificate warning):

```powershell
$caPath = Join-Path $env:TEMP 'stategraph-web-ca.crt'
$ca = kubectl -n stategraph get secret stategraph-web-ca -o jsonpath='{.data.tls\.crt}'
[IO.File]::WriteAllBytes($caPath, [Convert]::FromBase64String($ca))
Import-Certificate -FilePath $caPath -CertStoreLocation Cert:\CurrentUser\Root
Remove-Item -LiteralPath $caPath
```

- The server validates the edge and lab CA through the `stategraph-ca` ConfigMap generated from `clusters/k3s-lab/stategraph-ca.crt`; rebuild that bundle if the Stategraph CA is rotated.
- Credentials are SOPS-encrypted in `clusters/k3s-lab/secrets/`: `stategraph-db-auth` (chart DB password in namespace `stategraph`), `postgres-lab-stategraph-db-auth` (CloudNativePG role), `stategraph-oidc` (Authentik OIDC client) and `stategraph-web-ca` (edge CA).
- Infrastructure as a Database (states, `stategraph tf plan/apply`, transactions, `mtx`, `refactor`, SQL, blast radius, gap analysis) is sold separately as Stategraph Enterprise (self-hosted list price $25,000/year per the public pricing page). To switch this install: obtain a `STATEGRAPH_LICENSE_KEY`, create a Secret `stategraph-license` in namespace `stategraph` with key `license-key`, set `stategraph.edition: enterprise` and `stategraph.license.existingSecret: stategraph-license` in the HelmRelease, and reconcile. The Enterprise image is `ghcr.io/stategraph/stategraph-server`; the OSS image registers no `/api/v1/states` or `/api/v1/tx` routes and the Enterprise image exits at start with `LICENSE_REQUIRED` when human users exist and the key is missing or invalid. The console card `Infrastructure as a Database` -> `Set up Infrastructure as a Database` only restarts the Get Started wizard; it does not enable IaDB on the OSS server. On 2026-12-22 no Enterprise licence key exists on the Windows lab host, on `cloud-worker` or in the cluster (`stategraph-license` Secret absent), so IaDB stays off until a key is supplied. The CLI (`stategraph`, release 4.0.13) has Linux and macOS builds only; there is no native Windows binary, so run it on `cloud-worker` or in a Linux environment.
- Open-source alternative for the Infrastructure-as-a-Database exercises: **oxid** 0.9.0 (Apache-2.0, static musl binary in `/usr/local/bin/oxid` on `cloud-worker`, no license key; docs at https://oxid.sh/docs). It runs the existing Terraform/OpenTofu HCL with its own engine and stores state in SQLite (`.oxid/oxid.db`) or PostgreSQL (`OXID_DATABASE_URL`), with per-resource locks, stale-plan refusal, run history, `oxid query "SQL"` (read-only), `oxid blast-radius`, `oxid drift`, `oxid history`, `oxid state mv/export/import`, `moved`/`removed` blocks, `terraform_remote_state` (local and S3) and workspaces. The complete four-week lab is in [labs/stategraph](../labs/stategraph/README.md) and on `cloud-worker` under `/root/oxid-lab/`; the example lab is `/root/oxid-lab/week1`. A systemd timer `oxid-lab-drift.timer` on `cloud-worker` runs `oxid drift` across all lab workspaces every 15 minutes and appends results to `/var/log/oxid-lab-drift.log` (`systemctl list-timers oxid-lab-drift.timer`, `systemctl start oxid-lab-drift.service`); the script and unit sources are in `labs/stategraph/scripts/`. A companion timer `oxid-lab-terraviz-sync.timer` (sources in the same directory) exports every lab workspace state with `oxid state export` and uploads the snapshots to TerraViz every 15 minutes through its ClusterIP (`http://10.43.120.178/api/states`, upsert by state name), keeping all lab graphs current (week1, week2 refactor/mtx/lifecycle, week4 drift and the integrated `stategraph-oxid-lab`); it logs to `/var/log/oxid-lab-terraviz-sync.log`. OPA 1.23.3, conftest 0.71.1 and Checkov 3.4.3 are installed on `cloud-worker` for Week 4 policy checks; the GitOps templates (`.stategraph/config.yml`, OSS `config.oss.yml`, GitHub workflow, Rego policy, sample `lab/main.tf`) are in `labs/stategraph/week4/gitops` and synced to `/root/oxid-lab/week4/gitops`. A real GitHub/GitLab PR loop and automatic drift issues still need the Stategraph GitHub App (created/installed by a GitHub admin from the console) or GitLab group credentials; `gaps analyze` and native `stategraph` IaDB commands need an Enterprise licence, and AWS gap analysis needs AWS test credentials. Limits: pre-1.0, no Windows binary, no atomic multi-state transaction like `stategraph tf mtx` (run the connected directories in order), no provisioners/ephemeral/import blocks/override files. Week 4 Orchestration stays on this OSS Stategraph server.
- Combined learning sandbox: [integrated-project](../labs/stategraph/integrated-project/README.md), private GitLab project `ondrej-group/stategraph-oxid-lab`, with a project-scoped runner tagged `stategraph-sandbox`. The active MR !5 runs a successful Stategraph plan and Conftest on `stategraph-lab/`. A manual Apply was tested on an earlier closed MR; it ran only `random_pet`/`terraform_data` in the temporary runner workspace, but its local backend did not persist across jobs. No Kubernetes, cloud, VM or DNS resources were changed. Keep this Stategraph project plan-only. Oxid's durable local-only state is at `/root/oxid-lab/stategraph-integrated/oxid-lab`, with two random names, one `terraform_data` and one generated local file. Its `.tfstate` snapshot is uploaded to TerraViz as `stategraph-oxid-lab` (auto-synced every 15 minutes by `oxid-lab-terraviz-sync.timer` on `cloud-worker`; the upload upserts by state name). Oxid blast-radius for `random_pet.network` shows two direct dependents. A temporary local-file drift was detected (`oxid drift` exit 2), restored with Oxid, and the final drift check is clean; the test GitHub issue was closed. Use the existing `/root/oxid-lab/week2/refactor` state for the `moved`-block refactor exercise. Do not point Stategraph and Oxid at the same writable backend. Sandbox housekeeping 2026-12-24: the stale `stategraph-demo` branch was deleted (`stategraph-demo-clean` belongs to MR !5 and stays) and five empty `external` pipelines left over from the Stategraph debugging session were removed. Deleting pipelines requires the Owner role (the `stategraph-bot` Maintainer PAT got 403, and cancel is a documented no-op for pipelines without jobs — GitLab #414963), so a temporary root PAT (`api` scope, created through the UI and revoked right after) was used. Because the sandbox `.gitlab-ci.yml` restricts jobs to `CI_PIPELINE_SOURCE == "api"`, automatically created MR pipelines contain no job; a `noop_non_api` job (`.pre` stage, rule `$CI_PIPELINE_SOURCE != "api"`) was added 2026-12-24 (GitLab main `201fe101`) so any auto-created non-api pipeline runs a trivial job and completes instead of sitting pending forever. The terrateam pipeline (source `api`) is unaffected.
- Visual dashboard for state graphs and SQL: **TerraViz** (MIT, built from main commit 32efcaa as image `192.168.93.10:30500/ondrej-group/k3s-gitops/terraviz:main-32efcaa`) runs in namespace `terraviz` on `cloud-worker` with a 1Gi SQLite volume `terraviz-data`; Flux Kustomization `terraviz` manages it (`clusters/k3s-lab/terraviz`). The dashboard is exposed at `https://terraviz.k3s-lab.local/` through the Traefik `terraviz` Ingress with Authentik forward-auth (group `labops-sso-admins`, no port-forward). `terraviz.k3s-lab.local` resolves to `192.168.93.10` through the local hosts file; add `192.168.93.10 terraviz.k3s-lab.local` on Windows clients. TLS/cert-manager and the forward-auth Middleware live in `clusters/k3s-lab/terraviz/web.yaml`; the `terraviz-outpost` Ingress in `clusters/k3s-lab/authentik/ingress.yaml` routes `/outpost.goauthentik.io/` to `authentik-server`. The dedicated CA is stored SOPS-encrypted in `clusters/k3s-lab/secrets/terraviz-web-ca.sops.yaml`; trust it in each Windows client's current-user root store (do not bypass Chrome's certificate warning):

```powershell
$caPath = Join-Path $env:TEMP 'terraviz-web-ca.crt'
$ca = kubectl -n terraviz get secret terraviz-web-ca -o jsonpath='{.data.tls\.crt}'
[IO.File]::WriteAllBytes($caPath, [Convert]::FromBase64String($ca))
certutil -user -addstore -f Root $caPath
Remove-Item -LiteralPath $caPath
```

Upload Terraform/OpenTofu `.tfstate` files in the dashboard or `POST` them to `/api/states` (multipart field `states`, optional `names`); the bundled samples tab needs the `samples` directory, which this image does not include. SQL is read-only and the dashboard strips sensitive values. TerraViz does not run plans or applies; use oxid for that. The `cloud-worker` host reaches the ClusterIP service directly (it is a cluster node), which is how `oxid-lab-terraviz-sync.timer` refreshes the lab state snapshots (all nine workspaces: the seven original labs plus Cafe Lab `cafe-network` and `cafe-app`) without going through the SSO ingress; if the Service is ever recreated, update the IP in `labs/stategraph/scripts/oxid-lab-terraviz-sync.sh`. The SQLite database is in WAL mode: deleting/truncating `terraviz.db-wal` or `terraviz.db-shm` while the pod runs makes all read APIs fail with `disk I/O error (522)` (health stays `ok`); recover with `kubectl -n terraviz rollout restart deployment/terraviz` and scale to 0 before any direct DB edit or backup (see [TerraViz upload](../labs/stategraph/README.md#terraviz-upload)).

## oxid (PostgreSQL state backend)

oxid 0.9.0 can keep its state in PostgreSQL instead of the per-directory SQLite file, which gives one central state database, real SQL across workspaces and CNPG backups. Set up on 2026-12-22; verified with `init`/`apply`/`plan`/`query`/`blast-radius`/`drift` and workspace isolation.

- Database: `clusters/k3s-lab/postgres-lab/oxid-db.yaml` creates the `oxid_lab` role and `oxid_lab` database on `pg-ha-lab`; the password is the SOPS secret `clusters/k3s-lab/secrets/postgres-lab-oxid-db-auth.sops.yaml` (namespace `postgres-lab`, secret `oxid-db-auth`).
- One-time database preparation (repeat after recreating the database):
  - `CREATE EXTENSION pgcrypto` in `oxid_lab` (oxid encrypts sensitive outputs with it).
  - `ALTER ROLE oxid_lab CREATEROLE;` so `oxid state setup-query-role` can create the read-only query role.
  - `GRANT CONNECT ON DATABASE oxid_lab TO oxid_query_oxid_lab_public;` after `setup-query-role` (the role otherwise cannot connect).
- `cloud-worker` reaches the database through the `pg-ha-lab-rw` ClusterIP (`10.43.24.199:5432`; the host cannot resolve `*.svc.cluster.local`). The connection URLs live in `/root/.oxid-env` (mode 0600) and are sourced explicitly only for PostgreSQL-backed workspaces: `OXID_DATABASE_URL` (write role `oxid_lab`) and `OXID_QUERY_DATABASE_URL` (read-only role `oxid_query_oxid_lab_public`, created by `OXID_QUERY_ROLE_PASSWORD=... oxid state setup-query-role`). Do not source it from `/root/.bashrc`: the exported `OXID_DATABASE_URL` would switch every `/root/oxid-lab` SQLite workspace to the PostgreSQL backend (the non-interactive SSH shell inherits it, which the n8n SSH nodes exercise). `sslmode=disable` is used because the ClusterIP traffic stays inside the WireGuard/mesh network; oxid warns about this.
- Usage: `. /root/.oxid-env && cd <dir> && oxid init && oxid apply`. oxid prints `Using PostgreSQL backend` and creates its tables (`resources`, `runs`, `resource_history`, `resource_locks`, `workspaces`, ...) on first contact. `oxid query "SELECT ..."` runs as the read-only role.
- **Workspace isolation pitfall:** the workspace is selected by name, not by directory. Two directories sharing one database and the `default` workspace share state — an apply in the second directory destroyed the first directory's resources during testing. Give each directory its own workspace (`oxid workspace new <name> && oxid workspace select <name>`) or its own database. Verified: `default` and `pgsecond` kept separate resource sets in one database.
- Demo workspace: `/root/oxid-lab-pg/demo` on `cloud-worker` (two resources, workspace `default`). The SQLite labs under `/root/oxid-lab` are unchanged.
- Check: `kubectl -n postgres-lab get databaserole,database | grep oxid`; ` oxid query "SELECT w.name, COUNT(*) FROM resources r JOIN workspaces w ON r.workspace_id = w.id GROUP BY w.name;"` from the demo directory.

## Flux

- Check: `kubectl -n flux-system get kustomizations,gitrepositories,ocirepositories,helmrepositories`
- Suspended resources: `kubectl -n flux-system get kustomization -o custom-columns=NAME:.metadata.name,SUSPENDED:.spec.suspend`
- Force reconcile: annotate the resource with `reconcile.fluxcd.io/requestedAt=<timestamp>`.
- Source: the `flux-system` GitRepository reads GitHub (`https://github.com/ondrejnr/k3s-gitops.git`) with the SOPS-managed `flux-system-github` Secret (username/token). There is no inbound webhook (GitHub cannot reach the private lab), so Flux polls every minute. If it is not Ready, check the token and `kubectl -n flux-system describe gitrepository flux-system`.
- Image automation: `kubectl -n flux-system get imagepolicies,imageupdateautomations`; previews: `kubectl -n preview get resourcesets,kustomizations`. The ImageUpdateAutomation pushes the rewritten pins directly to `main`.
- Sync results appear as GitHub commit statuses posted by the `github-status` Alert (Provider `github`); a missing status usually means the token revoked or the notification-controller logs show an API error (`kubectl -n flux-system logs deployment/notification-controller`).

## Gitea (retired) and GitLab VM

- Gitea was retired in December 2026; its final archives are [gitea.md](gitea.md). GitHub `ondrejnr/k3s-gitops` is the single source of truth for Flux and lab-ci (see [gitops-delivery.md](gitops-delivery.md)).
- The internal GitLab VM on `cloud-worker` (`lab-gitlab`, 21G qcow2 in `/var/lib/libvirt/images`, 8G RAM since 2026-12-25) runs with autostart enabled for Stategraph Orchestration only. The `lab-gitlab-ci` runner VM was removed on 2026-12-25 (undefine + qcow2 deleted, ~28G freed): its GitLab Runner now runs in the cluster. The internal project is frozen at the pre-revert commit; do not push GitOps changes there.
- Cluster routing `clusters/k3s-lab/lab-gitlab.yaml` was restored (`lab-gitlab` namespace, Ingress `/gitlab` and `/api/v4`, middleware `gitlab-api-root`, EndpointSlice to GitLab VM `10.88.0.2:28080`). `legacy-gitlab-redirect` was removed so `/gitlab` reaches the internal GitLab instead of GitHub.
- GitLab Runner runs in-cluster since 2026-12-25: `clusters/k3s-lab/lab-gitlab-runner.yaml` (HelmRelease `gitlab-runner`, chart 0.96.0 from HelmRepository `gitlab` at `https://charts.gitlab.io`, namespace `lab-gitlab`) with the Kubernetes executor. `runners.configOverride` writes the complete config.toml with the existing glrt tokens for `lab-validation` (tag `lab-validation`, runs `terrateam_job`) and `Stategraph Oxid sandbox`; the lab root CA is mounted through `certsSecretName: lab-gitlab-ca` (Secret in the same manifest) and referenced as `tls-ca-file = "/home/gitlab-runner/.gitlab-runner/certs/lab-ca.crt"` because the chart mounts custom certs there (a plain volumeMount under `/etc/gitlab-runner` is unreadable: the directory is root-owned 0700). CI jobs run as ephemeral pods in `lab-gitlab`. Check: `kubectl -n lab-gitlab get helmrelease,pods` and `kubectl -n lab-gitlab logs deploy/gitlab-runner | grep valid`.
- The internal project still has the frozen GitLab-era `.gitlab-ci.yml` with `mirror:github` / `mirror:gitlabcom` push jobs; its pipeline schedules were deleted and the `GH_MIRROR_TOKEN` / `GITLABCOM_MIRROR_SSH_KEY_B64` variables removed so those jobs can no longer overwrite GitHub. Only Stategraph API pipelines (`CI_PIPELINE_SOURCE == "api"`, running just `terrateam_job`) are expected; do not push to the internal project or re-add schedules.
- The Windows runner `vmware-workstation-host` (scheduled task `K3sLab GitLab VMware Runner`, config `C:\Users\ondre\Documents\K3sLab\gitlab-runner\config.toml`, shell/powershell executor) also polls the restored GitLab at `https://192.168.93.10/gitlab`. Its 2026-12-22 polling timeouts were caused by the Traefik/svclb restart window during the GitLab restore, not by a dead endpoint or revoked token (verified: `POST /api/v4/jobs/request` with Bearer auth returns 200). If it times out again, first check `kubectl -n kube-system get pods -l app.kubernetes.io/name=svclb` and the GitLab VM before suspecting the runner config.

## Headlamp

- URL: `https://192.168.93.10/headlamp/`
- Check: `kubectl -n kube-system get pods -l app.kubernetes.io/name=headlamp`
- Permissions come from `clusters/k3s-lab/headlamp.yaml`; do not grant cluster-admin.

## LabOps

Removed in December 2026 together with its namespace, CronJob, database and
Authentik application. The Traefik default certificate moved to the
`kube-system` TLSStore in `traefik.yaml`.

## Logs

- Loki and Alloy in the `logging` namespace; query in Grafana → Explore → `Loki`. Alloy runs as a Deployment for pod logs in every namespace and as the `alloy-journal` DaemonSet for the systemd journal of every node.
- Check: `kubectl -n logging get pods,pvc`; details in [logging.md](logging.md).

## Control plane stability

`k3s-cp` runs the API server, the controller manager, the scheduler and the SQLite datastore (kine) in one Go process that grows to about 1 GB under load. Five host-level settings keep it stable; none of them is in Git, because they live on the VM:

- `Environment=GOMEMLIMIT=1536MiB` in `/etc/systemd/system/k3s.service.d/gomemlimit.conf` sets a soft limit for Go runtime memory, not a hard cap on the process or its containerd children. The API server caches OpenAPI schemas and the live data grew as services and CRDs were added. The former 1150MiB limit caused frequent garbage collection (about 0.7 cycles/s) and k3s used about 1.9 CPU cores despite low pod CPU usage. The limit was raised to 1536MiB in December 2026; check the node's available memory and the Windows host's memory headroom before raising it further. Compare `go_memstats_heap_alloc_bytes`, `go_memstats_next_gc_bytes`, and changes in `go_gc_duration_seconds_count` and `process_cpu_seconds_total` from `kubectl get --raw /metrics` over a measured interval. To profile the process, `enable-pprof: true` in `/etc/rancher/k3s/config.yaml` serves `/debug/pprof/heap` and `/debug/pprof/profile` through `kubectl get --raw`.
- `Environment=GOMAXPROCS=2` in `/etc/systemd/system/k3s.service.d/gomaxprocs.conf` limits the Go scheduler of k3s and its embedded containerd to two OS threads running Go code (the default equals the 4 vCPUs). Under VMware on a Hyper-V/VBS host, interrupt handling costs about 0.45 of a core, mostly function-call IPIs (`CAL`) from waking idle vCPUs; ftrace showed most wakeups came from `k3s-server` and containerd. After the change on 2026-12-15: `CAL` 2764→2503/s, `LOC` 3483→3294/s, irq 12.2→11.3 %, system 7.0→6.2 %, and scheduler wakeups dropped from 14.1k to 11.9k per 2 s. Shims keep `GOMAXPROCS=4` because containerd-shim-runc-v2 hard-codes it. The worker has 2 vCPUs, so the default already equals 2. Check: `sudo cat /proc/$(pgrep -x k3s-server)/environ | tr '\0' '\n' | grep GOMAXPROCS`. To revert: remove the file, `systemctl daemon-reload` and `systemctl restart k3s`.
- The server uses 4 GiB of zram, `vm.swappiness=100` and kubelet `LimitedSwap`. Check `swapon --show`, `free -m` and sustained `si`/`so` in `vmstat 2` alongside SQLite commit latency. Compressed swap is not additional physical RAM. The worker has no swap.
- `setroubleshootd` is masked (`systemctl mask setroubleshootd`). SELinux troubleshooting was burning about a third of a vCPU on every node after a container access denial, which raised the load average to 20-30 on its own.
- `/etc/sysctl.d/99-lab-inotify.conf` raises `fs.inotify.max_user_instances` to 8192 and `fs.inotify.max_user_watches` to 524288 on both nodes. k3s, containerd and the pods all count against the root budget; the default of 128 instances was down to one free slot on `k3s-cp`, and `fwupd` failed with `Could not initialize inotify`. After the 2026-12-21 workload move `cloud-worker` ran out of inotify instances too (`user@0.service`, conmon and container fsnotify watchers failed with `too many open files`); the same file is applied there. Check: `sudo find /proc/[0-9]*/fd -lname 'anon_inode:inotify' | wc -l`.
- The node has a kubelet drop-in `/var/lib/rancher/k3s/agent/etc/kubelet.conf.d/50-memory.conf` (the kubelet runs with `--config-dir` on that directory; K3s rewrites only `00-k3s-defaults.conf`). The K3s defaults set `evictionHard` for disk only, so the kubelet never evicted pods for memory and reserved nothing for the system: pods filled the RAM, the kernel dropped the page cache (program code and database pages) and re-read it at 300–500 MB/s, and the global OOM killer hit random processes. The drop-in reserves memory for k3s, containerd and the OS (`systemReserved.memory: 1Gi`), which also caps `kubepods.slice`, and evicts pods before the node thrashes (`evictionHard` `memory.available<100Mi`, `evictionSoft` `memory.available<200Mi` for 1m30s; disk thresholds stay at 5 %). Check: `kubectl get node -o custom-columns=NAME:.metadata.name,ALLOC:.status.allocatable.memory` (about 8.6Gi with 10 GB RAM).

After a change to any of them: `sudo systemctl daemon-reload && sudo systemctl restart k3s`. A k3s restart stops the API for about a minute and can restart the PostgreSQL instance.

### CPU scheduling on the Windows VMware host

The six-core Windows host also runs VS Code and VMware itself. Giving `k3s-cp`
six busy vCPUs left Windows at 100% CPU with a processor queue of 21-57, while
the guest load stayed around 30-40. VMware logged `Monitor Mode: ULM` with
Hyper-V present; this is an observation, not proof that Hyper-V alone caused
the issue. Memory pressure and paging on Windows were also observed.

On 2026-12-15 the server VM was reduced from 8976 to 7680 MiB, leaving
1296 MiB more headroom in the host memory budget. Change `memsize` only
after a verified local backup and a clean guest shutdown. Check Windows
`AvailableMBytes`, `PagesInputPersec` and `ProcessorQueueLength` alongside
guest `vmstat` after startup. Page reads include file-backed data and are
not proof of pagefile thrashing. SYS Load is `100 * node_load1 / vCPUs`,
not CPU utilization. Compare the running and blocked queues, CPU idle
time and I/O wait before changing the allocation again.

### Flux reconciliation bursts

On this single-server cluster several reconciliations overlapped while
Longhorn's global manager timed out renewing its leader lease. The root
Flux Kustomization [patch](../clusters/k3s-lab/flux-system/kustomization.yaml)
limits `kustomize-controller` to two reconciliations and one server-side
apply at a time per reconciliation. A 25% jitter spreads periodic checks
(7.5-12.5 minutes for a 10-minute interval). This can increase queueing on
large changes; Git revision events still trigger reconciliation.

Check the **running** Deployment arguments after the root reconciles, not
just the generated bootstrap manifest. Check the controller's `Starting
workers` and `Reconciliation finished` logs, `flux get all -A
--status-selector ready=false` and the restart counts of controllers with leader
election (Longhorn's global manager until its removal on 2026-12-15).
The live `spec.patches` was initially set separately from `main`. When
rolling back, remove only this controller patch from the root Kustomization
as well as from Git; do not suspend the other reconcilers.

### Server vCPU configuration

On 2026-12-13 a reversible guest CPU-hotplug test reduced active CPUs from six
to four. API handler timeouts fell from 72 to 3 per 90 seconds and guest load
fell to about 7. The guest now boots with `maxcpus=4`, leaving scheduling
headroom on Windows without disabling its security features or rebooting the VM.
This is not exclusive CPU reservation. Do not copy this setting to
`cloud-worker`; the VPS has its own 8 vCPUs and does not share the laptop.

On this CentOS `k3s-cp` VM, the persistent setting and immediate equivalent are:

```sh
sudo grubby --update-kernel=ALL --args=maxcpus=4
sudo sed -n '/^# Memory hotadd/,$p' /usr/lib/udev/rules.d/40-redhat-hotplug.rules | sudo tee /etc/udev/rules.d/40-redhat-hotplug.rules
sudo udevadm control --reload
echo 0 | sudo tee /sys/devices/system/cpu/cpu5/online
echo 0 | sudo tee /sys/devices/system/cpu/cpu4/online
cat /sys/devices/system/cpu/online
sudo grubby --info=ALL
```

`maxcpus=4` alone does not survive a reboot on EL10: the kernel starts four CPUs
(`smp: Brought up 1 node, 4 CPUs`), and nine seconds later udev onlines the other
two through the `CPU hotadd request` block of
`/usr/lib/udev/rules.d/40-redhat-hotplug.rules`. That is how the VM ran with six
CPUs from 2026-12-13 17:27 until 2026-12-14 03:20. The file of the same name in
`/etc/udev/rules.d/` overrides the vendor rule and keeps only its memory hotadd
block; `udevadm test --action=add /sys/devices/system/cpu/cpu4` then reports
`Skipping overridden file` for the vendor rule. Package updates of `systemd-udev`
no longer change this rule, so compare the two files after an upgrade.

Verify `0-3`, `maxcpus=4` in every boot entry, sustained API responsiveness,
controller restart counts and real Grafana queries. No VM reboot is required for
the immediate CPU-hotplug change; the boot argument preserves it after a reboot.
Kubelet can retain the old CPU capacity after hotplug. If it still advertises six
CPUs, take a consistent SQLite backup first, then restart only `k3s` in a
maintenance window (brief API outage). Wait for both node capacity and allocatable
CPU to report four; the update is not instantaneous after service startup.
On 2026-12-14 VMware itself was set to four vCPUs (`numvcpus = "4"`,
`cpuid.coresPerSocket = "4"` in `k3s-cp.vmx`, the previous file is
`k3s-cp.vmx.bak-20261214-vcpu6`), so the guest now sees only four CPUs and the
node reports four for capacity and allocatable. `maxcpus=4` and the udev
override stay as a harmless guard. Reassess the cap if the physical host
changes.

VMware memory tweaks were measured and not applied: the host had about 1 GB of
RAM available and paged about 1000 pages per second, and `MemTrimRate = "0"`
(keeps unused guest memory allocated on the host), disabling page sharing
(`sched.mem.pshare.enable`) and a smaller `memsize` for `k3s-cp` (about 73 %
used) would each take memory from the host or from the guest. Removing the
`.vmem` file (`mainMem.useNamedFile`) only changes where VMware backs guest
memory, not how much it uses.

To undo the guest cap on this VM:

```sh
sudo grubby --update-kernel=ALL --remove-args=maxcpus
sudo rm /etc/udev/rules.d/40-redhat-hotplug.rules
sudo udevadm control --reload
echo 1 | sudo tee /sys/devices/system/cpu/cpu4/online
echo 1 | sudo tee /sys/devices/system/cpu/cpu5/online
```

After recovery, all Flux Kustomizations applied `fadd0d4` and monitoring Helm
revision 4 held the intended datasource-init configuration. A real authenticated
Edge test of `Kubernetes / Views / Global` (one-hour range, 1440x1000 viewport)
completed its 12 visible-panel requests without errors in five navigations.
The first navigation settled in 7.1 s and subsequent ones in 3.8-5.3 s, including
a deliberate one-second observation period. Panel request durations peaked at
0.21-0.47 s. A separate batch exercised all 57 visible query targets with populated
results. These are point-in-time measurements, not a latency guarantee or a
VM-reboot/failover test. The SQLite backup passed `PRAGMA quick_check` and was
retained on the VM with mode `0600`.

### Registry trust on every node

Any node that pulls images from the Gitea registry (`192.168.93.10`, used by
`demo`, `telemetry` and the previews) needs two files, or the pull fails with
`x509: certificate signed by unknown authority` and the pods stay in
`ImagePullBackOff`:

- `/etc/rancher/k3s/lab-ca.crt` — the lab root CA, identical to
  [authentik-ca.crt](../clusters/k3s-lab/authentik-ca.crt).
- `/etc/rancher/k3s/registries.yaml`:
  ```yaml
  configs:
    "192.168.93.10":
      tls:
        ca_file: /etc/rancher/k3s/lab-ca.crt
  ```

`gcp-longhorn-test` lacked both until 2026-12-10, which only showed up once a
workload that pulls from Gitea was scheduled there. K3s reads
`registries.yaml` at start, so a restart is the durable fix; a running node
picks up the same trust from
`/var/lib/rancher/k3s/agent/etc/containerd/certs.d/192.168.93.10/hosts.toml`
(`server`, `capabilities = ["pull", "resolve"]`, `ca = "/etc/rancher/k3s/lab-ca.crt"`),
which containerd reads on every pull. Write both so the next k3s restart
regenerates the same configuration.

CoreDNS runs with two replicas (`kubectl -n kube-system scale deploy coredns --replicas=2`), so DNS keeps answering while one of them restarts; with the current two nodes one replica runs on each node. K3s owns the Deployment through `/var/lib/rancher/k3s/server/manifests/coredns.yaml`, which sets no `replicas`, so the scale survives a K3s restart; check it again after a K3s upgrade. The readiness timeout is set to 3 s in that K3s source manifest. Keep probe changes there: a partial Deployment in Flux conflicts with K3s ownership and cannot be safely reconciled. The Flux `coredns` Kustomization manages only the supported `coredns-custom` DNS override. With a single replica on a loaded worker, the 1 s liveness probe timed out, the kubelet restarted CoreDNS 24 times in 8 hours, and every restart was a cluster-wide DNS outage (`Temporary failure in name resolution` in the telemetry simulator and a periodic in-cluster status job). Check: `kubectl -n kube-system get pods -l k8s-app=kube-dns` shows two Running pods.

External DNS uses `1.1.1.1` and `8.8.8.8`, configured by `clusters/k3s-lab/coredns/coredns-custom.yaml` through K3s's supported `coredns-custom` override. The node's previous upstream (`192.168.93.2`) timed out from pods. Test from inside the cluster with a short-lived BusyBox pod and `nslookup example.com`.

### Event retention (Headlamp)

Kubernetes events have no "resolved" state; they only expire. `/etc/rancher/k3s/config.yaml` on `k3s-cp` sets `kube-apiserver-arg: ["event-ttl=10m"]` so the API server expires events after 10 minutes. With the kine/SQLite datastore the apiserver's event TTL garbage collector does not run reliably (observed: events older than the TTL were not deleted), so `clusters/k3s-lab/event-pruner.yaml` adds a CronJob in `kube-system` that deletes events older than 10 minutes every 2 minutes — that is what actually keeps Headlamp's Events page short. The seed script writes the same `event-ttl` into new server VMs (`scripts/New-LabNodeSeed.py`), so a rebuilt `k3s-cp` keeps the setting; the CronJob comes back through Flux.

Released local-path volumes: the provisioner deletes the directory of a deleted PVC with a `helper-pod-delete-pvc-*` pod and gives up after 15 failures (`VolumeFailedDelete`, `create process timeout after 120 seconds` while the node is overloaded). Then the PV stays `Released` and its data keeps using the node disk. Make sure no PVC uses it (`kubectl get pvc -A`), remove `/var/lib/rancher/k3s/storage/<pv-name>_*` on the node from `spec.nodeAffinity` as root (the directory is `0700`), delete the PV and the failed helper pod.

### Datastore compaction (kine)

Kine keeps every revision of every object in the `kine` table of `/var/lib/rancher/k3s/server/db/state.db` and deletes old revisions every 5 minutes, 1000 revisions per transaction with a fixed 5 s timeout that K3s does not expose. When the API server's own reads hold the database long enough, the delete never finishes in time: the log repeats `Compact failed: failed to compact to revision … context deadline exceeded`, the table only grows, and every list gets slower (`Slow SQL` warnings), which makes compaction fail again. On 2026-12-14 the table had 103 975 rows for about 8 000 live objects, the file was 530 MB, and the same `DELETE` that timed out inside kine took 0.02–0.5 s from a separate connection.

Check: `sudo journalctl -u k3s --since -1h | grep -c 'Compact failed'` should be 0, and `COMPACT … compacted to X/Y` lines should keep `Y - X` near 1000 or below. To read the table without blocking kine:

```sh
sudo python3 -c "import sqlite3; c=sqlite3.connect('file:/var/lib/rancher/k3s/server/db/state.db?mode=ro',uri=True); print(c.execute(\"SELECT (SELECT prev_revision FROM kine WHERE name='compact_rev_key'), MAX(id), COUNT(*) FROM kine\").fetchone())"
```

The output is the compact revision, the newest revision and the row count.

Fix: [Compact-Kine.py](../scripts/Compact-Kine.py) runs kine's own statements from a separate connection in batches of 250 revisions, each in a short `BEGIN IMMEDIATE` transaction, and keeps the newest 5000 revisions. It first writes a consistent backup through the SQLite backup API, sets it to mode `0600` (the datastore holds every Secret) and checks it with `PRAGMA quick_check`. K3s keeps running, and kine continues from the new compact revision:

```sh
scp scripts/Compact-Kine.py k3s-cp:/tmp/
ssh k3s-cp sudo systemd-run --unit=kine-compact --collect --nice=10 /usr/bin/python3 /tmp/Compact-Kine.py \
  --backup /var/lib/rancher/k3s/server/db/state-pre-compact-$(date +%Y%m%d).db
ssh k3s-cp sudo journalctl -fu kine-compact
```

Deleting rows does not shrink the file. Kine runs `VACUUM` at startup, so restart k3s once in a quiet moment to rebuild it (brief API outage). On 2026-12-14 the script deleted 98 508 rows (103 975 → 7 420) and `Slow SQL` warnings fell from 12 to 0 in the next 5 minutes; the restart shrank `state.db` from 530 MB to 66 MB. Kine's own runs then succeeded again (45 ms to 6 s per transaction of up to 1000 revisions), with one `Compact failed` during a load spike at 03:17, while the VM still ran on six CPUs (see "CPU scheduling on the Windows VMware host"); the next run caught up. A single failure is harmless; repeated failures for an hour mean the table is growing again. The same script run on a copy of the backup kept every live object and every revision above the compact revision unchanged. Remove the backup once the cluster is healthy.

### Controller leader leases

Each controller with leader election renews a Lease every 2 s and exits when it cannot renew it within its renew deadline; the kubelet then restarts it (`BackOff`, `Liveness probe failed ... connection refused` while it starts). Kine's compaction holds the SQLite write lock for 1-3.4 s per transaction of 1000 revisions (up to its 5 s timeout under IO pressure), so lease writes queue behind it. On 2026-12-14 at 04:08:37 the API server answered `Handler timeout` and `Failed to update lease ... context deadline exceeded` during such a `DELETE`, and `cnpg-controller-manager` exited with code 1 after losing `db9c8771.cnpg.io`. The CNPG operator (`--leader-lease-duration=60 --leader-renew-deadline=40`, [cnpg-operator/kustomization.yaml](../clusters/k3s-lab/cnpg-operator/kustomization.yaml)) and the VictoriaMetrics operator (`leader-elect-lease-duration: 60s`, `leader-elect-renew-deadline: 40s` in the monitoring HelmRelease) now ride out such stalls; Flux controllers already use 35 s/30 s, and `longhorn-manager -d global` had no flag for it (Longhorn was removed on 2026-12-15). Check: `kubectl get lease -A -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name,TRANSITIONS:.spec.leaseTransitions` should stay flat between checks while no pod restarts; every pod restart and node reboot also counts as a transition (on 2026-12-14 the counters stood at 232-436 after the migration, Flux included).

Large Helm history also slows every Secret list, because a release secret holds the whole rendered chart. Flux HelmReleases keep 5 revisions. The K3s `gateway-api-crd` HelmChart had kept eight failed 656 KiB revisions from repeated install retries on 2026-12-06. Failed revisions are not rollback targets, so they were deleted (`kubectl -n kube-system delete secret -l owner=helm,name=gateway-api-crd,status=failed`), leaving the deployed and the last superseded revision.

## Monitoring

- URL: `https://192.168.93.10/grafana/` (Sign in with Authentik; local `admin` as break-glass).
- Check: `kubectl -n monitoring get helmrelease,pods,pvc`; firing alerts in Grafana → Alerting.
- Details, scrape targets and alerts: [monitoring.md](monitoring.md).
- vmks chart 0.101+: `prometheus-node-exporter` renders `defaultArgs` (filesystem mount-points-exclude, fs-types-exclude) before `extraArgs`, and node-exporter rejects repeated flags. Override `defaultArgs` with the k3s containerd path (as in `clusters/k3s-lab/monitoring/helmrelease.yaml`) and keep only the netclass/netdev exclusions in `extraArgs`; otherwise the DaemonSet CrashLoopBackOffs and the Helm upgrade times out and rolls back.

## n8n

- URL: `https://n8n.k3s-lab.local/` behind Authentik SSO (Traefik forwardAuth middleware `n8n-n8n-authentik`, embedded proxy outpost provider `n8n` in the `authentik-blueprints` Secret). `n8n.k3s-lab.local` must resolve to `192.168.93.10` in the Windows hosts file and the `n8n-web-ca` certificate must be trusted in the client root store (same pattern as TerraViz).
- Deployment: `clusters/k3s-lab/n8n` (HelmRelease `n8n` chart `n8n` 2.x from `oci://ghcr.io/n8n-io/n8n-helm-chart`, standalone SQLite on a PVC, task runner sidecar). Secrets: `n8n-core-secrets` (encryption key, runners auth token), `n8n-web-ca` (SOPS).
- Chart 2.x restrictions: no `extraEnv` (use `env.shared` or `config`), `ingress.annotations` holds the Traefik middleware annotation; the chart sets `N8N_PROXY_HOPS` and the editor URL from the first ingress host automatically.
- Check: `kubectl -n n8n get helmrelease,pods,ingress,certificate`; `kubectl -n n8n logs deploy/n8n-main -c n8n-main`.
- n8n Community has no native OIDC/SAML login, so Authentik protects the whole host through forwardAuth (the outpost ingress `n8n-outpost` in `clusters/k3s-lab/authentik/ingress.yaml` serves `/outpost.goauthentik.io/`).
- Workflows (source JSON in `clusters/k3s-lab/n8n/workflows/`; imported with `n8n import:workflow --input=<file> --userId=0c0bfcc5-d008-41df-9957-89c78c449018`, activated with `n8n publish:workflow --id=<id>`, then `kubectl -n n8n rollout restart deploy/n8n-main`):
  - `pr-gate-oxid-plan` ("PR gate - oxid plan (/plan comment)"): runs every minute, polls open PRs in `ondrejnr/k3s-gitops` for a comment starting with `/plan` (optional argument: `week1` default, `week2/refactor`, `pg/demo`, ...). The SSH node runs `oxid plan -detailed-exitcode` on `cloud-worker` (SQLite workspaces under `/root/oxid-lab`, `pg/` sources `/root/.oxid-env`), posts the output as a PR comment and sets the `oxid/plan` commit status. Processed comment IDs are kept in workflow static data.
  - `drift-github-issue` ("Drift -> GitHub issue + Telegram"): runs every 15 minutes (the temporary 1-minute test schedule was restored), scans every `.oxid` workspace under `/root/oxid-lab` plus `/root/oxid-lab-pg/demo` over SSH, and for each `oxid drift` exit code 2 opens a GitHub issue titled `[Drift] <relative path> - mimo-Terraform zmena detekovana` with `ondrejnr` as assignee. It searches open issues by title first, so repeated runs and the `oxid-drift-issue` CronJob do not duplicate an issue. Since 2026-12-23 the run that opens a new issue also sends a Telegram alert (`Send Telegram drift alert` node, HTML message with workspace, timestamp and the `oxid apply` fix command) through the `Telegram account` credential; because it sits behind the issue-creation branch, a persistent drift alerts once per episode instead of every 15 minutes. The committed JSON keeps a `TELEGRAM_CHAT_ID` placeholder - supply the live chat id at import time (same pattern as the report generator), e.g. substitute it in a generated runtime copy and import that. Verified end-to-end 2026-12-23: a synthetic drift in the integrated sandbox produced issue #27 and a delivered Telegram message (execution success, Telegram `ok: true`); test issues #25-#27 were closed afterwards. Note: the Telegram node must read `$('Parse drift results').item.json.tgText`, not `$json.tgText`, because the preceding HTTP node replaces the item with the GitHub API response. Both workflows also have a Manual Trigger ("Manual run"). The `oxid-drift-issue` CronJob script (`scripts/oxid-drift-issue.sh`, ConfigMap `oxid-scripts`) was fixed the same day: it previously created an issue for any non-zero `oxid drift` exit, so the uninitialized `week4/gitops/lab` template directory (pure Stategraph Orchestration template; its stray `.oxid` was removed) produced the false-positive issue #24; now only exit 2 (real drift) opens an issue and other non-zero exits are logged as `ERROR` without an issue.
-  -  - `daily-upgrade-report` ("Daily upgrade report -> Telegram", source `daily-upgrade-report.json`): every day at 07:00 Europe/Bratislava it SSH-scans `cloud-worker` (dnf update count and package names, kernel, oxid/Stategraph versions, uptime, disk and `virsh list` state of the lab VMs) and `k3s-cp` (dnf update count and package names, kernel, k3s version, disk, node status and Flux component versions). The Telegram message is HTML-formatted with a summary, machine sections and package details. The lab VMs have no SSH port forwarded for automation and no QEMU guest agent, so their OS package/kernel status cannot be read; the report shows their libvirt state only.
- `daily-health-report` ("Daily health report -> Telegram", source `daily-health-report.json`): every day at 07:30 it SSH-scans `k3s-cp` and sends an HTML-formatted summary of Ready nodes, Flux Kustomizations (including the failure reason if any), problem pods, certificate readiness/expiry (cert-manager `Certificate.status.notAfter`, highlighting expiry within 14 days) and root-disk usage. It lists certificate expiries to make the next renewal visible. `kubectl` runs as `sudo -n /usr/local/bin/kubectl` because the sudo PATH does not include `/usr/local/bin`.
- Telegram delivery: the live Telegram credential is stored in the n8n database (type `telegramApi`, current display name `Telegram account`); its connection test succeeded. Do not commit the bot token or personal chat ID. The JSON generator uses the process environment variables `N8N_TELEGRAM_CREDENTIAL_ID`, `N8N_TELEGRAM_CREDENTIAL_NAME` and `TELEGRAM_CHAT_ID`; its defaults are placeholders, so supply the live values only for the import and do not commit the generated runtime JSON. Telegram's `parse_mode: HTML` is set explicitly and n8n attribution is disabled for the reports. The n8n pod timezone is `Europe/Bratislava`; reports are scheduled for 07:00 and 07:30 local time.
- Verified on 2026-12-23: both report workflows completed a manual execution successfully, and the Telegram `sendMessage` node returned `ok: true` for each report.
- Credentials are imported once with `n8n import:credentials` and are not in Git: `n8n-ssh-cloud-worker` (type `sshPrivateKey`, root@10.88.0.2), `n8n-github-pat` (type `httpHeaderAuth`, `Authorization: token <flux-system-github token>`) and `n8n-ssh-k3s-cp` (type `sshPrivateKey`, kubeadmin@192.168.93.10, key `~/.ssh/id_ed25519_aiot` from the Windows host; the key file must have LF line endings, CRLF makes the pod's ssh reject it with "error in libcrypto: unsupported").
- Note: workflow JSON files are ASCII-only because `n8n import:workflow` and the pod logs handle non-ASCII inconsistently when piped from PowerShell.
- `n8n execute --id=<id>` from inside the running pod fails on `Task Broker's port 5679 is already in use`; add `N8N_RUNNERS_BROKER_PORT=5689`, and it only starts from a Manual/Execute Workflow Trigger node (the Code node then needs the task runner, so scheduled/UI runs are the reliable test path).

## Puppet Enterprise

- Puppet Enterprise 2026.0.3 primary server (free for up to 10 nodes) is installed natively on `cloud-worker` (CentOS Stream 9), following the `aiot-platform` pattern: the PE master runs on the host, and Kubernetes only exposes the Console. The old open-source `puppetserver`/`puppetdb` containers and their CNPG `puppetdb` database were removed.
- Console URL: `https://puppet.k3s-lab.local/` (dedicated Windows hosts alias `192.168.93.10 puppet.k3s-lab.local`; nip.io names are blocked by the local router DNS). Traefik routes to Service `pe-console` -> Endpoints `10.88.0.2:4431` in namespace `pe-console`; backend TLS uses `ServersTransport pe-insecure` (`insecureSkipVerify: true`) because PE serves its own certificate. Service annotations must stay on the Service (`traefik.ingress.kubernetes.io/service.serversscheme`, `...service.serverstransport`), not on the Ingress.
- Authentik protects the Console with forward-auth: provider/application `pe-console` (group `labops-sso-admins`), linked to the embedded outpost by `secrets/authentik-pe-console-blueprint.sops.yaml`. Without an Authentik session the Ingress redirects to Authentik; after SSO, PE's own Sign In page appears.
- Console sessions last 30 days instead of the 1-hour default: the `PE Console` classifier node group sets `puppet_enterprise::profile::console` parameters `rbac_session_timeout: 43200` (minutes) and `session_maximum_lifetime: "30d"` (visible in `/etc/puppetlabs/console-services/conf.d/console.conf` as `session-timeout`/`session-maximum-lifetime`). Set via the Classifier API (`POST /classifier-api/v1/groups/<PE Console group id>` with the admin cert); `user_data.conf` is regenerated by `puppet infrastructure configure`, so do not edit it by hand.
- PE Console login: user `admin`; the password was set with `/opt/puppetlabs/bin/puppet infrastructure console_password --password ...` after installation. Change it in PE if needed.
- TLS: cert-manager `Certificate pe-console-web` (secret `pe-console-tls`, DNS SAN `puppet.k3s-lab.local`) signed by `pe-console-web-ca` (SOPS secret `clusters/k3s-lab/secrets/pe-console-web-ca.sops.yaml`). The CA is trusted in the Windows `CurrentUser\Root` store (installed with `certutil -user -addstore Root`).
- PE configuration: `puppet_master_host` and Puppet certname are `pe.192.168.93.10.nip.io`; `cloud-worker` maps that name to `10.88.0.2` in `/etc/hosts` for local services. The installer config is `/root/pe.conf` and `/etc/puppetlabs/enterprise/conf.d/pe.conf`; `puppet-enterprise-installer -y -c /root/pe.conf` can repair or upgrade the installation. On first install the `puppet infrastructure configure` step completed the filesystem-to-database CA migration.
- Check: `/opt/puppetlabs/bin/puppet infrastructure status` (currently 12 of 12 services operational), `systemctl status pe-puppetserver pe-puppetdb pe-nginx pe-console-services`, and `kubectl -n flux-system get kustomization pe-console` (True).
- Do not run open-source `puppetserver`/`puppetdb` containers on `cloud-worker` while PE is installed: their Java processes match PE's process checks and make systemd refuse the PE service start with `New main PID ... does not belong to service` / `Refusing to accept PID outside of service control group`.
- Installer artifacts in `/root/puppet-enterprise-2026.0.3-el-9-x86_64` are only needed for reinstall/upgrade; keep `/root/pe.conf`. The PE `pe-license` package provides the free up-to-10-node license; details are on the Console License page.
- Patch management (Console -> Patching -> System Updates): classifier node group `PE Patch Management` (id `aae9e4cd-fed5-4f07-8149-98a699a3b692`) declares `pe_patch` with `patch_group: "lab"` and has these nodes pinned: `pe.192.168.93.10.nip.io` (cloud-worker / PE server), `k3s-cp` and `lab-gitlab` (the `lab-gitlab-ci` runner VM was removed on 2026-12-25 when its GitLab Runner moved into the cluster). `reboot_override` stays at `default` (the patch task installs updates and never reboots on its own). `Run > Task` on the page runs `pe_patch::patch_server` (`yum upgrade -y` on EL, `apt-get dist-upgrade` on Ubuntu); nothing is patched until that task is run. A weekly scheduled `reboot` task (Sunday 03:00 local) targets `lab-gitlab` only.
- Managed nodes: `k3s-cp` (CentOS Stream 10, certname `k3s-cp`) and the libvirt VM `lab-gitlab` (Ubuntu 24.04, certname from `hostname -s`) run `puppet-agent` 9.1.5. The former `lab-gitlab-ci` runner VM was removed on 2026-12-25 (its GitLab Runner now runs in-cluster; see the lab-gitlab section). Each node maps `pe.192.168.93.10.nip.io` to `10.88.0.2` in `/etc/hosts` (on `k3s-cp` the WireGuard IP is the PE server; `192.168.93.10` is `k3s-cp` itself; `k3s-cp` also has the entry in `/etc/cloud/templates/hosts.redhat.tmpl` so cloud-init keeps it). Registrations: `puppet config set --section main server pe.192.168.93.10.nip.io`, `certname <name>`, start the agent, then on the PE host `/opt/puppetlabs/bin/puppetserver ca sign --certname <name>` (one certname per call).
- Agents are installed by hand, not through `pe_repo`: the built-in free license reports `{"type":"none","node_count":10}` from `https://<fqdn>:8147/license/v1/current`, `pe_repo` only downloads when the license type is `valid`, and the public `apt.puppet.com`/`yum.puppet.com` repos do not carry the PE 9.1.5 agent for EL 10 / Ubuntu 24.04. Extract the package from the PE installer tarball instead: `puppet-enterprise-2026.0.3-el-10-x86_64.tar.gz` -> `packages/el-10-x86_64/puppet-agent-9.1.5-1.el10.x86_64.rpm` and `puppet-enterprise-2026.0.3-ubuntu-24.04-amd64.tar.gz` -> `packages/ubuntu-24.04-amd64/puppet-agent_9.1.5-1noble_amd64.deb` (both under `https://pm.puppetlabs.com/puppet-enterprise/2026.0.3/`).
- Ubuntu runner VMs need the `cron` package (without it the `pe_patch` cron jobs fail with `Could not find a suitable provider for cron`) and a fresh `apt-get update` so the cached update lists (`apt upgrade -s`) show available patches. `pe_patch` writes its cache under `/opt/puppetlabs/pe_patch/` (`package_updates`, `security_package_updates`, `patch_group`, `reboot_override`, `pe_patch_fact_generation.sh`) and schedules the `pe_patch - Cache patching data` cron job (random minute per node) plus an `@reboot` run.
- Check patches: Console System Updates shows the nodes configured for patch management and the nodes with patches available. Raw data is the `pe_patch` fact in PuppetDB (`https://pe.192.168.93.10.nip.io:8081/pdb/query/v4/nodes/<certname>/facts/pe_patch`, e.g. with the host cert) and the page's `/api/patching/nodes` endpoint. The page's denominator "of total nodes with agents installed" comes from the license usage record (`/api/license/status` -> `usage`), which is written once per day and can briefly lag behind the real node count.

## PostgreSQL HA

- Check: `kubectl -n postgres-lab get cluster pg-ha-lab` (`Cluster in healthy state`, two ready instances).
- The cluster runs two instances, one per node (`instances: 2`, required anti-affinity); the preferred primary and the switchback CronJob are described in [longhorn.md](longhorn.md#preferred-primary). Until the second VMware node existed it ran a single instance, because replicas on the former 2 GB and 2.5 GB workers thrashed the page cache.
- Probe timeouts in `clusters/k3s-lab/postgres-lab/cluster.yaml` are raised on purpose: the CNPG isolation check calls the Kubernetes API, and its 1 s default is shorter than the K3s API latency on this lab, which made the primary restart in a loop. Keep them when editing the cluster.
- Any change to the `Cluster` spec that restarts the instance makes the read-write endpoint unavailable for about 1–3 minutes. Plan changes for a quiet moment.
- Instances use `requests.memory: 512Mi` and `limits.memory: 1Gi`: the working set of the primary reaches about 465 MiB, so the old 256Mi request made the CNPG dashboard show a Memory warning and the 512Mi limit left almost no headroom. The CNPG dashboard's Memory gauge divides the working set by the sum of the pods' memory **requests**.
- During a rolling restart the instance manager asks PostgreSQL for a **smart** shutdown (`pg_ctl -m smart stop -w -t 180`), which waits for every client to disconnect. Long-lived idle connections (the `netdata` postgres collector keeps one open) can hold it until the 180 s timeout and leave the pod `Terminating` for up to the 30-minute grace period. If a terminating CNPG pod stays at `pg_ctl ... smart stop` in its logs, send a fast shutdown to the postmaster: `kubectl -n postgres-lab exec <pod> -c postgres -- kill -INT <postmaster pid>` (find the pid with `ps -ef`; it is the `postgres -D .../pgdata` process). The pod then exits cleanly and the operator recreates it with the new spec. Avoid running `pg-switchback` (every 15 min) at the same moment as a `Cluster` spec rollout; the two switchovers can collide.
- Backups: since 2026-12-19 the cluster runs nightly base backups and WAL archiving into the lab MinIO (`s3://pg-ha-lab/`, 7-day retention, `ScheduledBackup` + `spec.backup.barmanObjectStore` in `cluster.yaml`). The MinIO data is on `cloud-worker` (moved there on 2026-12-21), so this is still not off-site protection; copy the bucket off the host regularly. The second instance protects against losing one node, not against deleting data. Take a `pg_dumpall` before risky changes; see [backup-vm.md](backup-vm.md). Verify after changes: `kubectl -n postgres-lab get backups,scheduledbackups`.
- A backup that fails while the API server or MinIO is unreachable can stay `running` forever if the instance manager cannot patch the `Backup` status; the ScheduledBackup then refuses to start new backups and `pg-switchback` skips every run. Delete the orphaned `Backup` object (`kubectl -n postgres-lab delete backup <name>`) and confirm the next scheduled backup completes and the cluster condition `LastBackupSucceeded` is `True`.
- CNPG 1.30 logs that `spec.backup.barmanObjectStore` is deprecated and will be removed in CNPG 1.32; before upgrading the operator past 1.31, migrate to the Barman Cloud Plugin method.

## Semaphore

- URL: `https://192.168.93.10/ansible/`
- Playbooks live in `ansible/playbooks/` of this repository; inventory and keys are managed in the Semaphore UI.
- Ping check: run the `Ping uzly` task template.
- Since v2.20 Semaphore links an OIDC login to its user through the `user__external_identity` table. An external user created by an older version has no link, and Authentik sends `email_verified: false`, so Semaphore does not match the user by e-mail and tries to create it again: the login fails with `could not exchange authorization code`, and the log shows `duplicate key value violates unique constraint "user_username_key"`. Link the existing user once in the `semaphore` database (the subject is the `labops_oidc_subject` attribute, see [authentik-sso.md](authentik-sso.md)):

  ```sql
  INSERT INTO user__external_identity (user_id, type, provider, external_uid)
  SELECT id, 'oidc', 'authentik', 'labops-admin' FROM "user" WHERE username = 'labops-admin';
  ```

  Run it with `kubectl -n postgres-lab exec <primary pod> -c postgres -- psql -d semaphore`. Reloading the failed callback page shows the same error, because the authorization code is already used; start a new sign-in.

## Traefik

- Check: `kubectl -n kube-system get pods -l app.kubernetes.io/name=traefik`
- The probe timeouts in `clusters/k3s-lab/traefik.yaml` are deliberately longer than the chart defaults: the control-plane's SQLite API can stall during heavy disk I/O, and the 2-second default probes restarted Traefik and took every ingress offline.
- TLS: the default certificate comes from the `headlamp-tls` Secret in `kube-system` (`TLSStore default` in `traefik.yaml`); rotate it together with `authentik-tls` and the `lab-tls` copy in `automation`.

## Telemetry

- Components: `kubectl -n telemetry get pods,helmreleases`
- Pipeline: simulator → ingester (FastAPI) → Redis Stream `telemetry:raw` → worker → PostgreSQL `telemetry` (CNPG).
- Redis is pinned to `cloud-worker` together with the ingester, worker and
  simulator, so the stream traffic stays inside that node. Only the database
  writes cross the node network to the PostgreSQL primary on `k3s-cp`. Since
  2026-12-25 the Redis master persists to a 1 GiB local-path PVC, so replacing
  the Redis pod keeps its streams, pending entries and status keys (before
  that the `emptyDir` storage lost them; the PVC starts empty once at the
  migration). PostgreSQL retains readings already committed by the worker.
- Failure resilience (2026-12-25, after a Redis pod recreation sent the worker
  and simulator into CrashLoopBackOff): the worker waits for Redis at start and
  reconnects with backoff instead of exiting on a Redis error; the simulator
  retries transport errors (`httpx` retries plus next-interval retry) and never
  exits on an ingester failure; the ingester answers 503 while Redis is
  unavailable instead of crashing. Worker and simulator refresh a heartbeat
  file in `/tmp` (an `emptyDir`, the root filesystem is read-only) every loop
  iteration and a liveness probe restarts them if the file goes stale for over
  two minutes; the ingester probes `/healthz`.
- Unacknowledged entries: the worker acknowledges a stream entry only after its reading is committed, so an entry read by a worker that then crashes stays pending in the `telemetry-workers` group while Redis survives. The worker claims back entries that have been pending for more than 60 seconds (at start and then every minute, with `XAUTOCLAIM`) and stores them; it runs anomaly detection only for readings stored for the first time, so a redelivered entry creates no duplicate anomaly. Malformed entries are moved to the `telemetry:dead` stream (capped at about 1000 entries) and acknowledged. Check: `kubectl -n telemetry exec telemetry-redis-master-0 -- redis-cli XPENDING telemetry:raw telemetry-workers` shows 0 or only a few seconds-old entries; `redis-cli XRANGE telemetry:dead - +` lists rejected entries.
- Database: partitioned `readings` table (monthly), `anomalies`, `reports`. Schema is created by the worker; it creates the monthly partitions from last month to three months ahead at start and refreshes them once a day.
- Backfill history: the suspended `telemetry-backfill` CronJob writes 30 days of one-minute samples (about 520k rows, about 6 minutes) straight into the database. Start it with `kubectl -n telemetry create job --from=cronjob/telemetry-backfill telemetry-backfill-manual` and follow it with `kubectl -n telemetry logs -f job/telemetry-backfill-manual` (the Job is removed one hour after it finishes; delete it earlier with `kubectl -n telemetry delete job telemetry-backfill-manual` before a re-run). The pod is capped at 256Mi, so do not run the backfill inside the worker (128Mi).
- Backfill writes readings only: it runs no anomaly detection, so historical days have no rows in `anomalies` (only the live worker fills it). The 30-day window ends when the Job starts, so a re-run (for example after an interrupted run) produces timestamps that do not line up with the earlier rows and `ON CONFLICT DO NOTHING` does not deduplicate them: always run `TRUNCATE readings` first, on the current primary (`kubectl -n postgres-lab get cluster pg-ha-lab -o jsonpath='{.status.currentPrimary}'`, then `kubectl -n postgres-lab exec <primary> -c postgres -- psql -U postgres -d telemetry -c "TRUNCATE readings"`). The worker keeps its detection state in memory, so truncating does not disturb it.
- Anomalies: streaming z-score detection in the worker (threshold 3.5, at least 10 samples per series). The simulator injects short episodes (5 minutes, about 2 per series per day); recent detections: `kubectl -n telemetry exec deployment/ingester -- python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/anomalies').read().decode())"` (the image has no `curl`).
- Live stream: the `simulator-live` deployment posts every 10 seconds.
- Capacity: the telemetry Deployments roll out without surge (`maxSurge: 0`, the old pod stops first), because doubled pods during a rollout made a small node thrash. If the node starts thrashing (load average far above the CPU count, `NotReady`), suspend the `flux-system` Kustomization (Flux would restore the replicas), scale the telemetry Deployments to 0, let the node recover and bring them back one at a time.

## Nodes

- Layout since the 2026-12-21 workload move (which followed the [cloud cutover](k3s-network-recovery.md#cloud-worker-cutover) on 2026-12-17): `k3s-cp` (192.168.93.10, VMware, 4 vCPU, 7680 MiB) remains the only server. To relieve its CPU, memory and 25 GB disk, only workloads tied to the control plane, local node addresses or separate backup copy stay there: Traefik and ServiceLB, `lab-registry`, `terrakube-proxy`, cert-manager webhook, one CoreDNS replica, Loki with the pod-log Alloy Deployment, the CNPG primary `pg-ha-lab-1` (the `pg-switchback` CronJob returns the primary there), the `terrakube-backup` CronJob with its retained volume, the k3s static addons metrics-server and local-path-provisioner, and the per-node DaemonSets (node-exporter, `alloy-journal`). `cloud-worker` (VPS, 8 vCPU, 31 GiB, reached through `wg-cloud`) runs the rest: all Flux controllers (preferred, with control-plane fallback where configured), cert-manager controller and cainjector, the CNPG operator, Headlamp, Gatus, the VictoriaMetrics operator, vmagent, vmalert, Alertmanager, kube-state-metrics, VMSingle and Grafana with their local-path volumes, the Authentik worker (the server stays on `k3s-cp`), Semaphore, the Netdata parent, Terrakube API, executor, UI, Dex, Valkey, PostgreSQL and MinIO, and telemetry with Redis. `vmks-grafana-cloud`, `vmsingle-vmks`, `data-terrakube-postgresql-0` and `terrakube-minio` on `cloud-worker` are copies of the old `k3s-cp` volumes made with matching file checksums; the old rollback copies on `k3s-cp` were deleted after verification (~8 GiB freed). Do not copy the old worker's `k3s-lab/small-node` taint. The CNPG standby needs its own new local volume; [local-path volumes](longhorn.md#local-path-migration-2026-12-15) do not move when a node is drained.
- Sizing history (superseded by the layout above): the cluster ran on one VM, `k3s-cp` (192.168.93.10, server role, 4 vCPU, 10 GB RAM, `memsize = "10240"`), which ran the control plane and every workload. Until December 2026 there were two agents as well, `k3s-w1` (2 vCPU, 2 GB) and `k3s-w2` (3 vCPU, 2.5 GB). The three small VMs each paid for their own kernel, systemd, k3s/containerd (about 0.6 GB per worker) and page cache, and each sat near its memory limit: the workers thrashed on the page cache, which loaded the shared host disk and slowed the SQLite datastore down until leases, probes and webhooks timed out. One 10 GB VM shares a single page cache, needs about 1 GB less host RAM and 5 fewer vCPUs, and has no cross-node scheduling to tune. 6 GB was too small: with every workload running the node had about 1.6Gi available but still re-read about 2900 file pages per second (11 MB/s) and used 57 % CPU; at 7 GB it had about 2.6Gi available, about 550 refaults per second and 30 % CPU. At 10 GB (December 2026) it reads nothing back from disk and idles at about 80 %: the check is `vmstat 1` showing `bi` at 0 for the idle node. Its weaknesses: no HA (there was none before either: one server, one SQLite datastore, one PostgreSQL instance), and node maintenance stops everything. VMware Workstation holds the size (`memsize`, `numvcpus`, `cpuid.coresPerSocket` in `C:\Users\ondre\Documents\K3sLab\el10\k3s-cp\k3s-cp.vmx`). The laptop (Ryzen 5 4500U, 6 threads, 15.4 GB RAM) is the limit: a running VM takes about its configured RAM from the host. Check `kubectl top nodes` before adding workloads.
- Resize: `vmrun -T ws stop C:\Users\ondre\Documents\K3sLab\el10\k3s-cp\k3s-cp.vmx soft`, edit the powered-off `.vmx` (`numvcpus` must be a multiple of `cpuid.coresPerSocket`), `vmrun -T ws start <vmx> nogui` and compare `kubectl get nodes -o custom-columns=NAME:.metadata.name,CPU:.status.capacity.cpu,MEM:.status.capacity.memory` with the new values (right after the start the node can still show the old capacity for a minute). The whole cluster, including PostgreSQL and Gitea, is down while the VM restarts; pods restart in place afterwards. Every boot is a CPU storm, so a few pods restart once on DNS or API timeouts.
- K3s upgrade: on `k3s-cp`, `curl -sfL https://get.k3s.io | sudo -n INSTALL_K3S_VERSION=v1.37.4+k3s1 sh -`. The installer replaces `/usr/local/bin/k3s`, keeps `/etc/rancher/k3s/`, the `gomemlimit.conf` and `gomaxprocs.conf` drop-ins and the kubelet drop-ins, and restarts the service. The restart stops the API for about a minute, can restart PostgreSQL, and re-applies the bundled addons (Traefik, CoreDNS, metrics-server, gateway-api-crd, Headlamp), so expect a burst of restarts and a few transient `pending` alerts. Check afterwards: `kubectl get nodes`, `kubectl get pods -A`, `kubectl -n kube-system get deploy traefik coredns metrics-server -o jsonpath='{range .items[*]}{.metadata.name}={.spec.template.spec.containers[0].image}{"\n"}{end}'`, that CoreDNS still has two replicas, and `kubectl -n postgres-lab get cluster`. Update the version pinned in `docs/centos10-rebuild.md` and in the `-K3sVersion` defaults of `scripts/New-LabNode.ps1` and `scripts/Invoke-EphemeralK3s.ps1` in the same change.
- K3s binary swap used on 2026-12-22 for v1.37.4 (server and agent): download the release `k3s` asset, verify it against `sha256sum-amd64.txt`, `install -m 0755` to `/usr/local/bin/k3s.v1.37.4`, `chcon -t container_runtime_exec_t`, `systemctl stop k3s`/`k3s-agent`, keep `/root/k3s-v1.37.3.bak`, `mv` the new binary over `/usr/local/bin/k3s`, start the service; the `kubectl`/`crictl`/`ctr` symlinks point at `k3s` and need no change. Restarting the agent restarts every pod on `cloud-worker` and `k3s-cp` needs a reboot for the new kernel. The `.skip` workaround below stays until a k3s release fixes issue #15097.
- K3s v1.37.3 `gateway-api-crd` loop: the bundled HelmChart sets `takeOwnership: true` together with `forceConflicts: true`, and the Helm 4 in klipper-helm v0.14 rejects that (`invalid client update option(s): forceConflicts enabled when serverSideApply disabled`). k3s then replaces the install Job every few seconds, writing a ~1 MB release Secret each time ([k3s#15097](https://github.com/k3s-io/k3s/issues/15097)). Workaround, which keeps the CRDs at bundle v1.7.0: `sudo touch /var/lib/rancher/k3s/server/manifests/gateway-api-crd.yaml.skip` so the deploy controller stops re-applying the manifest, then `kubectl -n kube-system patch helmchart gateway-api-crd --type=merge -p '{"spec":{"forceConflicts":false}}'`; the next Job completes and the release stays `deployed`. Remove the `.skip` file after installing a fixed k3s release, otherwise later `gateway-api-crd` chart updates are not applied.- Adding a worker again: install a k3s agent (see [centos10-rebuild.md](centos10-rebuild.md)), repeat the host settings below (THP, `setroubleshootd`, kubelet drop-in with a smaller `systemReserved`) and the registry CA trust. `local-path` volumes stay on the node where the pod first started, so pin stateful workloads before the first start if a second node exists. Pin through Git, not `kubectl patch`: Helm upgrades remove only fields that Helm applied, so a hand-patched `nodeSelector` or affinity stays until it is removed by hand (this kept the authentik server on `k3s-w2` after the move to one node).
- Host shutdown and resume: shutting the PC down while the VMs run suspends them in VMware (the guests do not reboot, `journalctl --list-boots` keeps a single boot), so the guest file systems survive. The resume is the risky part: the host and the guests stay near 100 % CPU for 10–20 minutes while the VM memory is faulted back in, probes time out, CloudNativePG can fail over (it did once: primary moved from `pg-ha-lab-3` to `pg-ha-lab-1`) and probe-sensitive pods (authentik, telemetry worker, CNPG operator) restart a few times. Wait for `kubectl get pods -A` to show everything Running and the CNPG cluster in `Cluster in healthy state` before touching anything; everything recovers on its own. A hard host power cut (no time to suspend) crashes the guests: then check each guest for XFS log recovery and `systemctl --failed` and give CNPG time to re-sync.
- Longhorn disk not mounted after boot (2026-12-14, `k3s-cp`): `var-lib-longhorn.mount` was stopped 27 ms after it started (`status=15/TERM`) and `k3s` did not start because it `RequiresMountsFor=/var/lib/longhorn`. The journal of the ext4 disk needed a replay; when fsck closed the disk, udev re-ran its `blkid` probe (inotify `watch` on block devices) while systemd mounted it, the probe briefly lost `ID_FS_UUID`, the `by-uuid` link disappeared and systemd stopped the mount together with its device unit. Both nodes now mount `/dev/disk/by-id/nvme-VMware_Virtual_NVMe_Disk_VMware_NVME_0000_2`, which udev builds from sysfs (model, serial, namespace) without `blkid`, with `nofail,x-systemd.device-timeout=30s` so a missing disk no longer drops the worker into emergency mode ([configure-k3s-network.yaml](../ansible/playbooks/configure-k3s-network.yaml)). If it happens again: `sudo udevadm trigger --action=change /dev/nvme0n2`, `sudo systemctl start var-lib-longhorn.mount`, check `findmnt /var/lib/longhorn`, then `sudo systemctl start k3s` (`k3s-agent` on the worker).
- Longhorn files under the mountpoint (2026-12-14): after the worker rebooted, systemd logged `Directory /var/lib/longhorn to mount over is not empty`. The root filesystem under the mountpoint held `longhorn-disk.cfg` and an empty `replicas/` written during the shutdown (`k3s-cp` had the same leftovers from 2026-12-07). Pods run under the transient `kubepods.slice`, which had no ordering against `var-lib-longhorn.mount`, and `k3s`/`k3s-agent` stop with `KillMode=process`, so systemd could unmount the disk while Longhorn still ran. The drop-in `/etc/systemd/system/kubepods.slice.d/10-longhorn-disk.conf` (`After=var-lib-longhorn.mount`, from [configure-k3s-network.yaml](../ansible/playbooks/configure-k3s-network.yaml)) makes systemd stop every pod first; after the next worker reboot the directory stayed empty and the warning was gone. Check: `systemctl show kubepods.slice -p After` lists `var-lib-longhorn.mount`. To inspect the root filesystem under the mount, `sudo mount --bind -o ro / /mnt` and list `/mnt/var/lib/longhorn` (only an empty directory is expected), then `sudo umount /mnt`. Until Longhorn was removed on 2026-12-15, a single-replica `longhorn-local` volume on the rebooted node, such as the CNPG replica, came back `faulted`; Longhorn auto-salvaged its only replica and the pod ran again about 2–3 minutes after the node booted.
- Node VM does not start after a host power loss or crash: VMware logs `Cannot open disk ... another process has locked a portion of the file` in `vmware.log` of the VM folder. This is a stale lock, not a damaged disk: the lock files name the PID of the dead `vmware-vmx.exe`, and Windows reuses that PID after a reboot, so VMware never reclaims the lock. Confirm with `vmrun list` that no `vmware-vmx` owns the VM, move the `root.vmdk.lck` and `*.vmem.lck` folders out of the VM directory (keep `<vm>.vmx.lck` while the VMware GUI is open), then start it with `vmrun -T ws start <vm>.vmx gui` and check the guest (`systemctl --failed`, `journalctl -b -p err`, XFS log recovery in `dmesg`).
- Memory budget: the node starts thrashing on its page cache well before `MemAvailable` reaches zero, because the program code of every running process is file cache too. On the former small nodes thrashing started at about 560–730Mi available, and the single node still refaulted heavily with 1.6Gi available; keep at least about 2Gi available (`free -m`). To find the thrashing process, compare `workingset_refault_file` in `memory.stat` of the pod cgroups under `/sys/fs/cgroup/kubepods.slice` over 10 seconds (the kernel has no PSI), and check `bi` in `vmstat 5` (sustained values over 50000 mean thrashing). Do not reconcile all Flux Kustomizations at once on a loaded cluster: the burst of API writes slows the datastore down until requests time out.
- Host memory: the VM and the desktop apps share the 15 GB laptop RAM (VM memory is file-backed and is paged out), which shows up as guest thrash and a slow API. With the former three VMs (8 GB) the host had only about 0.6–1.8 GB available while VS Code and browsers were open. With the former two VMs (about 12 GB) and VS Code and Edge open, the host had 1.1 GB available and paged about 10000 pages/s; both nodes then stalled at the same time (high `sy` in `vmstat`) and probes on `vmware-worker` timed out, with no load inside the cluster. Since 2026-12-17 only `k3s-cp` runs on the laptop; right after the old worker was deleted, with VS Code open, the host had about 1.5 GB available and paged about 60 pages/s. Watch `AvailableMBytes` and `PagesPerSec` (`Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory`; the `Get-Counter` names are localized). If `PagesPerSec` stays high at idle or available memory stays under about 0.5 GB, close the browsers before rollouts or a backfill, or lower `memsize`.
- Host CPU: the VMs run on WHP next to Hyper-V (VBS is active), so every vCPU is a normal Windows thread and a node or host restart saturates all 6 threads for a few minutes. Keep the AC power plan at `Maximum processor state` 100 % (`powercfg /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMAX 100`, then `powercfg /setactive SCHEME_CURRENT`); the cap was 90 % before and held the CPU back under load.
- Transparent huge pages are set to `madvise` on the node through `/etc/tmpfiles.d/transparent-hugepage.conf` (`w /sys/kernel/mm/transparent_hugepage/enabled - - - - madvise`). This is configured on the hosts, not by GitOps: repeat it on a rebuilt node and apply it with `sudo systemd-tmpfiles --create`.
