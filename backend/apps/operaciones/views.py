"""
SIGVER - Vistas de Operaciones
"""
import base64
import logging
from collections import Counter
from datetime import timedelta
from io import BytesIO

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.staticfiles import finders
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from rest_framework import status, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.inventario.models import Personal
from apps.usuarios.permisos import (
    SoloLecturaParaConsulta, filtrar_personal_por_rol, filtrar_reclamos_por_rol, filtrar_verificaciones_por_rol,
)
from . import firma, geo, reclamos
from .models import (
    ItemInspeccion, LecturaUnidad, PuntoInspeccionTermografia, Reclamo, TipoFallaETC, Verificacion, VerificacionETC,
)
from .serializers import (
    ItemInspeccionSerializer,
    PersonalSerializer, PuntoInspeccionTermografiaSerializer, ReclamoSerializer,
    TipoFallaETCSerializer, VerificacionETCSerializer, VerificacionSerializer,
)

logger = logging.getLogger(__name__)


class SincronizacionIdempotenteMixin:
    """
    Creación idempotente por `client_uuid`.

    Si la PWA reenvía una verificación que ya llegó (p. ej. el primer envío
    se guardó pero la respuesta se perdió por mala señal), devolvemos 200 con
    el registro existente en lugar de un 400, para que el cliente la pueda
    quitar de su cola sin perder datos.
    """
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        # Mínimo privilegio: el técnico ve las suyas, el supervisor las de sus agencias
        return filtrar_verificaciones_por_rol(self.request.user, super().get_queryset())

    def _ya_recibida(self, client_uuid):
        """
        Respuesta para un reenvío de algo que ya llegó, o None si es nuevo.
        Se busca en toda la tabla y no solo en el alcance del usuario: si el
        registro quedó fuera (p. ej. le cambiaron las agencias al supervisor),
        antes el reenvío terminaba en 400 y la PWA lo marcaba como rechazado.
        Fuera del alcance se devuelve solo el id: el client_uuid lo generó el
        propio celular al azar, así que no revela datos de nadie.
        """
        if not client_uuid:
            return None
        try:
            existente = self.queryset.model.objects.filter(client_uuid=client_uuid).first()
        except (ValueError, DjangoValidationError):
            return None
        if existente is None:
            return None
        if self.get_queryset().filter(pk=existente.pk).exists():
            datos = self.get_serializer(existente).data
        else:
            datos = {'id': str(existente.pk), 'client_uuid': str(existente.client_uuid)}
        return Response(datos, status=status.HTTP_200_OK)

    def create(self, request, *args, **kwargs):
        client_uuid = request.data.get('client_uuid')
        respuesta = self._ya_recibida(client_uuid)
        if respuesta is not None:
            return respuesta

        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            logger.warning('Verificación rechazada (%s): %s', self.__class__.__name__, serializer.errors)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                self.perform_create(serializer)
        except IntegrityError:
            # Dos envíos simultáneos del mismo client_uuid (el celular reintentó
            # antes de recibir la respuesta): el otro ganó la carrera. Se responde
            # como un reenvío normal en lugar de un error 500.
            respuesta = self._ya_recibida(client_uuid)
            if respuesta is not None:
                return respuesta
            raise
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)


class VerificacionETCViewSet(SincronizacionIdempotenteMixin, viewsets.ModelViewSet):
    """Crear y listar verificaciones de ETC (los registros no se editan ni borran por API)."""
    queryset = VerificacionETC.objects.select_related('equipo_etc', 'responsable').order_by('-fecha_verificacion')
    serializer_class = VerificacionETCSerializer
    permission_classes = [IsAuthenticated, SoloLecturaParaConsulta]
    parser_classes = (MultiPartParser, FormParser, JSONParser)


class VerificacionViewSet(SincronizacionIdempotenteMixin, viewsets.ModelViewSet):
    """Crear y listar verificaciones de Reguladores (los registros no se editan ni borran por API)."""
    queryset = Verificacion.objects.select_related('sitio', 'componente', 'responsable').order_by('-fecha_verificacion')
    serializer_class = VerificacionSerializer
    permission_classes = [IsAuthenticated, SoloLecturaParaConsulta]
    parser_classes = (MultiPartParser, FormParser, JSONParser)


class TipoFallaETCViewSet(viewsets.ReadOnlyModelViewSet):
    """Las 26 fallas del manual."""
    queryset = TipoFallaETC.objects.filter(activo=True)
    serializer_class = TipoFallaETCSerializer
    permission_classes = [IsAuthenticated]


