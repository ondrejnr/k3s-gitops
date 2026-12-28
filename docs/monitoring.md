# Monitoring

Metrics, dashboards and alerts for the lab run in the `monitoring` namespace. Flux installs them from [clusters/k3s-lab/monitoring/](../clusters/k3s-lab/monitoring/) with the `victoria-metrics-k8s-stack` Helm chart (release `vmks`).

| What | Where |
| --- | --- |
| Grafana | `https://192.168.93.10/grafana/` |
| Chart values | [monitoring/helmrelease.yaml](../clusters/k3s-lab/monitoring/helmrelease.yaml) |
| Extra scrape targets | [monitoring/config/scrapes.yaml](../clusters/k3s-lab/monitoring/config/scrapes.yaml) |
| Lab alerts | [monitoring/config/rules.yaml](../clusters/k3s-lab/monitoring/config/rules.yaml) |
| Credentials | [secrets/monitoring-grafana.sops.yaml](../clusters/k3s-lab/secrets/monitoring-grafana.sops.yaml) |

## Components

| Component | Role | Placement |
| --- | --- | --- |
| VictoriaMetrics operator | Turns the `VM*` custom resources into deployments and scrape configuration | `cloud-worker` |
| vmagent | Scrapes all targets every 60 s and adds the label `cluster="k3s-lab"` | Prefers `cloud-worker`, falls back to `k3s-cp` |
| vmsingle | Time series database, 3 days retention, 5Gi `local-path` volume | `cloud-worker` |
| vmalert | Evaluates the alert and recording rules every 60 s | Prefers `cloud-worker`, falls back to `k3s-cp` |
| Alertmanager | Groups and routes alerts | `cloud-worker` |
| Grafana | Dashboards, Explore, alert view; 1Gi `local-path` volume | `cloud-worker` |
| kube-state-metrics | Kubernetes object state (pods, deployments, PVCs) | `cloud-worker` |
| node-exporter | Node CPU, memory, disk and network (DaemonSet, host port 9100) | Both nodes |

Logs are collected separately: see [logging.md](logging.md). Loki and the
pod-log Alloy Deployment stay on `k3s-cp`.

On 2026-12-21 the monitoring stack moved from `k3s-cp` to `cloud-worker` to
relieve the laptop-hosted control plane: the VictoriaMetrics operator,
Alertmanager, vmsingle, Grafana and kube-state-metrics now run there, together
with their local-path data volumes. The earlier 3 GB `vmware-worker` thrashed
with the collecting side on it, and kube-state-metrics failed its `/livez`
probe (which calls the API server) in a loop; see
[runbooks.md](runbooks.md), Nodes. Until 2026-12 the collecting side ran on
the GCP node `gcp-longhorn-test` to keep CPU on `k3s-cp` free.
The k3s process alone grows to about 1 GB; check both VM and Windows host
memory before adding components.

VictoriaMetrics and Grafana keep their data on `local-path` volumes on
`cloud-worker`: both volumes were copied from `k3s-cp` on 2026-12-21 with
matching per-file checksums before the pods switched nodes (they were moved
from Longhorn to `k3s-cp` on 2026-12-15). They still have no backup. The
one-time snapshot uploaded to the GCS backup bucket on 2026-12-10 was deleted
with GCP on 2026-12-14.

Scrapes run every 60 s instead of the chart default 30 s to halve the load on the kubelets, which are part of the k3s process. The kubelet chart has a separate interval override: `kubelet.vmScrape.spec.interval` explicitly sets 60 s for `/metrics`, `/metrics/cadvisor` and `/metrics/probes`; vmagent's global interval alone does not override its 30 s default. Alert rules evaluate every 60 s, so the reaction time to a firing condition grows by up to two minutes; every alert waits several minutes (`for:`) anyway. The CNPG exporter (`cnpg-instances`) runs SQL per scrape and is scraped every 120 s with a 30 s timeout.

K3s shares a metrics registry between the API server and the control-plane kubelet.
The kubelet scrape drops `apiserver_*` and `etcd_*`, and the API server scrape
(`kubeApiServer.enabled: false`) is off since 2026-12-15: its histograms were
the most expensive target, timed out after 10 s on the loaded `k3s-cp` and fed
only the API server SLO rules and dashboard, whose rule groups the chart turns
off with it. The kubelet scrape also drops 16 cAdvisor families that no bundled
rule or dashboard reads (memory failures, blkio, pgsteal, threads and similar,
about a third of the cAdvisor samples); `container_fs_*`, `container_memory_rss`
and `container_memory_swap` are used and stay.
Check `up` and compare `scrape_samples_scraped` with
`scrape_samples_post_metric_relabeling` by job. Filtering saves ingestion and
storage work, not the cost of generating the response on K3s.

