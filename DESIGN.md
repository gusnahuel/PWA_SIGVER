# SIGVER · Sistema de diseño

Cómo se ve y cómo se comporta SIGVER: la PWA de campo, la consulta en escritorio y el
admin de Django. Si algo de la interfaz no está acá, se sigue lo que ya hace la app.

## 1. Para quién y en qué condiciones

| Superficie | Quién | Para qué | Dónde |
|---|---|---|---|
| PWA en el celular | Técnicos de campo de la Regional Sur | Verificar ETC y reguladores, atender reclamos, agregar equipos | Al sol, con una mano, muchas veces **sin señal** |
| PWA en escritorio (≥ 1024 px con mouse) | Jefes y supervisores | **Solo consulta**: mapa, búsqueda, reclamos | Oficina |
| Admin de Django (Jazzmin) | Supervisores de zona y admin EAM | Asignar y validar reclamos, inventario, indicadores, usuarios | Oficina (también se abre en el celular) |

Las tres son **herramientas de trabajo**: lo primero es leer rápido, no equivocarse y no perder
lo cargado. La marca se nota en los detalles (azul y amarillo ANDE, el regulador del logo), no en adornos.

**La escena que manda:** un técnico parado junto a un regulador, a pleno sol, sin señal,
con el celular en una mano. Todo se decide pensando en él:
- botones grandes (mínimo 44 px, los principales 48–54 px);
- contraste alto y la opción elegida **rellena** (no basta un borde o una sombra);
- nada se pierde: sin señal se guarda en el celular, y «atrás» pregunta antes de descartar;
- los errores se quedan a la vista hasta que se tocan.

## 2. Marca

- **Logo: un regulador de tensión amarillo** (tres aisladores, tapa y tanque) con un sello azul
  y tilde blanca (equipo verificado), sobre azul ANDE. Reemplazó al pin con tilde, que era
  genérico: el regulador es el equipo propio de SIGVER. Es el único logo de SIGVER: carga, login, menú, ícono instalado, pestaña del navegador, admin e informe PDF.
  - `frontend/static/icons/icon.svg`: cuadrado redondeado (favicon y ícono «any»).
  - `frontend/static/icons/icon-maskable.svg`: fondo a sangre y dibujo dentro del 80 % central
    (Android lo recorta). También la usan el admin y el PDF.
  - Los PNG (`icon-192/512`, `icon-maskable-192/512`, `apple-touch-icon`) se generan desde
    esos SVG. Al cambiarlos, subir el `?v=` de los íconos en `index.html`, `manifest.json` y `sw.js`.
  - En `index.html` el mismo dibujo va en línea (carga, login y menú) con `viewBox="60 53 392 392"`,
    que lo encuadra sin el fondo.
  - Sin texto dentro del ícono: a 16 px no se lee.
- **Nombre:** «SIGVER». Pie: «ANDE · Operación de Distribución Regional Sur».

## 3. Variables (tokens)

**Una sola fuente:** `frontend/static/css/tokens.css`. La usan la PWA (`style.css`) y el
admin (`backend/static/sigver_admin/admin.css`, que solo las traduce a nombres de Bootstrap y
define el modo oscuro). Ningún color va escrito a mano fuera de ahí.

| Grupo | Variables |
|---|---|
| Marca | `--ande-blue` #002f6c, `--ande-blue-dark`, `--ande-blue-soft`, `--ande-yellow` #f5b000, `--ande-yellow-soft`, `--teal` (reguladores) |
| Superficies y texto | `--bg-color`, `--surface`, `--surface-muted`, `--text-main`, `--text-body`, `--text-muted`, `--text-faint` (≥ 4,6:1), `--border-color`, `--border-strong` |
| Estados | `--success`, `--warning`, `--danger`, `--info`, `--pending`, `--neutral` y sus `-soft` (contraste AA del texto sobre su fondo suave) |
| Mapa | `--mapa-etc-cerrado`, `--mapa-etc-abierto`, `--mapa-regulador`, `--mapa-problema`, `--mapa-yo` |
| Forma | `--radius-sm` 10, `--radius-md` 14, `--radius-lg` 20, `--radius-xl` 24; `--shadow-sm/md/lg` |
| Letra | `--font-sans`: Inter (alojada en `static/vendor/`, funciona sin internet) |

## 4. Qué color lleva cada estado

**La misma tabla en la PWA y en el admin.** Si se agrega un estado, se agrega en las dos.

