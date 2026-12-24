# Stategraph IaDB lab (open-source Oxid + TerraViz track)

This directory contains the complete four-week Infrastructure-as-a-Database
curriculum from the Stategraph training plan, adapted to the open-source stack
that runs without a Stategraph Enterprise licence:

- **oxid 0.9.0** on `cloud-worker` (`/usr/local/bin/oxid`) executes HCL, plans,
  applies, moves, removes, exports state, queries SQLite state and detects drift.
- **TerraViz** (`https://terraviz.k3s-lab.local/`) shows the exported state
  graphs and runs read-only SQL across all lab states.
- **Stategraph OSS 4.0.17** still runs Orchestration only. Its `/api/v1/states`
  and `/api/v1/tx/session` routes return 404, so the Enterprise IaDB commands
  (`states create`, `import tf`, `tf plan/apply`, `refactor`, `mtx`, `sql`,
  `blast-radius`, `gaps`, scheduled drift) cannot be used until a valid
  `STATEGRAPH_LICENSE_KEY` is supplied.

Remote lab root on `cloud-worker`: `/root/oxid-lab/`. Every directory has its
own SQLite state in `.oxid/oxid.db`; the files in this repo are the source
configuration and exclude state (`.oxid/`, `.terraform*`, `*.tfstate`,
`plan.json`).

## Combined Stategraph + Oxid + TerraViz project

The isolated sandbox in [`integrated-project/`](integrated-project/README.md)
connects Stategraph OSS GitLab Orchestration (plan only), a separate Oxid state
and drift check, and a read-only TerraViz snapshot. Its Terraform resources
are only `random_pet`, `terraform_data`, and a local file; it does not create
cloud, Kubernetes, VM, or DNS resources. The internal GitLab GitOps project is
frozen; use the dedicated `ondrej-group/stategraph-oxid-lab` sandbox project.

The Oxid sandbox lives on `cloud-worker` at
`/root/oxid-lab/stategraph-integrated/lab`. Oxid owns `.oxid/oxid.db`; `oxid-lab-terraviz-sync.timer` on `cloud-worker`
exports the state with `oxid state export` and uploads it to TerraViz as
`stategraph-oxid-lab` every 15 minutes (upsert by state name). Stategraph and Oxid intentionally use separate state
owners; never let both apply the same state. The Stategraph workflow is plan
and policy-check only; the only apply is the manually run local-only Oxid
example used to create a graphable state snapshot.

## Cafe Lab — prepojená misia (Terraform + Oxid + Stategraph + GitOps + TerraViz)

[`cafe-lab/`](cafe-lab/README.md) je malý projekt pre začiatočníka, ktorý
prepojí všetky nástroje na jednej zmene menu `v1 -> v2`:

- `cafe-network` a `cafe-app` (Oxid na `cloud-worker`, `/root/oxid-lab/cafe-lab`)
  so stavmi oddelenými cez `terraform_remote_state`;
- politika `cafe-lab/policy/main.rego` a Stategraph MR !6 vo vetve
  `lab/cafe-gate-demo` (commit s `bad-menu` politika odmietne, `lab-menu`
  prejde; MR zostáva otvorený, plan-only);
- GitOps: `clusters/k3s-lab/cafe-lab/` (namespace `cafe-lab`, ConfigMap
  `cafe-menu` s vygenerovaným menu v2) riadený Flux Kustomization
  `cafe-lab` (`clusters/k3s-lab/cafe-lab.yaml`);
- TerraViz stavy `cafe-network`, `cafe-app-v1` a `cafe-app` (aktuálny v2)
  spolu s väzbou `cafe-app -> cafe-network`;
- `oxid-lab-drift.timer` aj `oxid-lab-terraviz-sync.timer` už kontrolujú a
  synchronizujú aj oba cafe-lab priečinky.

Podrobný návod, príkazy a záznam o zmene sú v
[`cafe-lab/README.md`](cafe-lab/README.md) a
[`cafe-lab/change-record.md`](cafe-lab/change-record.md).

## Week 1 — local state, plans and exit codes

