#!/usr/bin/env bash
set -euo pipefail

: "${LAB_AUTOMATION_TOKEN:?}"
: "${CI_API_V4_URL:?}"
: "${CI_PROJECT_ID:?}"
: "${CI_COMMIT_SHA:?}"
: "${CI_SERVER_TLS_CA_FILE:?}"
source_branch=flux/image-updates

api() {
  local path=$1
  shift
  curl --fail --silent --show-error --cacert "$CI_SERVER_TLS_CA_FILE" \
    --connect-timeout 10 --max-time 30 \
    --header "PRIVATE-TOKEN: ${LAB_AUTOMATION_TOKEN}" --header 'Content-Type: application/json' \
    "${API}${path}" "$@"
}

API="${CI_API_V4_URL}/projects/${CI_PROJECT_ID}"
project=$(api '')
[ "$(printf '%s' "$project" | jq -r .path_with_namespace)" = 'ondrej-group/k3s-gitops' ]
[ "$(printf '%s' "$project" | jq -r .visibility)" = 'private' ]

open=$(api "/merge_requests?state=opened&source_branch=flux%2Fimage-updates&target_branch=main&per_page=100")
iid=$(printf '%s' "$open" | jq -r '.[0].iid // empty')
if [ -z "$iid" ]; then
  created=$(jq -n --arg branch "$source_branch" '{
    source_branch: $branch, target_branch: "main",
    title: "chore(images): update app images",
    description: "Automated by Flux image automation. Merge only after the validation pipeline succeeds.",
    remove_source_branch: true, squash: true
  }' | api '/merge_requests' --request POST --data-binary @-)
  iid=$(printf '%s' "$created" | jq -r .iid)
  echo "Opened merge request !${iid}."
else
  mr=$(api "/merge_requests/${iid}")
  state=$(printf '%s' "$mr" | jq -r '.source_branch + " " + .target_branch')
  [ "$state" = "flux/image-updates main" ]
  echo "Reusing merge request !${iid}."
fi

find_pipeline() {
  local pipelines
  pipelines=$(api "/merge_requests/${iid}/pipelines?per_page=100")
  printf '%s' "$pipelines" | jq --arg sha "$CI_COMMIT_SHA" -r '
    [.[] | select(.sha == $sha and .source == "merge_request_event")] | sort_by(.id) | last | .id // empty'
}

# GitLab usually creates the MR pipeline asynchronously when the MR is opened.
# Let it appear before asking explicitly, otherwise two checks would run.
candidate=''
for attempt in $(seq 1 20); do
  candidate=$(find_pipeline)
  [ -n "$candidate" ] && break
  sleep 2
done
if [ -z "$candidate" ]; then
  # The first push creates the branch pipeline before any MR exists. Trigger
  # the normal MR validation pipeline so the branch pipeline is never the check.
  if created=$(printf '{}' | api "/merge_requests/${iid}/pipelines" --request POST --data-binary @-); then
    candidate=$(printf '%s' "$created" | jq -r .id)
    echo "Triggered merge request pipeline ${candidate}."
  else
    candidate=$(find_pipeline)
    if [ -z "$candidate" ]; then
      echo "Could not find or trigger an MR validation pipeline for !${iid}." >&2
      exit 1
    fi
  fi
else
  echo "Waiting for merge request pipeline ${candidate}."
fi

deadline=$((SECONDS + 780))
while :; do
  pipeline=$(api "/pipelines/${candidate}")
  status=$(printf '%s' "$pipeline" | jq -r .status)
  sha=$(printf '%s' "$pipeline" | jq -r .sha)
  [ "$sha" = "$CI_COMMIT_SHA" ]
  case "$status" in
    success) break ;;
    failed|canceled|skipped)
      echo "Validation pipeline ${candidate} is ${status}; merge request !${iid} stays open."
      exit 0
      ;;
    manual) echo "Pipeline ${candidate} requires manual action; merge request !${iid} stays open."; exit 0 ;;
  esac
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "Validation pipeline ${candidate} is still ${status}; merge request !${iid} stays open." >&2
    exit 1
  fi
  sleep 10
done

jq -n --arg sha "$CI_COMMIT_SHA" '{sha: $sha, squash: true, should_remove_source_branch: true}' |
  api "/merge_requests/${iid}/merge" --request PUT --data-binary @- |
  jq -er --arg iid "$iid" --arg sha "$CI_COMMIT_SHA" 'select(.state == "merged" and .merge_commit_sha != null) | "Merged !\($iid) for \($sha) as \(.merge_commit_sha)."'
