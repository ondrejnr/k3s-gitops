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

The only Kubernetes control-plane runs on `k3s-cp`. Losing that node also
loses the API and controller needed for automatic failover; the GCP standby
alone does not provide control-plane high availability. Longhorn replicas and
PostgreSQL streaming replication do not replace the GCS backups.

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
