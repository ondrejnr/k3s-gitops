# Lab Runbooks

Operational notes for every service in the LabOps catalog. Each section is linked from the service's runbook link in LabOps.

## Authentik

- Check: `kubectl -n authentik get pods,helmrelease`
- Logs: `kubectl -n authentik logs deployment/authentik-server`
- SSO blueprint: Authentik UI → Admin → Blueprints → `labops-sso-applications`.
- Restart: `kubectl -n authentik rollout restart deployment/authentik-server deployment/authentik-worker`

## CloudNativePG

- Check: `kubectl get clusters.postgresql.cnpg.io -A`
- Status detail: `kubectl -n postgres-lab get cluster pg-ha-lab -o wide`
- Databases: `authentik`, `labops`, `semaphore`. Never delete PVCs while pods are Running.

## Demo website

- URL: `http://192.168.93.10/demo`
- Image built by the Gitea Actions `demo` workflow; Flux image automation pushes `flux/image-updates`, and the `image-updates` workflow opens a `chore(images)` pull request that updates the pin in `clusters/k3s-lab/demo.yaml` and merges after its checks pass (see [gitops-delivery.md](gitops-delivery.md)).
- Pull request previews: label the PR `preview`, then open `http://192.168.93.10/preview/mr-<number>/`.

## Flux

- Check: `kubectl -n flux-system get kustomizations,gitrepositories,ocirepositories,helmrepositories`
- Suspended resources: `kubectl -n flux-system get kustomization -o custom-columns=NAME:.metadata.name,SUSPENDED:.spec.suspend`
- Force reconcile: annotate the resource with `reconcile.fluxcd.io/requestedAt=<timestamp>`.
- Source: the `flux-system` GitRepository reads the in-cluster Gitea; every push reaches Flux through the `gitea` Receiver. If it is not Ready, check Gitea first (see [gitea.md](gitea.md)).
- Image automation: `kubectl -n flux-system get imagepolicies,imageupdateautomations`; previews: `kubectl -n preview get resourcesets,kustomizations`.
- Sync results appear as Gitea commit statuses; a missing status usually means the `flux-system/gitea-flux-token` Secret is missing or its token was revoked (`kubectl -n flux-system logs deployment/notification-controller`).

## Gitea

- URL: `https://192.168.93.10/git/`; registry `192.168.93.10`.
- Check: `kubectl -n gitea get pods,helmreleases`; Actions runner: `kubectl -n gitea logs gitea-actions-runner-0 -c runner`.
- GitLab mirror: the `mirror` workflow pushes every change to `gitlab.com/ondrej-group/k3s-gitops`; rerun it in Actions if a run failed.
- Backup: `scripts\Backup-Gitea.ps1` (hourly Scheduled Task, one backup per day). Restore and disaster recovery: [gitea.md](gitea.md).

## Headlamp

- URL: `https://192.168.93.10/headlamp/`
- Check: `kubectl -n kube-system get pods -l app.kubernetes.io/name=headlamp`
- Permissions come from `clusters/k3s-lab/headlamp.yaml`; do not grant cluster-admin.

## LabOps

- URL: `https://192.168.93.10/labops/`
- Status sync: the `labops-status-sync` CronJob runs `update_statuses` every five minutes.
- Manual sync: `kubectl -n labops create job --from=cronjob/labops-status-sync labops-status-sync-manual` (the web pod has no ServiceAccount token, so `exec` cannot reach the Kubernetes API). The Job is not cleaned up automatically: remove it with `kubectl -n labops delete job labops-status-sync-manual` before the next manual run.

## Logs

- Loki and Alloy in the `logging` namespace; query in Grafana → Explore → `Loki`.
- Check: `kubectl -n logging get pods,pvc`; details in [logging.md](logging.md).

## Control plane stability

`k3s-cp` runs the API server, the controller manager, the scheduler and the SQLite datastore (kine) in one Go process that grows to about 1 GB under load. Four host-level settings keep it stable; none of them is in Git, because they live on the VM:

