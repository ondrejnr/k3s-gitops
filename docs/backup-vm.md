# Backup storage (GCS)

Database and Gitea backups are stored in Google Cloud Storage, outside the VMware host and Kubernetes cluster they protect.

| Setting | Value |
| --- | --- |
| GCS bucket | `k3s-lab-backups-907165679331` |
| Region | `us-central1` |
| CloudNativePG objects | Bucket root (`pg-ha-lab/...`), 14-day Barman retention |
| Gitea archives | `gitea/` prefix, local copies retained on the lab PC |
| CNPG service account | `cnpg-backup-writer@tough-cider-288916.iam.gserviceaccount.com` (`Storage Object Admin`, bucket scope) |
| Gitea service account | `gitea-backup-writer@tough-cider-288916.iam.gserviceaccount.com` (`Storage Object Creator`, bucket scope) |

The private JSON keys are kept outside Git under `%USERPROFILE%\Documents\K3sLab\secrets\gcs-backups\`. The CNPG key is also stored in the repository as an SOPS-encrypted Secret. The old Garage VM, disk, and credentials were removed after the final object inventory matched and the production GCS backup was restored successfully.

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

Do not rebuild this VM for backup storage. PostgreSQL and Gitea backups now use GCS; the old Garage VM scripts and build notes are retained only as historical migration references.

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

## CloudNativePG configuration

`clusters/k3s-lab/postgres-lab/objectstore.yaml` defines `ObjectStore/postgres-lab/gcs-backups`:

```yaml
apiVersion: barmancloud.cnpg.io/v1
kind: ObjectStore
metadata:
  name: gcs-backups
  namespace: postgres-lab
spec:
  configuration:
    destinationPath: gs://k3s-lab-backups-907165679331/
    googleCredentials:
      applicationCredentials:
        name: gcs-backup-credentials
        key: credentials.json
    wal: {compression: gzip, maxParallel: 1}
    data: {compression: gzip, jobs: 1}
  retentionPolicy: 14d
```

`Cluster/pg-ha-lab` uses the Barman Cloud Plugin to archive WAL and create base backups:

```yaml
spec:
  plugins:
    - name: barman-cloud.cloudnative-pg.io
      isWALArchiver: true
      parameters:
        barmanObjectName: gcs-backups
```

The credentials come from the SOPS Secret `gcs-backup-credentials` in the same namespace. The copied object keys stay at the bucket root, preserving the existing `pg-ha-lab/...` backup layout. Compression, parallelism, and 14-day retention are unchanged.

Flux installs cert-manager `v1.21.3` and the Barman Cloud Plugin `v0.16.0`; the plugin requires cert-manager and CloudNativePG `1.30` or newer. The CNPG operator Kustomization waits for both cert-manager and the plugin deployment before PostgreSQL resources reconcile.

`ScheduledBackup/postgres-lab/pg-ha-lab-nightly` takes a base backup every day at 02:10 UTC using `method: plugin`. The ObjectStore retention policy keeps 14 days. The plugin uses the same destination path and cluster name as the former in-tree integration, so existing backups remain readable.

Example existing in-tree backup (still readable by the plugin):

```
pg-ha-lab/base/20261202T072619/backup.info
pg-ha-lab/base/20261202T072619/data.tar.gz
pg-ha-lab/wals/0000005F00000005/0000005F000000050000001D.gz
```

## Watching backups

Grafana dashboard **CloudNativePG**, row *Backups*: <https://192.168.93.10/grafana/d/cloudnative-pg/cloudnativepg?var-namespace=postgres-lab>. vmagent scrapes the instance metrics (`VMPodScrape/cnpg-instances`), so the panels need no extra setup:

| Panel | Metric |
| --- | --- |
| Last Base Backup | `barman_cloud_cloudnative_pg_io_last_available_backup_timestamp` |
| First Recoverability Point | `barman_cloud_cloudnative_pg_io_first_recoverability_point` (oldest point a restore can reach) |
| Last archived WAL, Last Archive Age | `cnpg_pg_stat_archiver_*` (WAL shipping to GCS, normally under 5 minutes) |
| Archiver Status | rate of archived and failed WAL segments |

From the command line:

```bash
kubectl -n postgres-lab get backups.postgresql.cnpg.io -o custom-columns=NAME:.metadata.name,METHOD:.status.method,PHASE:.status.phase
kubectl -n postgres-lab get scheduledbackups.postgresql.cnpg.io
```

On this CNPG 1.30.2 cluster, `Cluster.status.lastSuccessfulBackup` still reports the last in-tree backup after a plugin backup completes. Verify plugin backups using the `Backup` resource's `method` and `phase`, and the plugin metric above.

GCS object count and size can be checked in the Cloud Storage bucket browser or with the `cnpg-backup-writer` service account.

Two alerts in [rules.yaml](../clusters/k3s-lab/monitoring/config/rules.yaml) watch the backups (Grafana → *Alerting → Alert rules*): `CNPGBackupTooOld` when the last base backup is older than 26 hours, and `CNPGWALArchivingFailing` when the last failed WAL archive attempt is newer than the last successful one.

## Restore drill

A backup nobody restored is only a guess. The drill builds a throwaway cluster in a separate namespace from the same bucket and checks the data:

```bash
kubectl create namespace pg-restore-drill
kubectl -n postgres-lab get secret gcs-backup-credentials -o yaml \
  | sed 's|namespace: postgres-lab|namespace: pg-restore-drill|' \
  | kubectl apply -f -
