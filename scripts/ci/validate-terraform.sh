#!/usr/bin/env bash
set -euo pipefail

TF_VERSION=1.17.2
export TF_IN_AUTOMATION=1 TF_INPUT=0
tools=$(mktemp -d)
trap 'rm -rf -- "$tools"' EXIT
curl -fsSLo "$tools/terraform.zip" "https://releases.hashicorp.com/terraform/${TF_VERSION}/terraform_${TF_VERSION}_linux_amd64.zip"
unzip -oq "$tools/terraform.zip" -d "$tools"
chmod +x "$tools/terraform"
"$tools/terraform" version

for dir in infra/terraform infra/terraform-cvicenie; do
  "$tools/terraform" -chdir="$dir" init -backend=false -input=false -no-color
  "$tools/terraform" -chdir="$dir" validate -no-color
done
