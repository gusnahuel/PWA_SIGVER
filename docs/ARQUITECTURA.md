# Arquitectura de SIGVER

Decisiones de arquitectura del sistema y sus razones (ADR: *Architecture Decision Records*).
Cada decisión dice qué se eligió, por qué, y qué se descartó cuando corresponde.
El uso del sistema está en el README; el diseño visual, en DESIGN.md.

---

## 1. Contexto

ANDE necesita registrar en forma digital las verificaciones en campo de los
**reguladores de tensión** y los **equipos telecomandados (ETC)** de la red de
distribución, y hacer el seguimiento de los reclamos que surgen de ellas.

Inventario cargado en el sistema:

| Elemento | Cantidad |
|---|---|
| Secciones regionales | 3 (Encarnación, Misiones, Pilar) |
| Agencias | 16 |
| Subestaciones | 19 |
| Alimentadores | 90 |
| Sitios de reguladores | 54 |
| Equipos telecomandados (ETC) | 313 |

Los técnicos trabajan en rutas y zonas rurales con poca o ninguna señal, con el
celular en la mano y a pleno sol. Por eso la aplicación tiene que funcionar sin
conexión y enviar lo pendiente cuando vuelve la red.

---

## 2. Arquitectura general

```
Celular (PWA)                         Servidor (Docker Compose)
┌──────────────────────┐   HTTPS    ┌─────────────────────────────────────────┐
│ Interfaz (JS ES6)    │──────────► │ nginx ── archivos de la PWA              │
│ Service Worker       │            │   │                                      │
│ IndexedDB (cola)     │            │   └──► Django + DRF (gunicorn)           │
└──────────────────────┘            │          ├── API REST (JWT)              │
                                    │          ├── Admin (Jazzmin)             │
PC de supervisores (navegador) ───► │          └── Actas PDF (WeasyPrint)      │
                                    │               │                          │
                                    │               ▼                          │
                                    │        PostgreSQL 15 + PostGIS 3.3       │
                                    └─────────────────────────────────────────┘
```

---

## 3. Modelo de datos (resumen)

```
SeccionRegional
├── Agencia
│   └── Personal ─────────── (1:1 opcional) Usuario
└── SubEstacion
    └── Alimentador
        ├── Sitio (pertenece a una Agencia)
        │   └── Componente (regulador)
        │       ├── ElementoEquipo (1:N)
        │       └── Verificacion (1:N)
        │           ├── MedicionTermografia (1:N) ── PuntoInspeccionTermografia
        │           └── EnsayoPAT (1:N)
        │               └── LecturaPAT (1:N)
        └── EquipoETC
            └── VerificacionETC (1:N) ── TipoFallaETC (N:M)

Reclamo (de una Verificacion/Componente o de una VerificacionETC/EquipoETC)
└── HistorialReclamo (1:N): cada cambio de estado, con usuario, fecha y motivo

Usuario
├── rol
└── agencias_asignadas (N:M con Agencia)
```

---

## 4. Decisiones

### ADR-001: Aplicación web instalable (PWA) en lugar de aplicación nativa
**Decisión:** Progressive Web App.
**Razones:** un solo desarrollo para Android, iPhone y PC; se instala desde el
navegador sin pasar por una tienda de aplicaciones; se actualiza sola; tiene acceso
a cámara, GPS y almacenamiento local, y funciona sin conexión gracias al Service Worker.
**Descartado:** aplicación nativa (dos desarrollos y publicación en tiendas).

### ADR-002: Django + Django REST Framework en el servidor
**Decisión:** Django 5 con Django REST Framework.
**Razones:** ORM maduro, panel de administración incluido, soporte geográfico
nativo (GeoDjango) y amplia documentación.

### ADR-003: PostgreSQL + PostGIS
**Decisión:** PostgreSQL 15 con PostGIS 3.3.
**Razones:** columnas de tipo `geography` que miden distancias en metros sobre el
elipsoide, índices espaciales y estándares OGC, integrado con GeoDjango.

