#!/usr/bin/env bash
# ==========================================
# SIGVER - Prueba de restauración
# Restaura la última copia (o la que se indique) en una base TEMPORAL,
# compara la cantidad de filas de cada tabla con la base real y borra la temporal.
# Después comprueba que cada foto del sistema esté en el espejo backups/fotos/.
# No toca la base real ni las fotos. Conviene correrlo una vez por mes.
#
# Uso:  scripts/probar-restauracion.sh
#       scripts/probar-restauracion.sh backups/sigver_db_<fecha>.dump
# ==========================================
set -euo pipefail

cd "$(dirname "$0")/.."
DESTINO="${BACKUP_DIR:-$PWD/backups}"
COPIA="${1:-$(ls -t "$DESTINO"/sigver_db_*.dump 2>/dev/null | head -1)}"
[[ -f "$COPIA" ]] || { echo "No encontré ninguna copia en $DESTINO"; exit 1; }
PRUEBA="sigver_prueba_restauracion"

psql_db() {  # psql_db <base> <sql>: una consulta, salida sin adornos
    docker compose exec -T db sh -c "psql -U \"\$POSTGRES_USER\" -d $1 -tAc \"$2\""
}
borrar_prueba() {
    docker compose exec -T db sh -c "dropdb -U \"\$POSTGRES_USER\" --if-exists $PRUEBA 2>/dev/null" > /dev/null
}
trap borrar_prueba EXIT

echo "Copia: $COPIA ($(du -h "$COPIA" | cut -f1))"
borrar_prueba
docker compose exec -T db sh -c "createdb -U \"\$POSTGRES_USER\" $PRUEBA"
docker compose exec -T db sh -c "pg_restore -U \"\$POSTGRES_USER\" -d $PRUEBA --no-owner --exit-on-error" < "$COPIA"
echo "Restaurada en la base temporal $PRUEBA. Comparando con la base real..."

# Filas por tabla (conteo exacto). La base real puede tener datos cargados después
# de la copia: más filas en la real es normal; menos filas en la real, no.
CONTAR="SELECT string_agg(format('%s %s', t, (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from public.%I', t), false, true, '')))[1]::text), E'\n' ORDER BY t) FROM unnest(ARRAY(SELECT tablename FROM pg_tables WHERE schemaname='public')) t"
REAL="$(psql_db '"$POSTGRES_DB"' "$CONTAR")"
COPIADA="$(psql_db $PRUEBA "$CONTAR")"

TABLAS=0; IGUALES=0; DISTINTAS=0; FILAS=0
while read -r tabla n_copia; do
    n_real="$(awk -v t="$tabla" '$1==t {print $2}' <<< "$REAL")"
    TABLAS=$((TABLAS + 1)); FILAS=$((FILAS + n_copia))
    if [[ "$n_real" == "$n_copia" ]]; then
        IGUALES=$((IGUALES + 1))
    else
        DISTINTAS=$((DISTINTAS + 1))
        echo "  distinta: $tabla (copia $n_copia, real ${n_real:-no existe})"
    fi
done <<< "$COPIADA"

echo "Tablas restauradas: $TABLAS ($FILAS filas). Iguales a la base real: $IGUALES. Distintas: $DISTINTAS."
[[ $DISTINTAS -eq 0 ]] || echo "Las diferencias son normales solo si se cargaron o borraron datos después de la copia."
echo "OK: la copia de la base se puede restaurar."

# Fotos: toda foto del sistema tiene que estar en el espejo (el espejo puede tener
# de más: guarda también las que se borraron del sistema)
ESPEJO="$DESTINO/fotos"
EN_SISTEMA="$(docker compose exec -T web sh -c 'cd /app/media && find . -type f' | sort)"
EN_ESPEJO="$(cd "$ESPEJO" 2>/dev/null && find . -type f | sort || true)"   # vacío si todavía no hay espejo
FALTAN="$(comm -23 <(echo "$EN_SISTEMA" | sed '/^$/d') <(echo "$EN_ESPEJO" | sed '/^$/d'))"
N_SISTEMA=$(echo "$EN_SISTEMA" | sed '/^$/d' | wc -l)
if [[ -z "$FALTAN" ]]; then
    echo "OK: las $N_SISTEMA fotos del sistema están en $ESPEJO."
else
    echo "Fotos del sistema que no están en el espejo: $(echo "$FALTAN" | wc -l) de $N_SISTEMA"
    echo "$FALTAN" | head -5 | sed 's/^/  /'
    echo "Es normal solo para fotos subidas después de la última copia; si no, revisar backup.log."
fi
