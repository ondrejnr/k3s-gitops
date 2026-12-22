#!/usr/bin/env bash
set -euo pipefail

: "${GITLABCOM_DEPLOY_SSH_KEY_B64:?}"
default_branch="${CI_DEFAULT_BRANCH:-main}"

install -d -m 700 "$HOME/.ssh"
printf '%s' "$GITLABCOM_DEPLOY_SSH_KEY_B64" | base64 -d | tr -d '\r' > "$HOME/.ssh/id_ed25519"
chmod 600 "$HOME/.ssh/id_ed25519"
ssh-keyscan -t ed25519 gitlab.com >> "$HOME/.ssh/known_hosts" 2>/dev/null
export GIT_SSH_COMMAND="ssh -i $HOME/.ssh/id_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes"

git clone --quiet --no-tags --branch "$default_branch" git@gitlab.com:ondrej-group/k3s-gitops.git repo
cd repo
git config user.name "lab-ci"
git config user.email "lab-ci@k3s-lab.local"
git fetch --quiet origin flux/image-updates
git merge --no-edit origin/flux/image-updates
git push origin "$default_branch"
git push origin --delete flux/image-updates || true
echo "Merged flux/image-updates into $default_branch after pipeline ${CI_PIPELINE_ID}."