Directory: `/root/oxid-lab/week1` (`week1/main.tf`)

- 5 `random_pet` resources plus 2 `terraform_data` resources, with a `moved`
  block (`random_pet.db` -> `random_pet.database`) and a `core_id` output.
- Exercises verified:
  - `oxid plan --detailed-exitcode` returns `2` when `terraform_data.release`
    changes `v1` -> `v2`; applying the saved plan returns to exit code `0`.
  - `oxid plan --out plan.json`, `oxid show plan.json`,
    `oxid apply plan.json`.
  - `oxid plan --refresh=false` (Oxid equivalent of `--skip-refresh`); there is
    no `--force` glob, use `-t ADDRESS` targets.
  - `oxid state export --out backup.tfstate` produces a version-4 Terraform
    state file (keep it out of Git).
  - `oxid query` inventory and `oxid blast-radius random_pet.core` work.

```bash
cd /root/oxid-lab/week1
oxid init
oxid plan --detailed-exitcode
oxid state list
oxid state export --out backup.tfstate
oxid blast-radius random_pet.core
```

## Week 2 — safe refactor, removed, replacements and two-state wiring

### Safe rename and move (`week2/refactor`)

- Initial state: `random_pet.old` (`id=legacy-boss-pug`) and
  `terraform_data.release` (`input=v1`).
- Final config moves both into `module.services` using two `moved` blocks and
  also changes `release` to `v2`.
- Verified plan/apply: `0 to add, 1 to change, 0 to destroy`; the pet kept the
  same id and only the state address changed; a following plan exits `0`.
- Oxid has no interactive `refactor start/step/abort` session. The declarative
  `moved` block is the supported safe-mapping mechanism; `oxid state mv` can
  also move an address imperatively.

```bash
cd /root/oxid-lab/week2/refactor
oxid plan --detailed-exitcode --out plan.json
oxid show plan.json
oxid apply plan.json
```

### Declarative `removed` and replacement chain (`week2/lifecycle`)

- `removed { from = terraform_data.temporary lifecycle { destroy = false } }`
  was applied: plan showed `. forget` and state kept only `random_pet.trigger`,
  `terraform_data.primary`, `terraform_data.dependent`.
- Changing `random_pet.trigger.prefix` from `trigger` to `trigger2` produced a
  three-resource replacement chain:
  `random_pet.trigger` (attribute change) -> `terraform_data.primary`
  (`triggers_replace = [random_pet.trigger.id]`) -> `terraform_data.dependent`
  (`lifecycle { replace_triggered_by = [terraform_data.primary] }`).
- Oxid has no `-replace`/`taint` command; the declarative lifecycle chain is
  the supported route.

### Linked states (`week2/mtx/network`, `week2/mtx/app`)

- `network` creates `random_pet.network` and `terraform_data.network_config`
  and exports `terraform.tfstate`.
- `app` reads it with `data "terraform_remote_state" "network"` using the
  local backend path `../network/terraform.tfstate`; its apply produced
  `network_id_from_remote = "net-helpful-anemone"` and `random_pet.app`.
- Oxid has no atomic multi-state `mtx` command. The connected states are
  applied in dependency order (`network`, export state, `app`), and each is
  independently observable in TerraViz.

```bash
cd /root/oxid-lab/week2/mtx/network && oxid apply -auto-approve && oxid state export --out terraform.tfstate
cd /root/oxid-lab/week2/mtx/app && oxid apply -auto-approve
```

### Lock recovery

`terraform force-unlock`/`stategraph tx abort` have no direct Oxid equivalent.
Oxid uses per-resource SQLite locks; inspect them with
`oxid query "SELECT * FROM resource_locks;"` and release a crashed run with
`oxid state unlock` (or `oxid state unlock --run <id>`).

## Week 3 — SQL inventory, dependencies and blast radius

Directory: `/root/oxid-lab/week1` (run queries against any lab state dir).
Queries: [`week3/queries.sql`](week3/queries.sql).