Kubernetes control plane: K3s runs the controller manager, the scheduler and kube-proxy inside the `k3s` process with their metrics bound to `127.0.0.1`, and the single server uses SQLite (kine), not etcd. These scrape jobs, their dashboards and their alert groups are disabled, as is the API server job. The kubelet, cAdvisor and CoreDNS are scraped.

## Sign-in

- **Sign in with Authentik** creates or updates the Grafana user from the OIDC claims. Members of `labops-sso-admins` get the `Admin` role, everyone else `Viewer`. Only that group may use the Authentik application, so in practice every SSO user is an Admin. The Grafana login is the stable subject `labops-admin` (see [authentik-sso.md](authentik-sso.md)).
- The local `admin` login form remains as break-glass. Read the password from the cluster without printing it to a shared screen:

  ```powershell
  kubectl -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | ForEach-Object { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($_)) } | Set-Clipboard
  ```

- Grafana validates the Authentik token endpoint with the lab CA from the `lab-ca` ConfigMap, generated by the root [kustomization.yaml](../clusters/k3s-lab/kustomization.yaml).
- The OIDC client ID and secret exist twice: in `authentik-app-clients` (for the Authentik blueprint) and in `grafana-oidc` (for Grafana). Rotate both together, then restart the Authentik server and worker, reapply the `labops-sso-applications` blueprint, and restart Grafana.

## Scrape targets

The chart scrapes the Kubernetes components and its own parts. [scrapes.yaml](../clusters/k3s-lab/monitoring/config/scrapes.yaml) adds the lab workloads with `VMPodScrape` objects; vmagent selects every `VMServiceScrape`, `VMPodScrape` and `VMRule` in the cluster, so another namespace can add its own.

| Target | Namespace | Port |
| --- | --- | --- |
| Flux controllers | `flux-system` | `http-prom` (8080) |
| Flux Operator (`flux_resource_info`) | `flux-system` | `http-metrics` (8080) |
| CloudNativePG instances | `postgres-lab` | `metrics` (9187) |
| CloudNativePG operator | `cnpg-system` | `metrics` (8080) |
| Traefik | `kube-system` | `metrics` (9100) |
| Authentik server and worker | `authentik` | `metrics` (9300) |

Gatus was removed on 2026-12-26 (its service checks duplicated what
VictoriaMetrics alerts already cover); the `gatus` VMPodScrape, the
`status.k3s-lab.local` Ingress, the dedicated CA and the Authentik
application/provider are gone. The `status.k3s-lab.local` hosts entry can be
removed from Windows clients.

The CNPG scrape honours its exported PostgreSQL `cluster` label over vmagent's
external Kubernetes cluster label. This lets the upstream CloudNativePG
dashboard select `pg-ha-lab` rather than `k3s-lab`. CNPG metrics without an
exported cluster label retain the Kubernetes cluster label.

The NetworkPolicy `flux-system/allow-scraping` accepts port 8080 from every namespace. Gitea metrics are not enabled.

Grafana serves from the `/grafana/` sub-path, so its scrape uses `path: /grafana/metrics`. On the default `/metrics` path Grafana redirects to `https://192.168.93.10/grafana/metrics`; vmagent does not trust the lab CA and the target stayed down (`x509: certificate signed by unknown authority`).

node-exporter runs with the SELinux type `spc_t`. The node has SELinux enforcing, and the default `container_t` type may not read `/host/proc/1/mountinfo` (`permission denied`, no AVC in the audit log because the policy hides it with `dontaudit`). The filesystem collector then failed, every `node_filesystem_*` series disappeared and the node dashboards showed `N/A` for disk usage. The pod keeps its non-root user, dropped capabilities and read-only root file system.

node-exporter skips the per-pod `veth*` interfaces (netclass and netdev collectors) and the containerd sandbox `shm` mounts under `/run/k3s/containerd/` (filesystem collector), the same exclusions kube-prometheus uses. Pod traffic comes from the cAdvisor `container_network_*` series. Its CPU limit is 500m because each scrape is one short burst of about 140 ms CPU; at 200m the burst was throttled over about seven CFS periods and `CPUThrottlingHigh` flapped around its 25 % threshold.

