#!/usr/bin/env bash
# ==========================================
# SIGVER - Copia de seguridad
# - Base de datos (pg_dump): una copia por día con la fecha en el nombre; se
#   guardan DIAS_A_GUARDAR días.
# - Fotos: una carpeta espejo, backups/fotos/, a la que cada día se suman solo las
#   fotos nuevas. Una foto subida nunca cambia (si se corrige, se guarda con otro
#   nombre), así que copiarlas todas cada día solo ocuparía espacio. El espejo no
#   borra: una foto eliminada en el sistema sigue en la copia.
# Después limpia las sesiones vencidas de la app (ya quedaron en la copia).
#
# Uso:            scripts/backup.sh
# Automático:     scripts/backup.sh --si-falta, cada hora con cron (ver README):
#                 solo copia si todavía no hay una de hoy, así una PC que estuvo
#                 apagada o suspendida a la hora de la copia la hace al volver.
# Otra carpeta:   BACKUP_DIR=/media/disco/sigver scripts/backup.sh
# Google Drive:   si rclone tiene configurado el remoto "sigver-drive" (ver README),
#                 cada copia nueva de la base se sube a la carpeta SIGVER-copias de Drive
#                 (allá se guardan DIAS_EN_DRIVE días, 90) y las fotos nuevas a
#                 SIGVER-copias/fotos (todas, sin vencimiento). Si no hay internet, se reintenta
#                 en la próxima hora. Sin rclone configurado, este paso no hace nada.
# Cifrado:        las copias tienen datos personales y contraseñas cifradas. Si el remoto
#                 no es de tipo "crypt" de rclone (ver README), igual se suben, pero el
#                 estado queda en AVISO hasta cifrarlas. BACKUP_SIN_CIFRAR=1 lo acepta a
#                 propósito (p. ej. un servidor interno de ANDE que ya cifra el disco).
# Estado:         cada corrida deja el resultado en backups/ESTADO.txt (OK, AVISO o FALLO).
#                 scripts/backup.sh --estado lo muestra y sale con error si la última
#                 copia falló o tiene más de 26 horas: sirve para conectarlo a una alerta.
# ==========================================
set -Eeuo pipefail

cd "$(dirname "$0")/.."
DESTINO="${BACKUP_DIR:-$PWD/backups}"
DIAS_A_GUARDAR="${DIAS_A_GUARDAR:-14}"
FECHA="$(date +%Y-%m-%d_%H%M)"
DIAS_EN_DRIVE="${DIAS_EN_DRIVE:-90}"
REMOTO="${BACKUP_REMOTO:-sigver-drive:SIGVER-copias}"
ESTADO="$DESTINO/ESTADO.txt"
ESPEJO="$DESTINO/fotos"
SUBIDA=nada   # resultado de subir_a_drive: nada / ok / fallo

if [[ "${1:-}" == "--estado" ]]; then
    [[ -f "$ESTADO" ]] || { echo "SIN DATOS: todavía no corrió ninguna copia en $DESTINO"; exit 2; }
    cat "$ESTADO"
    if [[ -n "$(find "$ESTADO" -mmin +$((26 * 60)))" ]]; then
        echo "VIEJO: no hubo ninguna copia en las últimas 26 horas (¿el cron está activo?)"
        exit 1
    fi
    grep -q '^OK' "$ESTADO"
    exit $?
fi

mkdir -p "$DESTINO"
# Cualquier paso que falle deja la marca de FALLO (set -e corta el script ahí mismo)
# y borra el archivo a medio escribir
trap 'echo "FALLO $(date "+%F %T"): la copia no se completó (ver backup.log)" > "$ESTADO"; rm -f "$DESTINO"/sigver_*.tmp' ERR

# Sube a Drive las copias que falten, solo si hay una más nueva que la última subida
subir_a_drive() {
    command -v rclone > /dev/null && rclone listremotes 2>/dev/null | grep -qx "${REMOTO%%:*}:" || return 0
    local ultima marca="$DESTINO/.ultima-subida-drive"
    ultima="$(ls -t "$DESTINO"/sigver_db_*.dump 2>/dev/null | head -1)"
    [[ -n "$ultima" ]] || return 0
    [[ -f "$marca" && "$(cat "$marca")" == "$(basename "$ultima")" ]] && return 0
    [[ "${1:-}" == "con-fecha" ]] && echo "[$(date '+%F %T')] Subida pendiente a Google Drive"
    # Base: los .dump de la raíz. Fotos: el espejo; rclone solo sube las que faltan.
    if rclone copy "$DESTINO" "$REMOTO" --include '/sigver_db_*' 2>/dev/null &&
       { [[ ! -d "$ESPEJO" ]] || rclone copy "$ESPEJO" "$REMOTO/fotos" 2>/dev/null; }; then
        basename "$ultima" > "$marca"
        rclone delete "$REMOTO" --include '/sigver_*' --min-age "${DIAS_EN_DRIVE}d" 2>/dev/null || true
        echo "  Google Drive:  subida ($REMOTO, se guardan $DIAS_EN_DRIVE días)"
        SUBIDA=ok
        if ! remoto_cifrado; then
            echo "  AVISO: $REMOTO no cifra las copias (tienen datos personales). Ver README: «Cifrar las copias»"
            SUBIDA=sin_cifrar
        fi
    else
        echo "  AVISO: no se pudo subir a Google Drive (¿sin internet?); se reintenta en la próxima hora"
        SUBIDA=fallo
    fi
}

