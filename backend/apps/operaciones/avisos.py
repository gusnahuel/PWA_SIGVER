"""
SIGVER - Avisos al supervisor

Qué se avisa (todo gira alrededor del reclamo):
    FALLA_NUEVA     una verificación reportó una falla y se abrió un reclamo
    FALLA_REPETIDA  otra verificación volvió a reportarla con mayor prioridad,
                    o mientras el trabajo esperaba validación
    PARA_VALIDAR    el técnico envió el trabajo terminado
    VENCIDO         el reclamo pasó su plazo sin terminarse

A quién: los supervisores y administradores activos que ven la agencia del
reclamo (los que no tienen agencias ven todo el departamento; un reclamo sin
agencia les llega a todos, como la bandeja de entrada). Nunca a quien hizo el
cambio.

Dónde: en el inicio del admin, en la app (para los supervisores) y, si el
servidor tiene correo configurado (SIGVER_AVISOS_CORREO), por correo.
"""
import logging

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.usuarios.models import Usuario
from .models import Aviso, Reclamo

logger = logging.getLogger(__name__)

PRIORIDADES_URGENTES = ('CRITICA', 'ALTA')
REVISAR_VENCIDOS_CADA_S = 300


def destinatarios(agencia_id, excepto=None):
    supervisores = Usuario.objects.filter(is_active=True).filter(
        Q(rol__in=('supervisor_zona', 'admin_eam')) | Q(is_superuser=True))
    if excepto is not None and getattr(excepto, 'pk', None):
        supervisores = supervisores.exclude(pk=excepto.pk)
    if agencia_id is None:
        return supervisores
    de_la_agencia = Q(agencias_asignadas=agencia_id) | Q(personal__agencia_id=agencia_id)
    sin_agencias = Q(agencias_asignadas__isnull=True) & (Q(personal__isnull=True) | Q(personal__agencia__isnull=True))
    return supervisores.filter(de_la_agencia | sin_agencias).distinct()


def nombre_equipo(reclamo):
    if reclamo.equipo_etc_id:
        return f'ETC {reclamo.equipo_etc.nro_equipo}'
    if reclamo.componente_id:
        return f'regulador {reclamo.componente.sitio.id_sitio}'
    return reclamo.id_reclamo   # sin equipo cargado


def _nombre(usuario):
    if usuario is None or not getattr(usuario, 'is_authenticated', False):
        return 'el sistema'
    personal = getattr(usuario, 'personal', None)
    return personal.nombre_completo if personal else (usuario.get_full_name() or usuario.username)


def avisar(reclamo, tipo, titulo, detalle='', clave='', urgente=False, autor=None):
    """Crea el aviso para cada destinatario que todavía no lo tenga. Devuelve los creados."""
    clave = clave or f'{tipo}:{reclamo.pk}:{timezone.now().isoformat()}'
    personas = list(destinatarios(reclamo.agencia_responsable_id, excepto=autor))
    ya_avisados = set(Aviso.objects.filter(clave=clave, usuario__in=personas).values_list('usuario_id', flat=True))
    nuevos = Aviso.objects.bulk_create([
        Aviso(usuario=u, tipo=tipo, urgente=urgente, reclamo=reclamo, titulo=titulo[:200], detalle=detalle, clave=clave)
        for u in personas if u.pk not in ya_avisados
    ], ignore_conflicts=True)
    if nuevos and settings.SIGVER_AVISOS_CORREO:
        correos = [u.email for u in personas if u.pk not in ya_avisados and u.email]
        if correos:
            transaction.on_commit(lambda: _enviar_correo(reclamo, titulo, detalle, urgente, correos))
    return nuevos


def _enviar_correo(reclamo, titulo, detalle, urgente, correos):
    enlace = ''
    if settings.SIGVER_URL_PUBLICA:
        ruta = reverse('admin:operaciones_reclamo_change', args=[reclamo.pk])
        enlace = f'\n\nVer el reclamo: {settings.SIGVER_URL_PUBLICA.rstrip("/")}{ruta}'
    try:
        # Uno por destinatario: nadie ve las direcciones de los demás
        for correo in correos:
            send_mail(f'[SIGVER]{" URGENTE:" if urgente else ""} {titulo}', f'{detalle}{enlace}',
                      None, [correo], fail_silently=False)
    except Exception:   # el correo nunca frena el guardado: el aviso ya quedó en el sistema
        logger.exception('No se pudo enviar el aviso por correo: %s', titulo)


