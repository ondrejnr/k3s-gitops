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
| Loki (`SingleBinary`) | Stores logs for 7 days in a 5Gi `local-path` volume; no object store, no caches, no gateway | prefers `k3s-cp` |
| Alloy | Reads the logs of every pod through the API server and pushes them to Loki | one Deployment, prefers `k3s-cp` |

Alloy runs as a single Deployment, not a DaemonSet: `loki.source.kubernetes` tails logs through the Kubernetes API, so one instance can collect the whole cluster, while three DaemonSets would each read every pod log.

Loki labels each stream with `namespace`, `pod` and `container`. Retention is 168h and the compactor deletes older chunks by itself. The `singleBinary.persistence` volume is deleted with the StatefulSet by the chart's default policy; the logs of the last 7 days survive pod and node restarts, not a `kubectl delete` of the release.

## Queries

```logql
{namespace="cnpg-system"}
{namespace="flux-system"} |= "error"
{namespace="monitoring", pod=~"vmks-grafana.*"} | json | level="error"
sum by (namespace) (count_over_time({namespace=~".+"}[5m]))
```

Open **Explore**, pick `Loki`, and use the builder or the code mode. A dashboard is not shipped: the Loki dashboards from the chart's sync job need the VictoriaLogs/LogQL datasource plugins, which the lab does not install.

## Operations

- Check: `kubectl -n logging get pods,pvc` and `kubectl -n logging logs deployment/alloy`.
- Loki ready: `kubectl -n logging port-forward svc/loki 3100` then `http://localhost:3100/ready`.
- Alloy UI with the running components: `kubectl -n logging port-forward deploy/alloy 12345` then `http://localhost:12345`.
- Disk: `kubectl -n logging exec loki-0 -- du -sh /var/loki`; lower `limits_config.retention_period` if the 5Gi volume fills.
- If Grafana shows no Loki data source, the Grafana pod predates the change: `kubectl -n monitoring rollout restart deployment/vmks-grafana`.
- If logs stop arriving, check the Alloy logs for `429` or `connection refused` from `http://loki.logging.svc.cluster.local:3100`.

## Exercises

- Add `discovery.relabel` in the Alloy configuration to drop the `kube-system` logs, then watch `sum by (namespace) (count_over_time({namespace=~".+"}[5m]))` change.
- Add a `loki.source.kubernetes_events` component to collect Kubernetes Events and delete the old Events afterwards.
- Lower the retention to 24h in a pull request and watch the compactor free disk space.
