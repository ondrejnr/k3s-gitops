# K3s network recovery

## Cloud worker cutover

Do not merge the placement change until `cloud-worker` is Ready and schedulable.
Keep `vmware-worker` available for rollback. Do not run the old LAN recovery
playbook during the migration, including from an older Semaphore checkout.

1. Verify the SSH host fingerprint against the provider console. Test separate
   Windows and `k3s-cp` keys, rotate the bootstrap password and restrict SSH.
   Block unsolicited public traffic on both IP families before joining K3s,
   including forwarded traffic to NodePorts, ServiceLB and host ports. Allow
   the WireGuard endpoint and management access only. Do not expose the API,
   kubelet, VXLAN or node-exporter to the Internet.
2. Use `wg-cloud` for the private link. Keep the API and registry reachable
   as `192.168.93.10` through it. Check routes between **all three nodes**
   during overlap, including the return path to the old agent. Verify the
   Flannel endpoints, matching effective pod MTUs and full-size DF pings both
   ways. Order the agent after WireGuard at boot. Match the server K3s
   version, use a private node IP and configure the Gitea registry CA.
3. Check cross-node DNS, API access, a private telemetry image pull and
   Terrakube API access from a test pod on the worker. Check the source IP
   observed by the proxy before changing its allowlist. Pause telemetry
   producers and check Redis `XINFO GROUPS telemetry:raw` (pending and lag
   zero) before rolling the ephemeral Redis pod. Wait for active plans to finish.
4. Rebuild the local-path CNPG standby from the primary, not by editing PV
   affinity. Use a temporary third instance on the new node and verify
   streaming and replay lag before retiring the old standby with CNPG.
   Keep `pg-ha-lab-1` primary and restore the desired two instances. Coordinate
   temporary scaling with the `postgres-lab` Flux Kustomization.
5. Check actual placements, Flux readiness, both DNS replicas, telemetry
   writes, monitoring and a Terrakube plan with readable logs. Drain the old
   node respecting PDBs only when no PV depends on it. Recheck after stopping
   its agent and before deleting the Node and its VMware guest.

## VMware-only layout (2026-12-14)

Both nodes are VMware VMs on the same LAN (`k3s-cp` 192.168.93.10,
`vmware-worker` 192.168.93.20). Flannel VXLAN runs directly over `ens160`
with MTU 1450; there is no WireGuard tunnel any more.

After the GCP node was retired, `k3s-cp` still had `flannel-iface: wg0`: its
VXLAN endpoint was the tunnel address `10.77.0.2`, its pod MTU stayed at 1330
while the worker used 1450, the worker reached that address only through
static routes added during the migration, and `k3s.service` required
`wg-quick@wg0`, whose only peer was the stopped GCP VM. The fix set
`flannel-iface: ens160`, removed the `10-wireguard.conf` drop-in, restarted K3s
on `k3s-cp`, disabled `wg-quick@wg0` and deleted the `10.77.0.x` routes from the
worker's `cloud-init ens160` NetworkManager profile. Afterwards both nodes
report the VXLAN endpoint on `192.168.93.x` and MTU 1450, a DF ping with a
1450-byte IP packet across the overlay succeeds in both directions, and the
round trip fell from 1.1–25 ms to 0.6–1.2 ms. Pods that existed before the
change keep MTU 1330 until they are recreated, which is safe.

`playbooks/configure-k3s-network.yaml` keeps this configuration:

- sets `flannel-iface` on K3s servers to the interface of the default route;
- removes the WireGuard drop-in and orders `k3s`/`k3s-agent` after the
  `/var/lib/longhorn` data mount on every node (the worker had no such
  ordering because the previous version only added it next to WireGuard);
- orders `kubepods.slice` after the same mount, so at shutdown every pod
  stops before the disk is unmounted (see [runbooks.md](runbooks.md#nodes),
  "Longhorn files under the mountpoint");
- mounts the Longhorn disk through its `/dev/disk/by-id/nvme-...` link with
  `nofail` and a 30 s device timeout instead of `UUID=` (see
  [runbooks.md](runbooks.md#nodes), "Longhorn disk not mounted after boot"),
  after checking that the link points at the disk currently mounted on
  `/var/lib/longhorn`;
- disables `wg-quick@wg0` and stops it unless the running Flannel still uses
  it, then removes only the retired `wg0.conf` once Flannel no longer uses `wg0`;
- does not restart K3s. A Flannel interface change takes effect when K3s
  restarts; on `k3s-cp` that is a short API outage while pods keep running
  (`KillMode=process`).

Check: `ip -d link show flannel.1` shows `local 192.168.93.x dev ens160`,
`/run/flannel/subnet.env` shows `FLANNEL_MTU=1450`, and
`ping -M do -s 1422 <podCIDR .1 of the other node>` succeeds.

## WireGuard period (until 2026-12-14)

The K3s nodes communicated over WireGuard (`wg0`) and Flannel VXLAN. The
measured path MTU between the nodes is 1330 bytes. The GCP node already used
`wg0` (MTU 1380, Flannel MTU 1330), while `k3s-cp` had selected `ens160`
(Flannel MTU 1450). That mismatch caused oversized pod-network packets and
intermittent packet loss during Longhorn replica rebuilds.

The previous version of `playbooks/configure-k3s-network.yaml` made the host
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
