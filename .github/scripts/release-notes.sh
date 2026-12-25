#!/usr/bin/env bash
# Titolo e note di una versione, letti da CHANGELOG.md.
#
# Ogni versione ha una sezione `## vX.Y.Z-hN: titolo`, fino alla successiva `## `.
#
# Uso: release-notes.sh <versione> <file changelog> <file config.py> <file note>
#   Stampa il titolo e scrive le note nel file indicato.
#   Si ferma con un errore se la versione non è valida, se X.Y.Z non è quella di
#   config.py o se la sezione manca, è doppia, non ha titolo o è vuota.

set -euo pipefail

version="${1:?versione}"
changelog="${2:?file changelog}"
config="${3:?file config.py}"
output="${4:?file note}"

fail() {
  echo "::error::$1" >&2
  exit 1
}

[[ "${version}" =~ ^v([0-9]+\.[0-9]+\.[0-9]+)-h[1-9][0-9]*$ ]] \
  || fail "Versione non valida: usare il formato v2.15.20-h1"
base="${BASH_REMATCH[1]}"

app=$(sed -nE 's/^APP_VERSION = "([^"]+)".*/\1/p' "${config}")
[ "${app}" = "${base}" ] || fail "La versione non corrisponde al codice: config.py indica ${app:-nessuna versione}"

heading="## ${version}: "
count=$(awk -v h="${heading}" 'index($0, h) == 1' "${changelog}" | wc -l)
[ "${count}" -eq 1 ] || fail "In CHANGELOG.md serve una sola sezione \"${heading}titolo\" (trovate: ${count})"

title=$(awk -v h="${heading}" 'index($0, h) == 1 { print substr($0, 4); exit }' "${changelog}")
[ -n "$(printf '%s' "${title#"${version}":}" | tr -d '[:space:]')" ] || fail "La sezione di ${version} non ha un titolo"

awk -v h="${heading}" '
  index($0, h) == 1 { inside = 1; next }
  inside && /^## /  { exit }
  inside && (started || NF) { started = 1; print }
' "${changelog}" > "${output}"
grep -q '[^[:space:]]' "${output}" || fail "La sezione di ${version} è vuota"

printf '%s\n' "${title}"
