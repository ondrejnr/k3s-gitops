# Lab SSO

Authentik is deployed at `https://192.168.93.10/auth/` behind the existing Traefik ingress. It uses the existing internal TLS certificate, the `authentik` database/role in CloudNativePG, and encrypted SOPS-managed client credentials. No modem, DNS, or WAN changes are needed.

The Authentik blueprint provisions the `admin` SSO user and the `labops-sso-admins` group. It identifies this user by the existing email `admin@k3s-lab.local`, so renaming the login preserves the user UUID and group membership. That group is bound to the Semaphore, LabOps Admin, Headlamp, Garage, Gitea, Grafana, and Flux Web UI applications. The LabOps catalog page remains public. WordPress and MariaDB were removed from the lab; the blueprint no longer provisions their Authentik application, provider, or group binding.

The separate `labops-authentik-admins` superuser group grants only the existing `admin` user access to Authentik administration. The application-access group remains non-superuser, and the separate `akadmin` recovery account is unchanged. After refreshing the dashboard, use **Admin interface** or open `https://192.168.93.10/auth/if/admin/`. Authentik administration does not grant Kubernetes administration.

The user's `labops_oidc_subject` attribute remains `labops-admin`. The `Lab SSO stable profile` scope mapping preserves that value in both `sub` and `preferred_username` for the remaining OIDC clients. This keeps the existing Semaphore external administrator account without colliding with Semaphore's local `admin` account. Do not rename those application identities when changing the Authentik login.

## Applications

