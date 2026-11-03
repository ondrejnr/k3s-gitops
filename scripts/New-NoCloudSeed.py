import argparse
import io
import json
import re
from pathlib import Path

from pycdlib import PyCdlib


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--ssh-public-key", required=True, type=Path)
    parser.add_argument("--k3s-version", required=True)
    args = parser.parse_args()

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", args.hostname):
        parser.error("hostname must be a DNS label")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+\+k3s[0-9]+", args.k3s_version):
        parser.error("k3s-version must be a pinned K3s release")

    public_key = args.ssh_public_key.read_text(encoding="ascii").strip()
    if not public_key.startswith(("ssh-ed25519 ", "ssh-rsa ", "ecdsa-sha2-")):
        parser.error("ssh-public-key does not contain a supported public key")

    metadata = f"instance-id: {args.hostname}\nlocal-hostname: {args.hostname}\n"
    user_data = f"""#cloud-config
hostname: {json.dumps(args.hostname)}
manage_etc_hosts: true
ssh_pwauth: false
users:
  - default
  - name: kubeadmin
    gecos: Ephemeral K3s Administrator
    groups: [sudo]
    shell: /bin/bash
    lock_passwd: true
    sudo: ALL=(ALL) NOPASSWD:ALL
    ssh_authorized_keys:
      - {json.dumps(public_key)}
packages:
  - curl
  - openssh-server
  - open-vm-tools
runcmd:
  - [systemctl, enable, --now, ssh]
  - [systemctl, enable, --now, open-vm-tools]
  - [sh, -c, "curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION={args.k3s_version} sh -s - server"]
"""

    files = {
        "USER_DATA.;1": ("/user-data", user_data.encode("utf-8")),
        "META_DATA.;1": ("/meta-data", metadata.encode("utf-8")),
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