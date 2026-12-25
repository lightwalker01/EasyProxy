#!/usr/bin/env bash
# Versione della prossima beta: vX.Y.Z-hN-beta.B
#
#   X.Y.Z  APP_VERSION in config.py
#   N      rilascio successivo all'ultimo tag vX.Y.Z-hN (1 se non ce ne sono)
#   B      numero dell'esecuzione della CI: cresce sempre, anche con salti
#
# Uso: beta-version.sh <file config.py> <B> < elenco dei tag, uno per riga

set -euo pipefail

config="${1:?file config.py}"
build="${2:?numero della beta}"

base=$(sed -nE 's/^APP_VERSION = "([0-9]+\.[0-9]+\.[0-9]+)".*/\1/p' "${config}")
if [ -z "${base}" ]; then
  echo "::error::APP_VERSION non trovata in ${config}" >&2
  exit 1
fi

last=0
while IFS= read -r tag; do
  if [[ "${tag}" =~ ^v([0-9.]+)-h([0-9]+)$ && "${BASH_REMATCH[1]}" == "${base}" ]]; then
    n=$((10#${BASH_REMATCH[2]}))
    if [ "${n}" -gt "${last}" ]; then last="${n}"; fi
  fi
done

echo "v${base}-h$((last + 1))-beta.${build}"
