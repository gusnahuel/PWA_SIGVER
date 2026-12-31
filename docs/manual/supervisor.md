# Guía del supervisor

El supervisor de zona revisa el trabajo de los técnicos, asigna y cierra los reclamos y sigue los indicadores de su zona. Trabaja en dos lugares:

- **La app del celular**, igual que el técnico (ver la *Guía del técnico*), con dos agregados: los avisos y el alta de equipos.
- **La administración** (en la computadora), para los reclamos, las verificaciones, las actas y los indicadores. Se entra desde el menú de la app (**Administración**) o con la dirección del servidor seguida de `/admin/`.

Si tenés agencias asignadas, ves solo lo de esas agencias. Sin agencias asignadas, ves todo el departamento.

## 1. En el celular

### Avisos

En **Reclamos**, arriba de la lista, aparecen los avisos sin leer:

| Aviso | Cuándo llega |
|---|---|
| Falla nueva | Un técnico registró una falla en un equipo que estaba bien |
| Falla repetida | El equipo vuelve a fallar con la misma falla |
| Para validar | Un técnico terminó un reclamo y envió la foto |
| Reclamo vencido | Un reclamo pasó su plazo y sigue abierto |

Los urgentes llevan el ícono rojo. El ✓ marca un aviso como leído; **Marcar todos como leídos** los limpia de una vez. Si el servidor tiene configurado el correo, los avisos llegan también por email.

<img src="img/s01-app-avisos.png" class="celular" alt="Avisos en la app">

### Agregar un equipo

Desde el menú, **Agregar equipo** da de alta un ETC o un regulador en el lugar donde estás parado. Elegí el tipo, escribí el número, el estado del seccionador y el alimentador, y tocá **Agregar al mapa**. Los demás datos se completan después en la administración.

<img src="img/s02-agregar-equipo.png" class="celular" alt="Agregar un equipo">

## 2. La pantalla de inicio de la administración

Al entrar se ven las **bandejas de trabajo**: cuántos reclamos esperan tu validación, cuántos están vencidos, sin agencia o sin técnico asignado, y cuántos están activos. Cada bandeja abre la lista filtrada.

Debajo están los **avisos sin leer** (los mismos de la app), las **últimas verificaciones recibidas** y tus últimos cambios.

<img src="img/s03-admin-inicio.png" class="pantalla" alt="Inicio de la administración">

El menú de la izquierda tiene dos partes:

- **Operación**: avisos, reclamos, verificaciones de reguladores y de ETC, indicadores.
- **Inventario**: sitios, equipos telecomandados, componentes, personal y agencias.

## 3. Reclamos

### Recorrido de un reclamo

```
Abierto → Asignado → En proceso → Pendiente de validación → Cerrado
                                         │
                                         └── devuelto al técnico → En proceso
```

En cualquier momento antes del cierre, el supervisor puede **rechazarlo** (por ejemplo, si es un duplicado). Nadie valida su propio trabajo: el técnico ejecuta y el supervisor valida.

### Asignar un reclamo

Abrí el reclamo (por ejemplo, desde la bandeja **Sin técnico asignado**). En **Gestión**, elegí el **técnico asignado**, cambiá el estado a **Asignado** y tocá **Guardar**. El técnico lo ve en su celular.

<img src="img/s06-reclamo-asignar.png" class="pantalla" alt="Asignar un reclamo">

El plazo se calcula solo según la prioridad: crítica 24 horas, alta 72 horas, media 7 días, baja 30 días.

### Validar el trabajo

1. Entrá en la bandeja **Pendientes de validación**.
2. Abrí el reclamo. Arriba está la **evidencia del técnico**: la foto del antes y del después, sus observaciones y la ubicación desde donde la envió.
3. Si está bien, cambiá el estado a **Cerrado** y guardá. Para cerrar varios a la vez, marcalos en la lista y usá la acción **Validar y cerrar**.
4. Si falta algo, cambiá el estado a **En proceso** y escribí en **Comentario o motivo** qué tiene que corregir. Vuelve al celular del técnico.

<img src="img/s04-bandeja-validacion.png" class="pantalla" alt="Bandeja de validación">

<img src="img/s05-reclamo-validar.png" class="pantalla" alt="Reclamo con la evidencia del técnico">

Devolver o rechazar exige escribir el motivo, que queda en el historial del reclamo.

## 4. Verificaciones

En **Verificaciones de ETC** y **Verificaciones de reguladores** están todas las verificaciones recibidas, con filtros por resultado, agencia y fecha.

Las verificaciones **no se cargan ni se borran desde la administración**: llegan solo desde el celular del técnico. Solo el administrador (admin_eam) puede corregir un dato, y la firma electrónica deja ver que se cambió.

### Firma electrónica

Cada verificación queda firmada por el técnico que la envió. En la ficha de la verificación, **Firma electrónica** muestra:

- quién la firmó y cuándo;
- la **huella**: un código calculado con todos los datos y las fotos;
- si los datos siguen iguales (**«Los datos no cambiaron desde la firma»**) o si alguien los modificó después.

<img src="img/s07-verificacion-firma.png" class="pantalla" alt="Firma electrónica de una verificación">

### Dar conformidad

Cuando revisaste una verificación, marcala en la lista, elegí la acción **Dar conformidad (firma del supervisor)** y tocá **Ir**. Tu nombre y la fecha quedan en la ficha y en el acta.

<img src="img/s08-conformidad.png" class="pantalla" alt="Dar conformidad">

### El acta en PDF

**Descargar informe PDF** (en la ficha) o el ícono **PDF** (en la lista) genera el acta de la verificación: el resultado, el equipo, lo inspeccionado, las fotos, la trazabilidad (ubicación del técnico y distancia al equipo) y el bloque de **firma electrónica** con un código QR que abre la verificación en el sistema.

<div class="par">
<img src="img/s09-acta-1.png" class="hoja" alt="Acta: primera página">
<img src="img/s09-acta-2.png" class="hoja" alt="Acta: segunda página con la firma electrónica">
</div>

### Exportar a Excel

En cualquier lista de verificaciones o de reclamos, marcá las filas (o todas, con la casilla de arriba), elegí la acción **Exportar a Excel** y tocá **Ir**.

## 5. Indicadores

### Indicadores de inspección

Muestra cuántos equipos están al día según el plan de inspección, cuántos tienen problemas, los vencidos por subestación, los ítems no conformes más frecuentes, las fallas más repetidas y los equipos que vuelven a fallar. Los botones de arriba eligen el período; **Exportar a Excel** baja los números.

<img src="img/s10-indicadores-inspeccion.png" class="pantalla" alt="Indicadores de inspección">

### Indicadores de reclamos

Muestra los reclamos recibidos, cerrados y resueltos en plazo, el tiempo medio de resolución, los devueltos al técnico y el detalle por prioridad y por agencia.

<img src="img/s11-indicadores-reclamos.png" class="pantalla" alt="Indicadores de reclamos">

## 6. Historial de un equipo

En la lista de **Equipos telecomandados** o de **Sitios**, **Ver historial** muestra todas las verificaciones del equipo, de la más reciente a la más antigua, con lo que cambió desde la visita anterior (batería, señal, contador de operaciones…).

<img src="img/s12-historial.png" class="pantalla" alt="Historial de un equipo">

## 7. Avisos en la administración

**Operación → Avisos** lista todos tus avisos, leídos o no, con filtros por tipo y urgencia. Al abrir uno, se marca como leído y te lleva al reclamo.

<img src="img/s13-avisos.png" class="pantalla" alt="Lista de avisos">