| Qué | Tono | PWA (`.chip-…`) | Admin (`.sg-…`) |
|---|---|---|---|
| Reclamo abierto / asignado | info (azul) | `chip-info` | `sg-estado-abierto/asignado` |
| Reclamo en proceso | warning (naranja) | `chip-aviso` | `sg-estado-en_proceso` |
| Reclamo en validación | pending (violeta) | `chip-pendiente` | `sg-estado-pendiente_validacion` |
| Reclamo cerrado | success (verde) | `chip-ok` | `sg-estado-cerrado` |
| Reclamo rechazado | neutral (gris) | `chip-neutro` | `sg-estado-rechazado` |
| Prioridad crítica / alta / media / baja | danger / warning / info / neutral | `chip-peligro` / `chip-aviso` / `chip-info` / `chip-neutro` | `sg-prioridad-…` |
| Plazo vencido / vence en < 24 h / con tiempo | danger / warning / neutral | `chip-peligro` / `chip-aviso` / `chip-neutro` | `sg-plazo-…` |
| Sitio normal / observado / crítico o fuera de servicio | success / warning / danger | `chip-ok` / `chip-aviso` / `chip-peligro` | `sg-sitio-…` |
| Guardado en el celular, sin enviar | amarillo ANDE suave | `chip-sync` | — |

Reglas:
- **El amarillo ANDE no es un estado.** Es marca y significa «pendiente de envío». Nunca
  «prioridad media» ni «en validación».
- **El color nunca va solo:** siempre con texto (y, si es grave, con ícono).
- **Rojo = algo anda mal.** No se usa para decorar.
- En el mapa, el ETC **cerrado** es azul y el **abierto** amarillo (estado del seccionador, no
  alarma); el **problema** es el anillo rojo. La leyenda y los chips `chip-etc-…` usan los mismos colores.

## 5. Letra

Inter. Tamaños de la PWA:

| Uso | Tamaño / peso |
|---|---|
| Título de panel | 19 px / 800 |
| Nombre del equipo en la tarjeta | 20 px / 800 |
| Texto de campo (inputs) | **16 px** (menos hace que el iPhone haga zoom) |
| Cuerpo, filas | 14–15 px |
| Etiquetas de campo | 13 px / 700 |
| Ayudas, fechas, chips | 12–13 px |

En el admin manda Bootstrap (rem); los títulos de sección van a 1rem / 700.

**Mayúsculas:** en castellano, solo la primera letra («En proceso», «Fuera de servicio»).
No usar `text-transform: capitalize`. Los códigos del servidor (`FUERA_SERVICIO`) se muestran
con un nombre escrito a mano (ver `NOMBRES` en `mapa.js`, `NOMBRE_ESTADO` en `reclamos.js`).

## 6. Componentes (PWA)

- **Botones** (`.btn` + variante): `btn-primary` (azul, la acción principal), `btn-ghost`
  (gris, cancelar o volver), `btn-outline`, `btn-accent` (amarillo, acción secundaria
  destacada), `btn-success` (finalizar), `btn-danger` (borrar, descartar, cerrar sesión).
  Alto 48 px; `btn-submit` 54 px para el «Guardar» de un formulario. **Un solo sistema**: no
  crear clases de botón nuevas.
- **Opciones de un toque** (`.segmented[data-for]`): reemplazan a un `<select>` oculto que
  sigue siendo el valor del formulario. La elegida va **rellena de azul con texto blanco**. Con
  punto de color (`.segmented.estados`) para estados.
- **Chips** (`.chip` + tono): ver la tabla de la sección 4.
- **Panel** (`.bottom-sheet`): hoja inferior en el celular, panel lateral a la derecha en
  escritorio. El regulador usa `.pantalla` (pantalla completa por pasos):
  **Datos → Fotos → Equipos → Mediciones → Reclamo**. Equipos va antes porque casi siempre
  es solo revisar lo cargado (arranca con un resumen y «¿Cambió algo?»); las mediciones
  cambian en cada visita y deciden el reclamo, por eso van justo antes. Las pestañas permiten
  saltar a cualquier paso.
- **Modal** (`.modal-overlay` + `.modal-card`, `.form` si tiene campos).
- **Tarjetas** (`.tarjeta`), **avisos dentro de tarjetas** (`.popup-nota`, `.popup-nota.aviso`).
- **Avisos flotantes** (`showToast` en `ui.js`): `success` y `warning` se van a los 4 s;
  **`error` queda hasta que se toca** (X de 44 px, máximo 3 a la vista).

## 7. Cómo se comporta

Todo esto ya está en `frontend/static/js/ui.js`; usarlo en vez de reinventarlo.

