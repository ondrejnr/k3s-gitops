# Logs

Pod logs and the persistent journal from `k3s-cp` are stored in VictoriaLogs and
queried in Grafana (see [monitoring.md](monitoring.md)). Alloy writes only to
VictoriaLogs; Loki has been removed from the GitOps configuration.

| What | Where |
| --- | --- |
| Query logs | Grafana → **Explore** → data source **VictoriaLogs** |
| Chart values | [logging/victoria-logs.yaml](../clusters/k3s-lab/logging/victoria-logs.yaml), [logging/alloy.yaml](../clusters/k3s-lab/logging/alloy.yaml) |
| Grafana data sources and plugin | [monitoring/helmrelease.yaml](../clusters/k3s-lab/monitoring/helmrelease.yaml) |
| Storage | 5Gi `local-path` PVC, 72h retention; no remote backup |

## Components

| Component | Role | Placement |
| --- | --- | --- |
| VictoriaLogs (`Single`) | Stores pod and journal logs for 72h on a local-path volume; a single instance, not replicated | `k3s-cp` |
| Alloy | One Deployment tails pod logs through the Kubernetes API and reads the persistent `k3s-cp` journal from `/var/log/journal`; sends both to VictoriaLogs | prefers `k3s-cp`; 50m/128Mi requests and 500m/256Mi limits |

The former Loki StatefulSet used `whenDeleted: Retain`; its `storage-loki-0`
PVC was verified `Bound` on Longhorn before the release was removed. It is
intentionally left in place for rollback. Removing the Loki release did not
delete that claim; do not delete it unless you explicitly intend to discard
the retained Loki data. The old snapshot that was once copied to GCS was
deleted with GCP on 2026-12-14. No remote logging backups remain.

Alloy tails logs with `loki.source.kubernetes`, which reads them through the
API server and forwards them using VictoriaLogs' Loki-compatible ingestion
endpoint. Reading `/var/log/pods` from a DaemonSet would keep log text off the
control plane, but the container cannot open that directory here: the nodes
run SELinux in enforcing mode and Alloy does not run as root. A DaemonSet
without the volume permission tailed nothing, so API-based collection is the
working choice for this lab. If switching to file reading, run Alloy as root
with the `container_logreader_t` SELinux type.

Streams are labelled with `namespace`, `pod`, `container`, `node` and, when the
pod template sets `app.kubernetes.io/name`, `app`. The `discovery.relabel`
copies these labels before the source drops its internal `__` labels.

## Node journal

The Kubernetes API only exposes pod logs, so it does not include the k3s
process (API server, controller manager, kubelet, kine), the kernel (OOM
killer, SELinux `AVC`, I/O errors) or systemd units. Alloy reads the persistent
journal on `k3s-cp` from `/var/log/journal` with `loki.source.journal` and
labels it with `job="journal"`, `unit` (systemd unit) and `identifier` (syslog
identifier, `kernel` for kernel messages). In Grafana Explore, LogsQL queries
such as these can be used:

```text
job:journal
namespace:kube-system
```

This is the layer to inspect for control-plane problems: restarts of
`k3s.service` and its Go runtime messages appear here, not in pod logs.

Implementation notes:

- `journald` is configured with `Storage=persistent` in
  `/etc/systemd/journald.conf.d/persistent.conf`; Alloy mounts
  `/var/log/journal` read-only. This history lives only on the VM's local disk.
  Check its disk use with `journalctl --disk-usage`.
- Alloy runs as **root** with the `spc_t` SELinux type for this source: the
  journal files are `root:systemd-journal` with mode 0640 and SELinux confines
  `container_t` away from them. This is a deliberate weakening of the pod,
  limited to the read-only `/journal` mount. Pod log collection through the
  API is unaffected.
- Alloy's `loki.source.journal` has no `format` argument in v1.22; the line is
  the raw journal message and fields come from labels. `format_as_json = true`
  would forward the whole journal entry instead.
- The `unit` label collapses every `session-N.scope` into `session.scope`:
  each SSH login and `kubectl exec` creates such a unit, so the raw label
  would add a stream per session. `identifier` still separates `sudo` from
  `sshd` and `kernel`.

## Operations

- Check: `kubectl -n logging get pods,pvc` and
  `kubectl -n logging logs deploy/alloy`.
- VictoriaLogs health: `kubectl -n logging port-forward svc/victoria-logs-victoria-logs-single-server 9428:9428`,
  then open `http://localhost:9428/health`.
- Query the API with `curl -G --data-urlencode "query=job:journal" http://localhost:9428/select/logsql/query`.
- Alloy UI: `kubectl -n logging port-forward deploy/alloy 12345:12345`,
  then open `http://localhost:12345`.
- If logs stop arriving, check Alloy logs and VictoriaLogs health, then query
  `namespace:kube-system` in Grafana Explore.
- If Grafana does not show the VictoriaLogs data source, check the Grafana
  HelmRelease and its rollout: `kubectl -n monitoring get helmrelease vmks`
  and `kubectl -n monitoring rollout status deployment/vmks-grafana`.

## Exercises

- Add `discovery.relabel` rules in the Alloy configuration to drop `kube-system`
  logs, then compare the results for `namespace:kube-system` in Grafana Explore.
- Lower the retention to 24h in a pull request and watch the local volume use
  after VictoriaLogs applies the change.
