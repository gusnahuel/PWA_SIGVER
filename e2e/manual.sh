#!/bin/sh
# Regenera las capturas del manual (docs/manual/img/) y el PDF.
# Usa la misma base de prueba que ./correr.sh (la borra y la vuelve a cargar).
set -e
cd "$(dirname "$0")"
./correr.sh --config manual/playwright.config.js "$@"
python ../docs/manual/generar_pdf.py