| Necesito… | Usar | No usar |
|---|---|---|
| Preguntar antes de borrar o descartar | `await confirmar({ titulo, texto, aceptar })` | `confirm()` |
| Avisar que falta un dato | `marcarError(ancla, mensaje, [campos])` (mensaje debajo, campo en rojo, foco ahí; se borra al escribir) | `alert()` |
| Un formulario que no se pierda al cerrar | `protegerPanel(id, { form, extra })` al iniciar; `marcarPanelGuardado(id)` al guardar; cerrar con `pedirCierrePanel(id)` | `cerrarPanel` desde la X |
| Abrir un panel o modal | `abrirPanel` / `abrirModal` (foco al título, Escape, Tab atrapado, **«atrás» del celular**) | mostrar el elemento a mano |
| Mostrar el resultado de una acción | `showToast(texto, tipo)` | |

**Botón «atrás»:** mientras haya un panel, modal o el menú abierto, `ui.js` agrega una
entrada al historial; «atrás» cierra lo de arriba (y si es un formulario con datos, pregunta).
Con la app instalada, sin esto «atrás» sale de SIGVER.

**Sin señal primero:** verificaciones, altas de equipos y la evidencia de los reclamos
(«Iniciar trabajo» y «Finalizar») se guardan en la cola del celular (IndexedDB, `sync.js`) y
se envían solas, en el orden en que se cargaron. Guardar en el celular **es un éxito**
(aviso verde), no una advertencia. Lo que el servidor rechaza queda marcado y se ve en la tarjeta.

## 8. Cómo se escribe

- **Voseo** y frases cortas: «Sacá una foto», «Elegí el alimentador», «Pedile al administrador».
- Decir **qué pasó y qué hacer**: «Falta el valor (Ω).», «Sin señal: se guarda en el celular y
  se envía sola al recuperarla.»
- Los mensajes de error no culpan ni usan jerga («HTTP 400» solo como último recurso).
- Las mismas palabras en todos lados: **Usuario, Contraseña, Ingresar** (app y admin).
- Etiqueta visible siempre; el texto de ejemplo («Ej: 37008») es solo una ayuda, nunca la etiqueta.

## 9. Admin de Django

Jazzmin 3 (AdminLTE 4 / Bootstrap 5.3) con `backend/static/sigver_admin/admin.css`.
- Menú lateral azul ANDE con el ítem activo en amarillo, como la PWA en escritorio.
- Claro u oscuro según el sistema; los colores del modo oscuro están en `admin.css`.
- Inicio = **bandejas de trabajo** (`templates/admin/index.html`): cantidad grande en el color
  del tono, ícono con fondo suave. **Sin franjas laterales de color.**
- Estados con `etiqueta()` (`apps/operaciones/admin.py`) → `.sg-badge` (tabla de la sección 4).
- Login propio (`templates/admin/login.html`): etiquetas visibles, sin mayúscula automática en
  el usuario, mensajes en el mismo español que la app (`LoginAdminForm`).

## 10. Lo que no se hace

- `alert()` / `confirm()` / `prompt()` nativos.
- Colores escritos a mano fuera de `tokens.css` (en JS, leer el token con `getComputedStyle`).
- Franjas laterales de color (`border-left` grueso) en tarjetas o avisos.
- Amarillo como estado; rojo como decoración; el color como única señal.
- Texto de ejemplo en lugar de etiqueta.
- Zonas de toque de menos de 44 px.
- `text-transform: capitalize` (Title Case).
- Un segundo logo.

## 11. Publicar un cambio

1. CSS o JS de la PWA: `scripts/version.sh` (sube el `?v=`, el caché del service worker y corre
   `collectstatic`). Sin esto los celulares siguen con el código viejo.
2. CSS del admin: `collectstatic` (lo hace el mismo script).
3. **Templates de Django: reiniciar el contenedor web** (`docker compose restart web`); el
   servidor los guarda en memoria.
4. Íconos: subir su `?v=` (ver la sección 2).

## 12. Pendientes conocidos

- La barra inferior mezcla secciones con acciones: «Pendientes» sincroniza (no abre una
  pantalla) y «Perfil» repite el botón redondo de arriba.
- Quedan estilos escritos dentro del HTML en `index.html` y en algunos JS.
- Los modales chicos (termografía, ensayo PAT, unidad del banco) se cierran con «atrás» sin
  preguntar.
- Un envío de la cola rechazado por el servidor se puede reintentar desde «Pendientes», pero no
  descartar.
