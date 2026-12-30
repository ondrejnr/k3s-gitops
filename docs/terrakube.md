# Terrakube lab

## Memory

Until 2026-12-14 Terrakube was scaled to zero: its three JVMs, PostgreSQL,
MinIO and Valkey needed about 3.1 GiB of RAM (API and executor about 1.2 GiB
each), which the two local VMware nodes (see [runbooks.md](runbooks.md#nodes))
could not spare. The images are Paketo buildpacks, whose memory calculator sizes
the heap from the container limit with 250 thread stacks and a 240M code cache,
so each JVM grew to its limit. `clusters/k3s-lab/terrakube/helmrelease.yaml` now
sets `JAVA_TOOL_OPTIONS` with a fixed heap (`-Xmx512m` API, `-Xmx768m` executor),
a smaller code cache, the serial GC and C1 only, and
`BPL_JVM_THREAD_COUNT`. The buildpack also attached the OpenTelemetry agent even
though `otel.enabled` is false; it instrumented every class at startup (load
about 25 on `k3s-cp`) and the API ran out of a 384m heap before it listened, so
`BPL_OPENTELEMETRY_ENABLED` and `OTEL_JAVAAGENT_ENABLED` are `false`. The calculator adds the remaining regions and refuses to
start the JVM if the total exceeds the limit (`insufficient memory`), so raise
the limit or lower the thread count together with the heap. A Terraform run in
the executor needs memory on top of its JVM. A 256m executor heap crashed with
`OutOfMemoryError` before a plan. A 512m heap completed a run with a cached
Terraform binary, but a fresh executor on the worker crashed again while
restoring that binary from MinIO. The executor therefore uses 768m and a 1536Mi
container limit so cold runs have room for the restore, JVM and Terraform. The private module registry (a third
JVM, about 250 MiB) is disabled because no lab workspace uses it; set
`registry.enabled: true` and add an ingress path for port 8445 to
`proxy.yaml`/`ingress.yaml` to restore it. The API and executor run on `cloud-worker`; on 2026-12-21 the UI, Dex,
Valkey, PostgreSQL and MinIO moved there too, leaving only the HTTPS proxy and
the backup CronJob on `k3s-cp`. The PostgreSQL and MinIO data volumes were
copied to `cloud-worker` with matching per-file checksums before the pods
restarted. Verify a cold plan, including the MinIO restore and log access,
after moving it.

## Overview
Terrakube provides its Terraform UI at `https://terrakube.k3s-lab.local`
(resolve it to `192.168.93.10` in the workstation hosts file, like
`terraviz.k3s-lab.local`). Its API and Dex are also served there
(same origin), plus on the shared origin at
`https://192.168.93.10/terraform-api` for the executor and the OIDC
issuer. Since 2026-12-30 the UI uses the single-domain layout the
upstream chart renders in its `ingress.singleDomain` mode: the UI
derives every auxiliary API path (`/graphql/api/v1`, `/tfoutput/v1`,
`/tfstate/v1`, `/access-token/v1`, `/callback/v1`, `/vcs/v1`, ...)
from the **origin** of `REACT_APP_TERRAKUBE_API_URL`, so the API must
answer on the same host as the SPA. The terrakube-proxy listener 8080
routes the API roots to the API service and everything else to the SPA
([proxy.yaml](../clusters/k3s-lab/terrakube/proxy.yaml),
[ingress.yaml](../clusters/k3s-lab/terrakube/ingress.yaml)); the
listener 8081 keeps serving the API + Dex under `/terraform-api` on the
shared origin. TLS terminates at ingress-nginx; the terrakube proxy
itself is plain HTTP. The workstation must trust the Terrakube Web CA
(`clusters/k3s-lab/terrakube-web-ca.crt`) for the UI hostname and the
existing K3s Lab Local Root CA for the shared origin. The proxy and the
backup CronJob stay on `k3s-cp`; the proxy restricts access to the lab
LAN and cluster pod network.
The API, executor, UI, Dex, Valkey, PostgreSQL and MinIO run on `cloud-worker`
(they moved there on 2026-12-21). The API is stateless and connects to the
database over the WireGuard-backed cluster network. PostgreSQL and MinIO use
`local-path` volumes on `cloud-worker` (copied from `k3s-cp` on 2026-12-21;
until 2026-12-15 they used single-replica `longhorn-local` volumes on
`vmware-worker`). The proxy
allows the lab LAN (`192.168.93.0/24`), the pod network (`10.42.0.0/16`) and
the `wg-cloud` tunnel (`10.88.0.0/24`). The executor calls the API through
`https://192.168.93.10/terraform-api` (kept by a postRenderer patch: the
executor has no hosts entry for the UI hostname and its CA bundle only
trusts the lab CA); requests from pods on `cloud-worker`
arrive with that node's tunnel address `10.88.0.2` and were rejected with 403
before the tunnel entry was added. The former entry for the GCP node's WireGuard
address `10.77.0.1` was removed with that tunnel. Update the proxy allowlist if
the node network changes.
The proxy mounts its configuration using `subPath`; increment its
`proxy-config-version` pod annotation whenever that configuration changes.
For completed-run logs, the UI makes a `HEAD` request before downloading
the Console output. On the same origin no CORS preflight is needed; the
proxy still translates `HEAD` to `GET` upstream on `/tfoutput/` because
the API does not implement `HEAD` (the client response remains bodyless).

Open the **Terraform** tile in Authentik and sign in with the existing lab SSO
account. The workstation needs two one-time steps: add
`192.168.93.10 terrakube.k3s-lab.local` to the hosts file and import
`clusters/k3s-lab/terrakube-web-ca.crt` into the trusted root store
(`Import-Certificate -FilePath ... -CertStoreLocation Cert:\LocalMachine\Root`,
elevated). Authentik limits the application to `labops-sso-admins`; Dex passes
that group to Terrakube and keeps the existing Terraform-compatible OIDC
endpoint. Dex's upstream group claims can remain valid until a token expires
after a user's group membership changes. The former local LDAP deployment and
account are disabled; encrypted credentials remain in Git for rollback. Signing,
database and storage credentials are SOPS-encrypted in Git. The proxy uses an encrypted copy of the lab IP
certificate; update that copy whenever the original `automation/lab-tls`
certificate is rotated.

The API startup probe allows ten minutes for initial database migrations.
Tightening it can restart the API before migration completes. The liveness
probe tolerates about three minutes (10 s timeout, every 30 s, six failures):
with 3 s and three failures, GC pauses while the heap was faulted back from swap
restarted the API while it still ran on `k3s-cp`, and each JVM warm-up then
took a full CPU there.
The API's `TerrakubeHostname` is `192.168.93.10/terraform-api` (the chart's
`ingress.api.domain` carries the path) so it generates reachable
state-upload and configuration-upload URLs; the chart's domain alone omits it.
Increment the API's `state-hostname-version` pod annotation when changing that
post-rendered value so its environment is reloaded.
Both executors combine their system CA bundle with the lab CA at startup and
set `SSL_CERT_FILE`, allowing Terraform providers to verify both lab and
public endpoints. Restart both executors after rotating the lab CA.

Until 2026-12-14 a dispatch gateway in front of the executor sent the
`lab-gcp-iam` workspace to a separate GCP executor with a federated identity.
GCP is gone, so the gateway, the GCP agent, its service account and
NetworkPolicies were removed and the API uses the chart's default executor URL
again. The `lab-gcp-iam` workspace and its state still exist in the Terrakube
database; delete the workspace in the UI after Terrakube is started again,
because its directory `infra/terraform-gcp` no longer exists.

The database and object storage are independent of HCP Terraform. The
`lab-gitops` workspace contains reconstructed state imported
from the live resources, not the inaccessible original HCP state. Verify plans
before applying changes. The `local-path` volumes are not replicated. The local backup described below is not sufficient protection for
important state.

## Retirement and restore (2026-12-15)

On 2026-12-15 Terrakube was removed (PR #150/#151) and Terraform moved to Gitea
Actions with a local backend; both workspaces were empty. The same day it was
restored: the manifests and SOPS secrets came back from Git, the retained
`terrakube-backups` volume was re-bound and the 07:00 UTC snapshot was loaded
into the new PostgreSQL and MinIO, so organizations, workspaces, teams and
history are those of that morning. `infra/terraform` and
`infra/terraform-cvicenie` use the Terrakube `cloud` backend again and the
`terraform` Gitea workflow only validates pull requests.

To re-bind the retained volume after the namespace was deleted, clear the old
claim UID so that the new `terrakube-backups` PVC binds to it:

```
kubectl patch pv <pv> --type=json -p='[{"op":"remove","path":"/spec/claimRef/uid"},{"op":"remove","path":"/spec/claimRef/resourceVersion"}]'
```

Restore a snapshot while the API and executor are scaled to 0: `pg_restore
--clean --if-exists --no-owner --no-acl` the `database.dump` from the archive
into `terrakube-postgresql`, upload each `objects/<sha256>` file to the
`terrakube` bucket under the key recorded in `manifest.json`, then scale the
API and executor back to 1.

## Backups

`terrakube-backup` runs daily at 02:35 UTC and stores a PostgreSQL dump and
all MinIO objects in one archive on a retained `local-path` volume on
`k3s-cp`. Since 2026-12-21 the PostgreSQL and MinIO volumes live on
`cloud-worker`, so the archive sits on a different disk than the data; it is
still a single copy on the same lab PC and protects against mistakes, not
against losing that host. It verifies checksums before publishing
the archive and retains 14 days of successful snapshots. The manifest inside
the archive maps the hashed object filenames back to their original MinIO keys.
The archive can contain credentials and Terraform state; restrict access to
the volume and namespace. Restore pods mounting the volume must use UID 26 and
SELinux level `s0:c751,c752`, matching the backup job.

The job fails if the MinIO object list or ETags change during the backup.
This detects some concurrent writes but does **not** make PostgreSQL and MinIO
an atomic snapshot: avoid Terrakube jobs and state writes during the scheduled
backup. Restore and verify both services together while Terrakube is stopped.
The retained volume is still a single local copy, not an offsite backup; loss
of `k3s-cp` can destroy it. Monitor CronJob failures and free disk space.
The `local-path` requested size is not a filesystem quota.
On a fresh installation the volume binds only when a job is scheduled. Start an
initial job with `kubectl -n terrakube create job --from=cronjob/terrakube-backup terrakube-backup-initial`
instead of waiting for the nightly schedule. The job's temporary in-memory
workspace is limited to 512 MiB, so an individual dump or object exceeding that
limit causes the backup to fail. Since 2026-12-19 the job waits up to 10 minutes
for MinIO and PostgreSQL to accept connections, so a missed run after a host
reboot no longer fails while the services are still starting (`botocore
EndpointConnectionError`).

The chart uses the vendor's legacy Bitnami images for its bundled database,
object storage and LDAP. This setup is for a trusted lab, not a production
deployment. The Bitnami MinIO subchart only renders `replicas` in distributed
mode; in standalone mode the field is absent, so a post-render patch in
[helmrelease.yaml](../clusters/k3s-lab/terrakube/helmrelease.yaml) pins
`spec.replicas` to 1 — do not scale the MinIO Deployment to zero and leave it,
Helm will not restore it on upgrade. The executor can execute Terraform
provider code with any credentials supplied to its workspace; grant access
only to trusted users.