- `oxid query --schema --format json` lists the SQLite tables and columns.
- Verified queries:
  - resource count by type: `random_pet=5`, `terraform_data=2` in week 1;
  - working dependency proxy: `random_pet.core=2`, `random_pet.app=1`
    (`resource_dependencies` is present but empty in oxid 0.9.0 for this lab;
    use `oxid blast-radius` for authoritative structural impact);
  - audit trail joining `resource_history` with `runs` shows action, timestamp,
    operation, actor (`root`), OS user, hostname (`cloud-worker`) and reason;
  - inventory with address/type/status/updated_at.
- `oxid blast-radius random_pet.core` reports severity LOW and 3 direct
  dependents: `core_id` output, `terraform_data.config`,
  `terraform_data.release`.
- Gap analysis (`tenant gaps analyze`) requires a cloud account (AWS/test
  credentials), which this lab does not have. Oxid supports importing an
  existing resource (`oxid import resource ADDRESS ID`), but providers without
  import support (for example `local_file`) cannot be adopted; no AWS test
  account was configured.

## Week 4 — GitOps templates, policies and drift

### Drift detection (`week4/drift`)

A `local_file` resource is managed by Oxid. After the file was modified outside
Oxid, `oxid drift` exited `2` and reported the out-of-band change; plan showed
`1 to add` and `oxid apply -auto-approve` restored the managed file. The next
`oxid drift` exited `0` (`No drift detected`).

Oxid has no built-in scheduler or GitHub/GitLab issue hook. A systemd timer on
`cloud-worker` runs the check across all lab workspaces instead:

- Script `oxid-lab-drift` (`/usr/local/bin/oxid-lab-drift`, source in
  [`scripts/oxid-lab-drift.sh`](scripts/oxid-lab-drift.sh)) runs `oxid drift`
  in every `/root/oxid-lab/*` workspace and logs `clean`, `DRIFT (exit 2)` or
  `error`.
- Units `oxid-lab-drift.service` and `oxid-lab-drift.timer` (source in
  [`scripts/`](scripts/)) run every 15 minutes (`OnCalendar=*:0/15`,
  `Persistent=true`).
- Output goes to the journal and to `/var/log/oxid-lab-drift.log`.
- Companion timer `oxid-lab-terraviz-sync.timer` (units in
  [`scripts/`](scripts/)) exports the integrated sandbox state with
  `oxid state export` and uploads it to TerraViz through its ClusterIP every
  15 minutes, upserting the `stategraph-oxid-lab` entry (plus the Cafe Lab
  `cafe-network` and `cafe-app` states); output goes to
  `/var/log/oxid-lab-terraviz-sync.log`.

```bash
systemctl list-timers oxid-lab-drift.timer
systemctl start oxid-lab-drift.service   # run now
tail -20 /var/log/oxid-lab-drift.log
journalctl -u oxid-lab-drift.service -n 40
systemctl list-timers oxid-lab-terraviz-sync.timer
systemctl start oxid-lab-terraviz-sync.service   # refresh TerraViz now
tail -5 /var/log/oxid-lab-terraviz-sync.log
```

The service exits `0` even when drift is found (a `SUMMARY: drift detected`
line is logged) and non-zero only when a workspace check fails to run. Reconcile
a drifted workspace with `oxid apply -auto-approve`. The `oxid-drift-issue`
CronJob (see [runbooks](../../docs/runbooks.md)) files GitHub issues only for
real drift (`oxid drift` exit 2); other non-zero exits (e.g. an uninitialized
workspace) are logged as errors without creating an issue.

### GitOps, policies and PR simulation (`week4/gitops`)

Ready-to-use Stategraph Orchestration repository files:

- [`.stategraph/config.yml`](week4/gitops/.stategraph/config.yml) — Enterprise
  variant with `engine: stategraph` (IaDB), a workflow using `init`, `plan`,
  `env` (`CONFTEST_POLICY`), `conftest` and `checkov`, one daily drift schedule
  `lab` (`tag_query: dir:lab`, `reconcile: false`) and the
  `drift_create_issue` post-hook.
