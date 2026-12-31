# SIGVER

**Sistema Integrado de Gestión y Verificación de Equipos de Distribución**

Trabajo Final de Grado — ANDE (Administración Nacional de Electricidad)

---

## 📋 Descripción

PWA offline-first para la verificación en campo de equipos telecomandados (ETC) y reguladores de tensión, con gestión de reclamos, control de acceso basado en roles y sincronización diferida.

## 🧱 Stack

- **Backend:** Django 5 + Django REST Framework + JWT (Simple JWT, con rotación y revocación)
- **Panel de administración:** admin de Django con Jazzmin
- **Base de datos:** PostgreSQL 15 + PostGIS 3.3
- **Frontend:** JavaScript ES6 modules (sin framework) + Leaflet; CSS propio con variables compartidas con el admin (`tokens.css`)
- **Offline:** IndexedDB (cola de envíos) + Service Worker propio (`frontend/sw.js`)
- **Actas en PDF:** WeasyPrint
- **Contenedores:** Docker + Docker Compose + Nginx

## 📁 Estructura

```
sigver/
├── backend/   # API Django
├── frontend/  # PWA
├── nginx/     # Configuración del proxy inverso
├── scripts/   # Certificado local, ngrok, versión de la PWA, copia de seguridad, prueba de restauración y pruebas automáticas
└── docs/      # Arquitectura (ARQUITECTURA.md) e instalación en servidor (INSTALACION.md)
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

**Desarrollo y producción.** `docker-compose.yml` es la configuración de producción.
En esta PC, `docker compose` le suma solo `docker-compose.override.yml`, que activa la
recarga automática de Django al guardar un `.py`. En el modo ngrok y en el servidor no
hay recarga: después de cambiar código, `docker compose restart web`. En el servidor,
el `.env` lleva `COMPOSE_FILE=docker-compose.yml` para que no se sume el archivo de desarrollo.

La imagen de Docker instala solo `backend/requirements.txt`. Las herramientas de
desarrollo (ruff, pytest) van en el entorno virtual de la PC:
`pip install -r backend/requirements-dev.txt`.

**Pruebas automáticas:** `scripts/test.sh` (todas, unos 3 minutos) o
`scripts/test.sh apps.operaciones` (una app). Usan una base temporal y siempre la
configuración de desarrollo, así que funcionan también con el modo ngrok activo.

**Pruebas en el navegador (`e2e/`):** un celular simulado hace el recorrido del
técnico (regulador, ETC, errores que la app frena, guardado sin señal) y después
el supervisor revisa en el admin indicadores, historial, Excel y acta PDF. Levantan
la app como en producción (nginx, gunicorn y PostGIS) con una base que borran y
cargan en cada corrida. Las corre el CI; en una PC con Linux, nginx y Node 22:
`cd e2e && npm ci && npx playwright install chromium && ./correr.sh`
(con `DB_NAME`, `DB_USER`, etc. de una base **solo para esto**).

**Integración continua:** GitHub Actions corre ruff, el control de migraciones,
la sintaxis de la PWA, todas las pruebas contra PostGIS y las pruebas en el
navegador en cada push (`.github/workflows/ci.yml`). Si estas fallan, el informe
con capturas queda como artefacto `e2e-informe` de la corrida.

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
solo acepta la dirección de ngrok, no se publican los puertos 8000 ni 5432 y nginx
atiende solo a esta PC: los demás equipos, incluso los de la red local, entran por
ngrok (`docker-compose.ngrok.yml`). Ctrl+C lo corta y vuelve al modo desarrollo.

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

Hay que correrlo cada vez que cambia algo de `frontend/`. Si se olvida, el CI
falla (`scripts/control-version.sh`, que también se puede correr antes de subir).

### Copia de seguridad

`scripts/backup.sh` guarda en `backups/`:
- **La base de datos:** una copia por día (`sigver_db_<fecha>.dump`). Comprueba que se
  pueda leer y borra las de más de 14 días.
- **Las fotos:** una carpeta espejo (`backups/fotos/`) a la que cada día se suman solo las
  fotos nuevas. Una foto subida nunca cambia, así que no hace falta copiarlas todas cada
  día. El espejo no borra: una foto eliminada en el sistema sigue en la copia. Al terminar, borra las sesiones vencidas de la app
(`flushexpiredtokens`), que ya quedaron guardadas en la copia. La carpeta `backups/` está en `.gitignore`.

**Automática, una vez por día** (`crontab -e` y agregar la línea). Corre cada hora pero
con `--si-falta` solo copia si todavía no hay una de hoy: si la PC estaba apagada o
suspendida, la copia se hace en la primera hora en que esté prendida.

```
0 * * * * /ruta/a/sigver/scripts/backup.sh --si-falta >> /ruta/a/sigver/backups/backup.log 2>&1
```

**Copia fuera de la PC (Google Drive).** Una copia en el mismo disco no sirve si el disco
se rompe. Con [rclone](https://rclone.org) configurado, cada copia nueva de la base se sube sola
a la carpeta `SIGVER-copias` de Drive, donde se guarda 90 días, y las fotos nuevas a
`SIGVER-copias/fotos`. Si no hay internet, se reintenta
en la próxima hora. Configuración, una sola vez:

```bash
sudo apt install rclone
rclone config    # n (nuevo) → nombre: sigver-drive → tipo: drive → Enter en todo lo demás;
                 # se abre el navegador para autorizar la cuenta de Google
