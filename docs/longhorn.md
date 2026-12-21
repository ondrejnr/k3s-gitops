# Longhorn (retired 2026-12-15)

Longhorn 1.13.0 ran in `longhorn-system` on the dedicated ext4 disks mounted at
`/var/lib/longhorn` on `k3s-cp` and `vmware-worker`. It was removed on
2026-12-15 to lower the load on `k3s-cp`: after the move to `local-path` no
workload attached a Longhorn volume, yet its 14 pods still took about 95m CPU
and 495Mi, about 21 exec probes per minute and 28 CRDs watched by the API
server. Both VMs share one laptop disk, so the replicas never gave real
redundancy.

The removal deleted the Flux manifests, the `longhorn-web-ca` SOPS Secret, the
`longhorn-outpost` Authentik Ingress, the `longhorn`, `longhorn-local` and
`longhorn-static` StorageClasses, every Longhorn volume including the retained
rollback copies (Gitea, Grafana, VMSingle and the former Loki
`storage-loki-0`) and the `longhorn.io` CRDs. `https://longhorn.k3s-lab.local/`
no longer exists; its hosts entry and the trusted Longhorn CA on clients can be
removed.

The disks stay attached and mounted at `/var/lib/longhorn`, with the K3s mount
ordering from [configure-k3s-network.yaml](../ansible/playbooks/configure-k3s-network.yaml),
so a reinstall needs no VM change. `local-path` (the cluster default) is the
only storage class; its data has no replica, and the lab keeps no off-site
backup.

## PostgreSQL replication

CloudNativePG runs two PostgreSQL instances on different nodes, each with its
own 2 GiB `local-path` volume. Streaming replication is asynchronous: commits do
not wait for the remote standby. A primary failure can therefore lose writes
that have not reached the standby. Monitor replication lag. There is no
continuous WAL archive. See [backup-vm.md](backup-vm.md) for the local recovery
point. The local-path PV's node affinity, not the instance name, pins
`pg-ha-lab-1` to `k3s-cp` and `pg-ha-lab-2` to `cloud-worker`; required CNPG
anti-affinity separates them.

The only Kubernetes control plane runs on `k3s-cp`. Losing that node also
loses the API and controller needed for automatic failover; the standby on
`cloud-worker` alone does not provide control-plane high availability.

## Local-path migration (2026-12-15)

Every Longhorn engine ran on `k3s-cp`, so the volumes added iSCSI, replica
traffic and instance-manager CPU to the busiest node. Gitea
(`gitea-shared-storage-local`), Grafana (`vmks-grafana-local`), VMSingle
(`vmsingle-vmks`, recreated with the same name and owner reference) and
Terrakube then moved to `local-path` volumes on `k3s-cp`. The data was copied while
each workload was scaled to zero: Gitea 4491 files, Grafana 700 files, VMSingle
1.1 GB (VictoriaMetrics reopened all 445 million rows). For VMSingle the
VictoriaMetrics operator was scaled to zero during the copy so it would not
recreate the claim. When you replace a disk or move a volume to another node,
update the workload's node pin in the same change, otherwise the pod stays
`Pending`. On 2026-12-21 the Grafana, VMSingle and Terrakube volumes were
copied again from `k3s-cp` to `cloud-worker` when those workloads moved off the
control plane; the local-path rules are the same.

## Preferred primary

`k3s-cp` remains the control-plane side of the lab: Traefik, the Authentik
server, `lab-registry`, the Terraform proxy and the CNPG primary run there,
while most other workloads (including the Flux controllers, Headlamp, Grafana
and Terrakube) now run on `cloud-worker`; see the layout in
[runbooks.md](runbooks.md#nodes). CloudNativePG has no automatic failback, so
after a failover the primary stays on `cloud-worker` and queries from
applications there stay local until `pg-switchback` returns it to `k3s-cp`,
when they cross the WireGuard tunnel.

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
