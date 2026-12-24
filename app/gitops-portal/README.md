# GitOps Self-Service Portal

Malá bez-závislostná Python web appka, ktorá cez GitLab API zakladá merge
requesty pre Stategraph sandbox. Je nasadená cez Flux v namespace
`gitops-portal` a dostupná na **https://192.168.93.10/portal**.

## Čo robí

Webové UI (tmavý dashboard v `static/style.css` a `static/app.js`) ponúka
galériu šablón zmien pre projekt `ondrej-group/stategraph-oxid-lab` (id 5):

| Šablóna | Operácia | Súbor | Čo zmení |
| --- | --- | --- | --- |
| `release-v3` | `set_revision` | `stategraph-lab/main.tf` | `lab_revision` na `v3` |
| `rollback-v2` | `set_revision` | `stategraph-lab/main.tf` | `lab_revision` späť na `v2` |
| `add-menu` | `set_menu_resource` | `stategraph-lab/main.tf` | nastaví prefix `random_pet.menu` (`lab-menu` / `lab-cafe` / `lab-special`); ak resource chýba, pridá ho a `output "menu_id"` |
| `policy-guard` | `add_policy_guard` | `policy/main.rego` + `stategraph-lab/main.tf` | pridá Rego pravidlo `random_pet.length <= 4` a output `policy_guard` (aby zmena spustila Stategraph workflow pre `dir:stategraph-lab`) |
| `release-v4` | `set_revision` | `stategraph-lab/main.tf` | `lab_revision` na `v4` |
| `rollback-v1` | `set_revision` | `stategraph-lab/main.tf` | `lab_revision` späť na `v1` |
| `release-channel` | `set_app_channel` | `stategraph-lab/main.tf` | do `terraform_data.app_config.input` pridá/upraví `channel` (`dev` / `staging` / `prod`) |
| `release-note` | `set_release_note` | `stategraph-lab/main.tf` | do `terraform_data.app_config.input` pridá/upraví `release_note` (3–80 znakov) |
| `menu-item` | `set_menu_item` | `stategraph-lab/main.tf` | upsert `terraform_data.menu_item` s `name`, `category` (`coffee` / `tea` / `dessert` / `food`) a `price` (0.50–99.99) |
| `menu-file` | `set_local_menu_file` | `stategraph-lab/main.tf` | pridá provider `local` a `local_file.menu` generujúci `menu.txt` s aktuálnou `lab_revision` (create-only) |
| `policy-blast-radius` | `add_policy_blast_radius` | `policy/main.rego` + `stategraph-lab/main.tf` | Rego pravidlo `count(changed) > 5` + output `policy_blast_radius` |
| `policy-menu-prefix` | `add_policy_menu_prefix` | `policy/main.rego` + `stategraph-lab/main.tf` | allowlist prefixov `random_pet.menu` (`lab-menu` / `lab-cafe` / `lab-special`) + output `policy_menu_prefix` |
| `cafe-release-v3` | `set_revision` | `cafe-lab/main.tf` | Cafe Lab Terraform: `lab_revision` na `v3` (GitLab MR + Stategraph workflow `dir:cafe-lab`) |
| `cafe-rollback-v2` | `set_revision` | `cafe-lab/main.tf` | Cafe Lab Terraform: `lab_revision` späť na `v2` |
| `flux-cafe-release-v3` | `set_flux_revision` | `clusters/k3s-lab/cafe-lab/configmap.yaml` | GitHub PR: `revision` v Cafe Lab ConfigMape na `v3`; po merge Flux nasadí |
| `flux-cafe-rollback-v2` | `set_flux_revision` | `clusters/k3s-lab/cafe-lab/configmap.yaml` | GitHub PR: `revision` v Cafe Lab ConfigMape späť na `v2` |