### ADR-004: JavaScript sin framework
**Decisión:** módulos ES6 nativos, sin React, Vue ni Svelte, y sin paso de compilación.
**Razones:** menos complejidad, carga rápida en celulares de gama baja y un alcance
que no justifica un framework.

### ADR-005: Funcionamiento sin conexión con IndexedDB
**Decisión:** cada verificación, con sus fotos, se guarda primero en IndexedDB
(cola de salida) y se envía cuando hay red.
**Razones:** IndexedDB guarda archivos (fotos) y sobrevive al cierre de la app.
**Cómo funciona:**
- Cada envío lleva un identificador único generado en el celular (`client_uuid`).
  Si un envío se repite por un corte de red, el servidor no lo duplica.
- La app reintenta al recuperar la conexión y cada cierto tiempo.
- No se usa *Background Sync*, porque Safari en iPhone no lo soporta.
- Las fotos se comprimen en el celular antes de guardarse: 1024 px de ancho, JPEG.

### ADR-006: Autenticación con JWT
**Decisión:** JWT con `djangorestframework-simplejwt`.
**Razones:** encaja con una app que trabaja sin conexión y habla con una API.
**Detalles:**
- El token de acceso dura 60 minutos y el de renovación 7 días.
- El token de renovación rota en cada uso, y los usados se revocan (lista negra).
- Cerrar sesión o cambiar la contraseña revoca los tokens de ese usuario.
- La copia de seguridad diaria borra los tokens vencidos.

### ADR-007: Cuatro roles con alcance por agencia
**Roles:**
- **Técnico de campo:** verifica y ejecuta los reclamos que tiene asignados.
- **Supervisor de zona:** asigna, valida y rechaza, en sus agencias.
- **Administrador EAM:** todo el sistema.
- **Consulta:** solo lectura.

**Razones:** cada usuario ve y modifica solo lo de las agencias que tiene asignadas.
El mismo filtro se aplica en la API y en el admin.

### ADR-008: Docker Compose para un despliegue reproducible
**Decisión:** tres servicios: `db` (PostGIS), `web` (Django con gunicorn) y `nginx`.
**Detalles:**
- `docker-compose.yml` es la configuración de producción.
- `docker-compose.override.yml` agrega la recarga automática solo en desarrollo.
- Solo nginx (puertos 80 y 443) atiende pedidos desde la red. La base y Django
  quedan accesibles únicamente desde la propia máquina.

### ADR-009: Verificaciones distintas para reguladores y ETC
**Decisión:** dos modelos, `Verificacion` (reguladores) y `VerificacionETC`.
**Razones:** la del regulador es extensa: datos, fotos, equipos, termografía,
puesta a tierra y reclamo. La del ETC es corta: estado, fallas de una lista fija y foto.
Un modelo único tendría la mayoría de los campos vacíos.

### ADR-010: Mediciones en tablas relacionales, no en JSON
**Modelos:** `PuntoInspeccionTermografia`, `MedicionTermografia`, `EnsayoPAT`, `LecturaPAT`.
**Razones:** se pueden validar, filtrar y comparar entre verificaciones con consultas SQL.

### ADR-011: CSS propio con variables compartidas, en lugar de Tailwind
**Decisión:** hojas de estilo propias. Colores, tamaños y estados salen de un solo
archivo (`tokens.css`), que usan tanto la PWA como el admin.
**Razones:**
- No hay paso de compilación (ver ADR-004).
- La app y el admin comparten una sola fuente de colores.
- El admin usa Bootstrap (Jazzmin), y Tailwind sería un segundo sistema de estilos que mantener.

**Descartado:** Tailwind, que figuraba en el plan inicial.

### ADR-012: Service Worker escrito a mano, en lugar de Workbox
**Decisión:** `frontend/sw.js` propio.
**Estrategias:**
- La interfaz de la app se guarda al instalar.
- Los mapas base: primero lo guardado, y se actualiza en segundo plano.
- La API: primero la red y, sin conexión, la última respuesta guardada.

