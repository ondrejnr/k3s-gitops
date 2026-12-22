#!/usr/bin/env bash
set -euo pipefail

: "${CI_REPOSITORY_URL:?}"
: "${CI_SERVER_TLS_CA_FILE:?}"
: "${GITLABCOM_MIRROR_SSH_KEY_B64:?}"

install -d -m 700 "$HOME/.ssh"
printf '%s' "$GITLABCOM_MIRROR_SSH_KEY_B64" | base64 -d | tr -d '\r' > "$HOME/.ssh/id_ed25519"
chmod 600 "$HOME/.ssh/id_ed25519"
ssh-keyscan -t ed25519 gitlab.com >> "$HOME/.ssh/known_hosts" 2>/dev/null
export GIT_SSH_COMMAND="ssh -i $HOME/.ssh/id_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes"

git -c "http.sslCAInfo=${CI_SERVER_TLS_CA_FILE}" clone --quiet --mirror "$CI_REPOSITORY_URL" repo.git
cd repo.git

git update-ref -d refs/heads/flux/image-updates 2>/dev/null || true
for ref in $(git for-each-ref --format='%(refname)' refs/heads/mirror/ refs/merge-requests/); do
  git update-ref -d "$ref"
done

git push --quiet --force --prune git@gitlab.com:ondrej-group/k3s-gitops.git \
  '+refs/heads/*:refs/heads/*' '+refs/tags/*:refs/tags/*'
echo "GitLab.com project updated from self-hosted GitLab ${CI_COMMIT_SHA}."
