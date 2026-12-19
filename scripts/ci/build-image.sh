#!/bin/sh
set -eu

context=$1
app=$2
version=$3
: "${CI_REGISTRY:?}"
: "${CI_REGISTRY_IMAGE:?}"
: "${CI_REGISTRY_USER:?}"
: "${CI_REGISTRY_PASSWORD:?}"
: "${CI_COMMIT_SHA:?}"
: "${CI_SERVER_TLS_CA_FILE:?}"

if [ "${CI_REGISTRY_IMAGE}" != "192.168.93.10:30500/ondrej-group/k3s-gitops" ]; then
  echo "Unexpected GitLab registry image prefix: ${CI_REGISTRY_IMAGE}" >&2
  exit 1
fi

image="${CI_REGISTRY_IMAGE}/${app}"
set -- --context "dir://${PWD}/${context}" --dockerfile "${PWD}/${context}/Dockerfile" \
  --registry-certificate "${CI_REGISTRY}=${CI_SERVER_TLS_CA_FILE}" \
  --build-arg "APP_VERSION=${version}" --build-arg "VCS_REF=${CI_COMMIT_SHA}"

if [ "${CI_COMMIT_BRANCH:-}" = "${CI_DEFAULT_BRANCH:-}" ]; then
  release="main-$(date -u +%Y%m%d%H%M%S)-$(printf '%.8s' "${CI_COMMIT_SHA}")"
  set -- "$@" --destination "${image}:${CI_COMMIT_SHA}" --destination "${image}:${release}"
else
  set -- "$@" --destination "${image}:${CI_COMMIT_SHA}"
fi

mkdir -p /kaniko/.docker
umask 077
auth=$(printf '%s:%s' "${CI_REGISTRY_USER}" "${CI_REGISTRY_PASSWORD}" | base64 | tr -d '\n')
printf '{"auths":{"%s":{"auth":"%s"}}}\n' "${CI_REGISTRY}" "${auth}" > /kaniko/.docker/config.json
unset auth CI_REGISTRY_PASSWORD
trap 'rm -f /kaniko/.docker/config.json' EXIT
exec /kaniko/executor "$@"
