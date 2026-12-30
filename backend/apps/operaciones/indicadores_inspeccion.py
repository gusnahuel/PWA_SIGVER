"""
SIGVER - Indicadores de inspección

    Cumplimiento del plan   equipos con la inspección al día según su plan
                            (PlanInspeccion). Es una foto del momento sobre todo
                            el inventario: no depende del período.
    Ítems no conformes      los de la lista de chequeo que más se encuentran mal.
    Fallas de los ETC       las del catálogo que más se repiten.
    Vuelven a fallar        equipos con problemas en dos o más verificaciones
                            del período: candidatos a una revisión de fondo.

Lo que sale de las verificaciones respeta el alcance por rol (el supervisor ve
las de sus agencias), igual que la API y el admin.
"""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.inventario.models import EquipoETC, Sitio
from apps.usuarios.permisos import filtrar_verificaciones_por_rol

from .indicadores import PERIODO_POR_DEFECTO, PERIODOS, _porcentaje
from .models import RespuestaInspeccion, TipoFallaETC, Verificacion, VerificacionETC
from .plan_inspeccion import con_ultima_verificacion_sitio, dias_por_tipo

MAXIMO_FILAS = 10
SIN_SUBESTACION = 'Sin subestación'

# Qué cuenta como «verificación con problemas» en cada tipo de equipo
PROBLEMA_REGULADOR = Q(inspeccion__resultado='NO_CONFORME') | Q(requiere_reclamo=True)
PROBLEMA_ETC = Q(tiene_inconveniente=True)


def _cumplimiento(fechas, dias, ahora):
    """fechas: [(subestación, última verificación o None)] de todo un tipo de equipo."""
    limite = ahora - timedelta(days=dias)
    total, vencidos, nunca = len(fechas), 0, 0
    por_subestacion = defaultdict(lambda: {'total': 0, 'vencidos': 0})
    for subestacion, ultima in fechas:
        vencido = ultima is None or ultima < limite
        vencidos += vencido
        nunca += ultima is None
        fila = por_subestacion[subestacion or SIN_SUBESTACION]
        fila['total'] += 1
        fila['vencidos'] += vencido
    al_dia = total - vencidos
    return {
        'dias': dias, 'total': total, 'vencidos': vencidos, 'nunca': nunca, 'al_dia': al_dia,
        'pct_al_dia': _porcentaje(al_dia, total),
        'por_subestacion': por_subestacion,
    }


def _subestacion(codigo, nombre):
    return f'{codigo} · {nombre}' if codigo and nombre else (codigo or None)


def cumplimiento_del_plan(ahora):
    dias = dias_por_tipo()
    reguladores = _cumplimiento(
        [(_subestacion(c, n), f) for c, n, f in con_ultima_verificacion_sitio(Sitio.objects.all()).values_list(
            'alimentador__subestacion__codigo', 'alimentador__subestacion__nombre', 'ultima_verificacion')],
        dias['REGULADOR'], ahora)
    etc = _cumplimiento(
        [(_subestacion(c, n), f) for c, n, f in EquipoETC.objects.values_list(
            'alimentador__subestacion__codigo', 'alimentador__subestacion__nombre', 'fecha_ultima_verificacion')],
        dias['ETC'], ahora)

    # Una fila por subestación con los dos tipos, de la que tiene más vencidos a la que menos
    nombres = set(reguladores['por_subestacion']) | set(etc['por_subestacion'])
    vacio = {'total': 0, 'vencidos': 0}
    por_subestacion = []
    for nombre in nombres:
        r = reguladores['por_subestacion'].get(nombre, vacio)
        e = etc['por_subestacion'].get(nombre, vacio)
        total, vencidos = r['total'] + e['total'], r['vencidos'] + e['vencidos']
        por_subestacion.append({
            'nombre': nombre, 'reguladores': r, 'etc': e, 'total': total, 'vencidos': vencidos,
            'pct_al_dia': _porcentaje(total - vencidos, total),
        })
    por_subestacion.sort(key=lambda f: (-f['vencidos'], f['nombre'] == SIN_SUBESTACION, f['nombre']))
    for tipo in (reguladores, etc):
        del tipo['por_subestacion']
    return {'reguladores': reguladores, 'etc': etc, 'por_subestacion': por_subestacion}


