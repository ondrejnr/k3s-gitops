# Logs

Container logs of every pod in the cluster are stored in Loki and visible in Grafana next to the metrics (see [monitoring.md](monitoring.md)).

| What | Where |
| --- | --- |
| Query logs | Grafana → **Explore** → data source **Loki** |
| Chart values | [logging/loki.yaml](../clusters/k3s-lab/logging/loki.yaml), [logging/alloy.yaml](../clusters/k3s-lab/logging/alloy.yaml) |
| Grafana data source | `defaultDatasources.extra` in [monitoring/helmrelease.yaml](../clusters/k3s-lab/monitoring/helmrelease.yaml) |

## Components

| Component | Role | Placement |
| --- | --- | --- |
| Loki (`SingleBinary`) | Stores logs for 3 days in a 5Gi `local-path` volume; no object store, no caches, no gateway, no rules sidecar (no ConfigMap has the `loki_rule` label) | workers only, prefers `k3s-w1` |
| Alloy | One Deployment that tails the logs of every pod through the Kubernetes API and pushes them to Loki | prefers `k3s-cp`; 50m/128Mi requests and 500m/256Mi limits |

Alloy tails the logs with `loki.source.kubernetes`, which reads them through the API server. Reading `/var/log/pods` from a DaemonSet on each node would keep the log text off the control plane, but the container cannot open that directory here: the nodes run SELinux in enforcing mode and Alloy does not run as root. A DaemonSet without the volume permission tailed nothing, so the API-based collection is the working choice for this lab. If you switch to file reading, run Alloy as root with the `container_logreader_t` SELinux type.

Loki also stays off the control plane: its chunks are written to the same disk that holds the k3s SQLite datastore, and the volume is pinned to the node of the first start. Moving Loki to another node needs a new volume, so delete the StatefulSet and the PVC (`kubectl -n logging delete statefulset loki`, `kubectl -n logging delete pvc storage-loki-0`) and let Flux recreate them.

Loki labels each stream with `namespace`, `pod`, `container`, `node` and, when the pod template sets `app.kubernetes.io/name`, `app`. `loki.source.kubernetes` keeps only labels without the `__` prefix, so the configuration copies them from the discovery labels in a `discovery.relabel`; without it the streams carry only `job` and `instance`. Retention is 72h (limit 384Mi, `GOMEMLIMIT` 300MiB) and the compactor deletes older chunks by itself. The `singleBinary.persistence` volume is deleted with the StatefulSet by the chart's default policy; the logs of the last 3 days survive pod and node restarts, not a `kubectl delete` of the release.

## Queries

```logql
{namespace="cnpg-system"}
{namespace="flux-system"} |= "error"
{namespace="monitoring", pod=~"vmks-grafana.*"} | json | level="error"
sum by (namespace) (count_over_time({namespace=~".+"}[5m]))
```

Open **Explore**, pick `Loki`, and use the builder or the code mode. A dashboard is not shipped: the Loki dashboards from the chart's sync job need the VictoriaLogs/LogQL datasource plugins, which the lab does not install.

## Operations

- Check: `kubectl -n logging get pods,pvc` and `kubectl -n logging logs deploy/alloy`.
- Loki ready: `kubectl -n logging port-forward svc/loki 3100` then `http://localhost:3100/ready`.
- Alloy UI with the running components: `kubectl -n logging port-forward deploy/alloy 12345` then `http://localhost:12345`.
- Disk: `kubectl -n logging exec loki-0 -- du -sh /var/loki`; lower `limits_config.retention_period` if the 5Gi volume fills.
- If Grafana shows no Loki data source, the Grafana pod predates the change: `kubectl -n monitoring rollout restart deployment/vmks-grafana`.
- If logs stop arriving, check the Alloy logs for `429` or `connection refused` from `http://loki.logging.svc.cluster.local:3100`.

## Exercises

- Add `discovery.relabel` rules in the Alloy configuration to drop the `kube-system` logs, then watch `sum by (namespace) (count_over_time({namespace=~".+"}[5m]))` change.
- Add a `loki.source.file` DaemonSet that reads `/var/log/pods` as root to keep the log text off the API server.
- Lower the retention to 24h in a pull request and watch the compactor free disk space.
