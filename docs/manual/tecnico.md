# Guía del técnico de campo

SIGVER es la aplicación del celular para verificar los equipos telecomandados (ETC) y los reguladores de tensión de la red de distribución. Funciona también **sin señal**: lo que cargás queda guardado en el celular y se envía solo cuando vuelve la conexión.

## 1. Instalar la app e ingresar

1. Abrí en el navegador del celular (Chrome) la dirección que te dio el administrador.
2. Chrome ofrece **«Instalar app»** (o, desde el menú ⋮, **«Agregar a la pantalla principal»**). Desde ese momento SIGVER se abre como cualquier otra aplicación, con su ícono.
3. Ingresá con tu usuario y tu contraseña. Te los da el administrador de SIGVER.

<img src="img/t01-ingreso.png" class="celular" alt="Pantalla de ingreso">

> Si te olvidaste la contraseña, pedile al administrador que te la restablezca. Para cambiarla vos, entrá en **Perfil → Cambiar contraseña** (ver la sección 8).

La primera vez que ingresás, la app descarga los equipos y las listas que necesita para trabajar sin señal. Hacelo con conexión.

## 2. El mapa

El mapa muestra los equipos de la red. La barra de abajo lleva a las demás pantallas: **Mapa**, **Por visitar**, **Reclamos**, **Pendientes** y **Perfil**.

| Símbolo | Qué es |
|---|---|
| Rayo azul | ETC |
| «R» verde | Regulador |
| Borde rojo | El equipo tuvo un problema en su última verificación |
| Círculo con número | Varios equipos juntos: tocalo para acercarte |
| Punto celeste | Tu ubicación |

<div class="par">
<img src="img/t02-mapa.png" class="celular" alt="El mapa con los equipos">
<img src="img/t03-filtro-vencidas.png" class="celular" alt="Filtro de inspección vencida">
</div>

- El botón de la mira (abajo a la derecha) centra el mapa en tu ubicación.
- Los botones de arriba filtran lo que se ve: **Con problemas**, **Inspección vencida**, **Reguladores** o **ETC**. **Todos** vuelve a mostrar todo.
- El botón de capas (arriba a la derecha) cambia entre la vista satelital y la de calles.

### Buscar un equipo

Tocá la barra **«Buscar ETC, sitio o alimentador»** y escribí parte del número del equipo, del sitio o del alimentador. Tocá el resultado para ir a ese equipo.

<img src="img/t04-busqueda.png" class="celular" alt="Búsqueda de equipos">

### La tarjeta del equipo

Al tocar un equipo se abre su tarjeta, con el alimentador, cuándo se verificó por última vez y si tiene problemas.

- **Cómo llegar** abre Google Maps con el camino hasta el equipo.
- **Verificar** abre el formulario de verificación.

<img src="img/t05-tarjeta.png" class="celular" alt="Tarjeta de un equipo">

## 3. Por visitar

La pantalla **Por visitar** junta lo que conviene atender:

- los reguladores de tus agencias con la inspección vencida o por vencer (15 días o menos);
- los ETC en esa situación a menos de 30 km de donde estás;
- tus reclamos activos.

Está ordenada del más cercano al más lejano. Sin GPS, la ordena por urgencia. Cada equipo tiene **Ir** (Google Maps) y **Verificar**; si tiene un reclamo, el botón **Reclamo** lo abre.

<img src="img/t06-por-visitar.png" class="celular" alt="Pantalla Por visitar">

## 4. Verificar un ETC

1. Abrí el equipo (desde el mapa, la búsqueda o **Por visitar**) y tocá **Verificar**.
2. Arriba aparece la distancia al equipo según tu GPS. Indicá si la ubicación del mapa **coincide** con la real.
3. Completá el **estado operativo**: la posición del seccionador en el campo y la que ve el Centro de Operación (SCADA), el modo de operación, el recierre, la protección y la prueba de telemando.
4. Cargá la **tensión de la batería**, la **señal** y las demás mediciones que correspondan.
5. Sacá la **foto del equipo** (es obligatoria).
6. Tocá **Guardar verificación**.

<div class="par">
<img src="img/t07-etc-inicio.png" class="celular" alt="Inicio de la verificación de un ETC">
<img src="img/t08-etc-estado.png" class="celular" alt="Estado operativo del ETC">
</div>

**La app marca sola algunas fallas.** Si la posición en el campo y la del SCADA no coinciden, marca la falla **F18 (discordancia)**. Si la batería está baja o la prueba de telemando falla, también propone la falla correspondiente. Podés agregar otras en **Tipos de falla**.

<img src="img/t09-etc-fallas.png" class="celular" alt="Fallas del ETC">

> **Firma electrónica.** Al guardar, la verificación queda firmada con tu usuario: el sistema registra quién la envió y una huella de todos los datos y fotos. Si después alguien cambia un dato, el acta lo muestra.

