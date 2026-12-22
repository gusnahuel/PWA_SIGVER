# Instalación de SIGVER en un servidor

Guía para instalar SIGVER en un servidor de ANDE, mantenerlo y actualizarlo.
Para el entorno de desarrollo, ver el README. Las razones de cada decisión técnica
están en `docs/ARQUITECTURA.md`.

---

## 0. Cómo está armado

Tres contenedores de Docker, en una red interna propia:

```
Internet / VPN
      │  443 (HTTPS) y 80 (solo redirige a HTTPS)
      ▼
┌──────────┐  red interna   ┌──────────────────────┐  red interna  ┌────────────────────┐
│  nginx   │ ─────────────► │  web                 │ ────────────► │  db                │
│          │                │  Django + gunicorn   │               │  PostgreSQL 15     │
│ sirve la │                │  API, admin, PDF     │               │  + PostGIS 3.3     │
│ app y    │                └──────────────────────┘               └────────────────────┘
│ las fotos│                  escucha solo en 127.0.0.1:8000         escucha solo en 127.0.0.1:5432
└──────────┘                  (diagnóstico desde el servidor)        (diagnóstico desde el servidor)
```

| Dónde queda guardado | Qué es |
|---|---|
| Volumen `pgdata` | La base de datos |
| Volumen `media_data` | Las fotos de verificaciones, reclamos y equipos |
| Volumen `static_data` | Archivos del admin (se regeneran solos al arrancar) |
| `/opt/sigver/.env` | Claves y configuración |
| `/opt/sigver/nginx/certs/` | Certificado HTTPS |
| `/opt/sigver/backups/` | Copias de seguridad diarias |
| `/opt/sigver/backend/logs/errores.log` | Errores y envíos rechazados |

Los tres servicios se reinician solos si se caen o si se reinicia el servidor
(`restart: unless-stopped`), siempre que Docker arranque con el sistema (ver 2).

## 1. Antes de empezar: decisiones del área de informática

| Tema | Qué hay que definir |
|---|---|
| **Acceso desde campo** | Los técnicos envían verificaciones con datos móviles. El servidor tiene que ser accesible desde internet en el puerto 443, o los celulares tienen que entrar por una VPN de ANDE. |
| **Dirección** | Un nombre fijo, por ejemplo `sigver.ande.gov.py`, con su registro DNS. |
| **Certificado HTTPS** | Emitido para ese nombre: el de ANDE o uno de Let's Encrypt. Sin HTTPS de confianza, la app no se instala ni usa la cámara ni el GPS. |
| **Destino de las copias** | Dónde se guarda la copia diaria fuera del servidor: un servidor de respaldo de ANDE o un almacenamiento en la nube aprobado. |
| **Quién recibe las alertas** | Una persona o un buzón que reciba los avisos de copia fallida, disco lleno o servicio caído (ver 4.3 y 8). |

## 2. Requisitos del servidor

- **Sistema:** Linux con **Docker Engine** y el complemento **Docker Compose** (versión 2.24 o posterior).
- **Git**, para descargar y actualizar el código.
- **Docker arranca con el sistema:**
  ```bash
  sudo systemctl enable --now docker
  ```
- **Usuario administrador:** un usuario del sistema administra SIGVER, por ejemplo `sigver`. Tiene que estar en el grupo `docker`. Todos los comandos de esta guía se corren con ese usuario, desde `/opt/sigver` y sin `sudo`:
  ```bash
  sudo useradd -m -s /bin/bash sigver
  sudo usermod -aG docker sigver
  sudo mkdir -p /opt/sigver && sudo chown sigver:sigver /opt/sigver
  ```
  Estar en el grupo `docker` equivale a tener permisos de administrador sobre el servidor. Por eso ese usuario tiene que ser solo para esto.
- **Zona horaria del servidor:** Paraguay. El cron de las copias usa la hora del servidor; los contenedores ya usan la de Paraguay.
  ```bash
  sudo timedatectl set-timezone America/Asuncion
  ```
- **Puertos:** solo el **80** y el **443** abiertos hacia los usuarios (ver 8).
- **Recursos, como orientación:**
  - 2 núcleos y 2 GB de RAM.
  - Disco: 20 GB para empezar. Lo que crece son las fotos y sus copias (ver 4.4).

## 3. Instalación

### 3.1 Descargar el código

