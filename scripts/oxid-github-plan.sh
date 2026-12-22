#!/bin/sh
# oxid-github-plan.sh — Spusti oxid plan v danom adresári a vyšle výsledok
# ako komentár na GitHub PR. Nahradzuje `stategraph plan` bez GitHub Actions.
#
# Použitie: ./oxid-github-plan.sh <cesta-k-adresáru> <pr-cislo> <repo>
# Premenne prostredia: GITHUB_TOKEN (PAT), GITHUB_API_BASE (default api.github.com)

set -eu

DIR="${1:?Chýba cesta k adresáru}"
PR="${2:?Chýba číslo PR}"
REPO="${3:?Chýba repo (napr. ondrejnr/k3s-gitops)}"
TOKEN="${GITHUB_TOKEN:?Nastav GITHUB_TOKEN}"
API_BASE="${GITHUB_API_BASE:-api.github.com}"

cd "$DIR" || exit 1

# Zachytil exit kod bez toho, aby set -e skript ukoncil pri neúspechu.
set +e
PLAN_OUTPUT=$(oxid plan -detailed-exitcode 2>&1)
EXIT_CODE=$?
set -e

if [ "$EXIT_CODE" -eq 0 ]; then
  STATUS="Žiadne zmeny (no-op)"
elif [ "$EXIT_CODE" -eq 2 ]; then
  STATUS="Planovane zmeny"
else
  STATUS="Chyba pri plane (exit $EXIT_CODE)"
fi

COMMENT_BODY=$(printf '%s' "### Stategraph/Oxid Plan pre PR #$PR

**Adresar:** \`$DIR\`
**Stav:** $STATUS
**Exit kod:** $EXIT_CODE

\`\`\`
$PLAN_OUTPUT
\`\`\`

*Vygenerované automaticky skriptom oxid-github-plan.*")

curl -s -X POST "https://$API_BASE/repos/$REPO/issues/$PR/comments" \
  -H "Authorization: token $TOKEN" \
  -H "Accept: application/vnd.github+json" \
  -H "Content-Type: application/json" \
  -d "{\"body\": $(printf '%s' "$COMMENT_BODY" | jq -Rs .)}" > /dev/null

echo "Komentar odoslany na PR #$PR ($STATUS)"