- [`.stategraph/config.oss.yml`](week4/gitops/.stategraph/config.oss.yml) —
  the same workflow with `engine: terraform` for the open-source server
  (Orchestration, one drift schedule and policy steps are included in OSS).
- [`.github/workflows/stategraph.yml`](week4/gitops/.github/workflows/stategraph.yml)
  — the workflow file Stategraph Orchestration requires on the default branch
  of a GitHub repository.
- [`lab/main.tf`](week4/gitops/lab/main.tf) — sample root directory with a
  `random_pet` resource using the allowed `lab` prefix.
- [`policy/main.rego`](week4/gitops/policy/main.rego) — Rego policy rejecting
  `random_pet` resources whose planned prefix does not start with `lab-`.
  Evaluate against Terraform plan JSON with OPA or conftest:
  `opa eval -d policy/main.rego -i testdata/plan-bad.json data.main.violation`
  returns one violation, `testdata/plan-good.json` returns `[]`;
  `conftest test --policy policy testdata/plan-bad.json` exits 1 and
  `plan-good.json` exits 0. OPA 1.23.3, conftest 0.71.1 and Checkov 3.4.3
  are installed on `cloud-worker` (`/usr/local/bin/opa`,
  `/usr/local/bin/conftest`, `/usr/local/bin/checkov`).
- `gaps analyze` and native `stategraph` IaDB commands remain blocked: they
  need a Stategraph Enterprise licence and, for AWS gap analysis, an AWS test
  account/credentials. `oxid import resource` is the Oxid fallback for
  adopting an existing resource, but the `local_file` provider does not
  implement import; providers with import support (for example AWS) can use it.
- A real GitHub/GitLab PR loop, concurrent PR lock simulation and automatic
  drift issues still need a configured Stategraph Orchestration connection:
  a GitHub App created and installed by a GitHub admin from the Stategraph
  console (`Get Started -> Connect GitHub`) or a GitLab group/token/webhook.
  The lab server currently only has the historical GitLab installation row; no
  GitHub App or GitLab credentials are installed. Once connected, fork/use a
  test repository containing this `week4/gitops` tree, enable Actions, open
  two PRs against the same state and use `stategraph repo-config`, `plan`,
  `apply` and `drift_create_issue`. Oxid itself has no PR orchestrator.

## TerraViz upload

All lab states are auto-synced into TerraViz's SQLite database by
`oxid-lab-terraviz-sync.timer` on `cloud-worker` (every 15 minutes, upsert by
state name):

| TerraViz state | Resources |
| --- | --- |
| `oxid-week1-current` | 7 |
| `oxid-week2-refactor` | 2 |
| `oxid-week2-mtx-network` | 2 |
| `oxid-week2-mtx-app` | 2 |
| `oxid-week2-lifecycle` | 3 |
| `oxid-week4-drift` | 1 |
| `stategraph-oxid-lab` | 4 (auto-synced every 15 min) |
| `cafe-network` | 2 (Cafe Lab, auto-synced every 15 min) |
| `cafe-app` | 3 (Cafe Lab current v2, auto-synced every 15 min) |
| `cafe-app-v1` | 3 (Cafe Lab v1 history, manual snapshot) |

The stale `oxid-week1` duplicate (same lineage as `oxid-week1-current`) was
removed from TerraViz on 2026-12-24; the timer keeps `oxid-week1-current`
current. TerraViz has no delete API, so the removal was a direct SQLite edit
on the `terraviz-data` hostPath with `terraviz` scaled to 0 (backup taken
first, `PRAGMA integrity_check` ok afterwards).

The database runs in SQLite WAL mode and the pod keeps `terraviz.db-wal` and
`terraviz.db-shm` open: never delete, truncate or overwrite those files while
`terraviz` is running. The process then keeps the unlinked WAL/SHM inodes, so
every read API (`/api/states`, `/api/summary`, `/api/edges`, `/api/resources`)
returns `{"error":"disk I/O error (522)"}` (SQLITE_IOERR_SHORT_READ) while
`/api/health` still says `ok` and `POST /api/states` appears to succeed but
does not persist. Fix: `kubectl -n terraviz rollout restart deployment/terraviz`
(the checkpointed DB on the volume is consistent and the 15-minute sync
re-ingests all states). For backups or direct SQLite edits always scale
`terraviz` to 0 first, or copy the files out and inspect the copy.