scripts/backup.sh   # la primera copia ya debe decir "Google Drive: subida"
```

Sin rclone configurado, la copia sigue funcionando igual y este paso no hace nada.
Los respaldos tienen datos personales del personal (nombres, usuarios, contraseñas
cifradas): en la instalación de ANDE, usar el destino que defina el área de informática
(`BACKUP_REMOTO=<remoto>:<carpeta>`) y no una cuenta personal.

**Cifrar las copias.** Drive guarda lo que se sube tal cual: quien acceda a la cuenta
ve la base completa. Con un remoto `crypt` de rclone, los archivos (y sus nombres) se
cifran en esta PC antes de subir. Mientras el remoto no cifre, `backup.sh` sube igual
pero deja el estado en `AVISO` (y `--estado` sale con error), así no queda olvidado.
Configuración, una sola vez, sobre el remoto `sigver-drive` de arriba:

```bash
rclone config    # n (nuevo) → nombre: sigver-cifrado → tipo: crypt
                 # remote: sigver-drive:SIGVER-copias-cifradas
                 # filename_encryption: standard · directory_name_encryption: true
                 # password: g (generar) y anotarla; password2: g y anotarla también
```

**Las dos claves son la única forma de leer las copias:** guardarlas fuera de esta PC
(gestor de contraseñas o sobre cerrado). Sin ellas, las copias de Drive no sirven.

Después, en el crontab, agregar el destino cifrado antes del comando:

```
0 * * * * BACKUP_REMOTO=sigver-cifrado:copias /ruta/a/sigver/scripts/backup.sh --si-falta >> /ruta/a/sigver/backups/backup.log 2>&1
```

Comprobar que se puede leer una copia (rclone descifra al bajar) y recién entonces
borrar la carpeta vieja sin cifrar:

```bash
BACKUP_REMOTO=sigver-cifrado:copias scripts/backup.sh   # debe terminar sin el AVISO de cifrado
rclone ls sigver-cifrado:copias                          # nombres legibles: rclone descifra
rclone purge sigver-drive:SIGVER-copias                  # borra las copias viejas sin cifrar
```

Si el destino ya está protegido de otra forma (por ejemplo, un servidor interno de ANDE
con el disco cifrado), `BACKUP_SIN_CIFRAR=1` en la misma línea del crontab quita el aviso.

**¿Salió bien la última copia?** `scripts/backup.sh --estado` muestra el resultado
guardado en `backups/ESTADO.txt` (OK, AVISO si no se pudo subir a Drive, o FALLO).
Termina con error si la copia falló o si no hubo ninguna en 26 horas, así que una
herramienta de monitoreo puede usarlo para avisar.

**Probar que las copias sirven** (una vez por mes): `scripts/probar-restauracion.sh`
restaura la última copia en una base temporal, compara tabla por tabla con la real y la
borra. No toca los datos reales.

**Restaurar** (reemplaza los datos actuales: hacer antes una copia de lo que haya):

```bash
docker compose stop web
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner' < backups/sigver_db_<fecha>.dump
docker compose start web
docker compose cp backups/fotos/. web:/app/media/     # fotos: agrega las que falten
```

### Avisos al supervisor

Los supervisores reciben un aviso cuando una verificación reporta una falla nueva,
cuando la falla vuelve a aparecer (con más prioridad o mientras el trabajo espera
validación), cuando un técnico envía un trabajo a validar y cuando un reclamo se
pasa del plazo. Los ven en el inicio del admin (y en **Operación › Avisos**) y en la
app, arriba de la lista de reclamos. Les llegan a los supervisores de la agencia del
reclamo y a los que ven todo el departamento; nunca a quien hizo el cambio.

**Por correo (opcional):** completar en `.env` `SIGVER_AVISOS_CORREO=True`, el
servidor de correo (`EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`,
`EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`) y `SIGVER_URL_PUBLICA` (para el
enlace al reclamo), y cargar el correo de cada supervisor en su usuario. Para que
el aviso de los vencidos salga aunque nadie entre al sistema, agregar al crontab:

```
0 * * * * cd /ruta/a/PWA_SIGVER && docker compose exec -T web python manage.py revisar_avisos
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

- `docs/ARQUITECTURA.md`: arquitectura, modelo de datos y decisiones de diseño con sus razones
- `docs/INSTALACION.md`: instalación en un servidor, actualización y mantenimiento
- `docs/manual/`: manual de usuario (guía del técnico y del supervisor, con capturas y PDF)
- `DESIGN.md`: diseño visual (colores, tipografía, componentes)

## 🔐 Roles del sistema

| Rol | Qué hace |
|---|---|
| `tecnico_campo` | Verifica equipos desde el celular y registra problemas |
| `supervisor_zona` | Supervisa, asigna y cierra reclamos. Sin agencias asignadas ve todo el departamento |
| `admin_eam` | Administrador total |
| `consulta` | Solo lectura |