**Razones:** son pocas reglas, se entienden leyendo un solo archivo y no
agregan una dependencia con paso de compilación.

### ADR-013: Jazzmin para el panel de supervisores
**Decisión:** el admin de Django con el tema Jazzmin, adaptado con los colores de
`tokens.css` y para usarse desde el celular.
**Razones:** listados, filtros, búsqueda y formularios ya resueltos. Las colas de
trabajo del supervisor, como "pendientes de validación" o "vencidos", se armaron
como filtros del admin.
**Descartado:** un panel hecho a medida, por mucho más desarrollo para el mismo resultado.

### ADR-014: Actas en PDF con WeasyPrint
**Decisión:** el servidor arma el acta de cada verificación como HTML y la convierte
a PDF con WeasyPrint.
**Razones:** el acta se diseña con HTML y CSS, como el resto del sistema, y sale
igual desde cualquier dispositivo.

### ADR-015: La distancia al equipo la calcula el servidor
**Decisión:** el celular envía su posición GPS y la precisión. El servidor calcula
con PostGIS la distancia al equipo y decide si la ubicación coincide:
- hasta 50 m: coincide;
- hasta 300 m: aproximada;
- más lejos: no coincide.

**Razones:** es la prueba de que la verificación se hizo en el lugar, y no depende de
lo que declare el usuario ni de un cálculo en el celular, que se podría alterar.

### ADR-016: Ciclo de estados de los reclamos en un solo lugar
**Decisión:** las transiciones permitidas, quién puede hacer cada una y cuáles exigen
un motivo están definidas en `apps/operaciones/reclamos.py`. Las usan la API y el admin.
**Ciclo:** Abierto → Asignado → En proceso → Pendiente de validación → Cerrado.
Desde cualquier estado activo, el supervisor puede rechazarlo.
**Razones:**
- Segregación de funciones: la persona asignada ejecuta el trabajo, con foto del
  antes y del después, y el supervisor valida. Nadie valida su propio trabajo.
- Cada cambio queda en el historial.

**Plazos:**
- Crítica: 24 h.
- Alta: 72 h.
- Media: 7 días.
- Baja: 30 días.

Son valores propuestos, a confirmar con ANDE.

### ADR-017: Pruebas con usuarios reales por medio de ngrok
**Decisión:** `scripts/ngrok.sh` publica el sistema con HTTPS válido y una dirección fija.
**Razones:** los supervisores pueden probar desde su celular, con datos móviles,
sin instalar certificados. Mientras corre, Django usa la configuración de producción.

### ADR-018: Copias de seguridad diarias, fuera de la PC y probadas
**Decisión:**
- `scripts/backup.sh` guarda cada día una copia de la base y conserva 14 días.
- Las fotos van a una carpeta espejo a la que cada día se suman solo las nuevas.
- Sube las copias de la base y las fotos nuevas a Google Drive con rclone. La base se conserva ahí 90 días.
- `scripts/probar-restauracion.sh` comprueba que la última copia de la base se pueda
  restaurar y que todas las fotos del sistema estén en el espejo.
- `scripts/backup.sh --estado` informa si la última copia falló, para conectarlo a una alerta.

**Razones:**
- Una copia en el mismo disco no protege de una falla del disco, y una copia que nunca se restauró no está comprobada.
- **Fotos en espejo y no en copias diarias completas:** una foto subida nunca cambia, así que 14 copias de la misma foto no protegen más que una. Con copias completas, el espacio crecería como el total de fotos multiplicado por los días guardados: unos 56 GB al año con un uso de 20 verificaciones diarias, contra unos 4 GB con el espejo. En la instalación de ANDE, el destino de las
copias lo define el área de informática.

