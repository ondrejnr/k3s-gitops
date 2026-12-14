# Terrakube lab

## Memory

Until 2026-12-14 Terrakube was scaled to zero: its three JVMs, PostgreSQL,
MinIO and Valkey needed about 3.1 GiB of RAM (API and executor about 1.2 GiB
each), which the two local VMware nodes (see [runbooks.md](runbooks.md#nodes))
could not spare. The images are Paketo buildpacks, whose memory calculator sizes
the heap from the container limit with 250 thread stacks and a 240M code cache,
so each JVM grew to its limit. `clusters/k3s-lab/terrakube/helmrelease.yaml` now
sets `JAVA_TOOL_OPTIONS` with a fixed heap (`-Xmx512m` API, `-Xmx256m` executor,
`-Xmx128m` registry), a smaller code cache, the serial GC and C1 only, and
`BPL_JVM_THREAD_COUNT`. The buildpack also attached the OpenTelemetry agent even
though `otel.enabled` is false; it instrumented every class at startup (load
about 25 on `k3s-cp`) and the API ran out of a 384m heap before it listened, so
`BPL_OPENTELEMETRY_ENABLED` and `OTEL_JAVAAGENT_ENABLED` are `false`. The calculator adds the remaining regions and refuses to
start the JVM if the total exceeds the limit (`insufficient memory`), so raise
the limit or lower the thread count together with the heap. A Terraform run in
the executor needs memory on top of its JVM. Check `free -m` on both nodes
after changes; `k3s-cp` should keep at least 2 GiB available.

## Overview
Terrakube provides a separate Terraform UI at `https://192.168.93.10:30443`.
Its API and registry use ports 30444 and 30445. The workstation must trust the
existing K3s Lab Local Root CA. The HTTPS proxy runs on `k3s-cp` and restricts
access to the lab LAN and cluster pod network. The Terrakube UI and Dex run
on `k3s-cp`, next to the proxy and Authentik, together with the API, executor
and registry. The database, object storage (MinIO), Valkey and their
single-replica Longhorn volumes are pinned to `vmware-worker` (before 2026-12
the second node was the GCP VM). The proxy
allows the lab LAN (`192.168.93.0/24`) and the pod network (`10.42.0.0/16`);
the former entry for the GCP node's WireGuard address `10.77.0.1` was removed
with the tunnel. Update the proxy allowlist if the node network changes.
The proxy mounts its configuration using `subPath`; increment its
`proxy-config-version` pod annotation whenever that configuration changes.

Open the **Terraform** tile in Authentik and sign in with the existing lab SSO
account. Authentik limits the application to `labops-sso-admins`; Dex passes
that group to Terrakube and keeps the existing Terraform-compatible OIDC
endpoint. Dex's upstream group claims can remain valid until a token expires
after a user's group membership changes. The former local LDAP deployment and
account are disabled; encrypted credentials remain in Git for rollback. Signing,
database and storage credentials are SOPS-encrypted in Git. The proxy uses an encrypted copy of the lab IP
certificate; update that copy whenever the original `automation/lab-tls`
certificate is rotated.

The API startup probe allows ten minutes for initial database migrations on the
two-vCPU worker. Tightening it can restart the API before migration completes.
The API's `TerrakubeHostname` includes port 30444 so it generates reachable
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
before applying changes. The `longhorn-local` volumes have one replica and are
not backups. The local backup described below is not sufficient protection for
important state.

## Backups

`terrakube-backup` runs daily at 02:35 UTC and stores a PostgreSQL dump and
all MinIO objects in one archive on a retained `local-path` volume on
`k3s-cp`, separate from the volumes on `vmware-worker`. It verifies checksums before publishing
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
limit causes the backup to fail.

The chart uses the vendor's legacy Bitnami images for its bundled database,
object storage and LDAP. This setup is for a trusted lab, not a production
deployment. The executor can execute Terraform provider code with any
credentials supplied to its workspace; grant access only to trusted users.
