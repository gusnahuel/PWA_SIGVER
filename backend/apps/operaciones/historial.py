"""
SIGVER - Historial de un equipo: la evolución visita a visita

Para anticiparse en lugar de corregir: una batería que baja de visita en visita,
una señal que se degrada, un regulador que acumula operaciones o se queda sin
taps (los arrastradores llegan al extremo).

Las verificaciones respetan el alcance por rol. Los gráficos son SVG armados acá
(sin librerías de JavaScript en el admin): una magnitud por gráfico, una línea
por unidad del banco y la tabla de visitas debajo con todos los valores.
"""
from django.utils import timezone
from django.utils.formats import number_format
from django.utils.html import escape
from django.utils.safestring import mark_safe

from .models import LecturaUnidad

# Colores de las series: clases .sg-serie-1..3 en admin.css (paleta categórica
# validada, con sus valores para el modo oscuro). Los tres primeros lugares, en
# este orden, se distinguen entre sí también con daltonismo.
SERIES = 3
ANCHO, ALTO = 560, 180
MARGEN = {'izq': 48, 'der': 92, 'arr': 14, 'aba': 26}
TAP_EXTREMO = 16   # ±16: el regulador ya no puede subir o bajar más


def _numero(valor, decimales=None):
    if valor is None:
        return '—'
    return number_format(valor, decimal_pos=decimales, use_l10n=True, force_grouping=True)


def grafico_lineas(titulo, unidad, series, decimales=0):
    """
    series: [(nombre, [(fecha, valor), ...])]. Devuelve (título, SVG),
    o None si no hay al menos dos visitas con dato (con una sola no hay evolución).
    """
    series = [(nombre, [(f, float(v)) for f, v in puntos if v is not None]) for nombre, puntos in series]
    series = [(nombre, puntos) for nombre, puntos in series if puntos]
    fechas = sorted({f for _, puntos in series for f, _ in puntos})
    if len(fechas) < 2:
        return None
    valores = [v for _, puntos in series for _, v in puntos]
    minimo, maximo = min(valores), max(valores)
    if minimo == maximo:
        minimo, maximo = minimo - 1, maximo + 1
    holgura = (maximo - minimo) * 0.1
    minimo, maximo = minimo - holgura, maximo + holgura

    inicio, fin = fechas[0].timestamp(), fechas[-1].timestamp()
    ancho_util = ANCHO - MARGEN['izq'] - MARGEN['der']
    alto_util = ALTO - MARGEN['arr'] - MARGEN['aba']

    def x(fecha):
        return MARGEN['izq'] + (fecha.timestamp() - inicio) / (fin - inicio) * ancho_util

    def y(valor):
        return MARGEN['arr'] + (maximo - valor) / (maximo - minimo) * alto_util

    def fecha_corta(f):
        return timezone.localtime(f).strftime('%d/%m/%y')

    partes = [
        f'<svg class="sg-grafico" viewBox="0 0 {ANCHO} {ALTO}" role="img" '
        f'aria-label="{escape(titulo)}: evolución en {len(fechas)} visitas (los valores están en la tabla)">',
        f'<title>{escape(titulo)}</title>',
    ]
    # Grilla: tres líneas finas con su valor (recesivas)
    for valor in (maximo - holgura, (maximo + minimo) / 2, minimo + holgura):
        partes.append(f'<line class="sg-grafico-grilla" x1="{MARGEN["izq"]}" x2="{ANCHO - MARGEN["der"]}" '
                      f'y1="{y(valor):.1f}" y2="{y(valor):.1f}"/>')
        partes.append(f'<text class="sg-grafico-eje" x="{MARGEN["izq"] - 6}" y="{y(valor) + 4:.1f}" '
                      f'text-anchor="end">{_numero(round(valor, decimales), decimales)}</text>')
    for fecha, ancla in ((fechas[0], 'start'), (fechas[-1], 'end')):
        partes.append(f'<text class="sg-grafico-eje" x="{x(fecha):.1f}" y="{ALTO - 6}" '
                      f'text-anchor="{ancla}">{fecha_corta(fecha)}</text>')

    etiquetas = []
    for i, (nombre, puntos) in enumerate(series):
        serie = f'sg-serie-{i % SERIES + 1}'
        camino = ' '.join(f'{"M" if j == 0 else "L"}{x(f):.1f},{y(v):.1f}' for j, (f, v) in enumerate(puntos))
        partes.append(f'<path class="sg-grafico-linea {serie}" d="{camino}"/>')
        for f, v in puntos:
            # El área sensible es más grande que el punto: el valor aparece al pasar el mouse
            partes.append(
                f'<g class="sg-grafico-punto"><circle cx="{x(f):.1f}" cy="{y(v):.1f}" r="10" fill="transparent"/>'
                f'<circle class="{serie}" cx="{x(f):.1f}" cy="{y(v):.1f}" r="4"/>'
                f'<title>{escape(nombre)} · {fecha_corta(f)}: {_numero(v, decimales)} {escape(unidad)}</title></g>')
        f, v = puntos[-1]
        etiquetas.append([y(v), x(f), nombre, v])
    # Valor al final de cada línea (con más de una serie, también su nombre), sin encimarse
    etiquetas.sort()
    for i in range(1, len(etiquetas)):
        etiquetas[i][0] = max(etiquetas[i][0], etiquetas[i - 1][0] + 15)
    for pos_y, pos_x, nombre, v in etiquetas:
        texto = f'{_numero(v, decimales)} {unidad}'
        if len(series) > 1:
            texto = f'{nombre}: {_numero(v, decimales)}'
        partes.append(f'<text class="sg-grafico-valor" x="{pos_x + 9:.1f}" y="{pos_y + 4:.1f}">{escape(texto)}</text>')
    partes.append('</svg>')
    return titulo, mark_safe(''.join(partes))


