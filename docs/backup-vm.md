# Backups

Since 2026-12-14 the lab keeps **no off-site backups**. The GCP project resources it
used (GCS bucket `k3s-lab-backups-907165679331`, the `cnpg-backup-writer` and
`gitea-backup-writer` service accounts, the Terrakube workload identity pool) were
deleted, and with them every PostgreSQL base backup, the WAL archive and the off-site
Gitea copies. Nothing in the cluster or in this repository talks to GCP any more.

What is left protects against the loss of one node or one disk, not against deleting
data by mistake or losing the lab PC:

| Data | Protection | Not covered |
| --- | --- | --- |
| PostgreSQL `pg-ha-lab` | Two CloudNativePG instances with streaming replication, each on a separate node's `local-path` volume; nightly base backups plus WAL archiving to the lab MinIO on `cloud-worker` (moved there 2026-12-21), 7-day retention since 2026-12-19 | MinIO shares the `cloud-worker` disk with the standby; a bad write reaches the replica and the backups within the retention window. A volume cannot move to another node. |
| Gitea (retired 2026-12) | Nothing runs; the final `gitea dump` archives remain in `%USERPROFILE%\Documents\K3sLab\backups\gitea\` ([gitea.md](gitea.md#final-backups)) | The archives live on the same PC as the VMs |
| Terrakube | `terrakube-backup` CronJob writes a verified PostgreSQL dump plus every MinIO object to a retained local volume on `k3s-cp` daily at 02:35 UTC, 14 days ([terrakube.md](terrakube.md#backups)) | The copies live on the same PC as the VMs |
| VictoriaMetrics, Grafana | Single `local-path` volumes on `cloud-worker`, no copy | Loss of the `cloud-worker` disk |
| Loki | Single `local-path` volume on `k3s-cp`, no copy | Loss of the `k3s-cp` disk |

## CloudNativePG backups

Since 2026-12-19 `Cluster/pg-ha-lab` runs nightly base backups (03:00 UTC, `ScheduledBackup`
in `clusters/k3s-lab/postgres-lab/scheduledbackup.yaml`) and WAL archiving into the lab
MinIO (`s3://pg-ha-lab/`, 7-day retention) via `spec.backup.barmanObjectStore`; S3
credentials come from the `pg-ha-lab-backup-s3` Secret. The MinIO data itself lives on
`cloud-worker`, so this protects against mistakes and single-volume loss, not against
losing the host. Before that date the Barman Cloud Plugin and its GCS `ObjectStore` were removed
with the GCP retirement (2026-12-14): archiving to the deleted bucket failed
(`barman-cloud-wal-archive` exit status 4, HTTP 404), WAL piled up on the primary and the
former primary could not rejoin because it waits for its ready WAL to be archived before
it demotes itself.

CloudNativePG keeps `archive_mode` on with
`archive_command = /controller/manager wal-archive ...`. Check the archive queue with:

```bash
P=$(kubectl -n postgres-lab get cluster pg-ha-lab -o jsonpath='{.status.currentPrimary}')
kubectl -n postgres-lab exec "$P" -c postgres -- \
  sh -c 'ls /var/lib/postgresql/data/pgdata/pg_wal/archive_status | grep -c ready'
```

`0` is the normal answer; a growing count means the MinIO endpoint is unreachable.

`spec.bootstrap` now reads `initdb` (database and owner `app`). It is only used when the
cluster is created from scratch; the original recovery from GCS is history. New or rebuilt
instances clone the primary with `pg_basebackup`.

### Before storage changes

Take a local backup **before** making changes and test restoring it in an isolated
PostgreSQL 18 instance. Replication is not a backup. For example, in a shell with
binary-safe redirection, in a private directory outside the Git checkout:

```bash
set -eu
umask 077
P=$(kubectl -n postgres-lab get cluster pg-ha-lab -o jsonpath='{.status.currentPrimary}')
test -n "$P"
out="pg-ha-lab-$(date -u +%Y%m%dT%H%M%SZ).sql"
kubectl -n postgres-lab exec "$P" -c postgres -- pg_dumpall -U postgres > "$out.partial"
test -s "$out.partial"
mv "$out.partial" "$out"
```