class ItemInspeccionViewSet(viewsets.ReadOnlyModelViewSet):
    """Lista de chequeo vigente (la app la guarda para usarla sin señal). Sin paginar: son pocos."""
    queryset = ItemInspeccion.objects.filter(activo=True)
    serializer_class = ItemInspeccionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None


class PersonalViewSet(viewsets.ReadOnlyModelViewSet):
    """Personal de campo activo."""
    queryset = Personal.objects.filter(activo=True)
    serializer_class = PersonalSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return filtrar_personal_por_rol(self.request.user, super().get_queryset())


class PuntoInspeccionTermografiaViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = PuntoInspeccionTermografia.objects.filter(activo=True)
    serializer_class = PuntoInspeccionTermografiaSerializer
    permission_classes = [IsAuthenticated]


class ReclamoViewSet(viewsets.ModelViewSet):
    """
    Reclamos filtrados por rol. Las reglas de cada cambio (quién, desde qué
    estado, con qué requisitos) están en apps/operaciones/reclamos.py, las
    mismas que usa el admin.
    Sin DELETE: un reclamo no se borra, se rechaza con motivo (queda en el historial).
    """
    queryset = Reclamo.objects.select_related('equipo_etc').prefetch_related('historial').order_by('-fecha_reclamo')
    serializer_class = ReclamoSerializer
    permission_classes = [IsAuthenticated, SoloLecturaParaConsulta]
    http_method_names = ['get', 'post', 'patch', 'head', 'options']

    def get_queryset(self):
        qs = filtrar_reclamos_por_rol(self.request.user, super().get_queryset())
        personal_id = self.request.query_params.get('responsable_asignado')
        if personal_id:
            try:
                qs = qs.filter(responsable_asignado_id=personal_id)
            except (ValueError, DjangoValidationError):
                return qs.none()
        # La PWA pide ?cerrados_dias=N: todos los reclamos activos y solo los
        # cerrados o rechazados en los últimos N días. Así la lista (que guarda
        # en el celular para verla sin señal) no crece sin límite con los años,
        # y un reclamo activo viejo nunca queda afuera.
        dias = self.request.query_params.get('cerrados_dias')
        if dias is not None:
            try:
                dias = max(int(dias), 0)
            except ValueError:
                raise ValidationError({'cerrados_dias': ['Tiene que ser un número de días.']})
            desde = timezone.now() - timedelta(days=dias)
            qs = qs.filter(~Q(estado__in=reclamos.ESTADOS_FINALES) | Q(fecha_cierre__gte=desde))
        return qs

    @staticmethod
    def _aplicar(funcion, *args, **kwargs):
        try:
            return funcion(*args, **kwargs)
        except reclamos.ReglaReclamo as e:
            if e.permiso:
                raise PermissionDenied(e.mensaje)
            raise ValidationError({e.campo or 'detail': [e.mensaje]})

    def perform_create(self, serializer):
        datos = dict(serializer.validated_data)
        comentario = datos.pop('comentario', '')
        datos = self._aplicar(reclamos.preparar_nuevo, self.request.user, datos)
        serializer.instance = reclamos.crear(self.request.user, detalle='Cargado a mano',
                                             comentario=comentario, **datos)

    def perform_update(self, serializer):
        cambios = dict(serializer.validated_data)
        comentario = cambios.pop('comentario', '')
        capturado = cambios.pop('capturado_sin_senal', None)
        nota = ''
        if capturado:
            nota = (f'Cargado sin señal en el celular el {timezone.localtime(capturado):%d/%m/%Y %H:%M} '
                    '(hora del celular); llegó al recuperar señal.')
        serializer.instance = self._aplicar(
            reclamos.actualizar, serializer.instance, self.request.user, cambios, comentario, nota=nota,
        )
        # El historial se precargó antes del cambio: que la respuesta traiga el nuevo
        serializer.instance = self.get_queryset().get(pk=serializer.instance.pk)


# =====================================================
# INFORMES PDF
# =====================================================

def imagen_a_base64(imagen, max_size=(800, 800)):
    """Reduce la imagen y la devuelve como data-URI JPEG para incrustarla en el PDF."""
    if not imagen:
        return None
    try:
        if not imagen.storage.exists(imagen.name):
            return None
        with imagen.open('rb') as f:
            img = Image.open(f)
            if img.mode != 'RGB':
                img = img.convert('RGB')
            img.thumbnail(max_size, Image.Resampling.LANCZOS)
            output = BytesIO()
            img.save(output, format='JPEG', quality=80)
        return 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode('ascii')
    except Exception:
        logger.exception('Error al codificar imagen %s', imagen.name)
        return None