```bash
git clone <repositorio> /opt/sigver
cd /opt/sigver
```

### 3.2 Configurar el `.env`

```bash
cp .env.example .env
chmod 600 .env        # solo el usuario sigver lo puede leer
```

Completar estos valores (las líneas de `NGROK_DOMAIN` y `VITE_API_BASE_URL` no se usan en el servidor):

| Variable | Valor en el servidor |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
| `DJANGO_DEBUG` | `False` |
| `DJANGO_SECRET_KEY` | Una clave nueva (ver abajo). Nunca la de desarrollo. |
| `DJANGO_ALLOWED_HOSTS` | `sigver.ande.gov.py,localhost`. `localhost` queda solo para los diagnósticos desde el propio servidor. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://sigver.ande.gov.py` |
| `DJANGO_CORS_ALLOWED_ORIGINS` | vacío (la app y la API están en la misma dirección) |
| `DB_PASSWORD` | Una contraseña nueva y larga |
| `COMPOSE_FILE` | `docker-compose.yml`. **Hay que quitar el `#` de esa línea**: sin eso se usa la configuración de desarrollo. Se comprueba en 3.4. |

Para generar la clave y la contraseña:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
```

Hay que guardar una copia del `.env` completo en el gestor de contraseñas o la bóveda de
secretos de ANDE. **No va en las copias diarias**, que pueden salir del servidor. Si el
`.env` se pierde:
- **Clave de Django (`DJANGO_SECRET_KEY`):** se genera una nueva. Nada queda inaccesible, porque la clave no cifra datos. El efecto es que se cierran todas las sesiones: la app y el admin piden iniciar sesión otra vez.
- **Contraseña de la base:** está guardada dentro de la base. Sin el `.env` hay que restablecerla. Por eso conviene tener la copia.

### 3.3 Instalar el certificado HTTPS

**Antes de levantar el sistema:** nginx no arranca si no encuentra el certificado.
Copiar el certificado y su clave con estos nombres exactos:

```bash
mkdir -p nginx/certs
cp <certificado-con-cadena> nginx/certs/servidor.crt   # incluir la cadena intermedia
cp <clave-privada>          nginx/certs/servidor.key
chmod 600 nginx/certs/servidor.key
```

No usar `scripts/certificado-local.sh`: ese script es solo para pruebas en una red local.

Una vez que el sistema funciona con HTTPS, los navegadores quedan obligados a usar
HTTPS en esa dirección durante un año (HSTS). Por eso hay que instalar el certificado
definitivo antes de dar acceso a los usuarios.

### 3.4 Levantar el sistema y comprobarlo

```bash
docker compose config | grep -c -- --reload      # tiene que dar 0 (configuración de producción)
docker compose up -d --build
```

Al arrancar, el sistema:
- crea las tablas de la base de datos;
- carga los datos fijos: secciones regionales, agencias, tipos de falla de ETC y puntos de termografía;
- crea el grupo "Supervisores de zona" con sus permisos.

Comprobaciones técnicas:

```bash
docker compose ps                                 # los tres servicios "Up"; db "healthy"
docker compose exec web python manage.py check --deploy
curl -sI https://sigver.ande.gov.py/ | head -1   # HTTP/2 200
sudo ss -tlnp                                     # desde fuera de 127.0.0.1, solo 80, 443 y SSH
```

`check --deploy` no tiene que mostrar errores. Puede mostrar avisos: se leen y se decide
si corresponden.

### 3.5 Cargar el inventario y los usuarios

**Opción recomendada: restaurar una copia del sistema de pruebas.** Trae el
inventario tal como quedó revisado (ubicaciones corregidas, reguladores agregados),
el personal y los usuarios.

La restauración **reemplaza la base completa**. Los datos fijos que se cargaron al
arrancar (secciones, agencias, tipos de falla) se borran y quedan los de la copia,
que ya los trae. Por eso se hace inmediatamente después de 3.4, antes de que nadie cargue datos:

```bash
# Copiar al servidor un archivo sigver_db_<fecha>.dump hecho con scripts/backup.sh
docker compose stop web
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner' < sigver_db_<fecha>.dump
docker compose start web          # al arrancar aplica las migraciones que falten
```

Después de restaurar, conviene:
- cambiar la contraseña de todos los usuarios;
- borrar en el admin las verificaciones y los reclamos de prueba, si los hubiera.

**Alternativa: cargar desde las planillas Excel.** Los comandos `importar_*`
(`docker compose exec web python manage.py help importar_sitios`) cargan el
inventario desde las planillas de `backend/data/`. Cada uno tiene `--dry-run` para
ver los cambios antes de guardarlos. Las correcciones hechas después en el sistema
de pruebas no están en las planillas, así que habría que repetirlas.

### 3.6 Crear el primer administrador

Solo si no se restauró una copia (la copia ya trae usuarios):

```bash
docker compose exec web python manage.py createsuperuser
```

Entrar a `https://sigver.ande.gov.py/admin/` con ese usuario y cambiarle la contraseña
inicial: menú del usuario, "Cambiar contraseña". El resto de los usuarios se crea desde
el admin, en "Usuarios y accesos". A cada uno se le asigna un rol y sus agencias.