```

Create an `ObjectStore` in the drill namespace (the Secret and ObjectStore must be in the same namespace as the restoring cluster):

```yaml
apiVersion: barmancloud.cnpg.io/v1
kind: ObjectStore
metadata:
  name: gcs-backups
  namespace: pg-restore-drill
spec:
  configuration:
    destinationPath: gs://k3s-lab-backups-907165679331/
    googleCredentials:
      applicationCredentials:
        name: gcs-backup-credentials
        key: credentials.json
    wal: {compression: gzip, maxParallel: 1}
    data: {compression: gzip, jobs: 1}
  retentionPolicy: 14d
```

Apply it with `kubectl apply -f objectstore.yaml`, then create the restore cluster:

```yaml
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: pg-restore-drill
  namespace: pg-restore-drill
spec:
  instances: 1
  imageName: ghcr.io/cloudnative-pg/postgresql:18.7-system-trixie
  storage:
    size: 2Gi
    storageClass: longhorn
  resources:
    limits: {cpu: 300m, memory: 384Mi}
    requests: {cpu: 50m, memory: 128Mi}
  externalClusters:
    - name: gcs-backup
      plugin:
        name: barman-cloud.cloudnative-pg.io
        parameters:
          barmanObjectName: gcs-backups
          serverName: pg-ha-lab
  bootstrap:
    recovery:
      source: gcs-backup
```

`serverName` must match the cluster name that wrote the backup (`pg-ha-lab`), because it is part of the path in the bucket. The recovery cluster reads the production store but does not configure a plugin for archiving its own WAL. When it reports `Cluster in healthy state`, compare the PostgreSQL system identifier and databases, check application data, then drop the namespace:

```bash
kubectl -n pg-restore-drill exec pg-restore-drill-1 -c postgres -- \
  psql -U postgres -d postgres -Atc 'select system_identifier from pg_control_system()'
kubectl -n pg-restore-drill exec pg-restore-drill-1 -c postgres -- \
  psql -U postgres -d gitea -Atc 'select count(*) from public.user'
kubectl delete namespace pg-restore-drill
```

On 2026-12-06, a restore from the latest production GCS backup onto a 2 GiB Longhorn volume reached `Cluster in healthy state`. The restored PostgreSQL system identifier matched production (`7704401379043328020`); database names, per-database user-table counts and table-name sets, and database sizes matched. The temporary namespace, PVC, and Longhorn volume were removed after verification. An earlier drill also restored the copied in-tree backups.

The Longhorn cutover restores from `gcs-backups` (`pg-ha-lab` under the bucket root) and archives new WALs and base backups to `gcs-longhorn-backups` (`longhorn-20261206/pg-ha-lab`). Keep the original archive for recovery; the new archive requires its own successful base backup before it can be used independently for recovery.

The backup service account's bucket metadata IAM grant is managed separately in `infra/terraform-gcp` using HCP Terraform workspace `lab-gcp-iam` in local execution mode. Authenticate to Google Cloud with Application Default Credentials, then run `terraform -chdir=infra/terraform-gcp init` and `terraform -chdir=infra/terraform-gcp plan` before applying changes. CI validates this configuration without GCP credentials; IAM plans and applies must run locally with an authorized account.

## Retirement verification

The final pre-shutdown comparison found all 365 Garage CNPG objects in GCS with matching sizes and no mismatches. Six WAL objects written during cutover were copied without overwriting existing GCS objects. The production plugin backup `backup-20261206112535` completed in GCS, and all seven local Gitea archives matched their GCS copies by size.
