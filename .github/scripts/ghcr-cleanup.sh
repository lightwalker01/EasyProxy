#!/usr/bin/env bash
# Pulizia delle versioni dell'immagine su GHCR.
#
# Tiene sempre:
#   - le versioni con tag `latest` o di rilascio `v*-h*`
#   - le ultime $KEEP immagini con tag `sha-*` (compresa quella `latest`)
#   - ogni versione creata dopo (soglia - $MARGIN_MIN minuti), dove la soglia è la
#     data della più vecchia immagine `sha-*` tenuta: così non si toccano le parti
#     interne (manifest per piattaforma, attestazioni) delle immagini tenute.
# Cancella tutto il resto.
#
# Uso: ghcr-cleanup.sh <file versioni TSV | -> [--dry-run]
#   TSV: id <TAB> created_at (ISO 8601) <TAB> tag1,tag2,...
#   Con --dry-run stampa soltanto cosa cancellerebbe.
# Variabili: KEEP (default 5), MARGIN_MIN (default 10), OWNER, PACKAGE, GH_TOKEN.

set -euo pipefail

input="${1:?file versioni}"
dry_run=false
[ "${2:-}" = "--dry-run" ] && dry_run=true
KEEP="${KEEP:-5}"
MARGIN_MIN="${MARGIN_MIN:-10}"

# Ordinamento dal più recente
sorted=$(sort -t$'\t' -k2,2r "${input}")

keep_ids=""
sha_kept=0
cutoff=""

while IFS=$'\t' read -r id created tags; do
  [ -z "${id}" ] && continue
  pinned=false
  case ",${tags}," in *,latest,*) pinned=true ;; esac
  if grep -qE '(^|,)v[^,]*-h[0-9]+(,|$)' <<<"${tags}"; then pinned=true; fi
  if grep -qE '(^|,)sha-[0-9a-f]+(,|$)' <<<"${tags}" && [ "${sha_kept}" -lt "${KEEP}" ]; then
    keep_ids+=" ${id}"
    sha_kept=$((sha_kept + 1))
    cutoff="${created}"
  elif [ "${pinned}" = true ]; then
    keep_ids+=" ${id}"
  fi
done <<<"${sorted}"

if [ -z "${cutoff}" ]; then
  echo "Nessuna immagine sha-* trovata: nessuna cancellazione."
  exit 0
fi

cutoff_epoch=$(( $(date -d "${cutoff}" +%s) - MARGIN_MIN * 60 ))
echo "Tenute ${sha_kept} immagini sha-*; soglia $(date -u -d "@${cutoff_epoch}" +%Y-%m-%dT%H:%M:%SZ)"

deleted=0
while IFS=$'\t' read -r id created tags; do
  [ -z "${id}" ] && continue
  case " ${keep_ids} " in *" ${id} "*) continue ;; esac
  created_epoch=$(date -d "${created}" +%s)
  [ "${created_epoch}" -ge "${cutoff_epoch}" ] && continue
  echo "Cancello ${id} (${created}) tag: ${tags:-nessuno}"
  if [ "${dry_run}" = false ]; then
    gh api -X DELETE "/users/${OWNER}/packages/container/${PACKAGE}/versions/${id}" --silent
  fi
  deleted=$((deleted + 1))
done <<<"${sorted}"

echo "Versioni cancellate: ${deleted}"
