#!/bin/sh
# oxid-drift-issue.sh — Skontroluje drift vo všetkých oxid pracovných
# adresároch a vytvorí GitHub issue pre každý drift.
#
# Použitie: ./oxid-drift-issue.sh <repo>
# Premenne prostredia: GITHUB_TOKEN (PAT), GITHUB_API_BASE, LAB_ROOT

set -eu

REPO="${1:?Chyba repo (napr. ondrejnr/k3s-gitops)}"
TOKEN="${GITHUB_TOKEN:?Nastav GITHUB_TOKEN}"
API_BASE="${GITHUB_API_BASE:-api.github.com}"
LAB_ROOT="${LAB_ROOT:-/root/oxid-lab}"

DRIFT_FOUND=0

for WS in "$LAB_ROOT"/*/; do
  [ -d "$WS" ] || continue
  WS_NAME=$(basename "$WS")
  cd "$WS" || continue

  if ! oxid drift > /dev/null 2>&1; then
    DRIFT_FOUND=1
    DRIFT_OUTPUT=$(oxid drift 2>&1 || true)

    ISSUE_TITLE="[Drift] $WS_NAME - mimo-Terraform zmena detekovana"
    ISSUE_BODY=$(printf '%s' "### Drift detekovany v pracovnom adresari

**Adresar:** \`$WS_NAME\`
**Typ:** mimo-Terraform zmena (drift)
**Cas:** $(date -u +"%Y-%m-%d %H:%M:%S UTC")

\`\`\`
$DRIFT_OUTPUT
\`\`\`

Opravte pomocou \`oxid apply -auto-approve\` v adresari \`$WS_NAME\`.

*Vygenerované automaticky skriptom oxid-drift-issue.*")

    curl -s -X POST "https://$API_BASE/repos/$REPO/issues" \
      -H "Authorization: token $TOKEN" \
      -H "Accept: application/vnd.github+json" \
      -H "Content-Type: application/json" \
      -d "{\"title\": $(printf '%s' "$ISSUE_TITLE" | jq -Rs .), \"body\": $(printf '%s' "$ISSUE_BODY" | jq -Rs .)}" > /dev/null

    echo "Issue vytvoreny pre drift v $WS_NAME"
  fi
done

if [ "$DRIFT_FOUND" -eq 0 ]; then
  echo "Ziadny drift detekovany."
fi