# K3s network recovery

The K3s nodes communicate over WireGuard (`wg0`) and Flannel VXLAN. The
measured path MTU between the nodes is 1330 bytes. The GCP node already used
`wg0` (MTU 1380, Flannel MTU 1330), while `k3s-cp` had selected `ens160`
(Flannel MTU 1450). That mismatch caused oversized pod-network packets and
intermittent packet loss during Longhorn replica rebuilds.

Run `playbooks/configure-k3s-network.yaml` from Semaphore to make the host
configuration persistent. It:

- sets WireGuard MTU to 1380, which gives Flannel VXLAN a 1330-byte MTU;
- selects `wg0` as the Flannel interface on K3s server nodes;
- enables WireGuard at boot and orders K3s after `wg-quick@wg0` and the
  `/var/lib/longhorn` data mount;
- does not restart K3s or WireGuard, to avoid disrupting the synchronous
  PostgreSQL cluster during configuration. MTU and Flannel changes take
  effect when those services are restarted; the systemd dependencies apply
  at the next K3s start.

The GCP K3s agent already has `--flannel-iface wg0` in its systemd command.
The host configuration is applied on both nodes. On `k3s-cp`, a controlled
K3s service restart activated the new interface and MTU; the GCP node already
had the target runtime values. Both K3s units are ordered after WireGuard and
the Longhorn mount.

Verification after the control-plane restart: both nodes are Ready, both
`wg0` links are MTU 1380, both Flannel interfaces and
`/run/flannel/subnet.env` report MTU 1330, and a DF ping with a 1330-byte IP
packet across the pod overlay succeeded 3/3. All 7 Longhorn volumes are
healthy, PostgreSQL is healthy with 2/2 instances, Flux Kustomizations are
Ready, and no pods are Pending or in an error state.

## Cold-start verification

On 2026-12-07, the VMs were stopped and started sequentially, not
simultaneously: the GCP worker was stopped first, then `k3s-cp`; startup was
`k3s-cp` first, then the GCP worker. The original PostgreSQL primary was on
the worker, so CloudNativePG promoted the standby on `k3s-cp`. When the worker
returned, the former primary rejoined through an automatic `pg_rewind` of
about 621 MB, which took roughly 20 minutes.

After recovery, both K3s nodes were Ready, CNPG was healthy with 2/2 instances
and the standby streaming in `quorum`, all 7 Longhorn volumes were healthy,
and all 14 Flux Kustomizations were Ready. Authentik recovered automatically;
Gitea retried its OIDC setup until Authentik returned HTTP 200. The Actions
runner waited for Gitea, then started and registered. At final verification,
no pods were unready and the registry returned the expected authentication
challenge.

This test confirms automatic recovery after a controlled, sequential shutdown.
It does not simulate a sudden simultaneous power loss and does not establish a
5-minute recovery-time guarantee. The PostgreSQL rewind and temporary
synchronous-replication waits explain the delay in this particular sequence;
they do not imply every restart will take 20 minutes.
