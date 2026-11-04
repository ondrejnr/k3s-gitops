# Ephemeral VMware K3s Smoke Test

This workflow creates one isolated Ubuntu VM from the clean cloud image, installs a pinned K3s release, checks that its node is Ready and the API `/readyz` endpoint responds, installs Flux, reconciles the isolated `clusters/ephemeral` overlay from GitLab, checks the Nginx endpoint, then stops the VM and deletes its temporary files. It does not modify the three long-running lab VMs or the production GitOps cluster.

## Prerequisites

- VMware Workstation with `vmrun.exe` and `vmware-vdiskmanager.exe` in the default installation directory.
- The clean Ubuntu cloud disk at `%USERPROFILE%\Documents\K3sLab\noble-server-cloudimg-amd64.vmdk`.
- Python 3 and `pycdlib` (`python -m pip install --user pycdlib`).
- Enough free host memory for the VM plus 1 GiB headroom. The script refuses to start below that threshold.

## Run Locally

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Invoke-EphemeralK3s.ps1 -RunId local-smoke
```

The execution-policy bypass applies only to that PowerShell process. On success or failure, the VM is stopped and temporary files are removed. `-KeepOnFailure` retains the isolated VM files, including its temporary private SSH key, for manual diagnosis; remove that directory after debugging.

## GitLab Job

The optional `vmware-k3s-smoke` job is manual and uses the `vmware-workstation` runner tag. It must run on a self-hosted Windows Shell runner installed on the same PC as VMware Workstation and the cloud image. Lock the runner to this project and mark it protected: it has VM-management access and the job is intentionally available only on protected `main`, not on merge-request branches. The job is allowed to be skipped, so ordinary GitLab CI pipelines do not depend on this runner.

In `-TestFlux` mode, the job uses its short-lived `CI_JOB_TOKEN` to authenticate Flux to this repository over HTTPS. The token is streamed over SSH stdin into a Secret inside the disposable cluster; it is not placed in process arguments, files, artifacts, or logs. The cluster and Secret are deleted when the job exits.

In GitLab, the script reads the effective job timeout from `CI_JOB_TIMEOUT`, which already includes the runner's maximum timeout. All waits and remote commands stop 5 minutes before that limit, so the script still has time to print diagnostics and remove the VM. If a job is canceled, `after_script` runs the script with `-CleanupOnly` to stop and delete that job's VM.

The default test applies only the dedicated Nginx smoke overlay. It does not install production applications or data services.

## Semaphore Stack Test

The optional `vmware-k3s-semaphore` job runs the script with `-TestFlux -TestSemaphore`. After the Nginx smoke test passes, Flux reconciles a safe subset of the real GitOps configuration from `main`:

- `ephemeral-cnpg-operator` applies the production CloudNativePG operator manifests from `clusters/k3s-lab/cnpg-operator`.
- `ephemeral-postgres-lab` applies `clusters/ephemeral/postgres-lab`, which reuses the production PostgreSQL manifests with one instance instead of three. Flux waits for the CNPG `Cluster` to be Ready and for the `semaphore` role and database to be applied.
- `ephemeral-semaphore` applies `clusters/ephemeral/semaphore`, which reuses the production Semaphore manifest without its Ingress.

Before Flux reconciles the stack, the script generates new random database, admin and encryption values and streams them over SSH stdin into Secrets in the disposable cluster. Production Secrets, PVCs and data are never read or copied. The test then checks the Semaphore rollout, `/ansible/api/ping`, admin login with the generated password, and the Semaphore database state (migrations present, exactly one admin, a login session, and database owner `semaphore`). On failure, it prints cluster diagnostics before the VM is removed.

The Semaphore test uses 2 vCPUs and 2048 MB RAM by default, so the host needs at least 3072 MB free memory. Use `-MemoryMB` to give the VM more memory when the host has spare capacity. Run it locally with:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Invoke-EphemeralK3s.ps1 -RunId local-semaphore -TestFlux -TestSemaphore
```

`-TestFlux` needs `CI_JOB_TOKEN`, so local runs require a short-lived GitLab token with repository read access in that variable. The GitLab job timeout is 50 minutes, but the runner's maximum job timeout setting also limits it. Set the runner limit to at least 3600 seconds before running this job. Both VMware jobs are non-interruptible, so a newer pipeline cannot kill a running job before it removes its VM.

To start the Semaphore test without clicking Play, merge a merge request whose title contains `[run-vmware-semaphore]`. GitLab's default merge commit message includes the merge request title, so the push pipeline on `main` starts the job automatically. Squash or custom merge commit messages must keep that marker. Only users who can merge or push to `main` can trigger it, the same users who can press Play. When triggered this way, a failed test fails the pipeline. Without the marker, the job stays manual.