Check the targets in vmagent: `kubectl -n monitoring port-forward svc/vmagent-vmks 8429` and open `http://localhost:8429/targets`.

## Dashboards

The chart's sync job (a Helm post-install and post-upgrade hook) downloads the default dashboards and alert rules from GitHub, so the cluster needs internet access during an install or upgrade. Besides the Kubernetes, node and VictoriaMetrics dashboards it adds:

- CloudNativePG (`cloudnative-pg/grafana-dashboards`)
- Traefik (`traefik/traefik` contrib)
- Flux control plane (`fluxcd/flux2-monitoring-example`)

Grafana's dashboard sidecar loads every ConfigMap labelled `grafana_dashboard: "1"` in any namespace. Dashboards edited in the Grafana UI are stored in its volume only; export them to a ConfigMap in Git to keep them. The sidecar reopens its watches hourly (`watchServerTimeout: 3600`, `watchClientTimeout: 3660`); every reopen receives all dashboard ConfigMaps again, which with the default 60 s kept the sidecar CPU-throttled. New dashboards still appear immediately through the open watch.

The data sources (VictoriaMetrics, Alertmanager and Loki) are written once at Grafana start by an init container (`sidecar.datasources.initDatasources: true`, `skipReload: true`). A one-shot `LIST` method must not run as a regular container: it exits successfully and Kubernetes restarts it, removing the pod from Service endpoints during backoff. Using an init container also avoids a health-port collision with the dashboard sidecar. After changing data sources, bump `grafana.podAnnotations.lab/datasources-rev` in Git.

## Netdata PostgreSQL view

Netdata is available independently at `https://192.168.93.10/netdata/`, which
redirects to the bundled local dashboard at `/netdata/v3/`. The Ingress blocks
external dashboard resources and connections with a Content Security Policy;
do not use Netdata Cloud sign-in. It uses the existing Authentik forward-auth provider for the lab IP
origin, shared with Headlamp, and the same `labops-sso-admins` access policy;
Netdata is not embedded in Headlamp. Keep it on the isolated lab network.

The single Netdata agent runs on `k3s-cp`, next to the preferred primary, and
monitors the primary and standby PostgreSQL services
with a dedicated `pg_monitor` role. Both connections verify the CNPG server
certificate against its CA. The agent uses Kubernetes DNS and retries initial
collector discovery if a database service is temporarily unavailable.
Credentials and collector configuration are
SOPS-encrypted. There are no node agents, host-wide monitoring privileges or
Netdata Cloud agent connection; anonymous usage reporting is disabled. Netdata uses
memory rather than persistent storage, so its short history is lost on restart.
Grafana and VictoriaMetrics remain the source of longer-lived cluster metrics.

## Alerts

The default kube-prometheus rules cover crash-looping pods, node readiness, memory, disk, failed scrapes (`TargetDown`) and the always-firing `Watchdog`. [rules.yaml](../clusters/k3s-lab/monitoring/config/rules.yaml) adds:

| Alert | Fires when |
| --- | --- |
| `FluxResourceNotReady` | A Flux object is not ready for 15 minutes |
| `FluxResourceSuspended` | A Flux object is suspended for over 1 hour |
| `CNPGInstanceMissing` | No PostgreSQL instance of `pg-ha-lab` reports metrics for 5 minutes |
| `CNPGReplicationLagHigh` | A replica is over 60 s behind for 5 minutes |
| `CNPGFailoverDetected` | An instance changed its role in the last 10 minutes (info) |
| `TraefikHighErrorRate` | A service returns over 5% HTTP 5xx for 10 minutes |

The lab keeps no backups of `pg-ha-lab` since GCP was retired (see [backup-vm.md](backup-vm.md)), so there are no backup or WAL archiving alerts.

`KubeCPUOvercommit` and `KubeMemoryOvercommit` are disabled (`defaultRules.rules` in the HelmRelease). They fire when the pod requests no longer fit after losing the largest node, i.e. on the 2 vCPU / 3 GB `vmware-worker` alone; with requests of about 3.3 CPU and 4.9 GB that can never pass, and `k3s-cp` is the only server, so losing it stops the cluster regardless. Node memory, CPU and disk alerts still cover the real capacity limits.

Flux Operator label values are capitalised: use `ready="False"` and `suspended="True"` in queries.

