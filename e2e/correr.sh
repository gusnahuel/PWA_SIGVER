#!/usr/bin/env bash
# ==========================================
# SIGVER - Pruebas en el navegador (de punta a punta)
# Levanta la app como en producción (nginx con la configuración del repo,
# gunicorn y PostGIS), la usa con un celular simulado (Playwright) y la baja.
#
# Necesita: nginx, Python con requirements.txt, Node 22 y una base PostGIS
# vacía cuyo usuario pueda crear la extensión (DB_NAME, DB_USER, DB_PASSWORD,
# DB_HOST, DB_PORT). La base se borra y se vuelve a cargar en cada corrida.
# El CI las corre en cada push; en una PC con Linux:
#   cd e2e && npm ci && npx playwright install chromium && ./correr.sh
# Uso:  e2e/correr.sh [argumentos de «playwright test»]
# ==========================================
set -euo pipefail
E2E="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$E2E")"
D="$E2E/.entorno"   # todo lo temporal (no va al repositorio)
rm -rf "$D"; mkdir -p "$D"/{estaticos,fotos,nginx,tmp}

export DJANGO_SETTINGS_MODULE=config.settings.e2e
export SIGVER_E2E_ESTATICOS="$D/estaticos" SIGVER_E2E_FOTOS="$D/fotos"
# Caché propia: la base arranca de cero en cada corrida y la caché también
# (límites de ingreso, última revisión de los reclamos vencidos)
export DJANGO_CACHE_DIR="$D/cache"
export DJANGO_SECRET_KEY="${DJANGO_SECRET_KEY:-e2e-clave-solo-para-pruebas-0123456789abcdef}"

cd "$REPO/backend"
echo "Base de datos y estáticos…"
# Desde cero: sin tablas (la extensión PostGIS la vuelve a crear migrate)
python manage.py shell -c "from django.db import connection
connection.cursor().execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public;')"
python manage.py migrate --noinput -v0
python manage.py collectstatic --noinput -v0
python manage.py shell < "$E2E/sembrar.py"

# nginx con las mismas reglas que producción (sigver-app.conf, cabeceras, CSP),
# cambiando solo las rutas de /var/www y /etc/nginx por las temporales
for f in sigver-app.conf cabeceras-seguridad.conf csp-app.conf; do
    sed -e "s|/var/www/frontend|$REPO/frontend|; s|/var/www/static/|$D/estaticos/|; s|/var/www/media/|$D/fotos/|" \
        -e "s|/etc/nginx/sigver/|$D/nginx/|" "$REPO/nginx/$f" > "$D/nginx/$f"
done
cat > "$D/nginx/nginx.conf" <<CONF
worker_processes 1;
pid $D/nginx.pid;
error_log $D/nginx-error.log;
events {}
http {
    include /etc/nginx/mime.types;
    access_log off;
    client_body_temp_path $D/tmp/cuerpo;
    proxy_temp_path $D/tmp/proxy;
    fastcgi_temp_path $D/tmp/fastcgi;
    uwsgi_temp_path $D/tmp/uwsgi;
    scgi_temp_path $D/tmp/scgi;
$(sed -n '/^map \$arg_v/,/^}/p' "$REPO/nginx/nginx.conf")
    upstream django { server 127.0.0.1:8000; }
    server {
        listen 127.0.0.1:8080;
        include $D/nginx/sigver-app.conf;
    }
}
CONF

bajar() {
    [[ -f "$D/gunicorn.pid" ]] && kill "$(cat "$D/gunicorn.pid")" 2>/dev/null || true
    [[ -f "$D/nginx.pid" ]] && nginx -p "$D" -e "$D/nginx-error.log" -c "$D/nginx/nginx.conf" -s quit 2>/dev/null || true
}
trap bajar EXIT
gunicorn config.wsgi -b 127.0.0.1:8000 -w 2 -p "$D/gunicorn.pid" --log-file "$D/gunicorn.log" --daemon
nginx -p "$D" -e "$D/nginx-error.log" -c "$D/nginx/nginx.conf"
for _ in $(seq 30); do curl -sf -o /dev/null http://127.0.0.1:8080/api/token/ -X OPTIONS && break; sleep 0.5; done

cd "$E2E"
echo "Pruebas…"
npx playwright test "$@" || { echo "--- gunicorn.log ---"; tail -40 "$D/gunicorn.log"; exit 1; }
