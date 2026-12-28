#!/usr/bin/env bash
# Control de la integración continua (también se puede correr a mano):
# si cambió algo de la PWA (frontend/) desde BASE y la versión no subió,
# falla. Sin subir la versión, el service worker de los celulares sigue
# sirviendo la app vieja desde su caché.
#
# Uso:  scripts/control-version.sh [BASE]     (por defecto: origin/main)
set -euo pipefail
cd "$(dirname "$0")/.."

base=${1:-origin/main}
if ! git rev-parse --verify --quiet "${base}^{commit}" >/dev/null; then
    echo "No encuentro la base '$base' (¿rama nueva?): no hay con qué comparar."
    exit 0
fi

version() { grep -oE "sigver-v[0-9]+" | head -1 | grep -oE "[0-9]+"; }
antes=$(git show "$base:frontend/sw.js" 2>/dev/null | version || echo 0)
ahora=$(version < frontend/sw.js)

cambiados=$(git diff --name-only "$base" -- frontend/)
if [[ -z "$cambiados" ]]; then
    echo "La PWA no cambió desde $base (versión $ahora)."
    exit 0
fi
if (( ahora > antes )); then
    echo "La PWA cambió y la versión subió: $antes -> $ahora."
    exit 0
fi
echo "Cambiaron archivos de la PWA pero la versión sigue en $ahora:" >&2
echo "$cambiados" | sed 's/^/  /' >&2
echo "Correr scripts/version.sh y subir el cambio." >&2
exit 1