Karty šablón sa načítajú z `main` a zobrazia stav: šablóna, ktorá už je na
`main` aplikovaná (napr. `lab_revision = "v3"` alebo policy marker), je
zašednutá s dôvodom. `add-menu` funguje ako upsert — existujúci
`random_pet.menu` vie prepnúť na iný prefix, rovnaký prefix odmietne s
vysvetlením. Nové šablóny upravujú iba create/update cesty, aby neporušili
politiku zákazu delete/replace (`random_pet` zmena prefixu/length je
`RequiresReplace`); `menu-file` je create-only a po vytvorení sa karta
zašedne. Dashboard ďalej zobrazuje aktuálnu verziu `lab_revision`, počet
otvorených MR/PR a štatistiky z auditu.

Cafe Lab je podporovaný dvoma cestami:

- **GitLab / Stategraph target `cafe-lab`** — portál commituje do
  `cafe-lab/main.tf` a otvorí GitLab MR. Stategraph workflow `dir:cafe-lab`
  spustí `init`, `plan`, `conftest` s politikou `cafe-lab/policy/main.rego`
  (prefixy `cafe-`, zákaz delete). Po merge portál rovnako auto-applyuje
  `stategraph apply`.
- **GitHub / Flux target `flux-cafe-lab`** — portál cez GitHub API vytvorí
  vetvu, commit a pull request v `ondrejnr/k3s-gitops` (zmena
  `clusters/k3s-lab/cafe-lab/configmap.yaml`). PR sa merguje ručne v GitHube;
  Flux potom zosynchronizuje ConfigMap do klastra. GitHub PR sa neauto-applyuje
  a jeho audit riadok zobrazuje `PR #N` namiesto `MR !N`.

Dostupnosť šablón sa v otvorenej stránke automaticky kontroluje (pri návrate
na tab, po `bfcache` a každých 30 s). Keď sa medzitým zmení `main`, stránka
sa obnoví, takže sa nedá omylom odoslať formulár so šablónou, ktorá už nie je
dostupná. Aj tak server stav vždy overí znova pred vytvorením vetvy a pri
nezhode vráti 400 s audit záznamom a výberom presunie na dostupnú šablónu.

Po odoslaní formulára (názov zmeny 3–60 znakov) backend cez GitLab API:

1. načíta `stategraph-lab/main.tf` a `policy/main.rego` z `main` a overí
   dostupnosť šablóny,
2. založí vetvu `portal/<template_id>-<slug>-<UTC čas>`,
3. commitne zmenu podľa šablóny (autor commit `project_5_bot`),
4. otvorí merge request do `main` s popisom šablóny, menom aktéra a detailom
   zmeny.

Stategraph na MR spustí `tf/init`, `tf/plan`, `env` a `tf/conftest`. Merge do
`main` sa robí ručne v GitLabe až po zelenom pláne a politike.

Dôležité pri skorom merge: MR sa vytvára s `remove_source_branch=false`, aby
Stategraph job vedel fetchovať vetvu aj vtedy, keď niekto klikne Merge skôr,
než sa plan stihne dokončiť. Aj tak však neodporúčame mergovať hneď — počkaj
60–90 s na komentár `Plans 👍` a zelený `terrateam_job`.

**Automatické dokončenie apply po merge:** portál na pozadí každých
`PORTAL_AUTO_APPLY_INTERVAL` sekúnd (predvolene 20 s) kontroluje ním vytvorené
MR. Keď je MR zlúčený, `terrateam_job` je zelený a externý check
`stategraph apply` je ešte `Pending`, portál sám pridá komentár
`stategraph apply` (ako `project_5_bot`) a po úspešnom apply zmaže vetvu
`portal/...`. Stavy si pamätá v tabuľke `apply_requests` v SQLite, takže
komentár nepridá dvakrát. Ak vetva už neexistuje (napr. staré MR), auto-apply
sa preskočí. Manuálne sa dá apply kedykoľvek spustiť aj komentárom
`stategraph apply` priamo v MR; externý check sa prepne na `Success`.

> Poznámka: `cafe-lab` v tomto MVP nie je samostatný cieľ — jeho GitOps
> manifesty sú v GitHub repozitári `ondrejnr/k3s-gitops`, ktorý má vlastný
> Flux source a token; portál je zámerne obmedzený na GitLab projekt s
> minimálnym project-scoped tokenom. Šablóna `add-menu` s prefixom `lab-cafe`
> je iba Terraform cvičenie v Stategraph sandboxe, nie nasadenie Cafe Labu.

