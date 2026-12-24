# GitOps Self-Service Portal

Malá bez-závislostná Python web appka, ktorá cez GitLab API zakladá merge
requesty pre Stategraph sandbox. Je nasadená cez Flux v namespace
`gitops-portal` a dostupná na **https://192.168.93.10/portal**.

## Čo robí

Formulár ponúka:

- cieľ `stategraph-lab` (súbor `stategraph-lab/main.tf` v projekte
  `ondrej-group/stategraph-oxid-lab`),
- verziu menu `v2` / `v3` (prepíše `variable "lab_revision"` default),
- názov zmeny (3–60 znakov).

Po odoslaní backend cez GitLab API:

1. načíta `stategraph-lab/main.tf` z `main`,
2. založí vetvu `portal/stategraph-lab-<verzia>-<slug>-<UTC čas>`,
3. commitne zmenu `lab_revision` (autor commit `project_5_bot`),
4. otvorí merge request do `main` s popisom a odkazom na tokenovú identitu.

Stategraph na MR spustí `tf/init`, `tf/plan`, `env` a `tf/conftest`. Merge do
`main` sa robí ručne v GitLabe až po zelenom pláne a politike.

> Poznámka: `cafe-lab` v tomto MVP nie je samostatný cieľ — jeho GitOps
> manifesty sú v GitHub repozitári `ondrejnr/k3s-gitops`, ktorý má vlastný
> Flux source a token; portál je zámerne obmedzený na GitLab projekt s
> minimálnym project-scoped tokenom.

## Bezpečnostné opatrenia

- **Token s minimálnymi právami:** GitLab project access token
  `gitops-portal-20261224` (id 37) rola **Developer (30)**, scope `api`, iba
  projekt `ondrej-group/stategraph-oxid-lab` (id 5), expirácia 2027-03-24.
  Je uložený iba v SOPS `clusters/k3s-lab/secrets/gitops-portal-gitlab.sops.yaml`
  a v klastri ako Secret `gitops-portal-gitlab`; do prehliadača sa neposiela.
- **Ochrana vetiev:** `main` v GitLab projekte je protected branch s push a
  merge iba pre Maintainerov a `allow_force_push=false`. Token portálu je
  Developer, takže nevie pushovať ani mergovať do `main` — vie len vytvoriť
  vetvu a MR; každý merge je manuálny review v GitLabe.
- **Autentifikácia web UI:** Traefik `BasicAuth` middleware
  `gitops-portal-auth` (apr1 hash v SOPS Secret `gitops-portal-auth`,
  credentials mimo repozitára v
  `C:\Users\ondre\Documents\K3sLab\secrets\gitops-portal-auth.txt`). Traefik
  posiela meno užívateľa v `X-Webauth-User`, appka ho používa ako actor v
  audite.
- **CSRF:** každý `POST` vyžaduje zhodu `Origin`/`Referer` s `Host`; bez nej
  vráti 403 a zapíše audit. Validácia vstupov je allowlist cieľov, verzií a
  regex názvu zmeny.
- **Audit:** každá požiadavka (úspech aj chyba) sa zapíše do SQLite
  `/data/audit.db` na PVC `gitops-portal-data` a zobrazí sa v UI (posledných
  20 akcií); zároveň ide štruktúrovaný JSON log na stdout (vidno cez
  `kubectl -n gitops-portal logs deploy/gitops-portal` a v log stacku).
  GitLab navyše vedie vlastnú históriu commitov/MR.
- **Image:** `python:3.12-alpine`, non-root UID 65532, read-only root FS,
  žiadne ServiceAccount mounty, bez prístupu ku Kubernetes API.

## Nasadenie a build

Manifesty: `clusters/k3s-lab/gitops-portal/` a Flux Kustomization
`clusters/k3s-lab/gitops-portal.yaml`; secrets
`clusters/k3s-lab/secrets/gitops-portal-*.sops.yaml`.

Image sa v tomto labe buildí manuálne na `cloud-worker` cez podman a pushuje
do in-cluster registru:

```bash
scp -r app/gitops-portal cloud-worker:/tmp/gitops-portal-build
ssh cloud-worker 'cd /tmp/gitops-portal-build && podman build -t 192.168.93.10:30500/ondrej-group/k3s-gitops/gitops-portal:main-20261224 . && podman push --tls-verify=false 192.168.93.10:30500/ondrej-group/k3s-gitops/gitops-portal:main-20261224'
```

Po zmene tagu uprav `image:` v `clusters/k3s-lab/gitops-portal/deployment.yaml`
a nechaj Flux reconciliovať.

## Stategraph OSS tier limit

Stategraph OSS počíta mesačne aktívnych GitLab užívateľov (limit 3). Project
access token `project_5_bot` sa počíta ako nový užívateľ, preto bol starý
nepoužívaný `lab-ci-automation` token z legacy projektu 1 zrušený a jeho
staré záznamy v Stategraph DB boli konsolidované pod `stategraph-bot`.
Aktuálne sú aktívni `root`, `stategraph-bot` a `project_5_bot` (3/3). Pri
pridávaní ďalšieho tokenu/bota je potrebné najprv uvoľniť slot (napr. zrušiť
nepoužívaný token), inak Stategraph MR beh odmietne hláškou
`Open Source Tier Limit Reached`.
