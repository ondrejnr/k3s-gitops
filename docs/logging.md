# Logs

Container logs of every pod in the cluster are stored in Loki and visible in Grafana next to the metrics (see [monitoring.md](monitoring.md)). VictoriaLogs is being introduced alongside Loki as a staged replacement; Loki remains the Grafana data source until the new store has been verified.

| What | Where |
| --- | --- |
| Query logs | Grafana → **Explore** → data source **Loki** |
| Chart values | [logging/loki.yaml](../clusters/k3s-lab/logging/loki.yaml), [logging/alloy.yaml](../clusters/k3s-lab/logging/alloy.yaml) |
| Grafana data source | `defaultDatasources.extra` in [monitoring/helmrelease.yaml](../clusters/k3s-lab/monitoring/helmrelease.yaml) |
| Candidate log store | [logging/victoria-logs.yaml](../clusters/k3s-lab/logging/victoria-logs.yaml), `local-path` PVC, 72h retention |

## Components

| Component | Role | Placement |
| --- | --- | --- |
| Loki (`SingleBinary`) | Stores logs for 3 days in a 5Gi Longhorn volume; no object store, no caches, no gateway, no rules sidecar (no ConfigMap has the `loki_rule` label) | `k3s-cp` |
| VictoriaLogs (`Single`) | Staged replacement candidate; receives the same logs as Loki and stores them for 72h on `local-path` | `k3s-cp` |
| Alloy | One Deployment that tails the logs of every pod through the Kubernetes API and reads the node journal, dual-writing both to Loki and VictoriaLogs | prefers `k3s-cp`; 50m/128Mi requests and 500m/256Mi limits |

During migration Alloy dual-writes pod and journal logs to both stores. Keep the existing Loki release and PVC until VictoriaLogs ingestion and querying have been verified; the candidate is not yet a Grafana data source. This avoids changing or deleting Loki's existing data during the initial rollout.

Alloy tails the logs with `loki.source.kubernetes`, which reads them through the API server. Reading `/var/log/pods` from a DaemonSet on each node would keep the log text off the control plane, but the container cannot open that directory here: the nodes run SELinux in enforcing mode and Alloy does not run as root. A DaemonSet without the volume permission tailed nothing, so the API-based collection is the working choice for this lab. If you switch to file reading, run Alloy as root with the `container_logreader_t` SELinux type.

