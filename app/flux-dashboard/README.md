# Flux Dashboard

Malý read-only dashboard nad Flux CRD v klastri. Beží v namespace
`flux-dashboard` a je dostupný na **https://192.168.93.10/flux-dashboard**
(ochrana Authentik forwardAuth, rovnaký vzor ako Headlamp).

## Čo robí

- Zoznamuje Kustomization, HelmRelease, GitRepository, HelmRepository,
  OCIRepository a ImageUpdateAutomation objekty priamo z Kubernetes API
  cez vlastný read-only ServiceAccount (`flux-dashboard-view` ClusterRole,
  iba get/list/watch na Flux API skupinách).
- Prehľad hore: počty Ready / Failed / Progressing / Suspended / Unknown.
- Auto-refresh každých 15 s (`/api/snapshot` JSON endpoint); pri chybe
  zostáva posledný snímok.
- Každý objekt linkuje do Flux Status UI (`/resource/...`) na detaily
  a akcie (Reconcile, Suspend) - dashboard sám je výhradne read-only.

## Bezpečnosť

- Žiadne write very, žiadne secrets; token SA je jediný kľúč podu.
- Authentik forwardAuth middleware na Ingress; neautentifikovaný
  návštevník ide na SSO login.
- Non-root UID 65532, read-only root FS, všetky capabilities dropnuté.

## Build a nasadenie

Image sa buildí na cloud-workeri cez podman (rovnako ako gitops-portal):

```bash
scp -r app/flux-dashboard cloud-worker:/tmp/flux-dashboard-build
ssh cloud-worker 'cd /tmp/flux-dashboard-build && podman build -t 192.168.93.10:30500/ondrej-group/k3s-gitops/flux-dashboard:main-YYYYMMDD . && podman push --tls-verify=false 192.168.93.10:30500/ondrej-group/k3s-gitops/flux-dashboard:main-YYYYMMDD'
```

Po zmene tagu uprav `image:` v
`clusters/k3s-lab/flux-dashboard/deployment.yaml` a pushni; Flux
kustomization `flux-dashboard` to nasadí.