- `Environment=GOMEMLIMIT=800MiB` in `/etc/systemd/system/k3s.service.d/gomemlimit.conf` caps the Go heap, so the process is collected before the node swaps. Without it the process reached 1.1 GB and the node thrashed.
- Swap is disabled (`swapoff -a`, `vm.swappiness=1` in `/etc/sysctl.d/99-lab-swap.conf`). With zram swap the SQLite writes slowed down under pressure and k3s exited with `Transaction commit failed: sql: transaction has already been committed or rolled back`; systemd restarted it and every restart cost minutes.
- `setroubleshootd` is masked (`systemctl mask setroubleshootd`). SELinux troubleshooting was burning about a third of a vCPU on every node after a container access denial, which raised the load average to 20-30 on its own.
- Every node has a kubelet drop-in `/var/lib/rancher/k3s/agent/etc/kubelet.conf.d/50-memory.conf` (the kubelet runs with `--config-dir` on that directory; K3s rewrites only `00-k3s-defaults.conf`). The K3s defaults set `evictionHard` for disk only, so the kubelet never evicted pods for memory and reserved nothing for the system: pods filled the RAM, the kernel dropped the page cache (program code and database pages) and re-read it at 300–500 MB/s, and the global OOM killer hit random processes. The drop-in reserves memory for k3s, containerd and the OS (`systemReserved.memory`: `1Gi` on `k3s-cp`, `256Mi` on the workers), which also caps `kubepods.slice`, and evicts pods before the node thrashes (`evictionHard` `memory.available<100Mi`, `evictionSoft` `memory.available<200Mi` for 1m30s; disk thresholds stay at 5 %). Check: `kubectl get node -o custom-columns=NAME:.metadata.name,ALLOC:.status.allocatable.memory`.

After a change to any of them: `sudo systemctl daemon-reload && sudo systemctl restart k3s` (`k3s-agent` on the workers). A k3s restart on `k3s-cp` stops the API for about a minute and can restart the PostgreSQL instance there.

CoreDNS runs with two replicas (`kubectl -n kube-system scale deploy coredns --replicas=2`); the topology spread constraint of the K3s manifest puts them on different nodes. K3s manages the Deployment from `/var/lib/rancher/k3s/server/manifests/coredns.yaml`, which sets no `replicas`, so the scale survives a k3s restart; it is not in Git, so check it again after a K3s upgrade. With the single default replica on the loaded `k3s-w2`, the 1 s liveness probe timed out, the kubelet restarted CoreDNS 24 times in 8 hours, and every restart was a cluster-wide DNS outage (`Temporary failure in name resolution` in the LabOps status sync and the telemetry simulator). Check: `kubectl -n kube-system get pods -l k8s-app=kube-dns -o wide` shows two Running pods on different nodes.

Released local-path volumes: the provisioner deletes the directory of a deleted PVC with a `helper-pod-delete-pvc-*` pod and gives up after 15 failures (`VolumeFailedDelete`, `create process timeout after 120 seconds` while the node is overloaded). Then the PV stays `Released` and its data keeps using the node disk. Make sure no PVC uses it (`kubectl get pvc -A`), remove `/var/lib/rancher/k3s/storage/<pv-name>_*` on the node from `spec.nodeAffinity` as root (the directory is `0700`), delete the PV and the failed helper pod.

## Monitoring

- URL: `https://192.168.93.10/grafana/` (Sign in with Authentik; local `admin` as break-glass).
- Check: `kubectl -n monitoring get helmrelease,pods,pvc`; firing alerts in Grafana → Alerting.
- Details, scrape targets and alerts: [monitoring.md](monitoring.md).

## PostgreSQL HA