### ADR-019: Fotos solo para quien puede ver el registro
**Decisión:** nginx ya no sirve `/media/` directamente. Cada pedido pasa por Django
(`apps/operaciones/archivos.py`), que exige sesión de staff, busca a qué registro
pertenece la foto y aplica el mismo alcance por rol que el admin. Si corresponde,
responde con `X-Accel-Redirect` y nginx entrega el archivo desde una ubicación interna.

**Razones:**
- Las fotos muestran instalaciones de la red y a veces personas: con un enlace
  filtrado, cualquiera podía abrirlas sin iniciar sesión.
- Con `X-Accel-Redirect`, Django solo decide el permiso; la descarga la hace nginx,
  así que gunicorn no queda ocupado enviando archivos.
- Un archivo sin registro o fuera del alcance responde 404, sin confirmar que existe.

### ADR-020: Integración continua
**Decisión:** GitHub Actions (`.github/workflows/ci.yml`) corre en cada push ruff,
el control de migraciones pendientes, la sintaxis de la PWA, el control de versión
`?v=` (todas las referencias iguales y, si cambió algo de `frontend/`, la versión
tiene que haber subido: `scripts/control-version.sh`) y todas las pruebas de Django contra PostGIS 15-3.3, la misma base que en producción.

**Razones:** un error se detecta en el push y no al instalar. Las reglas de ruff
están fijadas en `backend/ruff.toml`, así cualquier versión revisa lo mismo.

### ADR-021: Lecturas del control y estado operativo del ETC
**Decisión:**
- **Regulador:** cada visita guarda, por unidad del banco (`LecturaUnidad`), el
  contador de operaciones, la posición del tap (de -16 a +16; 0 es neutro), los
  arrastradores mínimo y máximo, si se repusieron y el modo del control
  (automático o manual). La verificación guarda los ajustes del control
  (tensión de referencia, ancho de banda, temporización) y si coinciden con los aprobados.
- **ETC:** modo de operación (remoto o local), recierre, prueba de telemando con
  el COD y su resultado, operador que la confirmó y tensión de la batería.
  Un telemando fallido marca la verificación «con inconveniente».
- Todo es opcional: las verificaciones guardadas sin señal con versiones
  anteriores de la app se siguen aceptando.

**Razones:**
- Los datos de placa (`ElementoEquipo`) se cargan una vez; las lecturas cambian en
  cada visita y se comparan con la anterior. Por eso van en un modelo aparte.
- El mantenimiento del cambiador de tomas se programa por operaciones: el admin,
  el acta y el celular muestran la diferencia con la visita anterior.
- Un contador menor que el anterior no se rechaza (puede haberse cambiado el
  control), pero se avisa al cargarlo y en el admin.
- Regla de los arrastradores, en la app y en el servidor: mínimo ≤ tap ≤ máximo
  (se leen antes de reponerlos).

**Rangos a confirmar con el manual de la ANDE:** referencia de 90 a 140 V (base de
120 V), ancho de banda de 0,5 a 10 V, temporización de 1 a 600 s, batería de 0 a 60 V
y tap de ±16 pasos.

### ADR-022: Lista de chequeo de la inspección visual
**Decisión:**
- La inspección visual del regulador y del ETC es una lista de ítems con
  respuesta cerrada: conforme, no conforme o no aplica (`ItemInspeccion` y
  `RespuestaInspeccion`). Lo que no se pudo ver queda sin responder.
- Los ítems son un **catálogo** editable desde el admin, como las fallas del ETC.
  La migración 0020 carga una propuesta inicial, a confirmar con el manual de la ANDE.
- Un ítem ya respondido no se borra: se desactiva y deja de preguntarse, pero
  las respuestas anteriores se conservan.
- Un «no conforme» exige una observación (es lo que lee el supervisor en el acta).
- Además:
  - en el regulador: tensión de salida, corriente de carga y prueba funcional;
  - en el ETC: tensión auxiliar, comunicación (tecnología, operadora y señal),
    firmware, contador, desgaste de contactos y foto del panel;
  - en los dos, el número de orden de trabajo;
  - en el ensayo PAT, qué tierra se midió y si estaba desconectada.