## Bezpečnostné opatrenia

- **Token s minimálnymi právami:** GitLab project access token
  `gitops-portal-20261224` (id 37) rola **Developer (30)**, scope `api`, iba
  projekt `ondrej-group/stategraph-oxid-lab` (id 5), expirácia 2027-03-24.
  Je uložený iba v SOPS `clusters/k3s-lab/secrets/gitops-portal-gitlab.sops.yaml`
  a v klastri ako Secret `gitops-portal-gitlab`; do prehliadača sa neposiela.
- **GitHub token pre Flux target:** `PORTAL_GITHUB_TOKEN` je fine-grained PAT
  pre repo `ondrejnr/k3s-gitops`, uložený iba v SOPS
  `clusters/k3s-lab/secrets/gitops-portal-github.sops.yaml` a v klastri ako
  Secret `gitops-portal-github`. Portál ho používa výhradne na čítanie
  `clusters/k3s-lab/cafe-lab/configmap.yaml`, vytvorenie vetvy/commitu a PR;
  nemerguje. Rovnaký token používa aj Flux source/image automation, preto pri
  rotácii treba aktualizovať oba secrety.
- **Ochrana vetiev:** `main` v GitLab projekte je protected branch s push a
  merge iba pre Maintainerov a `allow_force_push=false`. Token portálu je
  Developer, takže nevie pushovať ani mergovať do `main` — vie len vytvoriť
  vetvu a MR; každý merge je manuálny review v GitLabe.
- **Autentifikácia web UI (Authentik SSO / OIDC):** žiadne lokálne meno ani
  heslo. Ingress posiela neprihláseného návštevníka na `/portal/login`, appka
  ho presmeruje na Authentik OAuth2 provider `gitops-portal` (application
  `GitOps Portal`, launch URL `https://192.168.93.10/portal/`, redirect URI
  `https://192.168.93.10/portal/oauth2/callback`, iba skupina
  `labops-sso-admins`). Po prihlásení appka vymení authorization code za token
  cez `token_endpoint`, overí `id_token` (`iss`, `aud`, `nonce`, `exp`, `sub`),
  načíta `userinfo` (kontrola skupiny `labops-sso-admins`, ak je claim
  prítomný) a vydá HMAC-podpísanú session cookie `portal_session` (12 h,
  HttpOnly, Secure, SameSite=Lax). Odhlásenie ide cez Authentik
  `end_session_endpoint`. Blueprint je v
  `clusters/k3s-lab/secrets/authentik-portal-blueprint.sops.yaml`, klient v
  `authentik-portal-client.sops.yaml` a `gitops-portal-oidc.sops.yaml`.
- **CSRF:** každý `POST` vyžaduje zhodu `Origin`/`Referer` s `Host`; bez nej
  vráti 403 a zapíše audit. Validácia vstupov je allowlist šablón, prefixov a
  regex názvu zmeny; šablóna sa pred vytvorením vetvy znova overí voči `main`.
- **Audit:** každá požiadavka (úspech aj chyba) sa zapíše do SQLite
  `/data/audit.db` na PVC `gitops-portal-data` vrátane `template_id` a
  zobrazí sa v UI (posledných 20 akcií); zároveň ide štruktúrovaný JSON log
  na stdout (vidno cez `kubectl -n gitops-portal logs deploy/gitops-portal` a
  v log stacku). Staršia schéma audit tabuľky sa pri štarte automaticky
  doplní o stĺpec `template_id`. GitLab navyše vedie vlastnú históriu
  commitov/MR.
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
ssh cloud-worker 'cd /tmp/gitops-portal-build && podman build -t 192.168.93.10:30500/ondrej-group/k3s-gitops/gitops-portal:main-20261224-ui10 . && podman push --tls-verify=false 192.168.93.10:30500/ondrej-group/k3s-gitops/gitops-portal:main-20261224-ui10'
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