# Tono del veredicto del acta (mismo criterio de colores que el admin y el mapa)
TONO_ESTADO_SITIO = {'NORMAL': 'ok', 'OBSERVADO': 'aviso', 'CRITICO': 'peligro', 'FUERA_SERVICIO': 'peligro'}


def _ubicacion_del_acta(verificacion):
    """Qué dice el acta sobre dónde estaba el técnico (la distancia la midió el servidor)."""
    punto = verificacion.ubicacion_capturada
    if punto is None:
        declarada = verificacion.get_ubicacion_coincide_display() or 'sin dato'
        return {'texto': 'Sin GPS', 'detalle': f'Coincidencia declarada por el técnico: {declarada.lower()}',
                'tono': 'neutro'}
    metros = verificacion.distancia_equipo_m
    tono = {'SI': 'ok', 'APROXIMADA': 'aviso', 'NO': 'peligro'}[geo.coincide(metros)] if metros is not None else 'neutro'
    return {
        'texto': geo.texto_distancia(metros) if metros is not None else 'Registrada',
        'detalle': f'{punto.y:.6f}, {punto.x:.6f}'
                   + (f' · GPS ±{verificacion.precision_gps_m} m' if verificacion.precision_gps_m is not None else ''),
        'tono': tono,
    }


def _lecturas_del_acta(verificacion):
    """Lecturas de cada unidad, con textos listos para el acta."""
    texto = LecturaUnidad.texto_tap
    filas = []
    for n, lectura in enumerate(verificacion.lecturas_unidades.select_related('elemento'), start=1):
        diferencia = lectura.operaciones_desde_anterior()
        if diferencia is None:
            diferencia_txt = '—'
        elif diferencia < 0:
            diferencia_txt = 'El contador bajó'
        else:
            diferencia_txt = f'+{diferencia}'
        hay_arrastradores = lectura.tap_minimo is not None or lectura.tap_maximo is not None
        filas.append({
            'unidad': lectura.elemento.identificador_elemento or f'Unidad {n}',
            'contador': lectura.contador_operaciones,
            'diferencia': diferencia_txt,
            'tap': texto(lectura.posicion_tap),
            'arrastradores': (f'{texto(lectura.tap_minimo) or "?"} / {texto(lectura.tap_maximo) or "?"}'
                              if hay_arrastradores else '—'),
            'repuestos': lectura.arrastradores_repuestos,
            'modo': lectura.get_modo_control_display(),
            'manual': lectura.modo_control == 'MANUAL',
        })
    return filas


def _firma_del_acta(request, verificacion):
    """Bloque «Firma electrónica» del acta (apps/operaciones/firma.py)."""
    situacion = firma.estado(verificacion)
    if situacion == firma.SIN_FIRMA:
        return {'estado': situacion}
    ruta = reverse(f'admin:operaciones_{verificacion._meta.model_name}_change', args=[verificacion.pk])
    url = (f'{settings.SIGVER_URL_PUBLICA.rstrip("/")}{ruta}' if settings.SIGVER_URL_PUBLICA
           else request.build_absolute_uri(ruta))
    firmante = verificacion.firmada_por
    personal = getattr(firmante, 'personal', None) if firmante else None
    return {
        'estado': situacion,
        'firmante': firma.nombre(firmante),
        'usuario': firmante.username if firmante else '',
        'a_nombre_de': (verificacion.responsable.nombre_completo
                        if personal is None or personal.pk != verificacion.responsable_id else ''),
        'firmada_en': verificacion.firmada_en,
        'conforme': firma.nombre(verificacion.conforme_por) if verificacion.conforme_en else '',
        'conforme_en': verificacion.conforme_en,
        'huella': verificacion.huella,
        'huella_corta': firma.huella_corta(verificacion.huella),
        'qr': firma.qr_svg(url),
    }


