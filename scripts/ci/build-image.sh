#!/bin/sh
set -eu

context=$1
app=$2
version=$3
: "${CI_COMMIT_SHA:?}"

# GitLab.com pipelines do not run this within the in-cluster GitLab registry,
# so they override the registry coordinates through LAB_REGISTRY_* variables.
registry="${LAB_REGISTRY:-${CI_REGISTRY:-}}"
registry_image="${LAB_REGISTRY_IMAGE:-${CI_REGISTRY_IMAGE:-}}"
registry_user="${LAB_REGISTRY_USER:-${CI_REGISTRY_USER:-}}"
registry_password="${LAB_REGISTRY_PASSWORD:-${CI_REGISTRY_PASSWORD:-}}"
registry_ca="${LAB_REGISTRY_CA:-${CI_SERVER_TLS_CA_FILE:-}}"

: "${registry:?}"
: "${registry_image:?}"
: "${registry_ca:?}"

if [ "${registry_image}" != "192.168.93.10:30500/ondrej-group/k3s-gitops" ]; then
  echo "Unexpected lab registry image prefix: ${registry_image}" >&2
  exit 1
fi

image="${registry_image}/${app}"
set -- --context "dir://${PWD}/${context}" --dockerfile "${PWD}/${context}/Dockerfile" \
  --registry-certificate "${registry}=${registry_ca}" \
  --build-arg "APP_VERSION=${version}" --build-arg "VCS_REF=${CI_COMMIT_SHA}"

if [ "${CI_COMMIT_BRANCH:-}" = "${CI_DEFAULT_BRANCH:-}" ]; then
  release="main-$(date -u +%Y%m%d%H%M%S)-$(printf '%.8s' "${CI_COMMIT_SHA}")"
  set -- "$@" --destination "${image}:${CI_COMMIT_SHA}" --destination "${image}:${release}"
else
  set -- "$@" --destination "${image}:${CI_COMMIT_SHA}"
fi

if [ -n "${registry_user}" ] && [ -n "${registry_password}" ]; then
  mkdir -p /kaniko/.docker
  umask 077
  auth=$(printf '%s:%s' "${registry_user}" "${registry_password}" | base64 | tr -d '\n')
  printf '{"auths":{"%s":{"auth":"%s"}}}\n' "${registry}" "${auth}" > /kaniko/.docker/config.json
  unset auth
  trap 'rm -f /kaniko/.docker/config.json' EXIT
fi
unset registry_password
exec /kaniko/executor "$@"