- **LabOps Admin** redirects to Authentik with OIDC enabled. For local break-glass access, use `/labops/admin/login/?local=1`.
- **Semaphore** shows an Authentik OIDC login option. Local password login remains enabled as break-glass. OIDC creates an external identity; use the local administrator once to grant that identity the required Semaphore server/project role. The `labops-admin` external identity has been granted Semaphore administrator rights.
- **Headlamp** opens `/headlamp/` through Traefik forward authentication against Authentik's embedded outpost. Its backend uses its existing service account with read-only access plus permission to delete Events in the core and `events.k8s.io` API groups. No workload write permissions or separate OIDC client are added. Unauthenticated requests are redirected to Authentik rather than receiving the tokenless dashboard.
- **Garage** is a bookmark tile that opens `/garage/` using the same Headlamp forward-auth provider as the protected UI. Its backend is restricted to the cluster node on the backup VM; see [backup-vm.md](backup-vm.md#web-ui).
- **Grafana** shows a **Sign in with Authentik** button at `/grafana/login`. Members of `labops-sso-admins` get the Grafana `Admin` role (from the `groups` claim of the stable profile mapping); the Grafana login is the `labops-admin` subject. The local `admin` form login remains as break-glass. Grafana validates the Authentik certificate with the `lab-ca` ConfigMap. See [monitoring.md](monitoring.md).
- **Flux Web UI** opens at `/` (the lab origin root) and authenticates directly with Authentik OIDC. The operator serves its SPA and API from absolute `/assets` and `/api/v1` paths, so it cannot be mounted under a `/flux` prefix; the root Ingress rule is a catch-all behind the more specific application paths. The `labops-sso-admins` group is granted a dedicated role for Flux reconcile/suspend/resume/download and workload restart actions, with read access limited to Flux resources, workloads, pods, and events; it does not grant access to Kubernetes Secrets. Actions use Flux Operator's fine-grained authorization mode. The operator trusts Authentik through the public lab root CA in its `flux-operator-oidc-ca` ConfigMap.

Signing in directly at `https://192.168.93.10/auth/` opens the Authentik application dashboard. The blueprint sets an explicit launch URL for each tile, because Authentik otherwise derives it from the redirect URI origin, `https://192.168.93.10`, which is the shared application origin:

- LabOps Admin opens `/labops/admin/`.
- Semaphore opens `/ansible/api/auth/oidc/authentik/login`.
- Headlamp opens `/headlamp/`.
- Garage opens `/garage/`.
- Gitea opens `/git/user/oauth2/authentik`.
- Grafana opens `/grafana/`.
- Flux Web UI opens `/`.

The Headlamp proxy provider uses single-application forward-auth mode for the lab IP; the Headlamp and Garage UI ingresses use its authentication middleware. Authentik may therefore describe the Garage login as access to Headlamp. `/outpost.goauthentik.io/` routes to the embedded outpost for the sign-in callback and must not use that middleware itself. Set the embedded outpost's `authentik_host` to the public `https://192.168.93.10/auth/` URL: this version uses that setting for browser authorization redirects, even when `authentik_host_browser` is also set. The `headlamp-tls` Secret in `kube-system` and `flux-web-tls` in `flux-system` are encrypted copies of the existing lab certificate, and the `lab-tls` copies in `automation` and `labops` serve the Semaphore and LabOps ingresses and the Traefik default certificate; rotate all copies together. No extra outpost deployment is needed.

Client secrets are encrypted with SOPS and delivered to each application namespace. The Authentik signing key, CNPG password, bootstrap credentials, and client secrets are never placed in Helm values or logged.

## Deployment

When using `authentik.existingSecret`, the non-secret web path and base URL must also be set in `global.env`. Server and worker run on the single node `k3s-cp` (7 GB RAM). When the cluster had three small nodes, the server pushed whichever node it ran on into page-cache thrashing (on the 3.5 GB `k3s-cp`, k3s exited with `Transaction commit failed`; see [runbooks.md](runbooks.md#nodes)); the memory savings below come from that time. The server starts one gunicorn worker (`AUTHENTIK_WEB__WORKERS=1` in `global.env`, chart default 2); the gunicorn master and its worker each take about 240 MB, and `MALLOC_ARENA_MAX=2` limits the glibc allocator arenas in server and worker. The server requests 384Mi. Updates use no surge replica. Server and worker readiness probes allow ten seconds, while liveness probes allow twenty seconds and require six consecutive failures before restarting; the server's previous three-second timeout produced intermittent failures while it otherwise remained healthy. Server updates briefly interrupt sign-in; this single-node placement is for the lab, not a high-availability deployment.

The server requests 512Mi of memory and has a 1Gi limit. Its previous 512Mi limit caused OOM restarts during normal operation. The worker requests 100m CPU and 256Mi memory, with limits of 1 CPU and 512Mi memory. The CPU limit was raised from 500m after monitoring showed heavy cgroup throttling at the same time as worker healthcheck timeouts. Resource settings must stay consistent in [helmrelease.yaml](../clusters/k3s-lab/authentik/helmrelease.yaml) and [values.yaml](../clusters/k3s-lab/authentik/values.yaml): inline HelmRelease values override the values ConfigMap. Check node headroom before increasing requests, and retain the no-surge update strategy.

Use the discovery document as the source of OIDC endpoint URLs. Authorization, token, and userinfo endpoints are shared under `/auth/application/o/`; only the issuer, discovery document, and JWKS endpoint include the application slug.

LabOps OIDC routes are part of the application image, not just Kubernetes configuration. Promote a successful `build-labops-image` CI artifact that includes the OIDC code before enabling `LABOPS_OIDC_ENABLED`; an older image can serve the local admin form while returning 404 for the OIDC routes. LabOps passes the mounted Authentik CA bundle to `mozilla-django-oidc` through `OIDC_VERIFY_SSL`, retaining certificate verification for token and userinfo requests.

The LabOps container requests 128Mi and is limited to 256Mi. The OIDC-enabled image reached 116Mi in normal use against the previous 128Mi limit, leaving insufficient headroom for authentication work.

If deployment was suspended for troubleshooting, resume reconciliation in order: the `flux-system` Kustomization, the `authentik` Kustomization, then the `authentik` HelmRelease. Wait for the Kustomizations to apply the intended `main` revision and verify the HelmRelease memory values before resuming Helm. A suspended resource can still display `Ready=True` from its last successful reconciliation; check `spec.suspend` and the applied revision as well.

## SSO administrator password

Git stores only the `admin` SSO password hash: `AUTHENTIK_SSO_ADMIN_PASSWORD_HASH` in the `authentik-app-clients` Secret of [authentik.sops.yaml](../clusters/k3s-lab/secrets/authentik.sops.yaml) is a Django `pbkdf2_sha256` hash that the `labops-sso-applications` blueprint applies to the user. Keep the plaintext password in the local recovery store outside the repository. A password changed only in the Authentik UI or API lasts until that blueprint is applied again. The intentionally weak lab password must be replaced before exposing this service outside an isolated test environment.

To rotate it, generate a new password and replace only that hash with `sops edit`; `sops set` does not address the later documents in this multi-document file. After Flux applies the Secret, restart the Authentik server and worker deployments, because Secret environment variables are read only at container start. Then apply the `labops-sso-applications` blueprint in the Authentik admin UI or with `POST /auth/api/v3/managed/blueprints/<instance-uuid>/apply/`. A restart alone does not update the user: blueprint discovery reapplies only when the blueprint file changes, and the file still contains the same `!Env` reference. Confirm that the blueprint status is `successful` and that the user's password change date is updated.

## Verification

The Authentik discovery document is available at `https://192.168.93.10/auth/application/o/semaphore/.well-known/openid-configuration`; Flux Web UI uses `https://192.168.93.10/auth/application/o/flux-web/`. For each client, test a sign-in and sign-out before disabling any local recovery path. For Flux, verify the `labops-sso-admins` group can reconcile resources but cannot read Kubernetes Secrets, and that users outside the group are denied by Authentik. Semaphore password login is intentionally not disabled by this rollout.

After rollout and the sign-in tests, verify that both Authentik deployments are available, the server has the intended memory request/limit, and the new pods have no OOM terminations or increasing restart counts. Also confirm that the public application pages and local recovery logins remain accessible.

For admin access, verify that `admin` sees **Admin interface** and a tile for each application above. The Garage tile should open `/garage/` in the existing Authentik session; a request without a session should be redirected to sign-in. Also verify the Headlamp tile opens a working cluster view and an unauthenticated request to `/headlamp/` is redirected to sign-in. Confirm that `system:serviceaccount:kube-system:headlamp` can list pods and delete Events in both API groups but cannot read Secrets or create/delete workloads. Review and retain relevant warning evidence before deleting old Events: deletion only clears the history, not the underlying problem, and recurring failures will create new Events. Changes limited to blueprint content need a successful blueprint reapplication after the Secret volume updates, not a password rotation or an Authentik restart.