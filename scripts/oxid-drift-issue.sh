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

# Najdi vsechny pracovni adresare obsahujici .tf soubory (rekurzivne;
# busybox find bez -printf, pouziji dirname).
WORKSPACES=$(cd "$LAB_ROOT" && find . -name '*.tf' 2>/dev/null | xargs -r -n1 dirname | sort -u | sed 's|^\./|'"$LAB_ROOT"'/|; s|^\.$|'"$LAB_ROOT"'|')

for WS in $WORKSPACES; do
  [ -d "$WS/.oxid" ] || continue
  WS_NAME=${WS#"$LAB_ROOT"/}
  cd "$WS" || continue

  # oxid drift exit codes: 0 = clean, 2 = drift, anything else = error
  # (e.g. an uninitialized workspace). Only 2 is drift; errors are logged
  # but must never be reported as a "mimo-Terraform zmena" issue.
  RC=0
  DRIFT_OUTPUT=$(oxid drift 2>&1) || RC=$?
  if [ "$RC" -eq 2 ]; then
    DRIFT_FOUND=1

    ISSUE_TITLE="[Drift] $WS_NAME - mimo-Terraform zmena detekovana"

    # Deduplikace: přeskoč, pokud už existuje otevřené issue s stejným titulkem
    EXISTING=$(curl -s "https://$API_BASE/repos/$REPO/issues?state=open&per_page=100" \
      -H "Authorization: token $TOKEN" \
      -H "Accept: application/vnd.github+json" | jq -r --arg t "$ISSUE_TITLE" '.[] | select(.title == $t) | .number' | head -1)
    if [ -n "$EXISTING" ]; then
      echo "Issue uz existuje (#$EXISTING) pre $WS_NAME - preskacujem"
      continue
    fi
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
  elif [ "$RC" -ne 0 ]; then
    echo "ERROR rc=$RC v $WS_NAME (nie je drift) - preskacujem"
  fi
done

if [ "$DRIFT_FOUND" -eq 0 ]; then
  echo "Ziadny drift detekovany."
fi