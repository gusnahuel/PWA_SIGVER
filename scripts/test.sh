#!/usr/bin/env bash
# ==========================================
# SIGVER - Pruebas automáticas
# Corre las pruebas de Django dentro del contenedor, siempre con la configuración
# de desarrollo: así también funcionan mientras está activo el modo ngrok, que usa
# la de producción (y su redirección a HTTPS haría fallar las pruebas).
# Usa una base de datos temporal: no toca los datos reales.
#
# Uso:  scripts/test.sh                               todas las pruebas
#       scripts/test.sh apps.operaciones              solo una app
#       scripts/test.sh apps.operaciones.tests.ReclamoReglasTests   una clase
# ==========================================
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -z "$(docker compose ps -q --status running web 2>/dev/null)" ]]; then
    echo "El contenedor de Django no está corriendo. Levantalo con: docker compose up -d"
    exit 1
fi

docker compose exec -T \
    -e DJANGO_SETTINGS_MODULE=config.settings.dev \
    -e DJANGO_DEBUG=True \
    web python manage.py test --noinput "$@"