Open `https://terraviz.k3s-lab.local/` and sign in through Authentik
(`labops-sso-admins`). TerraViz is read-only for plans/applies; use `oxid` on
`cloud-worker` to change infrastructure.

## Stategraph Enterprise switch

When a licence key is available, save it outside Git (for example
`C:\Users\ondre\Documents\K3sLab\secrets\stategraph-license.key`), create the
Kubernetes Secret `stategraph-license` with key `license-key`, set
`stategraph.edition: enterprise` and
`stategraph.license.existingSecret: stategraph-license` in
`clusters/k3s-lab/stategraph/helmrelease.yaml`, and reconcile. The OSS server
and this Oxid/TerraViz track can then be replaced by the native `stategraph`
IaDB CLI.

## oxid PostgreSQL backend

oxid 0.9.0 can store state in PostgreSQL instead of per-directory SQLite files, which gives one central state database, real SQL across workspaces and CNPG backups. Set up on 2026-12-22; verified with `init`, `apply`, `plan`, `query`, `blast-radius`, `drift` and workspace isolation.

- Database/role: `clusters/k3s-lab/postgres-lab/oxid-db.yaml` creates the `oxid_lab` role and `oxid_lab` database on `pg-ha-lab`; the password is SOPS secret `clusters/k3s-lab/secrets/postgres-lab-oxid-db-auth.sops.yaml`.
- One-time database setup (repeat after recreating the database):
  - `CREATE EXTENSION pgcrypto WITH SCHEMA public` in `oxid_lab` (oxid encrypts sensitive outputs with pgcrypto).
  - `ALTER ROLE oxid_lab CREATEROLE;` (so `oxid state setup-query-role` can create the read-only query role).
  - `GRANT CONNECT ON DATABASE oxid_lab TO oxid_query_oxid_lab_public;` after `setup-query-role`.
- `cloud-worker` connects through the `pg-ha-lab-rw` ClusterIP (`10.43.24.199:5432`; the host cannot resolve `*.svc.cluster.local`). Credentials live in `/root/.oxid-env` (mode 0600) and are sourced explicitly only for PostgreSQL-backed workspaces: `OXID_DATABASE_URL` for `oxid_lab`, `OXID_QUERY_DATABASE_URL` for the read-only query role created with `OXID_QUERY_ROLE_PASSWORD=... oxid state setup-query-role`. Do not source it from `/root/.bashrc`: the exported `OXID_DATABASE_URL` would switch every `/root/oxid-lab` SQLite workspace to the PostgreSQL backend. `sslmode=disable` is used because ClusterIP traffic stays inside the lab network; oxid warns about this.
- Usage: `. /root/.oxid-env && cd <dir> && oxid init && oxid apply`. oxid prints `Using PostgreSQL backend` and creates its tables (`resources`, `runs`, `resource_history`, `resource_locks`, `workspaces`, ...) on first contact. `oxid query "SELECT ..."` runs as the read-only role.
- **Workspace isolation pitfall:** workspaces are selected by name, not by directory. Two directories sharing one database and the `default` workspace share state — an apply in the second directory destroyed the first directory's resources during testing. Give each directory its own workspace (`oxid workspace new <name> && oxid workspace select <name>`) or its own database. Verified: `default` and `pgsecond` kept separate resource sets in one database.
- Demo workspace: `/root/oxid-lab-pg/demo` on `cloud-worker` (workspace `default`). The SQLite labs under `/root/oxid-lab` are unchanged.
- Check: `kubectl -n postgres-lab get databaserole,database | grep oxid`; `oxid query "SELECT w.name, COUNT(*) FROM resources r JOIN workspaces w ON r.workspace_id = w.id GROUP BY w.name;"` from the demo directory.