- Check: `kubectl -n postgres-lab get cluster pg-ha-lab` (readyInstances should be 1).
- The cluster runs a single instance (`instances: 1`): two replicas on `k3s-w1` and `k3s-w2` did not fit into the worker RAM, thrashed the page cache, failed their liveness probes in a loop and kept rebuilding from the primary, which loaded the shared host disk and CPU and slowed down the K3s datastore. Add replicas back only after the workers get more RAM; there is no automatic failover with one instance.
- Probe timeouts in `clusters/k3s-lab/postgres-lab/cluster.yaml` are raised on purpose: the CNPG isolation check calls the Kubernetes API, and its 1 s default is shorter than the K3s API latency on this lab, which made the primary restart in a loop. Keep them when editing the cluster.
- Any change to the `Cluster` spec that restarts the instance makes the read-write endpoint unavailable for about 1–3 minutes. Plan changes for a quiet moment.

## Semaphore

- URL: `https://192.168.93.10/ansible/`
- Playbooks live in `ansible/playbooks/` of this repository; inventory and keys are managed in the Semaphore UI.
- Ping check: run the `Ping uzly` task template.

## Traefik

- Check: `kubectl -n kube-system get pods -l app.kubernetes.io/name=traefik`
- The probe timeouts in `clusters/k3s-lab/traefik.yaml` are deliberately longer than the chart defaults: the control-plane's SQLite API can stall during heavy disk I/O, and the 2-second default probes restarted Traefik and took every ingress offline.
- TLS: the default certificate comes from the `lab-tls` Secret in `labops`; rotate it together with `authentik-tls` and `headlamp-tls`.

## Telemetry

- Components: `kubectl -n telemetry get pods,helmreleases`
- Pipeline: simulator → ingester (FastAPI) → Redis Stream `telemetry:raw` → worker → PostgreSQL `telemetry` (CNPG).
- Unacknowledged entries: the worker acknowledges a stream entry only after its reading is committed, so an entry read by a run that then crashed (OOM kill, PostgreSQL failover, node restart) stays pending in the `telemetry-workers` group. The worker claims back entries that have been pending for more than 60 seconds (at start and then every minute, with `XAUTOCLAIM`) and stores them; it runs anomaly detection only for readings stored for the first time, so a redelivered entry creates no duplicate anomaly. Malformed entries are moved to the `telemetry:dead` stream (capped at about 1000 entries) and acknowledged. Check: `kubectl -n telemetry exec telemetry-redis-master-0 -- redis-cli XPENDING telemetry:raw telemetry-workers` shows 0 or only a few seconds-old entries; `redis-cli XRANGE telemetry:dead - +` lists rejected entries.
- Database: partitioned `readings` table (monthly), `anomalies`, `reports`. Schema is created by the worker; it creates the monthly partitions from last month to three months ahead at start and refreshes them once a day.
- Backfill history: the suspended `telemetry-backfill` CronJob writes 30 days of one-minute samples (about 520k rows, about 6 minutes) straight into the database. Start it with `kubectl -n telemetry create job --from=cronjob/telemetry-backfill telemetry-backfill-manual` and follow it with `kubectl -n telemetry logs -f job/telemetry-backfill-manual` (the Job is removed one hour after it finishes; delete it earlier with `kubectl -n telemetry delete job telemetry-backfill-manual` before a re-run). The pod is capped at 256Mi, so do not run the backfill inside the worker (128Mi).
- Backfill writes readings only: it runs no anomaly detection, so historical days have no rows in `anomalies` (only the live worker fills it). The 30-day window ends when the Job starts, so a re-run (for example after an interrupted run) produces timestamps that do not line up with the earlier rows and `ON CONFLICT DO NOTHING` does not deduplicate them: always run `TRUNCATE readings` first, on the current primary (`kubectl -n postgres-lab get cluster pg-ha-lab -o jsonpath='{.status.currentPrimary}'`, then `kubectl -n postgres-lab exec <primary> -c postgres -- psql -U postgres -d telemetry -c "TRUNCATE readings"`). The worker keeps its detection state in memory, so truncating does not disturb it.
- Anomalies: streaming z-score detection in the worker (threshold 3.5, at least 10 samples per series). The simulator injects short episodes (5 minutes, about 2 per series per day); recent detections: `kubectl -n telemetry exec deployment/ingester -- python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/anomalies').read().decode())"` (the image has no `curl`).
- Live stream: the `simulator-live` deployment posts every 10 seconds.
- Capacity: the nodes are small (`k3s-w1` has 2 GB RAM, no swap), so the telemetry Deployments roll out without surge (`maxSurge: 0`, the old pod stops first) and the stateless pods and the backfill Job prefer `k3s-w2`. If a node starts thrashing (load average far above the CPU count, `NotReady`), suspend the `flux-system` Kustomization (Flux would restore the replicas), scale the telemetry Deployments to 0, let the node recover and bring them back one at a time.