**Razones:**
- Un texto libre («estado de la base, maleza, óxido») no se puede filtrar ni
  comparar entre visitas; una respuesta cerrada sí (filtro «No conforme» en el admin).
- El catálogo se guarda en el celular al abrir la app, como las fallas, y la
  lista funciona sin señal.
- En el ETC la lista no repite lo que ya está en las 26 fallas (puerta sin
  cerradura, sin puesta a tierra, cable umbilical, insectos).
- El servidor acepta ítems desactivados: la verificación pudo guardarse sin
  señal antes del cambio en el catálogo.
- Un número vacío llega como texto vacío en el multipart y se guarda «sin dato».
  Antes la verificación se rechazaba entera: le pasaba a la del regulador sin
  temporización.

### ADR-023: Plan de inspección, fallas deducidas y datos de maniobra
**Decisión:**
- **Plan de inspección** (`PlanInspeccion`): cada cuántos días se inspecciona cada
  tipo de equipo. Se edita en el admin; la migración 0022 carga 180 días para el
  regulador y 90 para el ETC, a confirmar con el manual de la ANDE.
  - El mapa recibe la fecha de la última verificación (ahora también de los
    reguladores), la próxima inspección y los días del plan; el filtro
    «Inspección vencida» los usa sin señal y se actualiza al guardar.
  - El admin de sitios y de ETC muestra la próxima inspección y filtra los vencidos.
  - La lógica está en `operaciones/plan_inspeccion.py`, la misma para el mapa y el admin.
- **Fallas deducidas en el ETC:** lo medido que ya es una falla del catálogo se
  agrega solo, en el celular y en el servidor:
  - posición en campo distinta de la del SCADA: F18;
  - telemando fallido: F19;
  - test de batería fallido: F22.
- **Visita anterior en el ETC:** el mapa trae la última batería, señal y contador
  medidos; el formulario los muestra debajo de cada campo.
- **Maniobra y seguridad** en las dos verificaciones: orden de trabajo,
  consignación, operador del COD que autorizó y si se hizo el análisis de trabajo seguro.
- **Más datos:**
  - regulador: compensación R y X, limitador con sus límites (inferior < superior),
    modo ante flujo inverso, factor de potencia, demanda máxima y las condiciones
    de la termografía (carga, cielo y viento);
  - ETC: protección, falla a tierra, ajustes de protección contra el estudio de
    coordinación, fecha de instalación y test de la batería, registro de eventos,
    termografía del punto más caliente (con su nivel) y fotos de la placa y del gabinete.

**Razones:**
- Una falla deducida que dependa de que el técnico la marque a mano se pierde en
  las estadísticas y en el reclamo automático.
- El plazo fijo de 30 días del mapa no distinguía tipos de equipo ni servía para
  los reguladores, que no informaban la fecha.
- Los datos opcionales van en tarjetas plegables: el formulario corto sigue siendo
  el de todos los días.
- El atributo `hidden` oculta siempre (`[hidden] { display: none !important; }`):
  una clase con `display: flex` le ganaba y mostraba lo que tenía que estar oculto.

**A confirmar con el manual:** frecuencias de inspección, 4 años como edad para
cambiar la batería, rangos de compensación (±24 V) y de factor de potencia.

### ADR-024: Pruebas en el navegador, indicadores de inspección, historial y Excel
**Decisión:**
- **Pruebas de punta a punta en el repositorio** (`e2e/`, Playwright):
  - `correr.sh` levanta la app como en producción: la misma configuración de
    nginx del repo (con las rutas cambiadas a una carpeta temporal y sin root),
    gunicorn y PostGIS. Usa `config.settings.e2e`, que es la de desarrollo con
    DEBUG apagado.
  - `1-tecnico`: con un celular simulado, el técnico busca el equipo y abre su
    tarjeta como lo haría en el campo. Cubre la lista de chequeo, las lecturas,
    los errores que frenan el guardado (y abren la tarjeta plegada), las fallas
    deducidas, la visita anterior y el guardado sin señal con el envío al volver.
  - `2-supervisor`: en el admin, los indicadores, el historial, la exportación
    a Excel y el acta PDF.
  - Corren en el CI, en un trabajo aparte (`e2e`).
