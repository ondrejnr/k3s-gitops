# Logs

Logs of every pod in the cluster and the systemd journal of every node are
stored in Loki and queried in Grafana (see [monitoring.md](monitoring.md)).
VictoriaLogs was removed on 2026-12-21; Loki is again the only log store.

| What | Where |
| --- | --- |
| Query logs | Grafana → **Explore** → data source **Loki** |
| Chart values | [logging/loki.yaml](../clusters/k3s-lab/logging/loki.yaml), [logging/alloy.yaml](../clusters/k3s-lab/logging/alloy.yaml), [logging/alloy-journal.yaml](../clusters/k3s-lab/logging/alloy-journal.yaml) |
| Grafana data source | `defaultDatasources.extra` in [monitoring/helmrelease.yaml](../clusters/k3s-lab/monitoring/helmrelease.yaml) |
| Storage | 5Gi `local-path` PVC on `k3s-cp`, 72h retention; no remote backup |

## Components

| Component | Role | Placement |
| --- | --- | --- |
| Loki (`SingleBinary`) | Stores pod and journal logs for 72h in a 5Gi `local-path` volume; a single instance, not replicated | `k3s-cp` |
| Alloy (`alloy`) | One Deployment that tails the logs of every pod in every namespace through the Kubernetes API and sends them to Loki | prefers `k3s-cp`; 50m/128Mi requests and 500m/256Mi limits |
| Alloy journal (`alloy-journal`) | One DaemonSet pod on every Linux node that reads that node's persistent journal from `/var/log/journal` and sends it to Loki | one pod per node; 20m/64Mi requests and 200m/192Mi limits |

Loki has no object store, caches, gateway or rules sidecar (no ConfigMap carries
the `loki_rule` label). Its compactor deletes chunks older than 72h. The former
`storage-loki-0` Longhorn volume was deleted with Longhorn on 2026-12-15; the
restored Loki starts from a fresh `local-path` PVC and has no historical log
data. The old snapshot that was once copied to GCS was deleted with GCP on
2026-12-14. No remote logging backups remain, and the single replica does not
protect log history against a disk failure.

Alloy tails pod logs with `loki.source.kubernetes`, which reads them through the
API server. Reading `/var/log/pods` from a DaemonSet would keep the log text off
the control plane, but the container cannot open that directory here: the nodes
run SELinux in enforcing mode and the pod does not run as root. A DaemonSet
without the volume permission tailed nothing, so API-based collection is the
working choice for pod logs. If switching to file reading, run Alloy as root
with the `container_logreader_t` SELinux type.

Streams are labelled with `namespace`, `pod`, `container`, `node` and, when the
pod template sets `app.kubernetes.io/name`, `app`. The `discovery.relabel`
copies these labels before the source drops its internal `__` labels. Every
namespace is collected; there is no namespace filter.

## Node journal

The Kubernetes API only exposes pod logs, so it does not include the k3s
process (API server, controller manager, kubelet, kine), the kernel (OOM
killer, SELinux `AVC`, I/O errors) or systemd units. Alloy runs a journal-only
DaemonSet (`alloy-journal`), one pod per node, reading the persistent
`/var/log/journal` of its own node with `loki.source.journal` and pushing
streams labelled `job="journal"`, `node` (from `spec.nodeName`), `unit`
(systemd unit) and `identifier` (syslog identifier, `kernel` for kernel
messages) to Loki. Both nodes persist their journal: `k3s-cp` and
`cloud-worker`.

This is the layer to inspect for control-plane and node problems: restarts of
`k3s.service` and its Go runtime messages appear on `k3s-cp`, while
`k3s-agent.service` messages appear on `cloud-worker`. In Grafana Explore, switch
the Loki query editor to **Code** and enter `{job=~".+"}` to see all pod and
journal logs together, newest first. LogQL queries such as these can be used:

```logql
{job=~".+"}
{job="journal"}
{namespace="kube-system"}
{job="journal", node="cloud-worker"}
{job="journal", unit="k3s.service"}
{job="journal", unit="k3s-agent.service"}
{job="journal", identifier="kernel"} |~ "(?i)oom|avc|error"
sum by (namespace) (count_over_time({namespace=~".+"}[5m]))
```

Note that `{namespace=~".+"}` covers pod logs only; the node journal is a
separate stream set with `job="journal"`. `{job=~".+"}` returns both.

Implementation notes:

- `journald` is configured with `Storage=persistent` on both nodes (journal
  under `/var/log/journal`); the DaemonSet mounts `/var/log/journal` read-only.
  This history lives only on the node's local disk and is not backed up
  remotely. Check its disk use with `journalctl --disk-usage`.
- The journal pods run as **root** with the `spc_t` SELinux type: the journal
  files are `root:systemd-journal` with mode 0640 and SELinux confines
  `container_t` away from them. This is a deliberate weakening, limited to the
  read-only `/journal` mount. The pod-log Deployment runs non-root and is
  unaffected.
- Alloy's `loki.source.journal` has no `format` argument in v1.22; the line is
  the raw journal message and fields come from labels. `format_as_json = true`
  would forward the whole journal entry instead.
- The `unit` label collapses every `session-N.scope` into `session.scope`:
  each SSH login and `kubectl exec` creates such a unit, so the raw label would
  add a stream per session forever. `identifier` still separates `sudo` from
  `sshd` and `kernel`.
- On every start a journal reader replays the journal of the current boot from
  its beginning; Loki answers `entry too far behind` for entries older than its
  accepted window, which Alloy logs as dropped batches. This only fills gaps
  after an Alloy restart.

## Operations

- Check: `kubectl -n logging get pods,pvc` (one alloy Deployment pod and one
  alloy-journal pod per node).
- Logs: `kubectl -n logging logs deploy/alloy` and
  `kubectl -n logging logs ds/alloy-journal`.
- Loki ready: `kubectl -n logging port-forward svc/loki 3100:3100` then open
  `http://localhost:3100/ready`.
- Alloy UI: `kubectl -n logging port-forward deploy/alloy 12345:12345`, or for a
  journal pod `kubectl -n logging port-forward pod/<alloy-journal-pod> 12345:12345`,
  then open `http://localhost:12345`.
- Disk: `kubectl -n logging exec loki-0 -- du -sh /var/loki`; lower
  `limits_config.retention_period` if the 5Gi volume fills.
- If Grafana shows no Loki data source, check the Grafana HelmRelease and its
  rollout: `kubectl -n monitoring get helmrelease vmks` and
  `kubectl -n monitoring rollout status deployment/vmks-grafana`. The
  `grafana-datasource-cleanup` ConfigMap removes the stale VictoriaLogs data
  source on start.
- If logs stop arriving, check Alloy logs for connection errors to
  `http://loki.logging.svc.cluster.local:3100` and Loki health, then query
  `namespace:kube-system` in Grafana Explore.
- After adding a node, make sure `journald` has persistent storage there
  (`/var/log/journal`); otherwise the journal DaemonSet pod cannot mount it.

## Exercises

- Add `discovery.relabel` rules in the Alloy configuration to drop `kube-system`
  logs, then compare the results for `namespace=kube-system` in Grafana Explore.
- Lower the retention to 24h in a pull request and watch the local volume use
  after Loki applies the change.
