# Lab Ansible Playbooks

Playbooks for the three lab nodes, run through Semaphore at `https://192.168.93.10/ansible`.

Semaphore keeps its own inventory and the `k3s-admin` SSH key, so the playbooks only declare hosts and tasks.

- `playbooks/ping.yaml` — connectivity check against all nodes.
- `playbooks/update-nodes.yaml` — upgrade packages and reboot one node at a time; k3s workloads move to the remaining nodes.

Planned: CNPG database dump/restore drill and node maintenance (drain → reboot → uncordon).