### 3.7 Prueba completa antes de entregar

Desde un celular con datos móviles, sin wifi de ANDE:

1. Abrir `https://sigver.ande.gov.py/`, instalar la app e iniciar sesión con un **técnico**.
2. En el menú, comprobar el número de versión ("Versión N").
3. Verificar un ETC con foto y GPS. Debe enviarse sin errores.
4. Poner el celular en modo avión, verificar otro ETC y volver a conectar. El envío pendiente se tiene que mandar solo.
5. En una PC, entrar al admin con un **supervisor**. Las dos verificaciones tienen que aparecer, con foto y distancia al equipo.
6. Descargar el acta en PDF de una de ellas.
7. Con el supervisor, confirmar que no ve agencias que no tiene asignadas.
8. Borrar en el admin, con el administrador, las verificaciones de esta prueba.

## 4. Copias de seguridad

### 4.1 Copia diaria automática

Con `crontab -e`, en el usuario `sigver`:

```
0 * * * * /opt/sigver/scripts/backup.sh --si-falta >> /opt/sigver/backups/backup.log 2>&1
```

El script corre cada hora, pero copia una sola vez por día. Además:
- **Base de datos:** una copia por día; se conservan 14 días en el servidor.
- **Fotos:** se suman a la carpeta espejo `backups/fotos/` solo las nuevas. Una foto
  subida nunca cambia, así que basta con una copia de cada una. El espejo no borra
  nada: una foto eliminada en el sistema sigue en la copia.
- borra las sesiones vencidas de la app;
- si hay un destino externo configurado, sube ahí cada copia nueva.

### 4.2 Destino externo

