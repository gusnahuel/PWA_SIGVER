"""
Frecuencia de inspección: cuándo toca volver a cada equipo y cuáles están vencidos.

La usan el mapa (API de inventario) y el admin, para que los dos digan lo mismo.
La frecuencia por tipo de equipo está en PlanInspeccion (se edita en el admin).
"""
from datetime import timedelta

from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone

from .models import PlanInspeccion, Verificacion


def con_ultima_verificacion_sitio(queryset):
    """Sitios con `ultima_verificacion` anotada (los ETC la tienen como campo propio)."""
    return queryset.annotate(ultima_verificacion=Subquery(
        Verificacion.objects.filter(sitio=OuterRef('pk'))
        .order_by('-fecha_verificacion').values('fecha_verificacion')[:1]))


def dias_por_tipo():
    """{'REGULADOR': 180, 'ETC': 90}: una consulta para todo el listado."""
    dias = dict(PlanInspeccion.DIAS_POR_DEFECTO)
    dias.update(PlanInspeccion.objects.values_list('tipo_equipo', 'dias_entre_inspecciones'))
    return dias


def proxima_inspeccion(ultima, dias):
    """Fecha en que vence la inspección; None si nunca se verificó (está vencido)."""
    return (timezone.localtime(ultima) + timedelta(days=dias)).date() if ultima else None


def filtro_vencidos(campo_fecha, dias):
    """Q de los equipos sin verificar o verificados hace más de `dias`."""
    return Q(**{f'{campo_fecha}__isnull': True}) | Q(**{f'{campo_fecha}__lt': timezone.now() - timedelta(days=dias)})
