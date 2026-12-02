# Backup VM (Garage S3)

Second virtual machine in the lab network. It is not a cluster node: it runs only [Garage](https://garagehq.deuxfleurs.fr/), an S3-compatible object store, so database backups live outside the cluster they protect. A backup stored on the same single disk as PostgreSQL survives a bad migration, not a broken VM.

| Setting | Value |
| --- | --- |
| Name | `lab-backup` |
| Address | `192.168.93.20/24`, MAC `00:50:56:23:93:20`, `nat` |
| Guest | CentOS Stream 10, no K3s |
| Size | 1536 MB RAM, 2 vCPU, 30 GB disk |
| S3 endpoint | `http://192.168.93.20:3900`, region `garage` |
| Bucket | `cnpg-backups` |
| Files | `C:\Users\ondre\Documents\K3sLab\el10\lab-backup\` |

The lab PC has 15.4 GB of RAM, so the budget is fixed: `k3s-cp` 10 GB + `lab-backup` 1.5 GB leaves roughly 1 GB for Windows. Before building, check that the host has at least 400 MB available, that `k3s-cp` still reports 2.5 GB `MemAvailable`, and that `vmstat` shows `bi` near zero. Shrinking `k3s-cp` was not necessary: VMware ballooning keeps the page cache of the small guest small.

## Build

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\New-LabBackupVm.ps1
```

The script clones the `centos10-base.vmdk` image into a 30 GB disk, generates a cloud-init seed with [New-BackupVmSeed.py](../scripts/New-BackupVmSeed.py), starts the VM, and waits up to 25 minutes for the marker file and the Garage unit. Then it copies the S3 credentials off the VM and removes the seed ISO.

The seed does the same base work as a cluster node (static address, no firewalld, `open-vm-tools`, the `kubeadmin` account with the lab SSH key) plus the Garage install:

1. downloads the static `v2.6.0` binary into `/usr/local/bin/garage`;
2. creates the `garage` system user and `/var/lib/garage/{meta,data}` labelled `var_lib_t` for SELinux;
3. writes `/etc/garage/garage.toml` (`root:garage 0640`, otherwise the service cannot read it) and `/etc/systemd/system/garage.service`;
4. assigns the single node to zone `dc1` with 20 GB capacity, applies layout version 1;
5. creates key `cnpg` and bucket `cnpg-backups`, grants it read/write/owner, and writes `/root/garage-s3.txt`.

`replication_factor = 1` and one zone are deliberate: there is one disk, so pretending otherwise would only make the store refuse writes when a node is down.

Garage replaced MinIO: the MinIO community project is archived and `dl.min.io` answers `410 Gone`, so its binaries can no longer be downloaded.

## Credentials

`/root/garage-s3.txt` on the VM holds the endpoint, region, bucket, key ID, and secret. The build script copies it to `C:\Users\ondre\Documents\K3sLab\secrets\garage-s3-credentials` (off Git). The cluster reads the same values from the SOPS Secret `postgres-lab-garage-s3` in `clusters/k3s-lab/secrets/`, see [secrets-sops.md](secrets-sops.md).

Rebuilding the VM creates a new key and secret. Update the SOPS Secret after a rebuild, otherwise CloudNativePG backups fail with `403 Forbidden`.

## Check the store

From any host on the lab network:

```bash
KEY=$(grep access_key  secrets/garage-s3-credentials | cut -d= -f2)
SECRET=$(grep secret_key secrets/garage-s3-credentials | cut -d= -f2)
curl -sf --aws-sigv4 "aws:amz:garage:s3" --user "$KEY:$SECRET" \
  http://192.168.93.20:3900/cnpg-backups/
```

On the VM, `sudo garage -c /etc/garage/garage.toml status` shows the node, `... bucket list` the bucket, and `... key list` the key. Logs are in `journalctl -u garage`.

## Remove

```powershell
& 'C:\Program Files\VMware\VMware Workstation\vmrun.exe' -T ws stop "$env:USERPROFILE\Documents\K3sLab\el10\lab-backup\lab-backup.vmx" soft
Remove-Item "$env:USERPROFILE\Documents\K3sLab\el10\lab-backup" -Recurse -Force
```

Removing the VM destroys every backup it holds. Copy `cnpg-backups` elsewhere first if the data still matters; in this lab it does not.
