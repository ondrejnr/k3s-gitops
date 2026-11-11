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
- Image built by the GitLab CI `build-image` job; redeploy by updating the image tag in `clusters/k3s-lab/demo.yaml`.

## Flux

- Check: `kubectl -n flux-system get kustomizations,gitrepositories,helmrepositories`
- Suspended resources: `kubectl -n flux-system get kustomization -o custom-columns=NAME:.metadata.name,SUSPENDED:.spec.suspend`
- Force reconcile: annotate the resource with `reconcile.fluxcd.io/requestedAt=<timestamp>`.

## GitLab agent

- Check: `kubectl -n gitlab-agent get pods` and GitLab → Operate → Kubernetes clusters.
- Token lives in the Secret `gitlab-agent-token`; the Helm chart manages the deployment.

## Headlamp

- URL: `https://192.168.93.10/headlamp/`
- Check: `kubectl -n kube-system get pods -l app.kubernetes.io/name=headlamp`
- Permissions come from `clusters/k3s-lab/headlamp.yaml`; do not grant cluster-admin.

## LabOps

- URL: `https://192.168.93.10/labops/`
- Status sync: the `labops-status-sync` CronJob runs `update_statuses` every five minutes.
- Manual sync: `kubectl -n labops exec deployment/labops -- python manage.py update_statuses`

## PostgreSQL HA

- Check: `kubectl -n postgres-lab get cluster pg-ha-lab` (readyInstances should be 3).
- Failover is automatic with CloudNativePG; restore from base backups only when instructed by the operator.

## Semaphore

- URL: `https://192.168.93.10/ansible/`
- Playbooks live in `ansible/playbooks/` of this repository; inventory and keys are managed in the Semaphore UI.
- Ping check: run the `Ping uzly` task template.

## Traefik

- Check: `kubectl -n kube-system get pods -l app.kubernetes.io/name=traefik`
- TLS: the default certificate comes from the `lab-tls` Secret in `labops`; rotate it together with `authentik-tls` and `headlamp-tls`.
