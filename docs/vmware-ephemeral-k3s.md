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

The test applies only the dedicated Nginx smoke overlay. It deliberately does not install production applications, CloudNativePG, WordPress, or other production data services into the ephemeral cluster.