La copia se sube con [rclone](https://rclone.org), que funciona con servidores SFTP,
almacenamiento S3, Google Drive y otros destinos.
1. Instalar rclone: `sudo apt install rclone`.
2. Configurar con `rclone config` un remoto hacia el destino que defina ANDE.
3. Indicarlo en el crontab. La variable va **en la misma línea y antes del comando**:

```
0 * * * * BACKUP_REMOTO=respaldo-ande:sigver /opt/sigver/scripts/backup.sh --si-falta >> /opt/sigver/backups/backup.log 2>&1
```

En el destino, las copias de la base se guardan 90 días (`DIAS_EN_DRIVE=90`, se cambia
igual que `BACKUP_REMOTO`), y las fotos van a la subcarpeta `fotos/`, sin vencimiento:
cada día se suben solo las nuevas.
Si la subida falla, se reintenta cada hora hasta que funcione.

Las copias tienen datos personales y contraseñas cifradas. Si el destino no cifra por
sí mismo, conviene un remoto `crypt` de rclone sobre él (ver README, «Cifrar las copias»):
mientras el remoto no sea de ese tipo, el estado queda en `AVISO`. Si el destino ya está
protegido (disco cifrado, acceso restringido), `BACKUP_SIN_CIFRAR=1` en el crontab lo acepta.

### 4.3 Alerta si la copia falla

Cada corrida deja su resultado en `backups/ESTADO.txt`:

| Estado | Qué significa |
|---|---|
| `OK` | Se hizo la copia y, si hay destino externo, se subió. |
| `AVISO` | Se hizo la copia, pero no se pudo subir al destino externo, o se subió sin cifrar. |
| `FALLO` | La copia no se completó. |

```bash
scripts/backup.sh --estado
```

Muestra el estado y termina con error si la última copia no está OK o si no hubo
ninguna en 26 horas. Se puede conectar a la herramienta de monitoreo de ANDE (Zabbix,
Nagios u otra) como un control que corre ese comando. Si no hay ninguna, sirve un aviso
por correo desde cron. Requiere que el servidor pueda enviar correo:

```
MAILTO=soporte@ande.gov.py
30 8 * * * /opt/sigver/scripts/backup.sh --estado > /dev/null || /opt/sigver/scripts/backup.sh --estado
```

Si todo está bien, no hay salida y no llega nada. Si hay un problema, cron manda el estado por correo.

### 4.4 Espacio que ocupan

- **Base de datos:** chica. Unos 200 KB hoy, sin verificaciones. Crece de a poco.
- **Fotos:** cada foto pesa unos 100 a 200 KB. Una verificación de regulador tiene varias; una de ETC, una.
- **Copia de las fotos:** cada foto está una sola vez en el espejo, así que ocupa lo mismo que las fotos del sistema, más las que se hayan borrado.

Ejemplo: con 20 verificaciones por día y 4 fotos de 150 KB cada una, se suman unos
12 MB de fotos por día, unos 4 GB por año. En el servidor eso ocupa unos 4 GB en el
sistema y otros 4 GB en la copia, y lo mismo en el destino externo.

Para ver lo que ocupa:

```bash
du -sh backups/
docker system df -v | grep -E "VOLUME|sigver"
```

### 4.5 Comprobar que las copias sirven

Una vez por mes:

```bash
scripts/probar-restauracion.sh
```

Restaura la última copia en una **base temporal aparte**, compara tabla por tabla con
la base real y borra la temporal. Después comprueba que cada foto del sistema esté en
el espejo `backups/fotos/`. **No toca los datos de producción.**

## 5. Actualizar a una versión nueva

El sistema queda **sin servicio unos 10 a 30 segundos**, mientras se reinicia Django.
Los celulares no pierden nada: lo que se envía en ese momento queda en su cola y se
manda solo después. Igual conviene actualizar fuera del horario de trabajo de campo.

```bash
cd /opt/sigver
scripts/backup.sh                       # 1. copia antes de tocar nada (anotar el nombre del archivo)
git pull                                # 2. código nuevo
diff <(grep -oE '^#? ?[A-Z_]+=' .env.example | tr -d '# ' | sort) \
     <(grep -oE '^#? ?[A-Z_]+=' .env | tr -d '# ' | sort)
                                        # 3. variables nuevas: las líneas con "<" faltan en el .env
docker compose up -d --build            # 4. reconstruye y reinicia (aplica las migraciones solo)
docker compose restart nginx            # 5. solo si cambió algo en nginx/
docker compose ps                       # 6. comprobar que los tres están "Up"
```

Los celulares reciben la versión nueva solos, la próxima vez que abren la app con
conexión. Aparece un aviso de "versión nueva" y el número cambia en el menú
("Versión N"). Antes de cada entrega, quien desarrolla sube ese número con `scripts/version.sh`.

### Si algo sale mal: volver a la versión anterior

**Si la versión nueva no cambió la base de datos**, alcanza con volver al código anterior:

```bash
git log --oneline -5                    # buscar la versión anterior
git checkout <versión anterior>
docker compose up -d --build
```

**Si la versión nueva cambió la base de datos, o una migración falló**, hay que volver
también a la base. Cada migración que falla se deshace sola, pero las anteriores del mismo
lote quedan aplicadas, así que la base puede quedar en un estado intermedio. Para volver
al estado anterior:

```bash
git checkout <versión anterior>
docker compose stop web
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner' < backups/sigver_db_<fecha del paso 1>.dump
docker compose up -d --build
```

**Se pierde lo que se cargó entre la copia del paso 1 y la restauración.** Por eso conviene
actualizar en un horario sin actividad. Las verificaciones que todavía estaban en la cola de
los celulares no se pierden: se envían después.

## 6. Mantenimiento

| Qué | Cómo |
|---|---|
| Ver si está funcionando | `docker compose ps` |
| Mensajes de Django | `docker compose logs --tail 100 web` |
| Accesos y errores de nginx | `docker compose logs --tail 100 nginx` |
| Errores y envíos rechazados | `backend/logs/errores.log` (fecha, usuario, qué se rechazó y por qué) |
| Estado de la última copia | `scripts/backup.sh --estado` |
| Reiniciar | `docker compose restart` |
| Apagar todo (mantenimiento del servidor) | `docker compose down`. Los datos quedan en los volúmenes; se vuelve a levantar con `docker compose up -d`. **Nunca** agregar `-v`: borra la base y las fotos. |
| Renovar el certificado | Reemplazar los archivos de `nginx/certs/` y `docker compose restart nginx` (ver 8) |
| Espacio en disco | `df -h`, `du -sh backups/` y `docker system df` |

**Registros:**
- **Docker:** se rotan solos, con un máximo de 3 archivos de 10 MB por servicio. Incluyen los accesos de nginx.
- **`errores.log`:** solo registra problemas, así que crece poco. Lo escribe el contenedor como `root`; para leerlo alcanza con `cat`, y para vaciarlo hace falta `sudo truncate -s 0 backend/logs/errores.log`.

**Mudar a otro servidor:**
1. En el servidor nuevo, instalar siguiendo los pasos 2 a 3.4, con el mismo `.env` y el mismo certificado.
2. En el servidor viejo, hacer una copia final con `scripts/backup.sh`.
3. Copiar la carpeta `backups/` al servidor nuevo. Ahí, restaurar la base como en 3.5, y las fotos así:
   ```bash
   docker compose cp backups/fotos/. web:/app/media/
   ```
4. Cambiar el DNS para que la dirección apunte al servidor nuevo.

## 7. Seguridad: lo que ya está resuelto

- Solo nginx (puertos 80 y 443) recibe conexiones de afuera. La base de datos y Django
  escuchan únicamente dentro del servidor (`127.0.0.1`).
- Todo el tráfico va por HTTPS. HTTP redirige a HTTPS, salvo en `localhost`.
- Con `DEBUG=False`, un error no muestra código ni datos al usuario.
- **Sesiones:** la de la app dura como máximo 7 días sin uso. Cerrar sesión o cambiar
  la contraseña la invalida en todos los dispositivos.
- **Permisos:** cada usuario ve y modifica solo lo de sus agencias, según su rol.
  El mismo filtro se aplica en la app y en el admin.
- **Intentos de contraseña:**
  - Tras 5 intentos fallidos desde una misma dirección, ese usuario queda bloqueado 15 minutos en esa dirección, tanto en la app como en el admin.
  - Además, el inicio de sesión acepta como máximo 10 intentos por minuto desde una misma dirección.
- El `.env` (contraseñas y clave) no está en el repositorio.

## 8. Responsabilidad de infraestructura

Esto depende de las herramientas y políticas de ANDE. SIGVER no lo resuelve, pero el
servidor lo necesita:

| Tema | Qué hace falta | Cómo verificarlo |
|---|---|---|
| **Firewall** | Permitir solo 80, 443 y SSH (`ufw allow 80,443/tcp`, `firewalld` o reglas de red). Docker abre sus puertos por fuera de `ufw`; por eso SIGVER solo publica 80 y 443, y lo demás en `127.0.0.1`. | `sudo ss -tlnp` y un escaneo desde otra máquina |
| **SSH** | Acceso solo con clave, sin contraseña ni ingreso directo como `root`. Opcional: `fail2ban`. | `sudo sshd -T \| grep -E "passwordauth\|permitroot"` |
| **Actualizaciones del sistema** | Parches de seguridad automáticos (`unattended-upgrades` en Ubuntu/Debian). | `systemctl status unattended-upgrades` |
| **Renovación del certificado** | Con Let's Encrypt (vence cada 90 días): `certbot` con renovación automática, que deja los archivos en `nginx/certs/` y reinicia nginx. nginx ya atiende `/.well-known/acme-challenge/` desde la carpeta `/var/www/acme` del contenedor; hay que agregar en `docker-compose.yml` un volumen que monte ahí la carpeta de desafíos de certbot. Con un certificado de ANDE: el procedimiento interno. | `openssl x509 -enddate -noout -in nginx/certs/servidor.crt` |
| **Monitoreo y alertas** | Avisar al responsable si: el disco pasa el 80 %, el certificado vence en menos de 15 días, la copia falla (`scripts/backup.sh --estado`, ver 4.3) o el sitio no responde (`https://sigver.ande.gov.py/admin/login/` debe dar 200). | La herramienta de monitoreo de ANDE |
| **Límite de pedidos en nginx** | Opcional: `limit_req` en nginx, además del límite que ya tiene la API. | — |
