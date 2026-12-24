# Stategraph + Oxid + TerraViz sandbox

This is an isolated learning project for the self-managed GitLab Stategraph
Orchestration, Oxid state/plan/drift, and TerraViz state graph. It contains no
Kubernetes, cloud, VM, or DNS resources. The Terraform providers are `random`,
`terraform_data`, and `local_file`; Oxid's local apply only writes
`oxid-lab/managed.txt` and its private `.oxid/oxid.db`.

## How a change is observed

1. Open a merge request in the dedicated `ondrej-group/stategraph-oxid-lab`
   GitLab project. Stategraph starts a plan-only Orchestration job; Conftest
   rejects random resource names that do not start with `lab-`.
2. Stategraph plans only `stategraph-lab/`. Oxid independently plans and
   manages `oxid-lab/` at `/root/oxid-lab/stategraph-integrated/oxid-lab`.
   Oxid owns its own SQLite state; it never shares a writable state with
   Stategraph. The `stategraph-lab/` tree omits the local-file drift resource,
   so its job cannot write into an ephemeral runner checkout.
3. The Oxid state is exported as a Terraform v4 `.tfstate` and uploaded to
   TerraViz automatically every 15 minutes by `oxid-lab-terraviz-sync.timer`
   on `cloud-worker` (the upload upserts the `stategraph-oxid-lab` entry by
   name). TerraViz is a visual/read-only view, not a plan/apply engine.
4. Oxid's existing n8n drift scanner discovers this workspace automatically.
   A manual edit to `managed.txt` is a safe local drift exercise; `oxid apply`
   restores it.
5. Use `/root/oxid-lab/week2/refactor` for the existing `moved`-block state
   refactor exercise. Its before/after state snapshots are already visible in
   TerraViz.

Initial deployment is ready to inspect: the private GitLab project is
`ondrej-group/stategraph-oxid-lab`. Its Stategraph-managed tree contains three
synthetic resources; the Oxid-managed tree contains those resource types plus
one local file. Oxid's applied four-resource state is in TerraViz. Stategraph
and Oxid keep separate state owners. I tested Stategraph Apply once; it ran
only synthetic resources in the temporary runner workspace, but the next plan
still saw the three resources as absent because that local backend does not
persist across runner jobs. It did not change the cluster or create external
infrastructure. The supported flow here is Stategraph plan-only, Oxid as the
persistent state owner, and TerraViz as the state snapshot viewer.
The current demo MR has a successful Stategraph plan: `3 to add, 0 to change, 0 to
destroy`. These are additions to Stategraph's intentionally empty baseline,
not resources being added to the K3s cluster. Oxid already has its own v1
baseline, so its normal plan is a no-op. For a safe comparison, run
`oxid plan -var=lab_revision=v2`: that proposes updates only to the sandbox's
`terraform_data` and local file. Do not compare the raw counts directly; the
two tools deliberately use independent states.
The current demo MR is !5. Its Stategraph plan succeeded with `3 to add, 0 to
change, 0 to destroy`; these are additions to Stategraph's intentionally empty
backend, not resources being added to the K3s cluster.

The console's stale failed run from an intermediate MR !4 commit (work
manifest `dfcf9d29-a8eb-4b55-93b3-7d3777302135`, run 5359, `tf/init`:
`workspaces not supported`) was dismissed on 2026-12-24 without deleting
history: its row in `orchestration.workflow_step_outputs` of the `stategraph`
Postgres DB has `ignore_errors = true`, which excludes it from the Needs
attention and failed-run counters. Set `ignore_errors = false` on that row to
restore the warning.

## Safety rules

- The configured Stategraph workflow is plan and policy-check only. Do not use
  the Stategraph Apply comment for this project until a persistent Terraform
  backend that supports Stategraph's workspace operations is configured.
  Oxid's manual apply is restricted to the local sandbox file and its isolated
  SQLite state.
- Keep Stategraph and Oxid state separate. Do not import one into the other's
  writable backend or let both tools apply the same state.
- Never commit `.oxid/`, `.tfstate`, plan files, or generated `managed.txt`.
- Do not use the frozen internal `ondrej-group/k3s-gitops` GitLab project.
- The `.gitlab-ci.yml` has a `noop_non_api` job (`.pre` stage) so any
  auto-created non-api pipeline runs a trivial job and completes; without it
  those pipelines stay empty and pending forever (deletion needs Owner, cancel
  is a no-op for job-less pipelines). Keep the rule `$CI_PIPELINE_SOURCE !=
  "api"` so the Stategraph terrateam pipeline is never touched.

## Oxid commands on cloud-worker

```bash
cd /root/oxid-lab/stategraph-integrated/oxid-lab
oxid init
oxid plan --detailed-exitcode
oxid plan -var=lab_revision=v2
oxid blast-radius random_pet.network
oxid state export --out /tmp/stategraph-oxid-lab.tfstate
```

An initial local-only state can be created with `oxid apply`; this creates
random names and `managed.txt`, but no external infrastructure. To try drift,
edit `managed.txt`, run `oxid drift`, then restore it with `oxid apply`. That
apply only recreates the generated sandbox file and updates Oxid's private
SQLite state.

## TerraViz snapshot

`oxid-lab-terraviz-sync.timer` on `cloud-worker` (source in
[`../../scripts/`](../../scripts/), units `oxid-lab-terraviz-sync.service` /
`.timer`) exports this workspace with `oxid state export` and uploads it to
TerraViz through its ClusterIP every 15 minutes, upserting the
`stategraph-oxid-lab` entry (the same timer syncs the other lab workspaces
under their own names). The dashboard graph is therefore current within
15 minutes of any Oxid apply; no manual upload is needed. For an immediate
refresh run `systemctl start oxid-lab-terraviz-sync.service` and check
`/var/log/oxid-lab-terraviz-sync.log`. Existing Oxid network/app states are
also in TerraViz and show the cross-state dependency exercise.

## Watching the workflow

- Stategraph Console: `https://164.5.250.37/` -> Orchestration / Work manifests.
- GitLab sandbox: `https://192.168.93.10/gitlab/ondrej-group/stategraph-oxid-lab`
  -> Merge Requests / Pipelines. The current demo MR is linked from the
  repository's Merge Requests tab.
- The Stategraph plan comment links to the run in the console:
  follow the **Outputs can be viewed in the Stategraph Console** link in the
  MR comment.
- TerraViz: `https://terraviz.k3s-lab.local/` -> select `stategraph-oxid-lab`
  (auto-synced every 15 minutes).
- Drift alerts also arrive in Telegram (n8n workflow `Drift -> GitHub issue +
  Telegram`), once per new drift issue.
- Oxid runs: n8n `Drift -> GitHub issue` execution history, or the Oxid CLI on
  cloud-worker. Stategraph and Oxid results are independent because they have
  separate state owners.
