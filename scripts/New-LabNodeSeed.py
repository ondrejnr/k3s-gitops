"""Create a NoCloud seed ISO for a CentOS Stream 10 K3s lab node."""

import argparse
import io
import ipaddress
import json
import re
from pathlib import Path

from pycdlib import PyCdlib

K3S_SELINUX_URL = (
    "https://github.com/k3s-io/k3s-selinux/releases/download/"
    "v1.7.testing.5/k3s-selinux-1.7-5.el10.noarch.rpm"
)
K3S_SELINUX_SHA256 = "f68d26f90484e659e17ef2e20c8a75fd2ed49f250efc3291e51892e056434fdb"


def yaml_block(text: str, indent: int) -> str:
    prefix = " " * indent
    return "\n".join(prefix + line if line else "" for line in text.splitlines())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--role", required=True, choices=["server", "agent"])
    parser.add_argument("--ip", required=True, help="static address in CIDR form, e.g. 192.168.93.10/24")
    parser.add_argument("--mac", required=True, help="MAC address of the VM network adapter")
    parser.add_argument("--interface", default="ens160", help="guest NIC name; vmxnet3 in PCI slot 160 is ens160")
    parser.add_argument("--gateway", default="192.168.93.2")
    parser.add_argument("--dns", default="192.168.93.2")
    parser.add_argument("--server-ip", default="192.168.93.10")
    parser.add_argument("--ssh-public-key", required=True, type=Path)
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--k3s-version", required=True)
    args = parser.parse_args()

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", args.hostname):
        parser.error("hostname must be a DNS label")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+\+k3s[0-9]+", args.k3s_version):
        parser.error("k3s-version must be a pinned K3s release")
    if not re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", args.mac.lower()):
        parser.error("mac must look like 00:50:56:00:00:01")
    if not re.fullmatch(r"[a-z][a-z0-9]{1,14}", args.interface):
        parser.error("interface must be a Linux interface name")
    interface = ipaddress.ip_interface(args.ip)
    if interface.network.prefixlen == 32:
        parser.error("ip must include a prefix length")
    for value in (args.gateway, args.dns, args.server_ip):
        ipaddress.ip_address(value)

    public_key = args.ssh_public_key.read_text(encoding="ascii").strip()
    if not public_key.startswith(("ssh-ed25519 ", "ssh-rsa ", "ecdsa-sha2-")):
        parser.error("ssh-public-key does not contain a supported public key")
    token = args.token_file.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{32,}", token):
        parser.error("token-file must contain at least 32 alphanumeric characters")

    node_ip = str(interface.ip)
    k3s_config = {
        "node-name": args.hostname,
        "node-ip": node_ip,
        "token": token,
        "selinux": True,
    }
    if args.role == "server":
        k3s_config["tls-san"] = [args.server_ip]
        # Expire Kubernetes events after 10 minutes so Headlamp's Events page
        # does not fill with stale entries (clusters/k3s-lab/event-pruner.yaml
        # prunes them as well, because the apiserver TTL garbage collector does
        # not run reliably with the kine/SQLite datastore).
        k3s_config["kube-apiserver-arg"] = ['"event-ttl=10m"']
    else:
        k3s_config["server"] = f"https://{args.server_ip}:6443"
    config_yaml = "".join(f"{key}: {json.dumps(value)}\n" for key, value in k3s_config.items())

    install_exec = "INSTALL_K3S_EXEC=agent " if args.role == "agent" else ""
    install_script = f"""#!/bin/bash
set -euxo pipefail
cd /root
ip -4 -o addr show | grep -q " inet {node_ip}/"
curl -fsSL --retry 5 -o k3s-selinux.rpm {K3S_SELINUX_URL}
echo "{K3S_SELINUX_SHA256}  k3s-selinux.rpm" | sha256sum -c -
dnf -y install ./k3s-selinux.rpm
rm -f k3s-selinux.rpm
for unit in firewalld.service nm-cloud-setup.service nm-cloud-setup.timer; do
  if systemctl list-unit-files "$unit" >/dev/null 2>&1; then systemctl disable --now "$unit" || true; fi
done
systemctl enable vmtoolsd.service
# The kdump reservation would take 256 MiB from VMs with 2 GiB or more RAM.
if [ -f /etc/kdump.conf ]; then sed -i 's/^auto_reset_crashkernel .*/auto_reset_crashkernel no/' /etc/kdump.conf; fi
systemctl disable kdump.service 2>/dev/null || true
grubby --update-kernel=ALL --remove-args=crashkernel
curl -fsSL --retry 5 -o k3s-install.sh https://raw.githubusercontent.com/k3s-io/k3s/{args.k3s_version.replace('+', '%2B')}/install.sh
{install_exec}INSTALL_K3S_VERSION={args.k3s_version} INSTALL_K3S_SKIP_SELINUX_RPM=true INSTALL_K3S_SKIP_START=true sh k3s-install.sh
rm -f k3s-install.sh
# The installer skips relabeling when it does not install the SELinux RPM, and cloud-init leaves cloud_init_tmp_t.
restorecon -Fv /usr/local/bin/k3s
ls -Z /usr/local/bin/k3s | grep -q container_runtime_exec_t
find "/lib/modules/$(grubby --default-kernel | sed 's|^/boot/vmlinuz-||')" -name 'br_netfilter.ko*' | grep -q .
touch /var/lib/k3s-lab-provisioned
"""

    metadata = f"instance-id: {args.hostname}-el10\nlocal-hostname: {args.hostname}\n"
    network_config = f"""version: 2
ethernets:
  {args.interface}:
    match:
      macaddress: "{args.mac.lower()}"
    set-name: {args.interface}
    dhcp4: false
    dhcp6: false
    addresses:
      - {interface.with_prefixlen}
    routes:
      # cloud-init 24.4 on EL10 rejects the "default" alias.
      - to: 0.0.0.0/0
        via: {args.gateway}
    nameservers:
      addresses:
        - {args.dns}
"""
    user_data = f"""#cloud-config
hostname: {args.hostname}
manage_etc_hosts: true
ssh_pwauth: false
disable_root: true
users:
  - name: kubeadmin
    gecos: K3s Lab Administrator
    groups: [wheel]
    shell: /bin/bash
    lock_passwd: true
    sudo: ALL=(ALL) NOPASSWD:ALL
    ssh_authorized_keys:
      - {json.dumps(public_key)}
package_update: true
package_upgrade: true
packages:
  - container-selinux
  - kernel-modules
  # EL10 ships br_netfilter in kernel-modules-extra.
  - kernel-modules-extra
  - open-vm-tools
  - policycoreutils-python-utils
write_files:
  - path: /etc/rancher/k3s/config.yaml
    owner: root:root
    permissions: "0600"
    content: |
{yaml_block(config_yaml, 6)}
  - path: /usr/local/sbin/k3s-lab-install.sh
    owner: root:root
    permissions: "0700"
    content: |
{yaml_block(install_script, 6)}
runcmd:
  - [/usr/local/sbin/k3s-lab-install.sh]
power_state:
  mode: reboot
  delay: now
  message: Rebooting into the updated kernel before K3s starts
  condition: test -f /var/lib/k3s-lab-provisioned
"""

    files = {
        "USER_DATA.;1": ("/user-data", user_data.encode("utf-8")),
        "META_DATA.;1": ("/meta-data", metadata.encode("utf-8")),
        "NETWORK_CONFIG.;1": ("/network-config", network_config.encode("utf-8")),
    }
    iso = PyCdlib()
    iso.new(interchange_level=3, joliet=3, vol_ident="CIDATA")
    handles = []
    for iso_path, (joliet_path, contents) in files.items():
        handle = io.BytesIO(contents)
        handles.append(handle)
        iso.add_fp(
            handle,
            len(contents),
            iso_path=f"/{iso_path}",
            joliet_path=joliet_path,
        )
    try:
        iso.write(str(args.output))
    finally:
        iso.close()
        for handle in handles:
            handle.close()


if __name__ == "__main__":
    main()
