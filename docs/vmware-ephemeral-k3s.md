# Ephemeral VMware K3s Smoke Test

This workflow creates one isolated Ubuntu VM from the clean cloud image, installs a pinned K3s release, checks that its node is Ready and the API `/readyz` endpoint responds, installs Flux, reconciles the isolated `clusters/ephemeral` overlay from Gitea, checks the Nginx endpoint, then stops the VM and deletes its temporary files. It does not modify the three long-running lab VMs or the production GitOps cluster.

## Prerequisites

- VMware Workstation with `vmrun.exe` and `vmware-vdiskmanager.exe` in the default installation directory.
- The clean Ubuntu cloud disk at `%USERPROFILE%\Documents\K3sLab\noble-server-cloudimg-amd64.vmdk`.
- Python 3 and `pycdlib` (`python -m pip install --user pycdlib`).
- Enough free host memory for the VM plus 1 GiB headroom. If memory is below that threshold, the script checks it every 10 seconds for up to `-MemoryWaitMinutes` (default 10, limited by the job timeout), then stops before it creates a VM.

## Run Locally

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Invoke-EphemeralK3s.ps1 -RunId local-smoke
```

The execution-policy bypass applies only to that PowerShell process. On success or failure, the VM is stopped and temporary files are removed. `-KeepOnFailure` retains the isolated VM files, including its temporary private SSH key, for manual diagnosis; remove that directory after debugging.

Every run except `-CleanupOnly` also writes its log to `%LOCALAPPDATA%\k3s-ephemeral\logs\k3s-ci-<RunId>.log` on the host and keeps the newest 20 files. Gitea job logs require a sign-in, so this copy lets you read failures directly on the runner PC. Use `-LogDirectory` to choose another folder. The log contains the same text as the job log; the script never prints the test passwords or the Gitea token.

## Gitea Workflow

The `vmware` workflow (`.gitea/workflows/vmware.yml`) runs on a runner with the label `vmware-workstation`. It must be a Gitea `act_runner` in host mode, installed on the same Windows PC as VMware Workstation and the cloud image, and registered only for this repository. No such runner is installed yet, so a started job waits in the queue until you add one. The runner has VM-management access on the PC, and Gitea gives any workflow that asks for its label to it, including workflows changed in a pull request branch. Register it only if everyone who can push branches to this repository is trusted. The workflow itself runs only on `main`.

In `-TestFlux` mode, the job passes its short-lived job token in `GITEA_TOKEN` to authenticate Flux to this repository over HTTPS (`https://192.168.93.10/git/...`, with the lab CA). The token is streamed over SSH stdin into the Secret `ephemeral-git-auth` inside the disposable cluster; it is not placed in process arguments, files, artifacts, or logs. The cluster and Secret are deleted when the job exits.

The workflow passes its timeout (50 minutes) to the script as `-JobTimeoutMinutes`. All waits and remote commands stop 5 minutes before that limit, so the script still has time to print diagnostics and remove the VM. The last step runs with `if: always()` and calls the script with `-CleanupOnly`, so the VM is also removed when the test fails or the run is canceled.

The default test applies only the dedicated Nginx smoke overlay. It does not install production applications or data services.

## Semaphore Stack Test

Start the workflow by hand (Actions → `vmware` → Run workflow) and choose `semaphore` to run the script with `-TestFlux -TestSemaphore`. After the Nginx smoke test passes, Flux reconciles a safe subset of the real GitOps configuration from `main`:

- `ephemeral-cnpg-operator` applies the production CloudNativePG operator manifests from `clusters/k3s-lab/cnpg-operator`.
- `ephemeral-postgres-lab` applies `clusters/ephemeral/postgres-lab`, which reuses the production PostgreSQL manifests with one instance instead of three. Flux waits for the CNPG `Cluster` to be Ready and for the `semaphore` role and database to be applied.
- `ephemeral-semaphore` applies `clusters/ephemeral/semaphore`, which reuses the production Semaphore manifest without its Ingress.

Before Flux reconciles the stack, the script generates new random database, admin and encryption values and streams them over SSH stdin into Secrets in the disposable cluster. Production Secrets, PVCs and data are never read or copied. The test then checks the Semaphore rollout, `/ansible/api/ping`, admin login with the generated password, and the Semaphore database state (migrations present, exactly one admin, a login session, and database owner `semaphore`). On failure, it prints cluster diagnostics before the VM is removed.

The Semaphore test uses 2 vCPUs and 2048 MB RAM by default, so the host needs at least 3072 MB free memory. Use `-MemoryMB` to give the VM more memory when the host has spare capacity. Run it locally with:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Invoke-EphemeralK3s.ps1 -RunId local-semaphore -TestFlux -TestSemaphore
```

`-TestFlux` needs `GITEA_TOKEN`, so local runs require a Gitea token with repository read access in that variable (`$env:GITEA_TOKEN`); delete the token afterwards. The runner's own job timeout must be at least 50 minutes.

To start the Semaphore test without a manual run, merge a pull request with a merge commit whose message contains `[run-vmware-semaphore]`. Gitea's default merge commit message includes the pull request title, so putting the marker in the title is enough; squash merges must keep it in the message. Only users who can merge to `main` can trigger it. A push to `main` without the marker does not start a VM: the small `gate` job on the cluster runner checks the condition and is skipped, so Gitea also skips the VMware job instead of leaving it queued for a runner.

## Host Memory Budget

The lab PC has 16 GB RAM (15.7 GB usable). Linux page cache eventually fills all memory assigned to the long-running VMs, so budget with their configured sizes, not their current usage. They are sized so that the Semaphore test still fits with VS Code and a browser open:

| VM | RAM |
|---|---|
| `k3s-cp` | 10240 MB |

The cluster runs on this single VM; the former workers `k3s-w1` (2048 MB) and `k3s-w2` (2560 MB) were removed in December 2026. The measurement below was taken with the earlier sizing (2304, 1280 and 1280 MB, 4.8 GB in total); the current 10 GB leaves about 5 GB less for the host, so the temporary VM only fits while `k3s-cp` is shut down. With full guest caches and VS Code (about 2 GB) and Chrome (about 1 GB) open, the host still had about 3.6 GB available, above the 3072 MB threshold. Each VM kept about 0.5-0.75 GB of available memory. Check the value the script uses before a run:

```powershell
[math]::Floor((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
```

A second browser needs about 1 GB more. With Chrome and Edge both open, the host dropped to about 2.1 GB and the check stopped the job. Browser memory also changes quickly: with only Edge open, a job start once saw 2.9 GB while the host had 3.8 GB available seconds before and after. The script therefore waits up to 10 minutes for enough memory instead of failing on one reading. Keep only one browser open during the test, and close more applications if you give the long-running VMs more RAM. If memory stays low for the whole wait, the job stops before it creates a VM; free memory and retry the job.
