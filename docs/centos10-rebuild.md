# CentOS Stream 10 Lab Nodes

The lab cluster runs on a single VMware Workstation VM, `k3s-cp` (10 GB RAM since December 2026, 4 vCPU; see [runbooks.md](runbooks.md#nodes)). The agent rows below are only needed to add workers again. Each VM runs CentOS Stream 10 with SELinux enforcing and K3s `v1.37.3+k3s1`. Apart from database contents, everything the cluster needs is in Git or in the off-Git secrets folder. To rebuild the cluster, delete the VMs, create new ones with the scripts below, and let Flux install everything from `clusters/k3s-lab`. Databases are not backed up by this process; the CloudNativePG cluster starts empty. Gitea is the exception: restore it from its own backup (see [gitea.md](gitea.md#disaster-recovery)).

| Node | Role | IP | MAC | RAM | vCPU |
| --- | --- | --- | --- | --- | --- |
| `k3s-cp` | server | 192.168.93.10 | 00:50:56:23:93:10 | 2304 MB | 2 |
| `k3s-w1` | agent | 192.168.93.11 | 00:50:56:23:93:11 | 1280 MB | 2 |
| `k3s-w2` | agent | 192.168.93.12 | 00:50:56:23:93:12 | 1280 MB | 2 |

The VMs live in `%USERPROFILE%\Documents\K3sLab\el10\<name>\`. To show them in the Workstation library, open each `.vmx` with **File > Open**. The serial console of every VM is written to `console.log` in its folder. That log shows cloud-init and the install script, so check it first when a node does not come up.

## What a Node Gets

`scripts\New-LabNode.ps1` clones the base disk, writes a NoCloud seed ISO with `scripts\New-LabNodeSeed.py`, creates the VMX (EFI, NVMe disk, vmxnet3 NIC with a fixed MAC on the NAT network), and starts the VM. cloud-init then does the following:

- Sets a static address on `ens160` and creates the `kubeadmin` user with the `k3s-admin` SSH key and passwordless sudo.
- Upgrades all packages. Installs `container-selinux`, `kernel-modules-extra` (EL10 ships `br_netfilter` there), `open-vm-tools`, and the pinned `k3s-selinux` 1.7 testing RPM for EL10, which is checked against its SHA256.
- Disables firewalld and kdump, and removes the `crashkernel` reservation, which would take 256 MiB from VMs with 2 GiB or more RAM.
- Installs K3s with the pinned install script and `selinux: true`, relabels `/usr/local/bin/k3s` to `container_runtime_exec_t`, and reboots. K3s starts after the reboot.

When K3s runs, `New-LabNode.ps1` calls `scripts\Remove-LabNodeSeed.ps1`. The seed ISO contains the K3s token in plain text, so the script disables cloud-init, shuts the VM down, removes the CD-ROM from the VMX, deletes the ISO, and boots the node again. Use `-KeepSeed` only for debugging.

## Prepare the Base Image

You need this once per CentOS image. The scripts need Python with `pycdlib` (`pip install pycdlib`) and VMware Workstation.

1. Download `CentOS-Stream-GenericCloud-10-<date>.x86_64.qcow2` and `CHECKSUM` from <https://cloud.centos.org/centos/10-stream/x86_64/images/> into `%USERPROFILE%\Documents\K3sLab\el10\images\` and check the SHA256.
2. Convert the image to a raw disk:

   ```powershell
   cd $env:USERPROFILE\Documents\K3sLab\el10\images
   python <repo>\scripts\Convert-Qcow2ToRaw.py CentOS-Stream-GenericCloud-10-<date>.x86_64.qcow2 centos10-base-flat.vmdk
   ```

3. Describe the raw file as a flat VMDK, then convert it to the sparse base disk that `New-LabNode.ps1` clones:

   ```powershell
   $sectors = (Get-Item centos10-base-flat.vmdk).Length / 512
   @(
       '# Disk DescriptorFile', 'version=1', 'CID=fffffffe', 'parentCID=ffffffff', 'createType="monolithicFlat"', '',
       "RW $sectors FLAT `"centos10-base-flat.vmdk`" 0", '', 'ddb.adapterType = "lsilogic"', 'ddb.virtualHWVersion = "20"'
   ) | Set-Content -Encoding ascii centos10-flat-descriptor.vmdk
   & 'C:\Program Files\VMware\VMware Workstation\vmware-vdiskmanager.exe' -r centos10-flat-descriptor.vmdk -t 0 centos10-base.vmdk
   Remove-Item centos10-base-flat.vmdk, centos10-flat-descriptor.vmdk
   ```

## Rebuild the Cluster

1. Shut down and remove the old VMs, so that 192.168.93.10–12 do not answer ping.
2. Create the nodes one after another. The server creates `secrets\k3s-token` when it does not exist. Each node takes about five minutes.

   ```powershell
   cd <repo>
   powershell -ExecutionPolicy Bypass -File scripts\New-LabNode.ps1 -Name k3s-cp -Role server -IpAddress 192.168.93.10 -MacAddress 00:50:56:23:93:10 -MemoryMB 2304
   powershell -ExecutionPolicy Bypass -File scripts\New-LabNode.ps1 -Name k3s-w1 -Role agent -IpAddress 192.168.93.11 -MacAddress 00:50:56:23:93:11 -MemoryMB 1280
   powershell -ExecutionPolicy Bypass -File scripts\New-LabNode.ps1 -Name k3s-w2 -Role agent -IpAddress 192.168.93.12 -MacAddress 00:50:56:23:93:12 -MemoryMB 1280
   ```

3. Install Flux. The script (`-Source GitLab`, the default) waits for K3s and Traefik, applies `clusters/k3s-lab/flux-system`, reuses the existing `flux-system/flux-system-gitlab` Secret (on a truly fresh cluster decrypt and apply the `flux-system-gitlab` document from `clusters/k3s-lab/secrets/gitlab.sops.yaml` first) and the `sops-age` Secret, and waits until Flux syncs `main` from `gitlab.com/ondrej-group/k3s-gitops`:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\Initialize-LabFlux.ps1
   ```

   Disaster recovery without internal GitLab: `-Source GitHubMirror` bootstraps from the outbound GitHub mirror with the `flux-deploy-key` SSH key in `secrets\flux-deploy-key\`.

   The cluster pulls its images from the in-cluster registry (`192.168.93.10:30500`, `lab-registry`), so pods stay in `ImagePullBackOff` until that registry has the images (build and push them as described in [gitops-delivery.md](gitops-delivery.md)).

4. After about ten minutes, check that the cluster has converged:

   ```bash
   sudo /usr/local/bin/k3s kubectl -n flux-system get kustomizations
   sudo /usr/local/bin/k3s kubectl get clusters.postgresql.cnpg.io -A
   sudo /usr/local/bin/k3s kubectl get pods -A
   sudo ausearch -m avc -ts boot | grep denied
   ```

   Authentik answers at `https://192.168.93.10/auth/`, Semaphore at `https://192.168.93.10/ansible`, and the demo app at `http://192.168.93.10/demo`. The admin passwords are in `secrets\admin-passwords.txt`.

5. Update the client files, because the new nodes have new SSH host keys and the new cluster has a new CA. The scripts use their own `el10\known_hosts`; copy its entries into `%USERPROFILE%\.ssh\known_hosts` and `K3sLab\known_hosts` after removing the old ones with `ssh-keygen -R <ip>`. For a local kubeconfig, copy `/etc/rancher/k3s/k3s.yaml` from `k3s-cp` and replace `127.0.0.1` with `192.168.93.10`.

## Notes

- On CentOS, `sudo` does not search `/usr/local/bin`. Call K3s as `sudo /usr/local/bin/k3s kubectl`.
- cloud-init 24.4 on EL10 rejects `to: default` in network-config routes. The seed uses `to: 0.0.0.0/0`.
- The K3s installer relabels its binary only when it installs the SELinux RPM itself. The lab installs the EL10 testing RPM separately, so the install script runs `restorecon` and fails when the label is wrong.
- On a fresh cluster, pods can start before Flux decrypts their Secrets. They show `ImagePullBackOff` or `FailedMount` for a few minutes and recover on their own; delete the pod to retry at once.
- The CI job in [vmware-ephemeral-k3s.md](vmware-ephemeral-k3s.md) still uses its own Ubuntu image and does not touch these VMs.
- The lab keeps no off-site backups since GCP was retired (2026-12-14); Gitea dumps stay on the lab PC. See [backup-vm.md](backup-vm.md).
