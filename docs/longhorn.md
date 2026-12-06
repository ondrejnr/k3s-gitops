# Longhorn lab storage

Longhorn 1.13.0 is managed by Flux in `longhorn-system`. It uses the V1 data
engine and the dedicated ext4 disks mounted at `/var/lib/longhorn` on
`k3s-cp` and `gcp-longhorn-test`.

The existing `local-path` StorageClass remains the cluster default. New
Longhorn PVCs must request `storageClassName: longhorn` explicitly. The
Longhorn StorageClass is configured for two replicas, with one replica on
each node. Only PVCs explicitly created with this class store data on the
Longhorn disks; existing PVC data is not migrated automatically.

The two-node setup is a lab test, not production storage. Replicas are not a
backup: deletion or corruption can affect both copies. Keep independent
backups for important data. A 1 GiB test volume can use up to about 1 GiB on
each disk, plus metadata and snapshot overhead.