There is no notification channel yet: Alertmanager uses the `blackhole` receiver. Firing alerts are visible in Grafana under **Alerting → Alert rules** (data source VictoriaMetrics) and **Alerting → Silences / Alert groups** (data source Alertmanager). To send them somewhere, add a receiver (Telegram, e-mail, webhook) to `alertmanager.config` in the chart values with the credential in a SOPS Secret.

Every reboot of `k3s-cp` makes CloudNativePG fail over, so expect `CNPGFailoverDetected` and briefly `CNPGInstanceMissing` after a VM restart.

## Resources

Requests and limits are set for every component in the chart values. Retention is 3 days. VictoriaMetrics requests 512Mi and has a 1Gi limit; its 230MiB internal cache budget leaves room for queries and the file cache. The previous 640Mi limit caused an OOM kill during slow concurrent queries. `-inmemoryDataFlushInterval=30s` (default 5s) reduces fsync frequency; an unclean shutdown can lose up to the last 30 seconds of samples. Grafana requests 300m CPU/512Mi, has limits of 2 CPU/1536Mi and `GOMEMLIMIT=512MiB`; its probes allow a slow start, and `plugins.preinstall_disabled` stops it from downloading bundled apps at start. Check the real use with `kubectl top pods -n monitoring` and the node headroom with `kubectl top nodes` before raising retention or adding targets.

## Security posture (Radar Checks)

Radar's audit (Checks page) is kept at zero fixable danger findings. Every workload runs with `allowPrivilegeEscalation: false`, dropped capabilities and seccomp `RuntimeDefault`; most also run non-root with a read-only root filesystem:

- VictoriaMetrics components (vmsingle, vmagent, vmalert, alertmanager) use the operator's `useStrictSecurity: true` (non-root 65534, read-only root fs).
- authentik, terrakube (api/ui/executor/dex/proxy), alloy and oauth2-proxy set their container securityContext through chart values or postRender patches; netdata-parent gets its hardening through a postRender patch plus emptyDirs for `/var/cache/netdata`, `/var/lib/netdata` and `/tmp`.
- node-exporter runs without hostPID (no enabled collector needs it) and grafana's root `init-chown-data` init container is disabled because the local-path volume is already owned by 472:472.
- alloy-journal keeps uid 0 for the journal files (plus `spc_t` under SELinux) but blocks privilege escalation.

The only remaining High findings are beyla's `privileged`, `hostPID` and `privilegeEscalation`: eBPF instrumentation of the host network requires them by design. To hide them from the Checks page, annotate the beyla DaemonSet with `radarhq.io/ignore-checks`. The remaining Medium findings (single replica, automounted SA tokens, orphaned ConfigMaps) are accepted lab-wide trade-offs.

## Troubleshooting

Keep the release under Flux ownership; do not install the chart manually with default values or delete its Helm history. With `fullnameOverride: vmks`, the intended VMAgent, VMAlert, VMAlertmanager and VMSingle are all named `vmks`. A parallel set named `vmks-victoria-metrics-k8s-stack` indicates a default-value installation, not HA. Its datasource ConfigMap can overwrite the intended sources with the same UIDs, and its scrapes duplicate API/kubelet work. Compare objects with `helm get manifest vmks -n monitoring` before targeted cleanup; preserve PVCs and the original `vmsingle-vmks` data.

- Status: `kubectl -n monitoring get helmrelease,pods,pvc` and `kubectl -n flux-system get kustomization monitoring monitoring-config`.
- Operator logs: `kubectl -n monitoring logs deployment/vmks-victoria-metrics-operator`.
- Dashboards or rules missing: check the sync job of the last install or upgrade, `kubectl -n monitoring logs job/vmks-sync-job`.
- `monitoring-config` waits for `monitoring`, because the `VMPodScrape` and `VMRule` CRDs come from the chart.
- A failing node-exporter collector: `node_scrape_collector_success == 0` in Explore, the reason is in `kubectl -n monitoring logs ds/vmks-prometheus-node-exporter`. Expected failures: `pressure` (the CentOS kernel has PSI disabled without the `psi=1` boot argument) and collectors for hardware the VM lacks.
- **SWAP Used** shows `N/A` on the Node Exporter dashboard: the node has no swap on purpose (see [runbooks.md](runbooks.md#control-plane-stability)), and the panel divides by the swap size only when it is above zero.