def _diferencia(actual, anterior):
    if actual is None or anterior is None:
        return None
    return actual - anterior


def historial_etc(verificaciones):
    """Filas de la más reciente a la más antigua, con lo que cambió desde la visita anterior."""
    filas, anterior = [], None
    for v in verificaciones.select_related('responsable').prefetch_related('fallas').order_by('fecha_verificacion'):
        filas.append({
            'v': v,
            'fallas': [f.codigo for f in v.fallas.all()],
            'dif_bateria': _diferencia(v.tension_bateria_v, anterior and anterior.tension_bateria_v),
            'dif_senal': _diferencia(v.senal_dbm, anterior and anterior.senal_dbm),
            'operaciones': _diferencia(v.contador_operaciones, anterior and anterior.contador_operaciones),
        })
        anterior = v
    graficos = [g for g in (
        grafico_lineas('Tensión de la batería (V)', 'V', [('Batería', [(f['v'].fecha_verificacion, f['v'].tension_bateria_v)
                                                                    for f in filas])], decimales=1),
        grafico_lineas('Señal de comunicación (dBm)', 'dBm', [('Señal', [(f['v'].fecha_verificacion, f['v'].senal_dbm)
                                                                   for f in filas])]),
        grafico_lineas('Contador de operaciones', 'op.', [('Contador', [(f['v'].fecha_verificacion,
                                                                         f['v'].contador_operaciones) for f in filas])]),
    ) if g]
    return list(reversed(filas)), graficos


def historial_regulador(verificaciones):
    """Como historial_etc, con las lecturas de cada unidad del banco."""
    verificaciones = (verificaciones.select_related('responsable')
                      .prefetch_related('lecturas_unidades__elemento', 'inspeccion')
                      .order_by('fecha_verificacion'))
    filas, por_unidad, anteriores = [], {}, {}
    for v in verificaciones:
        unidades = []
        for lectura in sorted(v.lecturas_unidades.all(), key=lambda lec: lec.elemento.identificador_elemento):
            nombre = lectura.elemento.identificador_elemento
            previa = anteriores.get(lectura.elemento_id)
            extremos = [t for t in (lectura.tap_minimo, lectura.tap_maximo) if t is not None]
            unidades.append({
                'nombre': nombre,
                'contador': lectura.contador_operaciones,
                'operaciones': _diferencia(lectura.contador_operaciones, previa and previa.contador_operaciones),
                'tap': LecturaUnidad.texto_tap(lectura.posicion_tap),
                'minimo': LecturaUnidad.texto_tap(lectura.tap_minimo),
                'maximo': LecturaUnidad.texto_tap(lectura.tap_maximo),
                'al_limite': any(abs(t) >= TAP_EXTREMO for t in extremos),
                'modo': lectura.get_modo_control_display() if lectura.modo_control else '',
            })
            por_unidad.setdefault(nombre, []).append((v.fecha_verificacion, lectura.contador_operaciones))
            anteriores[lectura.elemento_id] = lectura
        filas.append({
            'v': v,
            'unidades': unidades,
            'no_conformes': sum(r.resultado == 'NO_CONFORME' for r in v.inspeccion.all()),
        })
    graficos = [g for g in (
        grafico_lineas('Contador de operaciones por unidad', 'op.', sorted(por_unidad.items())),
    ) if g]
    return list(reversed(filas)), graficos
