"""Create a NoCloud seed ISO for the lab backup VM running Garage.

The VM is plain CentOS Stream 10 with Garage on port 3900 (S3 API) and
garage-webui on port 3909. It does not
join the cluster: its job is to keep the database backups outside the cluster
that they protect. MinIO was the first choice, but the community project is
archived and its binaries are no longer published, so this uses Garage instead.
TLS is left to the lab CA later; inside 192.168.93.0/24 Garage speaks plain HTTP.
"""

import argparse
import io
import ipaddress
import json
import re
from pathlib import Path

from pycdlib import PyCdlib


def yaml_block(text: str, indent: int) -> str:
    pad = " " * indent
    return "\n".join(pad + line if line else pad.rstrip() for line in text.splitlines())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--ip", required=True, help="static address in CIDR form, e.g. 192.168.93.20/24")
    parser.add_argument("--mac", required=True, help="MAC address of the VM network adapter")
    parser.add_argument("--interface", default="ens160")
    parser.add_argument("--gateway", default="192.168.93.2")
    parser.add_argument("--dns", default="192.168.93.2")
    parser.add_argument("--ssh-public-key", required=True, type=Path)
    parser.add_argument("--garage-version", default="v2.6.0")
    parser.add_argument("--zone", default="dc1")
    parser.add_argument("--capacity", default="20G")
    parser.add_argument("--bucket", default="cnpg-backups")
    parser.add_argument("--key-name", default="cnpg")
    parser.add_argument("--webui-version", default="1.1.0")
    parser.add_argument(
        "--webui-sha256",
        default="180b5946957928f6cef1683c484a69d3b6c4f0ec00e132402863fc8ff824e746",
        help="SHA-256 of garage-webui-v<version>-linux-amd64 from the GitHub release",
    )
    args = parser.parse_args()

    if not re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", args.mac.lower()):
        parser.error("mac must look like 00:50:56:00:00:01")
    if not re.fullmatch(r"[a-z][a-z0-9]{1,14}", args.interface):
        parser.error("interface must be a Linux interface name")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", args.garage_version):
        parser.error("garage-version must look like v2.6.0")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.webui_version):
        parser.error("webui-version must look like 1.1.0")
    if not re.fullmatch(r"[0-9a-f]{64}", args.webui_sha256):
        parser.error("webui-sha256 must be 64 lowercase hex characters")
    interface = ipaddress.ip_interface(args.ip)
    if interface.network.prefixlen == 32:
        parser.error("ip must include a prefix length")
    for value in (args.gateway, args.dns):
        ipaddress.ip_address(value)

    public_key = args.ssh_public_key.read_text(encoding="ascii").strip()
    if not public_key.startswith(("ssh-ed25519 ", "ssh-rsa ", "ecdsa-sha2-")):
        parser.error("ssh-public-key does not contain a supported public key")

    node_ip = str(interface.ip)
    garage_url = f"https://garagehq.deuxfleurs.fr/_releases/{args.garage_version}/x86_64-unknown-linux-musl/garage"
    webui_url = (
        f"https://github.com/khairul169/garage-webui/releases/download/{args.webui_version}/"
        f"garage-webui-v{args.webui_version}-linux-amd64"
    )

    install_script = f"""#!/bin/bash
set -euxo pipefail
cd /root
ip -4 -o addr show | grep -q " inet {node_ip}/"
for unit in firewalld.service nm-cloud-setup.service nm-cloud-setup.timer; do
  if systemctl list-unit-files "$unit" >/dev/null 2>&1; then systemctl disable --now "$unit" || true; fi
done
systemctl enable vmtoolsd.service
# The kdump reservation would take memory from a small VM.
if [ -f /etc/kdump.conf ]; then sed -i 's/^auto_reset_crashkernel .*/auto_reset_crashkernel no/' /etc/kdump.conf; fi
systemctl disable kdump.service 2>/dev/null || true
grubby --update-kernel=ALL --remove-args=crashkernel
curl -fsSL --retry 5 -o /usr/local/bin/garage {garage_url}
chmod 0755 /usr/local/bin/garage
/usr/local/bin/garage --version > /var/lib/lab-backup-garage-version
id garage >/dev/null 2>&1 || useradd --system --home-dir /var/lib/garage --shell /sbin/nologin garage
install -d -o garage -g garage -m 0750 /var/lib/garage/meta /var/lib/garage/data
semanage fcontext -a -t var_lib_t "/var/lib/garage(/.*)?" || semanage fcontext -m -t var_lib_t "/var/lib/garage(/.*)?"
restorecon -Rv /var/lib/garage >/dev/null
install -d -m 0755 /etc/garage
RPC_SECRET=$(openssl rand -hex 32)
ADMIN_TOKEN=$(openssl rand -hex 24)
cat > /etc/garage/garage.toml <<EOF
metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "sqlite"
replication_factor = 1
rpc_bind_addr = "0.0.0.0:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "$RPC_SECRET"

[s3_api]
s3_region = "garage"
api_bind_addr = "0.0.0.0:3900"
root_domain = ".s3.lab"

[admin]
api_bind_addr = "127.0.0.1:3903"
admin_token = "$ADMIN_TOKEN"
EOF
# The service runs as the garage user, so the file must be readable by its group.
chown root:garage /etc/garage/garage.toml
chmod 0640 /etc/garage/garage.toml
cat > /etc/systemd/system/garage.service <<EOF
[Unit]
Description=Garage S3 object store
After=network-online.target
Wants=network-online.target

[Service]
User=garage
Group=garage
ExecStart=/usr/local/bin/garage -c /etc/garage/garage.toml server
Restart=always
RestartSec=5
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now garage.service
G="/usr/local/bin/garage -c /etc/garage/garage.toml"
for i in $(seq 1 30); do
  if $G status >/dev/null 2>&1; then break; fi
  sleep 2
done
$G status
NODE_ID=$($G status | awk '/^[0-9a-f]{{16}}/ {{print $1; exit}}')
test -n "$NODE_ID"
$G layout assign -z {args.zone} -c {args.capacity} "$NODE_ID"
$G layout apply --version 1
$G key create {args.key_name}
$G bucket create {args.bucket}
$G bucket allow --read --write --owner {args.bucket} --key {args.key_name}
KEY_ID=$($G key info {args.key_name} --show-secret | awk '/Key ID:/ {{print $3}}')
SECRET=$($G key info {args.key_name} --show-secret | awk '/Secret key:/ {{print $3}}')
test -n "$KEY_ID"
test -n "$SECRET"
cat > /root/garage-s3.txt <<EOF
endpoint=http://{node_ip}:3900
region=garage
bucket={args.bucket}
access_key=$KEY_ID
secret_key=$SECRET
EOF
chmod 0600 /root/garage-s3.txt
curl -fsS -o /dev/null --aws-sigv4 "aws:amz:garage:s3" --user "$KEY_ID:$SECRET" "http://127.0.0.1:3900/{args.bucket}/"
# garage-webui (third party, archived upstream in 2026-11) reads the admin token and endpoints from
# garage.toml, so it runs as the garage user. Downloads are served through it, not straight from S3.
curl -fsSL --retry 5 -o /tmp/garage-webui {webui_url}
echo "{args.webui_sha256}  /tmp/garage-webui" | sha256sum -c -
# install replaces the file instead of writing into it, which also works while the old binary runs.
install -Z -m 0755 /tmp/garage-webui /usr/local/bin/garage-webui
rm -f /tmp/garage-webui
# Keep the generated password out of the set -x trace (cloud-init log and serial console).
set +x
WEBUI_PASSWORD=$(openssl rand -hex 12)
htpasswd -nbBC 10 admin "$WEBUI_PASSWORD" | sed -n '1s/^/AUTH_USER_PASS=/p' > /etc/garage/webui.env
cat > /root/garage-webui.txt <<EOF
url=http://{node_ip}:3909
username=admin
password=$WEBUI_PASSWORD
EOF
set -x
chmod 0600 /etc/garage/webui.env /root/garage-webui.txt
# htpasswd -n ends with an empty line; a second, empty AUTH_USER_PASS would switch the login off.
test "$(wc -l < /etc/garage/webui.env)" -eq 1
grep -q '^AUTH_USER_PASS=admin:\\$2y\\$' /etc/garage/webui.env
cat > /etc/systemd/system/garage-webui.service <<EOF
[Unit]
Description=Garage web UI
After=garage.service
Wants=garage.service

[Service]
User=garage
Group=garage
Environment=CONFIG_PATH=/etc/garage/garage.toml
Environment=PORT=3909
EnvironmentFile=/etc/garage/webui.env
ExecStart=/usr/local/bin/garage-webui
Restart=always
RestartSec=5
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable garage-webui.service
# restart, not start: a rerun writes a new password hash that a running process would not see.
systemctl restart garage-webui.service
for i in $(seq 1 15); do
  if curl -fsS -o /dev/null http://127.0.0.1:3909/; then break; fi
  sleep 2
done
# Without a session every API call must be refused; after the login the bucket list comes from the admin API.
test "$(curl -s -o /dev/null -w '%{{http_code}}' http://127.0.0.1:3909/api/buckets)" = 401
COOKIES=$(mktemp)
set +x
curl -fsS -c "$COOKIES" -H 'Content-Type: application/json' \\
  -d '{{"username":"admin","password":"'"$WEBUI_PASSWORD"'"}}' http://127.0.0.1:3909/api/auth/login >/dev/null
set -x
curl -fsS -b "$COOKIES" http://127.0.0.1:3909/api/buckets | grep -q '"{args.bucket}"'
rm -f "$COOKIES"
touch /var/lib/lab-backup-provisioned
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
  - open-vm-tools
  - policycoreutils-python-utils
  - httpd-tools
write_files:
  - path: /usr/local/sbin/lab-garage-install.sh
    owner: root:root
    permissions: "0700"
    content: |
{yaml_block(install_script, 6)}
runcmd:
  - [/usr/local/sbin/lab-garage-install.sh]
power_state:
  mode: reboot
  delay: now
  message: Rebooting into the updated kernel
  condition: test -f /var/lib/lab-backup-provisioned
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
        iso.add_fp(handle, len(contents), iso_path=f"/{iso_path}", joliet_path=joliet_path)
    iso.write(str(args.output))
    iso.close()


if __name__ == "__main__":
    main()