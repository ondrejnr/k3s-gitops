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

## PostgreSQL replication

CloudNativePG runs two PostgreSQL instances on different nodes, each with its
own 2 GiB Longhorn volume. PostgreSQL uses synchronous streaming replication
and requires one standby to acknowledge commits. If the standby or the
network connection fails, writes with synchronous commit wait until a standby
is available again. Following promotion, writes likewise wait until another
standby rejoins.

The PostgreSQL volumes use the `longhorn-local` StorageClass: one replica
next to the pod (`dataLocality: best-effort`). CNPG already keeps a
synchronous copy on the other node, so a second Longhorn replica would only
add another write over the WAN. With two Longhorn replicas each commit took
400–600 ms and Gitea queries stalled for 7–30 s. With one local replica, a
local fsync takes about 2–14 ms, and a synchronous commit takes about 130 ms
(the WAN round trip to the standby).

The `vmsingle-vmks` and `storage-loki-0` volumes were also reduced to one
local replica in place, because losing metrics or log history is acceptable.
Their charts still request the `longhorn` class, and changing the class of an
existing PVC is not possible. If such a volume is recreated, it gets two
replicas again. Reduce it by removing the remote replica first:

```sh
kubectl -n longhorn-system delete replicas.longhorn.io <remote-replica>
kubectl -n longhorn-system patch volumes.longhorn.io <volume> --type merge \
  -p '{"spec":{"numberOfReplicas":1,"dataLocality":"best-effort"}}'
```

The existing PostgreSQL volumes were changed the same way.
`numberOfReplicas: 2` on the volume restores the second replica. Gitea, Grafana
and runner volumes keep two replicas, because no application-level copy
exists for them.

## Pod placement for single-replica volumes

A Longhorn volume can only start on a node that holds one of its replicas.
With a single replica, moving the pod to the other node forces Longhorn to
copy the entire volume over WireGuard first. After a hard reboot the
scheduler may pick the wrong node: `vmsingle-vmks` moved from `k3s-cp` to
`gcp-longhorn-test` and spent 16 minutes copying 5 GiB, which delayed the
whole recovery.

Since a pod template cannot influence replica placement, keep the pod on the
node that holds the replica with a `nodeSelector` (or `nodeAffinity`):

- `vmsingle-vmks` and `loki-0`: pinned to `gcp-longhorn-test` in the
  monitoring and logging HelmReleases.
- `pg-ha-lab-1` on `k3s-cp` and `pg-ha-lab-2` on `gcp-longhorn-test`: CNPG
  already spreads the instances and keeps the pod next to its volume; the
  instance names make the assignment stable.

When you replace the disk or move a volume to another node, update the pin in
the same change, otherwise the pod stays `Pending`.

The only Kubernetes control-plane runs on `k3s-cp`. Losing that node also
loses the API and controller needed for automatic failover; the GCP standby
alone does not provide control-plane high availability. Longhorn replicas and
PostgreSQL streaming replication do not replace the GCS backups.

## Preferred primary

`k3s-cp` is the main side of the lab: Traefik, Authentik, Headlamp, Flux and
the Git server run there. CloudNativePG has no automatic failback, so after a
failover the primary stays on `gcp-longhorn-test` and every query from those
applications crosses WireGuard (~134 ms per statement, ~265 ms per commit).

The `pg-switchback` CronJob in `postgres-lab` moves the primary back to
`pg-ha-lab-1` every two minutes when all of these hold:

- the cluster phase is `Cluster in healthy state` and both instances are in
  `status.instancesStatus.healthy`,
- no switchover or failover is already in progress,
- `pg-ha-lab-1` streams from the current primary and has replayed exactly up
  to the primary's current LSN, so the switchover costs nothing.

It only patches `status.targetPrimary`, the same thing `kubectl cnpg promote`
does; the operator performs the switchover. Expect a sub-second write pause.
Gitea and the Actions runner are pinned to `k3s-cp` as well, because they write
to PostgreSQL constantly.

`gcp-longhorn-test` therefore keeps the standby, the Longhorn replica, and the
monitoring and logging workloads.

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