contar_fotos() { find "$ESPEJO" -type f 2>/dev/null | wc -l; }

# true si el remoto cifra lo que se sube (tipo "crypt" de rclone) o se aceptó sin cifrar
remoto_cifrado() {
    [[ "${BACKUP_SIN_CIFRAR:-0}" == 1 ]] && return 0
    rclone config show "${REMOTO%%:*}" 2>/dev/null | grep -qE '^type[[:space:]]*=[[:space:]]*crypt$'
}

# Deja el resultado en ESTADO.txt; $1 = nombre de la última copia local
anotar_estado() {
    if [[ "$SUBIDA" == fallo ]]; then
        echo "AVISO $(date '+%F %T'): copia local OK ($1), pero no se pudo subir al destino externo ($REMOTO)" > "$ESTADO"
    elif [[ "$SUBIDA" == sin_cifrar ]]; then
        echo "AVISO $(date '+%F %T'): copia OK ($1), pero se subió SIN CIFRAR a $REMOTO (ver README: «Cifrar las copias»)" > "$ESTADO"
    else
        echo "OK $(date '+%F %T'): $1 + fotos/ ($(contar_fotos) fotos)" > "$ESTADO"
    fi
}

if [[ "${1:-}" == "--si-falta" ]] && compgen -G "$DESTINO/sigver_db_$(date +%Y-%m-%d)_*.dump" > /dev/null; then
    subir_a_drive con-fecha   # por si la subida de hoy falló (sin mensaje si no hay nada que subir)
    [[ "$SUBIDA" == nada ]] || anotar_estado "$(basename "$(ls -t "$DESTINO"/sigver_db_*.dump | head -1)")"
    exit 0
fi

echo "[$(date '+%F %T')] Copia de seguridad en $DESTINO"

# 1. Base de datos: formato comprimido de PostgreSQL (se restaura con pg_restore)
BASE="$DESTINO/sigver_db_$FECHA.dump"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$BASE.tmp"
# Si el archivo está roto, pg_restore --list falla: así nunca queda una copia inservible
docker compose exec -T db pg_restore --list < "$BASE.tmp" > /dev/null
mv "$BASE.tmp" "$BASE"
echo "  base de datos: $(du -h "$BASE" | cut -f1)"

# 2. Fotos de verificaciones, reclamos y equipos: se suman al espejo solo las nuevas.
#    Un contenedor de un solo uso lee el volumen de fotos y copia con "cp -n", que
#    no reescribe lo que ya está. Corre con el usuario de esta PC, así los archivos
#    de backups/fotos/ quedan a su nombre (sin sudo para leerlos o moverlos).
mkdir -p "$ESPEJO"
ANTES=$(contar_fotos)
docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" \
    -v "$ESPEJO:/espejo" --entrypoint cp web -a -n /app/media/. /espejo/
NUEVAS=$(( $(contar_fotos) - ANTES ))
echo "  fotos:         $NUEVAS $([[ $NUEVAS == 1 ]] && echo nueva || echo nuevas), $(contar_fotos) en total ($(du -sh "$ESPEJO" | cut -f1))"

# 3. Borrar las copias viejas de la base (el espejo de fotos no vence)
BORRADAS=$(find "$DESTINO" -maxdepth 1 -name 'sigver_*' -mtime +"$DIAS_A_GUARDAR" -print -delete | wc -l)
echo "  copias de más de $DIAS_A_GUARDAR días borradas: $BORRADAS"
# 4. Sesiones de la app ya vencidas (llaves de renovación de más de 7 días): no sirven
#    para nada y la tabla crecería sin límite. Si falla, la copia ya está hecha.
if docker compose exec -T web python manage.py flushexpiredtokens > /dev/null; then
    echo "  sesiones vencidas de la app: borradas"
else
    echo "  AVISO: no se pudieron borrar las sesiones vencidas (la copia está bien)"
fi
# 5. Copia fuera de esta PC
subir_a_drive
anotar_estado "$(basename "$BASE")"
echo "[$(date '+%F %T')] Listo"
