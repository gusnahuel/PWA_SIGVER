# SIGVER

**Sistema Integrado de Gestión y Verificación de Equipos de Distribución**

Trabajo Final de Grado — ANDE (Administración Nacional de Electricidad)

---

## 📋 Descripción

PWA offline-first para la verificación en campo de equipos telecomandados (ETC) y reguladores de tensión, con gestión de reclamos, control de acceso basado en roles y sincronización diferida.

## 🧱 Stack

- **Backend:** Django 5 + Django REST Framework + JWT
- **Base de datos:** PostgreSQL 15 + PostGIS 3.3
- **Frontend:** JavaScript ES6 modules + Leaflet + Tailwind CSS v4
- **Offline:** IndexedDB + Service Worker (Workbox)
- **Contenedores:** Docker + Docker Compose + Nginx

## 📁 Estructura

```
sigver/
├── backend/   # API Django
├── frontend/  # PWA
├── nginx/     # Configuración del proxy inverso
├── scripts/   # Certificado local, ngrok, versión de la PWA, copia de seguridad
└── docs/      # Documentación y decisiones arquitectónicas
```

El sistema de diseño (colores, estados, componentes, cómo se escribe) está en [DESIGN.md](DESIGN.md).

## 🚀 Arranque (desarrollo)

```bash
# 1. Copiar variables de entorno
cp .env.example .env

# 2. Generar el certificado HTTPS (una sola vez; nginx no arranca sin él)
scripts/certificado-local.sh

# 3. Levantar contenedores (las migraciones se aplican solas al arrancar)
docker compose up -d --build

# 4. Crear superusuario
docker compose exec web python manage.py createsuperuser

# 5. Acceder desde esta PC (HTTP, sin advertencias de certificado)
# PWA:      http://localhost/
# Admin:    http://localhost/admin/
# API:      http://localhost/api/
# Desde celulares u otras PCs de la red: https://<IP-de-la-PC>/ (ver abajo)
```

### HTTPS y celulares de prueba

Fuera de `localhost`, los navegadores solo permiten service worker, GPS y cámara
con HTTPS de confianza. `scripts/certificado-local.sh` crea una autoridad
certificadora (CA) propia de SIGVER y firma con ella el certificado del servidor
(válido para `localhost` y la IP de la PC en la red).

1. **En cada celular, una sola vez:** abrir `http://<IP-de-la-PC>/sigver-ca.crt` e
   instalarla como certificado de CA (Android: Ajustes › Seguridad › Cifrado y
   credenciales › Instalar un certificado › Certificado de CA. iPhone: instalar el
   perfil y activarlo en Ajustes › General › Información › Ajustes de confianza).
2. Entrar a `https://<IP-de-la-PC>/`.

En la propia PC se usa `http://localhost/`: el navegador ya lo considera seguro,
así que no hace falta instalar la CA (solo si se quiere probar `https://` en la PC).

> nginx monta sus archivos de configuración uno por uno: después de editarlos,
> `docker compose restart nginx` (un `nginx -s reload` puede seguir leyendo la versión anterior).

Si cambia la IP de la PC, volver a correr el script (la CA se conserva, no hay que
reinstalarla) y `docker compose restart nginx`.

**Producción:** no se usa la CA local. Se copia el certificado real (de ANDE o de
Let's Encrypt) como `nginx/certs/servidor.crt` y `nginx/certs/servidor.key`, y se
usa `DJANGO_SETTINGS_MODULE=config.settings.prod` (cookies seguras y HSTS).
La carpeta `nginx/certs/` está en `.gitignore`: las claves privadas nunca van al repositorio.

### Pruebas por internet (supervisores, con wifi o datos móviles)

`scripts/ngrok.sh` publica SIGVER con ngrok: HTTPS válido, sin instalar la CA en
los celulares. Mientras corre, Django usa la configuración de producción (sin DEBUG),
solo acepta la dirección de ngrok y no se publican los puertos 8000 ni 5432
(`docker-compose.ngrok.yml`). Ctrl+C lo corta y vuelve al modo desarrollo.

1. **Una sola vez:** crear una cuenta gratis en ngrok, correr
   `ngrok config add-authtoken <TOKEN>` y poner el dominio fijo gratis de la cuenta
   en el `.env` (`NGROK_DOMAIN=algo.ngrok-free.app`). El dominio fijo importa:
   si cambiara, la app instalada en los celulares y su cola sin señal quedarían en la dirección vieja.
2. `scripts/ngrok.sh` y pasar a los supervisores `https://<NGROK_DOMAIN>/`.

Mientras está activo, en esta PC también se entra por la dirección de ngrok
(`http://localhost` redirige a HTTPS). La PC tiene que estar prendida y con internet.

### Publicar una versión nueva de la PWA

```bash
scripts/version.sh   # sube el ?v= en todos los archivos y corre collectstatic
```

### Copia de seguridad

`scripts/backup.sh` guarda en `backups/` la base de datos (`sigver_db_<fecha>.dump`) y
las fotos (`sigver_media_<fecha>.tar.gz`). Comprueba que la copia de la base se pueda leer
y borra las de más de 14 días. Al terminar, borra las sesiones vencidas de la app
(`flushexpiredtokens`), que ya quedaron guardadas en la copia. La carpeta `backups/` está en `.gitignore`.

**Automática, una vez por día** (`crontab -e` y agregar la línea). Corre cada hora pero
con `--si-falta` solo copia si todavía no hay una de hoy: si la PC estaba apagada o
suspendida, la copia se hace en la primera hora en que esté prendida.

```
0 * * * * /ruta/a/sigver/scripts/backup.sh --si-falta >> /ruta/a/sigver/backups/backup.log 2>&1
```

Una copia en el mismo disco no sirve si el disco se rompe: copiar `backups/` de vez en
cuando a un disco externo o a la nube, o guardarla ahí directamente con
`BACKUP_DIR=/media/disco/sigver scripts/backup.sh`.

**Restaurar** (reemplaza los datos actuales: hacer antes una copia de lo que haya):

```bash
docker compose stop web
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner' < backups/sigver_db_<fecha>.dump
docker compose start web
docker compose exec -T web tar xzf - -C /app < backups/sigver_media_<fecha>.tar.gz
```

### Registro de errores

`backend/logs/errores.log` guarda, con fecha, usuario y dirección del pedido:

- los **errores del servidor** (500), con el detalle técnico completo;
- los **envíos rechazados**: verificaciones o altas de equipos con datos inválidos.

Sobrevive a los reinicios de los contenedores (está en la carpeta del proyecto) y no
se sube a git. Durante el piloto conviene mirarlo cada mañana:

```bash
grep "^$(date +%F)" backend/logs/errores.log      # lo de hoy
tail -n 50 backend/logs/errores.log                # lo último
```

Ejemplo de línea:
`2026-12-02 09:14:31 WARNING [rmartinez] POST /api/operaciones/verificaciones-etc/ | apps.operaciones.views: Verificación rechazada ...`

## 📚 Documentación

- `docs/ARQUITECTURA.md`: decisiones arquitectónicas
- `docs/PROGRESO.md`: checklist de avance

## 🔐 Roles del sistema

| Rol | Qué hace |
|---|---|
| `tecnico_campo` | Verifica equipos desde el celular y registra problemas |
| `supervisor_zona` | Supervisa, asigna y cierra reclamos. Sin agencias asignadas ve todo el departamento |
| `admin_eam` | Administrador total |
| `consulta` | Solo lectura |