The dump contains password hashes. Keep it private and off the VM. Do not put it
in Git. Check the actual PV reclaim policy on **both** nodes; `local-path` defaults
to `Delete`. Set the bound PVs to `Retain` and verify before any migration.
Retention is a per-PV safeguard and does not transfer to a replacement PV.
Never remove a primary PVC to trigger failover. Use a planned switchover only
after verifying replay and keep a working replica throughout the operation.

### Local recovery point, 2026-12-15

The private directory `%USERPROFILE%\Documents\K3sLab\backups\recovery-20261215`
contains `pg-ha-lab-20261215-145119UTC-verified.tar.gz`, a **cold physical**
PostgreSQL 18 backup, not a SQL dump. It contains the contents of `PGDATA` at
the archive root. System identifier `7704401379043328020`, source timeline 136,
last verified source commit `B/CC044128` at 14:51:19 UTC, end `B/CC044158`.
After replay and Gitea reindexing, `pg_amcheck` and offline `pg_checksums`
passed. SHA-256: `4c1436c8a43199fcdaa722f0d52e41e1731e555df608f35f84dc6c27d122811f`.
Restore only into an empty, isolated directory with PostgreSQL ownership and
mode `0700`; verify the checksum, system identifier and shutdown state before
starting it. Never start the archive with the production endpoints or the old
replication settings in a test environment. This one-time copy is not a schedule.

## Retired Garage VM (historical build notes)

`lab-backup` was powered off and its VMware files, virtual disk, and Garage credentials were deleted on 2026-12-06. These notes describe the former migration source only; the VM is no longer available.

| Setting | Value |
| --- | --- |
| Name | `lab-backup` |
| Address | `192.168.93.20/24`, MAC `00:50:56:23:93:20`, `nat` |
| Guest | CentOS Stream 10, no K3s |
| Size | 1536 MB RAM, 2 vCPU, 30 GB disk |
| S3 endpoint | `http://192.168.93.20:3900`, region `garage` |
| Web UI | `https://192.168.93.10/garage/` via Authentik (garage-webui) |
| Bucket | `cnpg-backups` |
| Files | `C:\Users\ondre\Documents\K3sLab\el10\lab-backup\` |

The lab PC has 15.4 GiB of RAM. After retiring `lab-backup`, `k3s-cp` was increased from 10 GiB to 11 GiB; check current host memory before adding any more VMs.

### Build the legacy VM

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\New-LabBackupVm.ps1
```

The script clones the `centos10-base.vmdk` image into a 30 GB disk, generates a cloud-init seed with [New-BackupVmSeed.py](../scripts/New-BackupVmSeed.py), starts the VM, and waits up to 25 minutes for the marker file, the Garage unit, and the web UI unit. Then it copies the S3 credentials off the VM, removes the seed ISO, and opens the VM in VMware Workstation. `vmrun ... nogui` alone runs the VM without adding it to the Workstation library; opening the `.vmx` (or *File → Open*) adds it and attaches to the running VM without a restart. Use `-SkipLibrary` to stay headless.

The seed does the same base work as a cluster node (static address, no firewalld, `open-vm-tools`, the `kubeadmin` account with the lab SSH key) plus the Garage install:

1. downloads the static `v2.6.0` binary into `/usr/local/bin/garage`;
2. creates the `garage` system user and `/var/lib/garage/{meta,data}` labelled `var_lib_t` for SELinux;
3. writes `/etc/garage/garage.toml` (`root:garage 0640`, otherwise the service cannot read it) and `/etc/systemd/system/garage.service`;
4. assigns the single node to zone `dc1` with 20 GB capacity, applies layout version 1;
5. creates key `cnpg` and bucket `cnpg-backups`, grants it read/write/owner, and writes `/root/garage-s3.txt`;
6. installs the web UI and its firewall (see below).

`replication_factor = 1` and one zone are deliberate: there is one disk, so pretending otherwise would only make the store refuse writes when a node is down.