# =====================================================
# Lo llaman los cambios de los reclamos (apps/operaciones/reclamos.py)
# =====================================================

def falla_nueva(reclamo, verificacion, usuario):
    prioridad = reclamo.get_prioridad_display() or 'Media'
    detalle = [f'Reportada por {_nombre(usuario)} en la verificación {verificacion.id_verificacion}.']
    if verificacion.observaciones:
        detalle.append(f'Observaciones: {verificacion.observaciones}')
    detalle.append('El reclamo está en la bandeja: falta asignarle un técnico.')
    avisar(reclamo, 'FALLA_NUEVA', f'Falla nueva en {nombre_equipo(reclamo)} (prioridad {prioridad.lower()})',
           '\n'.join(detalle), clave=f'falla:{reclamo.pk}', urgente=reclamo.prioridad in PRIORIDADES_URGENTES,
           autor=usuario)


def falla_repetida(reclamo, verificacion, usuario, subio_prioridad):
    motivos = []
    if subio_prioridad:
        motivos.append(f'La prioridad subió a {reclamo.get_prioridad_display().lower()}.')
    if reclamo.estado == 'PENDIENTE_VALIDACION':
        motivos.append('El trabajo espera validación y la falla sigue presente.')
    if not motivos:
        return
    detalle = [f'{_nombre(usuario)} la volvió a reportar en la verificación {verificacion.id_verificacion}.', *motivos]
    avisar(reclamo, 'FALLA_REPETIDA', f'La falla de {nombre_equipo(reclamo)} volvió a aparecer',
           '\n'.join(detalle), clave=f'repetida:{verificacion.pk}',
           urgente=reclamo.prioridad in PRIORIDADES_URGENTES, autor=usuario)


def cambio_de_estado(reclamo, anterior, nuevo, usuario):
    if nuevo == 'PENDIENTE_VALIDACION':
        avisar(reclamo, 'PARA_VALIDAR', f'{nombre_equipo(reclamo)}: trabajo terminado para validar',
               f'{_nombre(usuario)} envió la evidencia del reclamo {reclamo.id_reclamo}.', autor=usuario)
    elif anterior == 'PENDIENTE_VALIDACION':
        # Otro supervisor ya lo validó, lo devolvió o lo rechazó: el aviso ya no pide nada
        reclamo.avisos.filter(tipo='PARA_VALIDAR', leido__isnull=True).update(leido=timezone.now())
    if nuevo in ('CERRADO', 'RECHAZADO'):
        reclamo.avisos.filter(leido__isnull=True).update(leido=timezone.now())


def revisar_vencidos(forzar=False):
    """
    Avisa los reclamos que pasaron su plazo (una vez por plazo: si se lo
    cambia, se vuelve a avisar). Se llama al mirar los avisos, como mucho cada
    5 minutos, y desde `manage.py revisar_avisos` (para el correo, con cron).
    """
    if not forzar and not cache.add('sigver_avisos_vencidos', True, REVISAR_VENCIDOS_CADA_S):
        return 0
    from .reclamos import ESTADOS_ACTIVOS
    vencidos = (Reclamo.objects.filter(estado__in=ESTADOS_ACTIVOS, fecha_limite__lt=timezone.now())
                .select_related('equipo_etc', 'componente__sitio', 'responsable_asignado'))
    total = 0
    for r in vencidos:
        quien = r.responsable_asignado.nombre_completo if r.responsable_asignado else 'sin técnico asignado'
        limite = timezone.localtime(r.fecha_limite)
        total += len(avisar(
            r, 'VENCIDO', f'Reclamo vencido: {nombre_equipo(r)}',
            f'El reclamo {r.id_reclamo} ({r.get_prioridad_display() or "Media"}, {quien}) '
            f'venció el {limite:%d/%m/%Y a las %H:%M} y sigue {r.get_estado_display().lower()}.',
            clave=f'vencido:{r.pk}:{limite:%Y%m%d%H%M}', urgente=True,
        ))
    return total


def no_leidos(usuario):
    revisar_vencidos()
    return usuario.avisos.filter(leido__isnull=True).select_related('reclamo')