- **Indicadores de inspección** (admin, junto a los de reclamos):
  - cumplimiento del plan por tipo de equipo y por subestación;
  - ítems no conformes y fallas más frecuentes;
  - equipos que vuelven a fallar.
  - Se exportan a Excel. El cálculo está en `operaciones/indicadores_inspeccion.py`.
  - Los ETC no tienen agencia propia, así que el corte común a los dos tipos de
    equipo es la subestación.
- **Historial por equipo** (`operaciones/historial.py`): cada verificación con lo
  que cambió desde la anterior.
  - Gráficos en SVG armados en el servidor, sin JavaScript en el admin: una
    magnitud por gráfico y la paleta categórica validada para daltonismo.
  - Marca «al límite» cuando los arrastradores llegan al tap ±16.
- **Exportar a Excel** (`operaciones/excel.py`): una acción en los listados de
  verificaciones, reclamos, sitios y ETC. Exporta con el mismo alcance por rol,
  el texto visible de las opciones y fechas que Excel reconoce como fechas.

**Razones:**
- Los errores que más costaron (el número vacío rechazado, `hidden` vencido por
  `display: flex`) no los veían las pruebas de Django: aparecen solo con el
  navegador.
- Comprobado: si se rompe la marca automática de fallas, la prueba falla.
- Los datos ya se registraban, pero solo se veían de a una verificación.
  Anticiparse (una batería que baja, un regulador sin margen de taps) necesita
  ver la serie.

**Límites:**
- Las pruebas en el navegador necesitan Linux con nginx; en Windows se confía en el CI.
- Los indicadores de inventario (el plan) son de todo el inventario: los sitios
  y ETC no se filtran por rol, igual que en el mapa.

### ADR-025: «Por visitar», la ruta del día en el celular
**Decisión:**
- Una pestaña nueva en la barra inferior (`por-visitar.js`) arma la lista con lo
  que el celular ya tiene guardado, así que funciona sin señal:
  - reguladores de las agencias del usuario con la inspección vencida o que vence
    en los próximos 15 días (según el plan de `dias_inspeccion`);
  - ETC en la misma situación a menos de 30 km del GPS: los ETC no tienen agencia,
    así que la cercanía reemplaza a la agencia;
  - los reclamos del técnico sin terminar (abierto, asignado, en proceso), estén
    donde estén. Si el equipo además tiene la inspección pendiente, va en la misma fila.
- Orden: con GPS, del más cercano al más lejano (en línea recta); sin GPS, primero
  los reclamos por prioridad y después las inspecciones más vencidas, con un aviso.
- Cada fila: «Ir» (Google Maps), «Verificar» (el mismo formulario del mapa) y
  «Reclamo». Al guardar, la verificación actualiza la fecha del equipo en el
  celular y la fila sale de la lista la próxima vez que se abre.
- El servidor manda lo que faltaba: la agencia de cada regulador en el mapa y las
  agencias del usuario en `/api/usuarios/me/` (sin agencias = todo el departamento,
  y entonces los reguladores también se eligen por cercanía).
- Se llama «Por visitar» y no «Pendientes» porque esa pestaña ya es la cola de lo
  guardado sin señal.

**Límites:**
- La distancia es en línea recta, no por camino.
- Un celular con el mapa guardado por una versión anterior no conoce la agencia de
  los reguladores: no los muestra hasta que el mapa se actualice con señal.

