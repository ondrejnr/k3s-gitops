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

**Recovery guard:** While `main` still declares the old classes, the live
`Cluster/pg-ha-lab` in `postgres-lab` and PVC `data-runner-gitea-actions-runner-0`
in `gitea` have `kustomize.toolkit.fluxcd.io/reconcile: disabled`. Flux still
manages the other objects and CNPG still manages both instances. Before removing
the two annotations, reconcile the Git manifests with the actual `local-path`
claims, including the runner's immutable StatefulSet claim template. Do not
force-replace a PVC. Check both live classes and replication again after Flux
reconciles.

The `vmsingle-vmks` and `storage-loki-0` volumes were also reduced to one
local replica in place, because losing metrics or log history is acceptable.
The active VMSingle chart still requests the `longhorn` class; the removed Loki
release left its `storage-loki-0` claim retained on Longhorn for rollback.
Changing the class of an existing PVC is not possible. If a volume is recreated,
it gets two replicas again. Before reducing the replica count, verify that the
engine is attached to `k3s-cp`, a healthy local replica exists, and all replicas
are `RW`. With `dataLocality: best-effort`, Longhorn prefers retaining the local
replica. After the change, verify that the remaining replica is healthy and
local; do not delete replicas blindly:

```sh
kubectl -n longhorn-system patch volumes.longhorn.io <volume> --type merge \
  -p '{"spec":{"numberOfReplicas":1}}'
```

`numberOfReplicas: 2` on the volume restores the second replica. Gitea shared
storage and Grafana still use two Longhorn replicas. Do not remove Longhorn
while those claims, the metrics data or the Loki rollback copy are needed.

## Pod placement for single-replica volumes

A Longhorn volume can attach to a node without a local replica, but its I/O
then crosses the node network. With best-effort data locality, Longhorn may also
rebuild a replica on the new node. After a hard reboot the scheduler picked
the other node for `vmsingle-vmks`, and copying its 5 GiB volume delayed
recovery by 16 minutes.

Since a pod template cannot influence replica placement, keep the pod on the
node that holds the replica with a `nodeSelector` (or `nodeAffinity`):

- `vmsingle-vmks`: pinned to `k3s-cp` in its HelmRelease. The retained
  `storage-loki-0` PVC is not attached to a pod; keep it intact for rollback.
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
