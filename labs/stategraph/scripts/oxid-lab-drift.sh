#!/usr/bin/env bash
# Scheduled drift detection for the oxid labs (Week 4 replacement for
# Stategraph Enterprise drift schedules, which need a licence key).
# Exits 0 when drift is detected (it is logged) and non-zero only on errors.
set -uo pipefail

LABS=(
  /root/oxid-lab/week1
  /root/oxid-lab/week2/refactor
  /root/oxid-lab/week2/mtx/network
  /root/oxid-lab/week2/mtx/app
  /root/oxid-lab/week2/lifecycle
  /root/oxid-lab/week4/drift
  /root/oxid-lab/stategraph-integrated/oxid-lab
  /root/oxid-lab/cafe-lab/cafe-network
  /root/oxid-lab/cafe-lab/cafe-app
)

errors=0
drifted=0
for dir in "${LABS[@]}"; do
  [ -f "$dir/main.tf" ] || continue
  out=$(cd "$dir" && oxid drift --no-color 2>&1)
  rc=$?
  case $rc in
    0) state=clean ;;
    2) state=DRIFT; drifted=$((drifted + 1)) ;;
    *) state=error; errors=$((errors + 1)) ;;
  esac
  printf '%s %s: %s (exit %s)\n' "$(date -Is)" "$dir" "$state" "$rc"
  if [ "$rc" -ne 0 ]; then
    printf '%s\n' "$out" | sed -n '/Drift Detected/,$p' | head -20
  fi
done

if [ "$drifted" -gt 0 ]; then
  printf '%s SUMMARY: drift detected in %s lab(s)\n' "$(date -Is)" "$drifted"
fi
if [ "$errors" -gt 0 ]; then
  printf '%s SUMMARY: %s lab(s) failed to run drift check\n' "$(date -Is)" "$errors"
  exit 1
fi
exit 0
