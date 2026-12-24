#!/usr/bin/env bash
# Exports every Oxid lab state as a Terraform v4 .tfstate snapshot and uploads
# it to TerraViz, so the dashboard graphs stay current without manual uploads.
# TerraViz runs in the cluster (namespace terraviz) on this node; the script
# talks to its ClusterIP service directly, bypassing the SSO-protected ingress.
# If the terraviz Service is ever recreated its ClusterIP can change; update
# TERRAVIZ_URL (current IP: kubectl -n terraviz get svc terraviz).
set -uo pipefail

TERRAVIZ_URL="${TERRAVIZ_URL:-http://10.43.120.178/api/states}"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# Sync one Oxid workspace: export its state, then POST it to TerraViz.
sync_one() {
  dir=$1
  name=$2
  if [ ! -f "$dir/.oxid/oxid.db" ]; then
    printf '%s %s: SKIP (no .oxid/oxid.db)\n' "$(date -Is)" "$name"
    return 0
  fi
  out="$TMP/$name.tfstate"
  if ! (cd "$dir" && oxid state export --out "$out" >/dev/null 2>&1) || [ ! -s "$out" ]; then
    printf '%s %s: ERROR oxid state export failed\n' "$(date -Is)" "$name"
    return 1
  fi
  resp="$TMP/$name.resp"
  code=$(curl -s -o "$resp" -w '%{http_code}' --connect-timeout 10 \
    -F "states=@$out" -F "names=$name" "$TERRAVIZ_URL")
  case $code in
    200|201) printf '%s %s: OK uploaded (HTTP %s)\n' "$(date -Is)" "$name" "$code" ;;
    *) printf '%s %s: ERROR upload HTTP %s: %s\n' "$(date -Is)" "$name" "$code" "$(head -c 200 "$resp")"
       return 1 ;;
  esac
}

rc=0
# workspace directory -> TerraViz state name (add more pairs as needed)
sync_one /root/oxid-lab/week1                            oxid-week1-current     || rc=1
sync_one /root/oxid-lab/week2/refactor                   oxid-week2-refactor    || rc=1
sync_one /root/oxid-lab/week2/mtx/network                oxid-week2-mtx-network || rc=1
sync_one /root/oxid-lab/week2/mtx/app                    oxid-week2-mtx-app     || rc=1
sync_one /root/oxid-lab/week2/lifecycle                  oxid-week2-lifecycle   || rc=1
sync_one /root/oxid-lab/week4/drift                      oxid-week4-drift       || rc=1
sync_one /root/oxid-lab/stategraph-integrated/oxid-lab   stategraph-oxid-lab    || rc=1
sync_one /root/oxid-lab/cafe-lab/cafe-network            cafe-network           || rc=1
sync_one /root/oxid-lab/cafe-lab/cafe-app                cafe-app               || rc=1
exit "$rc"