## Nodes

- Sizing: `k3s-cp` 4 vCPU and 3.5 GB (`memsize = "3584"`), `k3s-w1` 2 vCPU and 2 GB, `k3s-w2` 3 vCPU and 2.5 GB RAM, no swap. It is set in VMware Workstation (`memsize`, `numvcpus`, `cpuid.coresPerSocket` in `C:\Users\ondre\Documents\K3sLab\el10\<node>\<node>.vmx`); before the first resize every node had 2 vCPU, with 2.25 GB (`k3s-cp`, `k3s-w2`) and 1.25 GB (`k3s-w1`). `k3s-cp` went from 2.5 GB to 3.5 GB before the monitoring stack was added, because it was at about 70 % memory with only the control plane, Traefik, Flux and a few apps. The laptop (Ryzen 5 4500U, 6 threads, 15.4 GB RAM) is the limit: a running VM takes about its configured RAM from the host, so keep the sum of VM RAM near 8 GB (now 8.0 GB) and the vCPU sum at most 1.5 times the host threads. A node that runs out of memory thrashes on its page cache (load average far above the CPU count) and goes `NotReady`; check `kubectl top nodes` before adding workloads.
- Resize a node VM one node at a time (`k3s-w1`, `k3s-cp`, then `k3s-w2`) and wait for the node and CloudNativePG to be healthy before the next one. With the single PostgreSQL instance, stopping its node stops the database until the node is back. When replicas are configured, switch the primary over before stopping the node with the primary: `kubectl patch cluster pg-ha-lab -n postgres-lab --subresource=status --type=merge --patch-file switchover.json` with `{"status":{"targetPrimary":"pg-ha-lab-3","targetPrimaryTimestamp":"<UTC now as 2006-01-02T15:04:05.000000Z>","phase":"Switchover in progress","phaseReason":"Switching over to pg-ha-lab-3"}}` (this is what `kubectl cnpg promote` does; the plugin is not installed) and wait for `Cluster in healthy state`. Then `vmrun -T ws stop <node>.vmx soft`, edit the powered-off `.vmx` (`numvcpus` must be a multiple of `cpuid.coresPerSocket`), `vmrun -T ws start <node>.vmx gui` and compare `kubectl get nodes -o custom-columns=NAME:.metadata.name,CPU:.status.capacity.cpu,MEM:.status.capacity.memory` with the new values (right after the start the node can still show `Ready` with the old capacity). Pods restart in place when the node is back within 5 minutes. Every boot is a CPU storm, so a few pods restart once on DNS or API timeouts while `k3s-cp` boots.
- Host shutdown and resume: shutting the PC down while the VMs run suspends them in VMware (the guests do not reboot, `journalctl --list-boots` keeps a single boot), so the guest file systems survive. The resume is the risky part: the host and the guests stay near 100 % CPU for 10–20 minutes while the VM memory is faulted back in, probes time out, CloudNativePG can fail over (it did once: primary moved from `pg-ha-lab-3` to `pg-ha-lab-1`) and probe-sensitive pods (authentik, telemetry worker, CNPG operator) restart a few times. Wait for `kubectl get pods -A` to show everything Running and the CNPG cluster in `Cluster in healthy state` before touching anything; everything recovers on its own. A hard host power cut (no time to suspend) crashes the guests: then check each guest for XFS log recovery and `systemctl --failed` and give CNPG time to re-sync.
- Node VM does not start after a host power loss or crash: VMware logs `Cannot open disk ... another process has locked a portion of the file` in `vmware.log` of the VM folder. This is a stale lock, not a damaged disk: the lock files name the PID of the dead `vmware-vmx.exe`, and Windows reuses that PID after a reboot, so VMware never reclaims the lock. Confirm with `vmrun list` that no `vmware-vmx` owns the VM, move the `root.vmdk.lck` and `*.vmem.lck` folders out of the VM directory (keep `<vm>.vmx.lck` while the VMware GUI is open), then start it with `vmrun -T ws start <vm>.vmx gui` and check the guest (`systemctl --failed`, `journalctl -b -p err`, XFS log recovery in `dmesg`).
- While a node is down for more than 5 minutes Kubernetes evicts its pods and they all land on the remaining nodes, which overloads the smallest node `k3s-w1`. Cordon the small nodes (`kubectl cordon k3s-w1 k3s-cp`) until the lost node is back, delete the pods that should move back (there is no descheduler) and uncordon. The Authentik server stays on `k3s-w2`; its worker prefers `k3s-w1` to distribute CPU load and can fall back to another schedulable node. CloudNativePG elects a new primary on its own: look it up before running SQL.
- Memory budget: a node starts thrashing on its page cache well before `MemAvailable` reaches zero, because the program code of every running process is file cache too. Measured thresholds: `k3s-w2` (most distinct processes: Grafana, the Authentik server, Flux controllers, CI) thrashed at 560–650Mi available, `k3s-w1` stays healthy at about 520Mi, and `k3s-cp` thrashed at about 730Mi (the k3s binary and the SQLite pages) and is healthy above 1000Mi. Moving the Authentik server (about 430Mi) to `k3s-cp` thrashed the node within minutes, and k3s exited with `Transaction commit failed` during a Helm upgrade; do not add workloads there. To find the thrashing process, compare `workingset_refault_file` in `memory.stat` of the pod cgroups under `/sys/fs/cgroup/kubepods.slice` over 10 seconds (the kernel has no PSI), and check `bi` in `vmstat 5` (sustained values over 50000 mean thrashing). Do not reconcile all Flux Kustomizations at once on a loaded cluster: the burst of API writes slows the datastore down until requests time out.
- Host memory: the three VMs and the desktop apps overcommit the 15 GB laptop RAM (VM memory is file-backed and is paged out), which shows up as guest thrash and a slow API. With the 7 GB sizing the host had only about 0.6 GB available while VS Code, Edge and Chrome were open (the browsers alone hold about 3 GB); with the 8 GB sizing keep a single browser open while the lab runs. Watch `AvailableMBytes` and `PagesPerSec` (`Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory`; the `Get-Counter` names are localized). If `PagesPerSec` stays high at idle or available memory stays under about 0.5 GB, close the browsers before rollouts or a backfill, or lower `memsize` of the VMs.
- Host CPU: the VMs run on WHP next to Hyper-V (VBS is active), so every vCPU is a normal Windows thread and a node or host restart saturates all 6 threads for a few minutes. Keep the AC power plan at `Maximum processor state` 100 % (`powercfg /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMAX 100`, then `powercfg /setactive SCHEME_CURRENT`); the cap was 90 % before and held the CPU back under load.
- Transparent huge pages are set to `madvise` on all nodes through `/etc/tmpfiles.d/transparent-hugepage.conf` (`w /sys/kernel/mm/transparent_hugepage/enabled - - - - madvise`). This is configured on the hosts, not by GitOps: repeat it on a rebuilt node and apply it with `sudo systemd-tmpfiles --create`.
