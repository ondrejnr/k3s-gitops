# Longhorn lab storage

Longhorn 1.13.0 is managed by Flux in `longhorn-system`. It uses the V1 data
engine and the dedicated ext4 disks mounted at `/var/lib/longhorn` on
`k3s-cp` and `vmware-worker` (until 2026-12 the second node was the GCP VM
`gcp-longhorn-test`; the WAN measurements below date from that period).

The existing `local-path` StorageClass remains the cluster default. New
Longhorn PVCs must request `storageClassName: longhorn` explicitly. The
Longhorn StorageClass is configured for two replicas, with one replica on
each node. Only PVCs explicitly created with this class store data on the
Longhorn disks; existing PVC data is not migrated automatically.

The V1 engine replica timeout is set to 30 seconds, Longhorn's supported
maximum, to tolerate slow outstanding I/O across the lab's cross-node link.
This can delay detection of an unresponsive replica; it does not replace
independent backups or reliable network connectivity.

The engine image DaemonSet runs the Longhorn binary for both probes on each
node. `engineImagePodLivenessProbePeriod: 17` reduces execs and avoids running
both probes every five seconds. Readiness still runs every five seconds. With
three failures required, liveness restart detection can take about 51 seconds
instead of 15. This does not change the replica I/O timeout. Verify the actual
DaemonSet probes and `EngineImage` deployment on both nodes after an upgrade.

The two-node setup is a lab test, not production storage. Replicas are not a
backup: deletion or corruption can affect both copies. Keep independent
backups for important data. A 1 GiB test volume can use up to about 1 GiB on
each disk, plus metadata and snapshot overhead.

## PostgreSQL replication

CloudNativePG runs two PostgreSQL instances on different nodes, each with its
own 2 GiB `local-path` volume. Streaming replication is asynchronous: commits do
not wait for the remote standby. A primary failure can therefore lose writes
that have not reached the standby. Monitor replication lag. There is no continuous
WAL archive. See [backup-vm.md](backup-vm.md) for the local recovery point and
checks required before changing storage.

The PostgreSQL volumes no longer use `longhorn-local`. The two PVs restored
on 2026-12-15 are set to `Retain`; check the actual policy on replacement PVs.
The Gitea Actions runner also uses a node-local claim. Neither workload's local
data is replicated by Longhorn.

The runner's immutable StatefulSet claim template was aligned with its existing
`local-path` claim by orphaning the idle runner pod and letting Helm recreate
the controller. The PVC and PV were retained. Do not force-replace the claim.
After recovery, verify the actual classes and PV identities, replication and
runner state before removing temporary Flux reconciliation guards.

## Local-path migration (2026-12-15)

Every Longhorn engine ran on `k3s-cp`, so the volumes added iSCSI, replica
traffic and instance-manager CPU to the busiest node without real redundancy
(both VMs share one laptop disk). Gitea (`gitea-shared-storage-local`),
Grafana (`vmks-grafana-local`) and VMSingle (`vmsingle-vmks`, recreated with
the same name and owner reference) now use `local-path` volumes on `k3s-cp`.
The data was copied while each workload was scaled to zero: Gitea 4491 files,
Grafana 700 files, VMSingle 1.1 GB (VictoriaMetrics reopened all 445 million
rows). For VMSingle the VictoriaMetrics operator was scaled to zero during the
copy so it would not recreate the claim.

The old Longhorn PVs are `Retain`: `pvc-0d7482fe-?` (Gitea), `pvc-ac0bd969-?`
(Grafana), `pvc-32beb85d-?` (VMSingle) stay `Released` as rollback copies,
next to the retained `storage-loki-0` (`pvc-c50a2950-?`). No pod attaches a
Longhorn volume any more. Before removing Longhorn, confirm the new volumes are
healthy and decide whether the rollback copies are still needed; uninstalling
Longhorn deletes them.

## Pod placement for single-replica volumes

A Longhorn volume can attach to a node without a local replica, but its I/O
then crosses the node network. With best-effort data locality, Longhorn may also
rebuild a replica on the new node. After a hard reboot the scheduler picked
the other node for `vmsingle-vmks`, and copying its 5 GiB volume delayed
recovery by 16 minutes.

Since a pod template cannot influence replica placement, keep the pod on the
node that holds the replica with a `nodeSelector` (or `nodeAffinity`):

- `vmsingle-vmks`: pinned to `k3s-cp` in its HelmRelease; its `local-path`
  PV is bound to that node. The retained `storage-loki-0` PVC is not attached
  to a pod; keep it intact for rollback.
- `pg-ha-lab-1` on `k3s-cp` and `pg-ha-lab-2` on `vmware-worker`: required
  CNPG anti-affinity separates the instances. The `local-path` PV's node
  affinity, not the instance name, pins each pod to its disk.

When you replace the disk or move a volume to another node, update the pin in
the same change, otherwise the pod stays `Pending`.

The only Kubernetes control-plane runs on `k3s-cp`. Losing that node also
loses the API and controller needed for automatic failover; the standby on
`vmware-worker` alone does not provide control-plane high availability. Longhorn replicas and
PostgreSQL streaming replication are not backups: a deletion or a bad write
reaches every copy, and the lab keeps no off-site backup.

## Preferred primary

`k3s-cp` is the main side of the lab: Traefik, Authentik, Headlamp, Flux and
the Git server run there. CloudNativePG has no automatic failback, so after a
failover the primary stays on `vmware-worker` and queries from those
applications cross the node network.

The `pg-switchback` CronJob in `postgres-lab` moves the primary back to
`pg-ha-lab-1` every 15 minutes when all of these hold:

- the cluster phase is `Cluster in healthy state` and both instances are in
  `status.instancesStatus.healthy`,
- no switchover or failover is already in progress,
- no CNPG backup is in the `started` or `running` phase,
- `pg-ha-lab-1` streams from the current primary and has replayed exactly up
  to the primary's current LSN, so there is no observed replication lag.

It only patches `status.targetPrimary`, the same thing `kubectl cnpg promote`
does; the operator performs the switchover. Expect a sub-second write pause.
Gitea and the Actions runner are pinned to `k3s-cp` as well, because they write
to PostgreSQL constantly.

`vmware-worker` therefore keeps the standby and remote Longhorn replicas
for volumes that use them.

## Web interface

The Longhorn UI is available at `https://longhorn.k3s-lab.local/`. It has its
own Kubernetes Ingress and Authentik application and does not use Headlamp.
The `labops-sso-admins` group is allowed to access it; the UI grants storage
administration privileges, so keep it on the isolated lab network.

Point `longhorn.k3s-lab.local` to `192.168.93.10` in the client's DNS or hosts
file. The lab Windows PC has a hosts entry. The Longhorn-specific CA certificate
is [longhorn-web-ca.crt](../clusters/k3s-lab/longhorn/longhorn-web-ca.crt);
clients must trust it to validate HTTPS. Its signing key is stored in the
SOPS-encrypted `longhorn-web-ca` Secret. The CA is name-constrained to the
Longhorn hostname, and cert-manager renews the ingress certificate. Back up
the SOPS age key and distribute the public CA only to trusted clients.
