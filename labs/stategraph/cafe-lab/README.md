# Cafe Lab — jedna zmena cez Terraform, Oxid, Stategraph, GitOps a TerraViz

Toto je malý „prepojený“ projekt pre začiatočníka. Predstav si kaviareň
**Cafe Lab**, ktorá chce vydať menu verzie `v2`. Na jednej zmene si ukážeme,
ako spolu spolupracujú štyri nástroje:

| Nástroj | Otázka, na ktorú odpovedá |
| --- | --- |
| **Terraform / Oxid** | *Čo presne chcem zmeniť a čo už reálne existuje?* |
| **Stategraph** | *Smie táto zmena prejsť? Splní plán a politiky?* |
| **GitOps / Flux** | *Ako sa želaný stav dostane do klastra a ako ho stráži?* |
| **TerraViz** | *Ako to celé vyzerá, čo od čoho závisí a čo sa pokazí pri zmene?* |

Všetko je bezpečne lokálne: Terraform/Oxid vytvárajú iba `random_pet`,
`terraform_data` a jeden textový súbor `menu.txt` na `cloud-worker`. Do
klastra ide iba obyčajný `ConfigMap/cafe-menu` cez Flux (žiadny cloud, VM ani
DNS). Stategraph beží v režime **plan-only** – MR sa nemerguje.

## Ako to funguje (pre amatéra)

1. **Terraform recept** (`cafe-network/main.tf`, `cafe-app/main.tf`) opisuje
   želaný stav. `oxid plan` ukáže, čo by sa zmenilo; `oxid apply` zmenu spraví
   a zapíše si ju do vlastného `.oxid/oxid.db`.
2. **Dva oddelené stavy.** `cafe-network` vlastní sieťové meno. `cafe-app` si
   ho prečíta cez `terraform_remote_state` z `../cafe-network/terraform.tfstate`.
   Preto TerraViz vidí väzbu `cafe-app → cafe-network`.
3. **Zmena `v1 → v2`** zmení `terraform_data.release` a vygeneruje nový
   `menu.txt`. `local_file.menu` sa pritom „vymení“ (replace), lebo sa zmenil
   jeho obsah; `random_pet.app` zostáva rovnaký (rovnaké meno aj identita).
4. **Stategraph brána.** Rovnaký princíp overí GitLab MR: najprv commit so
   zlým prefixom `bad-menu` politika (`policy/main.rego`) odmietne, po oprave
   na `lab-menu` prejde plán aj Conftest.
5. **GitOps.** Obsah vygenerovaného `menu.txt` (verzia v2) je v
   `clusters/k3s-lab/cafe-lab/configmap.yaml`; Flux Kustomization `cafe-lab`
   ho aplikuje do namespace `cafe-lab`. Terraform/Oxid a GitOps nevlastnia ten
   istý objekt – Oxid generuje obsah, Flux doručuje ConfigMap.
6. **TerraViz** je fotka skladu: exportované `v1` a `v2` snapshoty a graf
   závislostí. `oxid-lab-terraviz-sync.timer` udržiava `cafe-app` aktuálne.

## Súbory

```
labs/stategraph/cafe-lab/
├── cafe-network/main.tf     # random_pet.network + terraform_data.network_config
├── cafe-app/main.tf         # remote_state siete, random_pet.app, release, local_file.menu
├── policy/main.rego         # prefix musí začínať cafe-, žiadne delete
├── policy/testdata/         # plan-bad.json / plan-good.json pre lokálny conftest
├── change-record.md         # záznam o zmene v1 -> v2 (dôkazy z behu)
└── README.md
```

Nasadené súbory a výsledky:

- `cloud-worker:/root/oxid-lab/cafe-lab/` – živé Oxid pracovné priečinky a state.
- `cloud-worker:/root/oxid-lab/exports/cafe-app-v1.tfstate` a `cafe-app-v2.tfstate`
  – uložené snapshoty.
- `clusters/k3s-lab/cafe-lab/` + `clusters/k3s-lab/cafe-lab.yaml` – GitOps
  manifest a Flux Kustomization.
- TerraViz stavy: `cafe-network`, `cafe-app-v1` (história v1), `cafe-app`
  (aktuálny v2).

## Fáza 1 — Terraform + Oxid (v1)

Na `cloud-worker` (alebo si najprv nakopíruj `cafe-lab` do
`/root/oxid-lab/cafe-lab`):

```bash
cd /root/oxid-lab/cafe-lab/cafe-network
oxid init
oxid apply -auto-approve
oxid state export --out terraform.tfstate

cd /root/oxid-lab/cafe-lab/cafe-app
oxid init
oxid apply -auto-approve -var=lab_revision=v1
oxid state export --out /tmp/cafe-app-v1.tfstate
```

