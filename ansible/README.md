# Lab Ansible Playbooks

Playbooks for the lab nodes (`k3s-cp`, `vmware-worker`), run through Semaphore at `https://192.168.93.10/ansible`.

Semaphore keeps its own inventory and the `k3s-admin` SSH key, so the playbooks only declare hosts and tasks.

- `playbooks/ping.yaml` — connectivity check against all nodes.
- `playbooks/update-nodes.yaml` — upgrade packages and reboot one node at a time; k3s workloads move to the remaining nodes.
- `playbooks/configure-k3s-network.yaml` — keep Flannel on the LAN interface, mount the Longhorn disk by its stable `by-id` link, order K3s after that mount, stop pods before it is unmounted at shutdown and remove the retired WireGuard tunnel; configuration is staged without restarting K3s. See [docs/k3s-network-recovery.md](../docs/k3s-network-recovery.md).

Planned: CNPG database dump/restore drill and node maintenance (drain → reboot → uncordon).