@staff_member_required
def generar_informe_pdf(request, tipo, id):
    """Acta PDF de una verificación. Solo accesible desde el admin (usuarios staff)."""
    from weasyprint import HTML  # import diferido: carga pesada

    # Mismo alcance por rol que el admin: un supervisor no descarga informes de otras zonas
    if tipo == 'etc':
        verificacion = get_object_or_404(
            filtrar_verificaciones_por_rol(request.user, VerificacionETC.objects.select_related(
                'equipo_etc__alimentador__subestacion', 'equipo_etc__sitio', 'responsable', 'agencia_responsable',
            )), id=id)
        fotos = [('Equipo', imagen_a_base64(verificacion.foto))]
        if verificacion.tiene_inconveniente:
            veredicto = {'texto': 'Con falla', 'tono': 'peligro'}
        else:
            veredicto = {'texto': 'Operativo', 'tono': 'ok'}
        contexto = {'tipo': 'ETC', 'nombre_tipo': 'Equipo telecomandado (ETC)',
                    'fallas': verificacion.fallas.order_by('numero')}
    elif tipo == 'regulador':
        verificacion = get_object_or_404(
            filtrar_verificaciones_por_rol(request.user, Verificacion.objects.select_related(
                'sitio__alimentador__subestacion', 'sitio__agencia', 'componente', 'responsable',
                'agencia_responsable',
            )), id=id)
        fotos = [('Frontal', imagen_a_base64(verificacion.foto_frontal)),
                 ('Entorno', imagen_a_base64(verificacion.foto_entorno)),
                 ('Control único', imagen_a_base64(verificacion.foto_control_unico))]
        veredicto = {'texto': verificacion.get_estado_sitio_display() or 'Sin dato',
                     'tono': TONO_ESTADO_SITIO.get(verificacion.estado_sitio, 'neutro')}
        contexto = {'tipo': 'REGULADOR', 'nombre_tipo': 'Regulador de tensión',
                    'mediciones': verificacion.mediciones_termografia.select_related('punto').order_by('fecha_hora'),
                    'ensayos': verificacion.ensayos_pat.prefetch_related('lecturas'),
                    'elementos': verificacion.componente.elementos.all() if verificacion.componente_id else [],
                    'lecturas': _lecturas_del_acta(verificacion)}
        fotos += [(f'Ensayo PAT {n}', imagen_a_base64(e.foto))
                  for n, e in enumerate(contexto['ensayos'], start=1) if e.foto]
    else:
        raise Http404('Tipo de informe desconocido.')

    inspeccion = list(verificacion.inspeccion.select_related('item').order_by('item__orden', 'item__codigo'))
    cuenta = Counter(r.resultado for r in inspeccion)
    contexto['inspeccion'] = inspeccion
    plural = lambda n, uno, varios: f'{n} {uno if n == 1 else varios}'  # noqa: E731
    contexto['resumen_inspeccion'] = (
        f'{plural(len(inspeccion), "ítem revisado", "ítems revisados")}: '
        f'{plural(cuenta["CONFORME"], "conforme", "conformes")}, '
        f'{plural(cuenta["NO_CONFORME"], "no conforme", "no conformes")}, '
        f'{plural(cuenta["NO_APLICA"], "no aplica", "no aplican")}.')
    if tipo == 'etc':
        fotos += [('Panel del control', imagen_a_base64(verificacion.foto_control)),
                  ('Placa', imagen_a_base64(verificacion.foto_placa)),
                  ('Gabinete abierto', imagen_a_base64(verificacion.foto_gabinete))]

    if verificacion.requiere_reclamo:
        veredicto['detalle'] = f'Requiere intervención · prioridad {verificacion.get_prioridad_display().lower() or "media"}'
    else:
        veredicto['detalle'] = 'Sin reclamo de mantenimiento'

    contexto.update(
        verificacion=verificacion,
        firma=_firma_del_acta(request, verificacion),
        veredicto=veredicto,
        ubicacion=_ubicacion_del_acta(verificacion),
        fotos=[(titulo, b64) for titulo, b64 in fotos if b64],
        reclamos=verificacion.reclamos.order_by('fecha_reclamo'),
        fecha_actual=timezone.now(),
        emitido_por=request.user.get_full_name() or request.user.username,
        # Archivos locales: el PDF se arma sin pedir nada a internet
        fuente_inter=finders.find('vendor/inter-5.2.5/inter-latin-wght-normal.woff2'),
        fuente_inter_ext=finders.find('vendor/inter-5.2.5/inter-latin-ext-wght-normal.woff2'),
        logo=finders.find('icons/icon-maskable.svg'),
    )
    html_string = render_to_string('reportes/informe_verificacion.html', contexto, request=request)
    pdf = HTML(string=html_string).write_pdf()

    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="acta_{verificacion.id_verificacion}.pdf"'
    response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return response
