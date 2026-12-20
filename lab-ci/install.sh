#!/usr/bin/env bash
# Installs the lab-ci poller on a k3s node that has rootful podman (cloud-worker).
# Run as root from a checkout of the repository:
#   GITHUB_TOKEN=<fine-grained PAT with Contents: read, Commit statuses: write> bash lab-ci/install.sh
set -euo pipefail

: "${GITHUB_TOKEN:?set GITHUB_TOKEN to a GitHub PAT with Contents read and Commit statuses write}"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
registry="${LAB_CI_REGISTRY:-192.168.93.10:30500}"

for tool in bash curl tar diff grep git podman python3; do
  command -v "$tool" >/dev/null || { echo "missing required tool: $tool" >&2; exit 1; }
done
if ! command -v unzip >/dev/null; then
  dnf install -y unzip
fi

install -d -m 0755 /opt/lab-ci /etc/lab-ci /var/lib/lab-ci /var/lib/lab-ci/logs /var/lib/lab-ci/work
install -m 0755 "$repo_dir/lab-ci/lab_ci.py" /opt/lab-ci/lab_ci.py
install -m 0644 "$repo_dir/lab-ci/lab-ci.service" /etc/systemd/system/lab-ci.service

install -d -m 0755 "/etc/containers/certs.d/${registry}"
install -m 0644 "$repo_dir/clusters/k3s-lab/authentik-ca.crt" "/etc/containers/certs.d/${registry}/ca.crt"
install -m 0644 "$repo_dir/clusters/k3s-lab/authentik-ca.crt" /etc/pki/ca-trust/source/anchors/lab-ca.crt
update-ca-trust extract

umask 077
cat > /etc/lab-ci/lab-ci.env <<EOF
GITHUB_TOKEN=${GITHUB_TOKEN}
GITHUB_REPOSITORY=${GITHUB_REPOSITORY:-ondrejnr/k3s-gitops}
LAB_CI_DEFAULT_BRANCH=${LAB_CI_DEFAULT_BRANCH:-main}
LAB_CI_POLL_SECONDS=${LAB_CI_POLL_SECONDS:-45}
LAB_CI_REGISTRY=${registry}
LAB_CI_REGISTRY_NAMESPACE=${LAB_CI_REGISTRY_NAMESPACE:-ondrej-group/k3s-gitops}
LAB_CI_APP_VERSION=${LAB_CI_APP_VERSION:-1.1.0}
LAB_CI_TLS_VERIFY=${LAB_CI_TLS_VERIFY:-true}
LAB_CI_PYTHON_IMAGE=${LAB_CI_PYTHON_IMAGE:-python:3.12-slim}
LAB_CI_STATUS_PREFIX=${LAB_CI_STATUS_PREFIX:-lab-ci}
LAB_CI_STATE_DIR=${LAB_CI_STATE_DIR:-/var/lib/lab-ci}
LAB_CI_LOG_RETENTION_DAYS=${LAB_CI_LOG_RETENTION_DAYS:-14}
EOF
chmod 0600 /etc/lab-ci/lab-ci.env
chown root:root /etc/lab-ci/lab-ci.env

systemctl daemon-reload
systemctl enable --now lab-ci.service
systemctl --no-pager --full status lab-ci.service || true
