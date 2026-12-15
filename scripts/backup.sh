#!/usr/bin/env bash
# ==========================================
# SIGVER - Copia de seguridad
# Guarda la base de datos (pg_dump) y las fotos (media) en backups/,
# con la fecha en el nombre, y borra las copias de más de DIAS_A_GUARDAR días.
# Después limpia las sesiones vencidas de la app (ya quedaron en la copia).
#
# Uso:            scripts/backup.sh
# Automático:     scripts/backup.sh --si-falta, cada hora con cron (ver README):
#                 solo copia si todavía no hay una de hoy, así una PC que estuvo
#                 apagada o suspendida a la hora de la copia la hace al volver.
# Otra carpeta:   BACKUP_DIR=/media/disco/sigver scripts/backup.sh
# ==========================================
set -euo pipefail

cd "$(dirname "$0")/.."
DESTINO="${BACKUP_DIR:-$PWD/backups}"
DIAS_A_GUARDAR="${DIAS_A_GUARDAR:-14}"
FECHA="$(date +%Y-%m-%d_%H%M)"
mkdir -p "$DESTINO"

if [[ "${1:-}" == "--si-falta" ]] && compgen -G "$DESTINO/sigver_db_$(date +%Y-%m-%d)_*.dump" > /dev/null; then
    exit 0   # ya hay copia de hoy (sin mensaje, para no llenar el log cada hora)
fi

echo "[$(date '+%F %T')] Copia de seguridad en $DESTINO"

# 1. Base de datos: formato comprimido de PostgreSQL (se restaura con pg_restore)
BASE="$DESTINO/sigver_db_$FECHA.dump"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$BASE.tmp"
# Si el archivo está roto, pg_restore --list falla: así nunca queda una copia inservible
docker compose exec -T db pg_restore --list < "$BASE.tmp" > /dev/null
mv "$BASE.tmp" "$BASE"
echo "  base de datos: $(du -h "$BASE" | cut -f1)"

# 2. Fotos de verificaciones, reclamos y equipos
FOTOS="$DESTINO/sigver_media_$FECHA.tar.gz"
docker compose exec -T web tar czf - -C /app media > "$FOTOS.tmp"
mv "$FOTOS.tmp" "$FOTOS"
echo "  fotos:         $(du -h "$FOTOS" | cut -f1)"

# 3. Borrar las copias viejas
BORRADAS=$(find "$DESTINO" -name 'sigver_*' -mtime +"$DIAS_A_GUARDAR" -print -delete | wc -l)
echo "  copias de más de $DIAS_A_GUARDAR días borradas: $BORRADAS"
# 4. Sesiones de la app ya vencidas (llaves de renovación de más de 7 días): no sirven
#    para nada y la tabla crecería sin límite. Si falla, la copia ya está hecha.
if docker compose exec -T web python manage.py flushexpiredtokens > /dev/null; then
    echo "  sesiones vencidas de la app: borradas"
else
    echo "  AVISO: no se pudieron borrar las sesiones vencidas (la copia está bien)"
fi
echo "[$(date '+%F %T')] Listo"