Loki uses a single local Longhorn replica and is pinned to `k3s-cp` to avoid
synchronous WAN writes. Moving it requires a healthy replica at the destination
and a matching node selector; do not delete its PVC to move it. See
[longhorn.md](longhorn.md#pod-placement-for-single-replica-volumes).

A one-time snapshot of Loki's filesystem was copied to the GCS backup bucket on
2026-12-10 and restored into an isolated Loki instance; three historical queries
matched production. The bucket was deleted with GCP on 2026-12-14, so that
snapshot no longer exists. There is no recurring backup, and the single replica does not
protect log history against a disk failure.

Loki labels each stream with `namespace`, `pod`, `container`, `node` and, when the pod template sets `app.kubernetes.io/name`, `app`. `loki.source.kubernetes` keeps only labels without the `__` prefix, so the configuration copies them from the discovery labels in a `discovery.relabel`; without it the streams carry only `job` and `instance`. Retention is 72h (limit 384Mi, `GOMEMLIMIT` 300MiB) and the compactor deletes older chunks by itself. The configured PVC retention policy retains the volume when the StatefulSet is scaled or deleted; it does not protect against explicit PVC deletion or disk failure.

## Node journal

The Kubernetes API only exposes pod logs, so the k3s process (API server, controller manager, kubelet, kine), the kernel (OOM killer, SELinux `AVC`, I/O errors) and every systemd unit were missing from Loki. Alloy now also reads the node journal with `loki.source.journal` and pushes it with `job="journal"`, labelled with `unit` (systemd unit) and `identifier` (syslog identifier, `kernel` for kernel messages):

```logql
{job="journal"}
{job="journal", unit="k3s.service"}
{job="journal", identifier="kernel"} |~ "(?i)oom|avc|error"
```

This is the layer to look at for control-plane problems: every restart of `k3s.service` and its Go runtime messages appear here, not in the pod logs.

Implementation notes:

- `journald` uses the default volatile storage on this VM (no `/var/log/journal`), so the journal lives in `/run/log/journal` and holds only the current boot. It is **lost on every reboot**. Loki keeps what it already received for 72h. Enable `Storage=persistent` in `/etc/systemd/journald.conf` plus `mkdir /var/log/journal` if the history has to survive a restart, then change the `hostPath` to `/var/log/journal`.
- Alloy runs as **root** with the `spc_t` SELinux type for this source: the journal files are `root:systemd-journal` with mode 0640 and SELinux confines `container_t` away from them. This is a deliberate weakening of the pod, limited to the mount of `/journal` (read-only). The pod log collection through the API is unaffected.
- Alloy's `loki.source.journal` has no `format` argument in v1.22; the line is the raw journal message and the fields come from the labels. `format_as_json = true` would forward the whole journal entry instead.
- On every start the reader sends the journal of the current boot from its beginning, whatever `max_age` says (2m and 15m behaved the same, so the argument is not set). Loki keeps the entries of the last hour and answers `entry too far behind` for the older ones, which Alloy logs as a handful of dropped batches. That is expected and also backfills a gap: Loki deduplicates entries with the same stream, timestamp and line. The journal of one boot is only about 17 MB.
- The `unit` label collapses every `session-N.scope` into `session.scope`: each SSH login and `kubectl exec` creates such a unit, so the raw label would add a stream per session forever. `identifier` still separates `sudo` from `sshd` from `kernel`. Streams created before this rule keep their old `unit` value until the 72h retention drops them.


## Queries

```logql
{namespace="cnpg-system"}
{namespace="flux-system"} |= "error"
{namespace="monitoring", pod=~"vmks-grafana.*"} | json | level="error"
sum by (namespace) (count_over_time({namespace=~".+"}[5m]))
{job="journal", unit="k3s.service"}
```

Note that `{namespace=~".+"}` covers pod logs only; the node journal is a separate stream set with `job="journal"`. `{job=~".+"}` returns both.

Open **Explore**, pick `Loki`, and use the builder or the code mode. A dashboard is not shipped: the Loki dashboards from the chart's sync job need the VictoriaLogs/LogQL datasource plugins, which the lab does not install.

## Operations

- Check: `kubectl -n logging get pods,pvc` and `kubectl -n logging logs deploy/alloy`.
- Loki ready: `kubectl -n logging port-forward svc/loki 3100` then `http://localhost:3100/ready`.
- Alloy UI with the running components: `kubectl -n logging port-forward deploy/alloy 12345` then `http://localhost:12345`.
- Disk: `kubectl -n logging exec loki-0 -- du -sh /var/loki`; lower `limits_config.retention_period` if the 5Gi volume fills.
- If Grafana shows no Loki data source, the Grafana pod predates the change: `kubectl -n monitoring rollout restart deployment/vmks-grafana`.
- If logs stop arriving, check the Alloy logs for `429` or `connection refused` from either `http://loki.logging.svc.cluster.local:3100` or the VictoriaLogs ingest endpoint. To inspect the candidate directly, run `kubectl -n logging port-forward svc/victoria-logs-victoria-logs-single-server 9428:9428`, then query `http://localhost:9428/select/logsql/query` with `query=namespace:kube-system`. Do not remove Loki until this and Grafana querying have been checked.

## Exercises

- Add `discovery.relabel` rules in the Alloy configuration to drop the `kube-system` logs, then watch `sum by (namespace) (count_over_time({namespace=~".+"}[5m]))` change.
- Add a `loki.source.file` DaemonSet that reads `/var/log/pods` as root to keep the log text off the API server.
- Lower the retention to 24h in a pull request and watch the compactor free disk space.