def calcular(usuario, periodo=PERIODO_POR_DEFECTO, ahora=None):
    ahora = ahora or timezone.now()
    periodo = periodo if periodo in PERIODOS else PERIODO_POR_DEFECTO
    nombre_periodo, duracion = PERIODOS[periodo]

    regs = filtrar_verificaciones_por_rol(usuario, Verificacion.objects.all())
    etcs = filtrar_verificaciones_por_rol(usuario, VerificacionETC.objects.all())
    if duracion:
        regs = regs.filter(fecha_verificacion__gte=ahora - duracion)
        etcs = etcs.filter(fecha_verificacion__gte=ahora - duracion)

    total_regs, total_etcs = regs.count(), etcs.count()
    con_problemas = regs.filter(PROBLEMA_REGULADOR).distinct().count() + etcs.filter(PROBLEMA_ETC).count()

    # Ítems de la lista de chequeo: cuántas veces no conformes y de cuántas en que se revisaron
    items = (RespuestaInspeccion.objects
             .filter(Q(verificacion__in=regs) | Q(verificacion_etc__in=etcs))
             .values('item__codigo', 'item__descripcion', 'item__grupo', 'item__tipo_equipo')
             .annotate(veces=Count('id', filter=Q(resultado='NO_CONFORME')),
                       revisados=Count('id', filter=~Q(resultado='NO_APLICA')),
                       equipos=Count('verificacion__sitio', filter=Q(resultado='NO_CONFORME'), distinct=True)
                       + Count('verificacion_etc__equipo_etc', filter=Q(resultado='NO_CONFORME'), distinct=True))
             .filter(veces__gt=0)
             .order_by('-veces', 'item__codigo')[:MAXIMO_FILAS])
    items = [{**i, 'pct': _porcentaje(i['veces'], i['revisados']),
              'tipo': 'Regulador' if i['item__tipo_equipo'] == 'REGULADOR' else 'ETC'} for i in items]

    fallas = list(VerificacionETC.fallas.through.objects
                  .filter(verificacionetc__in=etcs)
                  .values('tipofallaetc__codigo', 'tipofallaetc__descripcion', 'tipofallaetc__gravedad')
                  .annotate(veces=Count('id'), equipos=Count('verificacionetc__equipo_etc', distinct=True))
                  .order_by('-veces', 'tipofallaetc__numero')[:MAXIMO_FILAS])
    gravedades = dict(TipoFallaETC._meta.get_field('gravedad').choices)
    for f in fallas:
        f['pct'] = _porcentaje(f['veces'], total_etcs)
        f['gravedad'] = gravedades.get(f['tipofallaetc__gravedad'], '')

    repetidos = [
        {'tipo': 'Regulador', 'id': r['sitio'], 'codigo': r['sitio__id_sitio'], 'veces': r['veces'],
         'ultima': r['ultima'], 'url_tipo': 'sitio'}
        for r in regs.filter(PROBLEMA_REGULADOR).values('sitio', 'sitio__id_sitio')
        .annotate(veces=Count('id', distinct=True), ultima=Max('fecha_verificacion')).filter(veces__gte=2)
    ] + [
        {'tipo': 'ETC', 'id': e['equipo_etc'], 'codigo': e['equipo_etc__nro_equipo'], 'veces': e['veces'],
         'ultima': e['ultima'], 'url_tipo': 'equipoetc'}
        for e in etcs.filter(PROBLEMA_ETC).values('equipo_etc', 'equipo_etc__nro_equipo')
        .annotate(veces=Count('id'), ultima=Max('fecha_verificacion')).filter(veces__gte=2)
    ]
    repetidos.sort(key=lambda r: (-r['veces'], -r['ultima'].timestamp()))

    return {
        'periodo': periodo,
        'nombre_periodo': nombre_periodo,
        'periodos': [(clave, nombre) for clave, (nombre, _) in PERIODOS.items()],
        'plan': cumplimiento_del_plan(ahora),
        'verificaciones': total_regs + total_etcs,
        'verificaciones_reguladores': total_regs,
        'verificaciones_etc': total_etcs,
        'con_problemas': con_problemas,
        'pct_con_problemas': _porcentaje(con_problemas, total_regs + total_etcs),
        'items': items,
        'fallas': fallas,
        'repetidos': repetidos[:MAXIMO_FILAS * 2],
    }


def hojas_excel(ind):
    """Los mismos indicadores, una hoja por tabla, para exportar."""
    plan = ind['plan']
    return [
        ('Cumplimiento del plan', ['Tipo de equipo', 'Plan (días)', 'Equipos', 'Al día', 'Vencidos',
                                   'Nunca verificados', '% al día'],
         [(nombre, t['dias'], t['total'], t['al_dia'], t['vencidos'], t['nunca'], t['pct_al_dia'])
          for nombre, t in (('Regulador', plan['reguladores']), ('ETC', plan['etc']))]),
        ('Por subestación', ['Subestación', 'Reguladores', 'Reguladores vencidos', 'ETC', 'ETC vencidos',
                             '% al día'],
         [(s['nombre'], s['reguladores']['total'], s['reguladores']['vencidos'], s['etc']['total'],
           s['etc']['vencidos'], s['pct_al_dia']) for s in plan['por_subestacion']]),
        ('Ítems no conformes', ['Código', 'Equipo', 'Grupo', 'Ítem', 'Veces no conforme', 'Veces revisado',
                                '% no conforme', 'Equipos distintos'],
         [(i['item__codigo'], i['tipo'], i['item__grupo'], i['item__descripcion'], i['veces'], i['revisados'],
           i['pct'], i['equipos']) for i in ind['items']]),
        ('Fallas de los ETC', ['Código', 'Falla', 'Gravedad', 'Veces', '% de las verificaciones',
                               'Equipos distintos'],
         [(f['tipofallaetc__codigo'], f['tipofallaetc__descripcion'], f['gravedad'], f['veces'],
           f['pct'], f['equipos']) for f in ind['fallas']]),
        ('Vuelven a fallar', ['Tipo', 'Equipo', 'Verificaciones con problemas', 'Última'],
         [(r['tipo'], r['codigo'], r['veces'], r['ultima']) for r in ind['repetidos']]),
    ]