Výstup: sieť `cafe-net-...`, aplikácia `cafe-app-...`, `menu.txt` s
`revision: v1`.

## Fáza 2 — Stategraph brána (MR, plan-only)

GitLab projekt `ondrej-group/stategraph-oxid-lab`:

- MR !6, vetva `lab/cafe-gate-demo`.
- Commit `869dcf88` pridal `random_pet.menu` s prefixom `bad-menu` →
  `tf/plan` prešiel, ale `tf/conftest` zlyhal s
  `random_pet.menu: random_pet prefix must start with lab-`.
- Commit `90af93bd` prefix opravil na `lab-menu` → `tf/init`, `tf/plan`, `env`
  aj `tf/conftest` úspešné (`2 tests, 2 passed`).

Politika sa dá overiť aj lokálne na `cloud-worker`:

```bash
cd /root/oxid-lab/cafe-lab
conftest test --policy policy policy/testdata/plan-bad.json   # FAIL, exit 1
conftest test --policy policy policy/testdata/plan-good.json  # PASS, exit 0
```

MR zostáva otvorený ako ukážka; **nemerguje sa**. Zámerný zlyhaný beh
`bad-menu` je v DB označený `ignore_errors = true`, takže sekcia „Needs
attention“ zostáva čistá, ale história a dôkaz politiky ostávajú zachované.

## Fáza 3 — Zmena na v2 (Oxid + Terraform)

`cafe-app/main.tf` má predvolené `lab_revision = "v2"`. Plán ukáže zmenu:

```bash
cd /root/oxid-lab/cafe-lab/cafe-app
oxid plan
oxid apply -auto-approve
oxid state export --out /tmp/cafe-app-v2.tfstate
oxid drift          # má vrátiť 0 a "No drift detected"
```

Očakávaný výsledok: `Plan: 1 to add, 1 to change, 1 to destroy` –
`terraform_data.release` sa zmení in-place (`revision v1 -> v2`),
`local_file.menu` sa nahradí novým obsahom a `random_pet.app` ostáva
(`cafe-app-warm-hen`).

Po aplikácii sa aktuálny stav nahrá do TerraVizu ako `cafe-app`:

```bash
curl -s -F "states=@/tmp/cafe-app-v2.tfstate" -F "names=cafe-app" \
  http://10.43.120.178/api/states
```

História `v1` je v TerraVizi uložená ako `cafe-app-v1` (dá sa porovnať
s `cafe-app` v2).

## Fáza 4 — GitOps (Flux)

- `clusters/k3s-lab/cafe-lab/configmap.yaml` obsahuje presne vygenerované
  menu v2 (`Cafe Lab menu`, `revision: v2`, app a network mená).
- `clusters/k3s-lab/cafe-lab.yaml` je Flux Kustomization, ktorá sleduje
  `./clusters/k3s-lab/cafe-lab` každých 10 minút (`prune: true`, `wait: true`).
- Po commite do `main` Flux vytvorí namespace `cafe-lab` a ConfigMap
  `cafe-menu`.

Overenie:

```bash
kubectl -n flux-system get kustomization cafe-lab
kubectl -n cafe-lab get configmap cafe-menu -o yaml
kubectl -n cafe-lab get configmap cafe-menu -o jsonpath='{.data.menu\.txt}'
```

Čo by Flux urobil pri ďalšej zmene: každý commit, ktorý zmení súbor v
`clusters/k3s-lab/cafe-lab/`, sa do 10 minút (alebo hneď po reconcile)
prejaví v klastri; `prune` odstráni objekty, ktoré z Gitu zmiznú. Rollback v
GitOps je ďalší commit (`git revert`) – nie ručné mazanie v klastri.

## Fáza 5 — Čo si odniesť

Pozri [`change-record.md`](change-record.md): stručný záznam o tom, čo sa
zmenilo, aký bol plán, kto to schválil/odmietol, aké sú dôkazy pred/po, aké je
riziko a ako sa rollbackuje.

## Údržba na `cloud-worker`

`oxid-lab-drift.timer` aj `oxid-lab-terraviz-sync.timer` už zahŕňajú
`/root/oxid-lab/cafe-lab/cafe-network` a `cafe-app`. Ručné spustenie:

```bash
systemctl start oxid-lab-drift.service
systemctl start oxid-lab-terraviz-sync.service
tail -n 10 /var/log/oxid-lab-drift.log
tail -n 10 /var/log/oxid-lab-terraviz-sync.log
```