### ADR-026: Avisos al supervisor
**Decisión:**
- Los avisos se arman en el servidor (`apps/operaciones/avisos.py`), a partir del
  ciclo de vida del reclamo, que es donde termina todo lo que pide atención:
  - **falla nueva:** una verificación abrió un reclamo;
  - **la falla volvió a aparecer:** otra verificación la reportó con mayor
    prioridad, o mientras el trabajo esperaba validación;
  - **trabajo para validar:** el técnico envió la evidencia;
  - **reclamo vencido:** pasó su plazo sin terminarse.
  Son urgentes los de prioridad crítica o alta y los vencidos.
- Un aviso por destinatario (modelo `Aviso`), con una clave para no repetir el
  mismo hecho. Les llega a los supervisores y administradores de la agencia del
  reclamo y a los que ven todo el departamento. Un reclamo sin agencia les llega a
  todos, como la bandeja de entrada. Nunca le llega a quien hizo el cambio.
- Cuando otro supervisor valida, devuelve o rechaza el trabajo, el aviso de los
  demás se da por leído: ya no pide nada.
- Los vencidos no dependen de un evento: se revisan cuando alguien mira los avisos
  (como mucho cada 5 minutos) y con `manage.py revisar_avisos` (cron), una vez por
  plazo.
- Dónde se ven: en el inicio del admin (abrir un aviso lo marca como leído y lleva
  al reclamo), en **Operación › Avisos**, y en la app arriba de la lista de reclamos,
  revisados junto con los reclamos (al abrir, al volver y cada 5 minutos).
- El correo es opcional y está apagado por defecto. Sale después de guardar, uno
  por destinatario, y si falla no frena nada: el aviso ya quedó en el sistema.

**Límites:**
- No hay notificaciones push: en el celular, el aviso aparece cuando la app está
  abierta. Para tenerlas habría que agregar Web Push (claves VAPID y un servicio
  que las envíe).
- Los avisos son para supervisores. El técnico ya recibe los reclamos nuevos
  asignados con el aviso de la app.

### ADR-027: Firma electrónica de las verificaciones (a prueba)
**Decisión:**
- **Firma por usuario, sin dibujo.** La verificación queda firmada por el usuario
  que la envió. Su identidad la da el ingreso con usuario y contraseña. Si un
  supervisor la carga a nombre de un técnico, la firma es del supervisor y el acta
  lo dice.
- **Huella** (`apps/operaciones/firma.py`): un SHA-256 de todos los campos de la
  verificación, de sus filas relacionadas (lecturas, mediciones, ensayos, respuestas
  de inspección, fallas) y del contenido de cada foto. Se calcula en el servidor al
  recibirla, leyendo los datos de la base, y se guarda. Al abrir la verificación o
  emitir el acta se vuelve a calcular y se compara. Los reclamos no entran, porque
  cambian después por su cuenta; la conformidad tampoco.
- **Conformidad del supervisor:** una acción del admin. Solo se da si la huella
  está intacta, y queda el usuario y la hora.
- **En el acta:** firmante, conformidad, la huella (corta y completa), si los datos
  cambiaron, y un QR a la verificación en el sistema (`segno`). Las verificaciones
  recibidas antes no tienen huella y conservan las líneas para firmar a mano.
- Todo está aislado para poder quitarlo: el módulo `firma.py`, el modelo abstracto
  `FirmaElectronica` (migración 0024), el bloque del acta, el `FirmaAdminMixin` y la
  nota en los formularios de la app.

- **Las verificaciones nacen solo en el celular.** Desde el admin nadie las carga ni
  las borra, ni siquiera el administrador EAM o el superusuario: una cargada ahí se
  saltearía el GPS, los controles de la app y la firma, y borrarla eliminaría
  evidencia. Solo el administrador EAM las corrige, y el cambio se nota en la huella
  y en el historial del admin (`InmutableSalvoAdminEAM`).

**Límites:**
- Es una firma electrónica, no una firma digital con certificado (Ley 4017/2010).
- Quien tenga acceso directo a la base puede cambiar un dato y recalcular la
  huella. La prueba fuerte es el acta ya emitida y archivada.
- Vale si cada técnico usa su propio usuario.
