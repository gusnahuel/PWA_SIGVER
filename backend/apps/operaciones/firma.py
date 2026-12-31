"""
SIGVER - Firma electrónica de las verificaciones (ADR-027, a prueba).

- Firma: la verificación queda firmada por el usuario que la envió (su
  identidad la da el ingreso con usuario y contraseña, no un dibujo).
- Huella: SHA-256 de todos los datos de la verificación, sus mediciones,
  lecturas, respuestas y fotos, calculado en el servidor al recibirla. Si después
  cambia algo, la huella calculada de nuevo no coincide con la guardada.
  Los reclamos no entran: cambian después por su cuenta.
- Conformidad: el supervisor la da desde el admin (queda su usuario y la hora).

Todo lo de la firma está en este módulo, en los campos huella / firmada_* /
conforme_* y en el bloque «Firma electrónica» del acta.
"""
import hashlib
import json
from datetime import datetime, timezone as zona
from decimal import Decimal

from django.db import models
from django.utils import timezone

CAMPOS_DE_LA_FIRMA = {'huella', 'firmada_por', 'firmada_en', 'conforme_por', 'conforme_en'}
RELACIONES_FUERA = {'reclamos'}   # cambian después sin tocar lo verificado

INTEGRA, ALTERADA, SIN_FIRMA = 'integra', 'alterada', 'sin_firma'


def _valor(campo, valor):
    if valor is None:
        return None
    if isinstance(campo, models.FileField):
        if not valor:
            return ''
        valor.open('rb')
        try:
            return 'sha256:' + hashlib.file_digest(valor, 'sha256').hexdigest()
        finally:
            valor.close()
    if hasattr(valor, 'geom_type'):   # punto GPS
        return f'{valor.x:.7f},{valor.y:.7f}'
    if isinstance(valor, datetime):
        return valor.astimezone(zona.utc).isoformat()
    if isinstance(valor, Decimal):
        return format(valor.normalize(), 'f')
    if isinstance(valor, (str, int, float, bool, list, dict)):
        return valor
    return str(valor)


def _fila(obj, excluir=()):
    datos = {}
    for campo in obj._meta.concrete_fields:
        if campo.name in CAMPOS_DE_LA_FIRMA or campo.name in excluir:
            continue
        datos[campo.name] = _valor(campo, getattr(obj, campo.attname if campo.is_relation else campo.name))
    for campo in obj._meta.many_to_many:
        datos[campo.name] = sorted(str(pk) for pk in getattr(obj, campo.name).values_list('pk', flat=True))
    for relacion in obj._meta.related_objects:
        nombre = relacion.get_accessor_name()
        if nombre in RELACIONES_FUERA or relacion.many_to_many or not relacion.one_to_many:
            continue
        hijos = getattr(obj, nombre).all()
        # El orden de las filas no importa: se ordenan por su contenido
        datos[nombre] = sorted(json.dumps(_fila(h, excluir={relacion.field.name}), sort_keys=True,
                                          ensure_ascii=False) for h in hijos)
    return datos


def calcular_huella(verificacion):
    # Leída de la base: los mismos tipos y redondeos que cuando se vuelva a comprobar
    guardada = type(verificacion).objects.get(pk=verificacion.pk)
    texto = json.dumps(_fila(guardada), sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


def firmar(verificacion, usuario):
    """Al recibir la verificación (dentro de la misma transacción que la guarda)."""
    verificacion.huella = calcular_huella(verificacion)
    verificacion.firmada_por = usuario if usuario is not None and usuario.is_authenticated else None
    verificacion.firmada_en = timezone.now()
    type(verificacion).objects.filter(pk=verificacion.pk).update(
        huella=verificacion.huella, firmada_por=verificacion.firmada_por, firmada_en=verificacion.firmada_en)


def estado(verificacion):
    if not verificacion.huella:
        return SIN_FIRMA   # recibida antes de la firma electrónica
    return INTEGRA if calcular_huella(verificacion) == verificacion.huella else ALTERADA


def huella_corta(huella):
    return '-'.join(huella[i:i + 4] for i in range(0, 16, 4)).upper() if huella else ''


def nombre(usuario):
    if usuario is None:
        return 'el sistema'
    personal = getattr(usuario, 'personal', None)
    return personal.nombre_completo if personal else (usuario.get_full_name() or usuario.username)


def dar_conformidad(verificacion, usuario):
    """Devuelve un texto de error, o None si quedó la conformidad."""
    if verificacion.conforme_en:
        return 'ya tenía la conformidad'
    situacion = estado(verificacion)
    if situacion == SIN_FIRMA:
        return 'es anterior a la firma electrónica'
    if situacion == ALTERADA:
        return 'los datos cambiaron después de la firma'
    verificacion.conforme_por = usuario
    verificacion.conforme_en = timezone.now()
    type(verificacion).objects.filter(pk=verificacion.pk).update(
        conforme_por=usuario, conforme_en=verificacion.conforme_en)
    return None


def qr_svg(url):
    """Código QR del acta (lleva a la verificación en el sistema), como imagen SVG embebida."""
    import segno   # import diferido: solo lo usa el acta
    return segno.make(url, error='m').svg_data_uri(scale=3, border=0, dark='#0f172a')