## 5. Verificar un regulador

La verificación del regulador va en cinco pasos. La barra de arriba muestra en cuál estás; podés volver a uno anterior tocándolo.

1. **Datos.** Distancia al equipo, tipo de control y de banco, estado general del sitio.
2. **Inspección.** Fotos del sitio (frontal, entorno y control) y la lista de inspección visual por grupos (tanque, bushings, control…). Lo que no pudiste ver dejalo sin marcar. Si algo **no está conforme**, escribí qué encontraste en el renglón que aparece. **Resto conforme** marca de una vez lo que falta del grupo.
3. **Equipos.** Confirmá los números de serie de las unidades (**No, seguir** si no cambió nada) y cargá las lecturas del control de cada fase: contador de operaciones, tap actual y arrastradores. La app muestra la lectura anterior para comparar.
4. **Mediciones.** Termografía y ensayo de puesta a tierra, si se hicieron.
5. **Reclamo.** El resumen de todo lo cargado y, si hace falta, el pedido de un reclamo de mantenimiento.

<div class="par">
<img src="img/t10-regulador-paso1.png" class="celular" alt="Paso 1: datos">
<img src="img/t11-regulador-inspeccion.png" class="celular" alt="Paso 2: inspección visual">
</div>

<div class="par">
<img src="img/t12-regulador-lecturas.png" class="celular" alt="Paso 3: lecturas del control">
<img src="img/t14-regulador-resumen.png" class="celular" alt="Paso 5: resumen">
</div>

Revisá el resumen y tocá **Guardar verificación**.

### Si algo está mal cargado

La app controla los datos antes de guardar. Si hay un error, te lleva al paso donde está, marca el campo en rojo y explica qué corregir. Por ejemplo, un límite inferior de tensión mayor que el superior:

<img src="img/t13-error.png" class="celular" alt="Un dato mal cargado">

## 6. Trabajar sin señal

No hace falta hacer nada distinto: verificá como siempre.

- Si no hay señal, la verificación se guarda en el celular y la app avisa **«Guardada en el celular. Se envía sola al recuperar señal.»**
- El número sobre **Pendientes** indica cuántas verificaciones faltan enviar.
- Cuando vuelve la señal se envían solas. También podés tocar **Pendientes** (o **Sincronizar datos** en el menú) para enviarlas en el momento.

<img src="img/t15-sin-senal.png" class="celular" alt="Verificación guardada sin señal">

> No borres los datos del navegador ni desinstales la app mientras haya pendientes: se perderían.

## 7. Mis reclamos

En **Reclamos** están los reclamos que te asignaron, en tres pestañas: **Abiertos**, **En proceso** y **Cerrados**. Cada uno muestra la prioridad, el equipo y el plazo («Vence en 1 d»).

1. Al llegar al equipo, tocá **Iniciar trabajo** y sacá una foto del estado inicial.
2. Al terminar, tocá **Finalizar reclamo**, sacá la foto del trabajo terminado y escribí qué se hizo.
3. Tocá **Enviar a validación**. La app guarda también tu ubicación.

<div class="par">
<img src="img/t16-reclamos.png" class="celular" alt="Mis reclamos">
<img src="img/t18-finalizar-reclamo.png" class="celular" alt="Finalizar un reclamo">
</div>

El supervisor revisa la foto y cierra el reclamo. Si falta algo, te lo devuelve con un comentario y vuelve a aparecer en **En proceso**. Mientras tanto, la tarjeta dice **«Esperando que el supervisor lo valide»**.

<img src="img/t17-reclamo-en-proceso.png" class="celular" alt="Reclamos en proceso y en validación">

| Prioridad | Plazo para resolverlo |
|---|---|
| Crítica | 24 horas |
| Alta | 72 horas |
| Media | 7 días |
| Baja | 30 días |

## 8. Perfil

**Perfil** abre el menú con:

- **Sincronizar datos**: envía lo pendiente y trae lo nuevo del servidor;
- **Cambiar contraseña**;
- **Cerrar sesión**. Si hay verificaciones sin enviar, la app avisa antes de salir: no se pierden, se envían cuando vuelvas a ingresar con tu usuario y haya señal.

Abajo se ven tu nombre, tu rol y la versión de la app.

<img src="img/t19-menu.png" class="celular" alt="Menú del perfil">

## Preguntas frecuentes

**El GPS dice «Buscando tu ubicación…» y no avanza.** Activá la ubicación del celular y dale permiso a SIGVER (o a Chrome). Al aire libre el GPS tarda menos.

**Aparece «Hay una versión nueva de SIGVER».** Guardá o cerrá el formulario que tengas abierto y tocá el aviso para actualizar. Lo pendiente no se pierde.

**No veo un equipo en el mapa.** Fijate que el filtro esté en **Todos** y buscalo por número. Si no existe, avisá al supervisor: puede darlo de alta desde la app.
