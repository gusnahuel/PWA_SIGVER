"""
SIGVER - Vistas de Inventario
Todos consultan el inventario; solo los jefes (supervisores) dan de alta
equipos nuevos desde la PWA. Corregir o borrar se hace en el admin.
"""
import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import OuterRef, Prefetch, Subquery
from rest_framework import status, viewsets
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response

from apps.operaciones.models import LecturaUnidad, VerificacionETC
from apps.operaciones.plan_inspeccion import con_ultima_verificacion_sitio

from .models import Alimentador, ElementoEquipo, EquipoETC, Sitio
from .serializers import (
    AlimentadorSerializer, AltaEquipoETCSerializer, AltaSitioSerializer,
    EquipoETCSerializer, SitioSerializer,
)

logger = logging.getLogger(__name__)


class AltaSoloSupervisores(BasePermission):
    """Leer: cualquier usuario. Dar de alta: supervisores (los jefes) y admin_eam."""
    message = 'Solo los jefes pueden agregar equipos.'

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return request.user.es_supervisor


class AltaEnCampoMixin:
    """
    Alta idempotente por `client_uuid`: si el celular reenvía un alta que ya
    llegó (se perdió la respuesta por mala señal), devuelve 200 con el equipo
    existente en lugar de un error de "ya existe".
    """
    http_method_names = ['get', 'post', 'head', 'options']
    permission_classes = [IsAuthenticated, AltaSoloSupervisores]
    pagination_class = None
    serializer_alta = None

    def create(self, request, *args, **kwargs):
        client_uuid = request.data.get('client_uuid')
        if client_uuid:
            try:
                existente = self.get_queryset().filter(client_uuid=client_uuid).first()
            except (ValueError, DjangoValidationError):   # uuid mal formado: lo rechaza el serializer
                existente = None
            if existente is not None:
                return Response(self.get_serializer(existente).data, status=status.HTTP_200_OK)

        alta = self.serializer_alta(data=request.data, context=self.get_serializer_context())
        if not alta.is_valid():
            logger.warning('Alta rechazada (%s): %s', self.__class__.__name__, alta.errors)
            return Response(alta.errors, status=status.HTTP_400_BAD_REQUEST)
        equipo = alta.save()
        # Responde con el mismo GeoJSON del mapa, para dibujarlo enseguida
        equipo = self.get_queryset().get(pk=equipo.pk)
        return Response(self.get_serializer(equipo).data, status=status.HTTP_201_CREATED)


class EquipoETCViewSet(AltaEnCampoMixin, viewsets.ModelViewSet):
    """ETC del mapa (GeoJSON). POST: alta de un ETC nuevo."""
    serializer_class = EquipoETCSerializer

    def get_queryset(self):
        def anterior(campo):
            return Subquery(VerificacionETC.objects.filter(equipo_etc=OuterRef('pk'), **{f'{campo}__isnull': False})
                            .order_by('-fecha_verificacion').values(campo)[:1])
        return EquipoETC.objects.select_related('alimentador__subestacion').annotate(
            anterior_bateria_v=anterior('tension_bateria_v'),
            anterior_senal_dbm=anterior('senal_dbm'),
            anterior_contador=anterior('contador_operaciones'),
        )
    serializer_alta = AltaEquipoETCSerializer


class SitioViewSet(AltaEnCampoMixin, viewsets.ModelViewSet):
    """Sitios con regulador (GeoJSON). POST: alta de un regulador nuevo."""
    queryset = con_ultima_verificacion_sitio(Sitio.objects.select_related('alimentador__subestacion')).prefetch_related(
        Prefetch('componentes__elementos', queryset=ElementoEquipo.objects.annotate(
            ultimo_contador=Subquery(
                LecturaUnidad.objects.filter(elemento=OuterRef('pk'), contador_operaciones__isnull=False)
                .order_by('-verificacion__fecha_verificacion').values('contador_operaciones')[:1]),
        )))
    serializer_class = SitioSerializer
    serializer_alta = AltaSitioSerializer


class AlimentadorViewSet(viewsets.ReadOnlyModelViewSet):
    """Alimentadores para el formulario de alta."""
    queryset = Alimentador.objects.select_related('subestacion').order_by('codigo')
    serializer_class = AlimentadorSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None