Garage replaced MinIO: the MinIO community project is archived and `dl.min.io` answers `410 Gone`, so its binaries can no longer be downloaded.

### Legacy credentials

Historically, `/root/garage-s3.txt` held the Garage endpoint, region, bucket, key ID, and secret. The off-Git credential file and SOPS Secret were removed when Garage was retired.

Do not rebuild this VM for backup storage. The lab keeps no off-site backups any more (see the top of this page); the old Garage VM scripts and build notes are retained only as historical migration references.

### Retired Web UI

The former [garage-webui](https://github.com/khairul169/garage-webui) 1.1.0 route at <https://192.168.93.10/garage/> was removed with the Garage VM. The remaining details are historical; this third-party project was archived in November 2026.

- `garage-webui.service` runs as the `garage` user because it reads the admin token and endpoints from `/etc/garage/garage.toml`. The admin API stays on `127.0.0.1:3903`; downloads go through the UI, not straight to the S3 port.
- Traefik uses the same Authentik forward-auth provider and `labops-sso-admins` group as Headlamp. An existing Authentik session signs in automatically; otherwise Authentik requests login. The UI's own password login is disabled.
- `garage-webui-firewall.service` loads nftables rules before the UI starts. Port 3909 accepts only loopback and the cluster node `192.168.93.10`; other IPv4 and IPv6 clients are dropped. The UI requires this service, so firewall setup failure prevents it from starting. The S3 port 3900 is unaffected.
- The cluster node and its workloads are trusted: they can reach the unauthenticated backend directly. The connection from Traefik to the VM is plain HTTP on the lab network. Do not expose port 3909 or use this configuration on an untrusted network.
- The UI has full admin rights (it can delete buckets and keys). The previous local web UI credentials are no longer used.

Logs: `journalctl -u garage-webui`. Disable it with `sudo systemctl disable --now garage-webui`.

### Historical Garage checks

These checks no longer work because the Garage VM and its credentials have been deleted. They are retained only to document the former source:

```bash
KEY=$(grep access_key  secrets/garage-s3-credentials | cut -d= -f2)
SECRET=$(grep secret_key secrets/garage-s3-credentials | cut -d= -f2)
curl -sf --aws-sigv4 "aws:amz:garage:s3" --user "$KEY:$SECRET" \
  http://192.168.93.20:3900/cnpg-backups/
```

On the VM, `sudo /usr/local/bin/garage -c /etc/garage/garage.toml status` shows the node, `... bucket list` the bucket, and `... key list` the key (`sudo` does not search `/usr/local/bin`, so use the full path). Logs are in `journalctl -u garage`.

## GCS retirement (2026-12-14)

Removed from the repository and the cluster:

- `ObjectStore` `gcs-backups` and `gcs-longhorn-backups`, `ScheduledBackup` `pg-ha-lab-nightly`
  and the old `Backup` resources, which only pointed to deleted objects;
- the Barman Cloud Plugin `v0.16.0` (Deployment, Service, RBAC, certificates and the
  `objectstores.barmancloud.cnpg.io` CRD) and its Flux health check; cert-manager stays
    because the Authentik web certificate uses it (the Longhorn and Gatus ones did
    until 2026-12-15 / 2026-12-26);
- the SOPS Secret `gcs-backup-credentials`;
- the alerts `CNPGBackupTooOld` and `CNPGWALArchivingFailing`;
- the GCS upload in `scripts\Backup-Gitea.ps1` and `scripts/Upload-Gcs.py`;
- the Terrakube GCP executor (dispatch gateway, `terrakube-gcp-iam-agent`, NetworkPolicies)
  and `infra/terraform-gcp` with its CI validation.

The service account keys under `%USERPROFILE%\Documents\K3sLab\secrets\gcs-backups\`
belonged to the deleted project and can be deleted from the lab PC.

Earlier history: on 2026-12-06 the backups moved from the retired Garage VM to GCS (all 365
Garage objects were verified in GCS), and a restore drill from GCS onto a 2 GiB Longhorn volume
matched the production system identifier `7704401379043328020`.
