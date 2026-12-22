#!/usr/bin/env bash
set -euo pipefail

: "${CI_REPOSITORY_URL:?}"
: "${GH_MIRROR_TOKEN:?}"
clone=(git)
if [ -n "${CI_SERVER_TLS_CA_FILE:-}" ]; then
  clone+=(-c "http.sslCAInfo=${CI_SERVER_TLS_CA_FILE}")
fi
"${clone[@]}" clone --quiet --mirror "$CI_REPOSITORY_URL" repo.git
cd repo.git

# GitLab is the only writer. Internal automation refs are not published.
git update-ref -d refs/heads/flux/image-updates 2>/dev/null || true
for ref in $(git for-each-ref --format='%(refname)' refs/heads/mirror/ refs/merge-requests/); do
  git update-ref -d "$ref"
done

basic=$(printf 'x-access-token:%s' "$GH_MIRROR_TOKEN" | base64 | tr -d '\n')
export GIT_TERMINAL_PROMPT=0
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0='http.https://github.com/.extraHeader'
export GIT_CONFIG_VALUE_0="Authorization: Basic ${basic}"
unset GH_MIRROR_TOKEN basic
git push --quiet --force --prune https://github.com/ondrejnr/k3s-gitops.git \
  '+refs/heads/*:refs/heads/*' '+refs/tags/*:refs/tags/*'
echo "GitHub mirror updated from GitLab ${CI_COMMIT_SHA}."
