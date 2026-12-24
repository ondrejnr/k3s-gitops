# Change record — Cafe Lab menu v1 → v2

Dátum: 2026-12-24
Autor: lab (Copilot-assisted)
Projekt: `labs/stategraph/cafe-lab`

## 1. Čo sa mení a prečo

Kaviareň **Cafe Lab** vydáva menu verzie `v2`. Mení sa:

- `terraform_data.release.input.revision`: `v1` → `v2` (in-place update),
- `local_file.menu` (obsah `menu.txt`): prepis `revision: v1` → `revision: v2`
  (resource sa nahradí, lebo sa zmenil obsah),
- `random_pet.app` sa **nemení** – rovnaké meno aj identita `cafe-app-warm-hen`,
- sieťový stav `cafe-network` sa nemení – `cafe-net-loyal-pegasus`.

## 2. Plán a schválenie

**Oxid plán (lokálne, `cafe-app`):**

```
Plan: 1 to add, 1 to change, 1 to destroy.

  # local_file.menu must be replaced
  ~ content = ... revision: v1 -> revision: v2
  # terraform_data.release will be updated in-place
  ~ input = { revision = "v1" -> "v2" }
```

Po apply: `oxid drift` → `No drift detected` (exit 0).

**Stategraph brána (GitLab MR !6, plan-only):**

| Krok | Commit | Výsledok |
| --- | --- | --- |
| `tf/init` | `869dcf88` (prefix `bad-menu`) | OK |
| `tf/plan` | `869dcf88` | OK (plán vytvorenia) |
| `env` | `869dcf88` | OK (policy cesta) |
| `tf/conftest` | `869dcf88` | **FAIL** – `random_pet.menu: random_pet prefix must start with lab-` |
| `tf/init` | `90af93bd` (prefix `lab-menu`) | OK |
| `tf/plan` | `90af93bd` | OK |
| `tf/conftest` | `90af93bd` | OK – `2 tests, 2 passed` |

MR: `https://192.168.93.10/gitlab/ondrej-group/stategraph-oxid-lab/-/merge_requests/6`
(zostáva otvorený, nemerguje sa). Zámerný `FAIL` beh
(`d051c6ac-797d-4c0e-9037-64ebfa7619bc`) bol po zdokumentovaní skrytý z
„Needs attention“ cez `ignore_errors = true` v
`orchestration.workflow_step_outputs`; história aj dôkaz ostávajú v DB.

## 3. Dôkazy pred / po (TerraViz)

| TerraViz state | Verzia | Resources | Poznámka |
| --- | --- | --- | --- |
| `cafe-network` | – | 2 | `random_pet.network`, `terraform_data.network_config` |
| `cafe-app-v1` | v1 | 3 | snapshot pred zmenou |
| `cafe-app` | v2 | 3 | aktuálny stav (sync timer ho udržiava) |

TerraViz nájde väzbu `cafe-app → cafe-network` (cez
`terraform_remote_state` / `network_id_from_remote`). Exporty sú na
`cloud-worker` v `/root/oxid-lab/exports/cafe-app-v1.tfstate` a
`cafe-app-v2.tfstate`.

**GitOps dôkaz (Flux):** commit `6cc81aa` do `main`; Flux Kustomization
`flux-system/cafe-lab` je `Ready=True` (applied revision `main@sha1:6cc81aa`)
a v namespace `cafe-lab` existuje ConfigMap `cafe-menu` s rovnakým obsahom ako
`/root/oxid-lab/cafe-lab/cafe-app/menu.txt` (revision `v2`,
`cafe-app-warm-hen`, `cafe-net-loyal-pegasus`).

## 4. Riziko a blast radius

- Lokálne cvičenie: žiadne cloudové ani klastrové prostriedky okrem
  ConfigMap `cafe-lab/cafe-menu`.
- `random_pet.app` a `random_pet.network` sú stabilné; mení sa iba obsah menu
  a `terraform_data.release`.
- Ak by sa zmenilo `network_id`, `terraform_data.release` sa podľa
  `triggers_replace` vymení a `cafe-app` by potreboval nový snapshot; žiadny
  iný stav na to nezávisí.

## 5. Rollback

- Oxid: vrátiť `lab_revision` na `v1` a spustiť `oxid apply -auto-approve`
  (alebo obnoviť `exports/cafe-app-v1.tfstate` podľa `oxid state import --help`).
- GitOps: `git revert <commit>` – Flux vráti ConfigMap do predošlej podoby.
- Stategraph MR: close bez merge (žiadny apply sa nedeje).

## 6. Vlastníctvo

| Objekt | Vlastník |
| --- | --- |
| `menu.txt` / verzia menu | Terraform + Oxid (`cafe-app`) |
| `ConfigMap/cafe-menu` v namespace `cafe-lab` | Flux (GitOps, `clusters/k3s-lab/cafe-lab`) |
| Schvaľovanie zmien (plán + politika) | Stategraph OSS (plan-only) |
| Graf a história stavov | TerraViz (`cafe-network`, `cafe-app`, `cafe-app-v1`) |
