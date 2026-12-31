"""
SIGVER - Serializers de Inventario
Devuelven GeoJSON listo para Leaflet.
"""
from django.contrib.gis.geos import Point
from django.db import connection, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer

from apps.operaciones.plan_inspeccion import dias_por_tipo, proxima_inspeccion

from .models import Alimentador, Componente, ElementoEquipo, EquipoETC, Sitio


class ProximaInspeccionMixin(serializers.Serializer):
    """Fecha en que vence la inspección según el plan (None: nunca se verificó)."""
    proxima_inspeccion = serializers.SerializerMethodField()
    # Con los días el celular calcula los vencidos sin señal y después de guardar una verificación
    dias_inspeccion = serializers.SerializerMethodField()

    def _dias(self):
        # El contexto lo comparten todos los equipos del listado: el plan se lee una vez
        if '_dias_plan' not in self.context:
            self.context['_dias_plan'] = dias_por_tipo()
        return self.context['_dias_plan'][self.TIPO_PLAN]

    def get_dias_inspeccion(self, obj):
        return self._dias()

    def get_proxima_inspeccion(self, obj):
        fecha = proxima_inspeccion(getattr(obj, self.CAMPO_ULTIMA), self._dias())
        return fecha.isoformat() if fecha else None


class EquipoETCSerializer(ProximaInspeccionMixin, GeoFeatureModelSerializer):
    """Serializer GeoJSON para ETCs."""
    TIPO_PLAN, CAMPO_ULTIMA = 'ETC', 'fecha_ultima_verificacion'
    tipo = serializers.SerializerMethodField()
    # Lo medido en la última visita (lo anota la vista): el técnico compara con lo de hoy
    anterior_bateria_v = serializers.DecimalField(max_digits=4, decimal_places=1, read_only=True, default=None)
    anterior_senal_dbm = serializers.IntegerField(read_only=True, default=None)
    anterior_contador = serializers.IntegerField(read_only=True, default=None)
    alimentador_codigo = serializers.CharField(source='alimentador.codigo', read_only=True)
    subestacion_codigo = serializers.CharField(
        source='alimentador.subestacion.codigo', read_only=True
    )
    subestacion_nombre = serializers.CharField(
        source='alimentador.subestacion.nombre', read_only=True, default=''
    )

    class Meta:
        model = EquipoETC
        geo_field = 'ubicacion'
        fields = (
            'id', 'nro_equipo', 'tipo',
            'alimentador_codigo', 'subestacion_codigo', 'subestacion_nombre',
            'estado_seccionador', 'cuchillas_laterales',
            'tiene_problema_actual', 'fecha_ultima_verificacion', 'proxima_inspeccion', 'dias_inspeccion',
            'anterior_bateria_v', 'anterior_senal_dbm', 'anterior_contador',
        )

    def get_tipo(self, obj):
        return 'ETC'


class ElementoEquipoSerializer(serializers.ModelSerializer):
    """Datos de placa de cada unidad del banco (los ve el técnico al verificar)."""
    fotos = serializers.SerializerMethodField()
    # Contador de la última visita (lo anota la vista): el técnico compara con lo que lee hoy
    ultimo_contador = serializers.IntegerField(read_only=True, default=None)

    class Meta:
        model = ElementoEquipo
        fields = ('id', 'identificador_elemento', 'marca', 'modelo', 'numero_serie',
                  'estado_elemento', 'observaciones', 'fotos', 'ultimo_contador')

    def get_fotos(self, obj):
        return sum(bool(f) for f in (obj.foto_equipo, obj.foto_placa, obj.foto_control))


class SitioSerializer(ProximaInspeccionMixin, GeoFeatureModelSerializer):
    """Serializer GeoJSON para Sitios (reguladores)."""
    TIPO_PLAN, CAMPO_ULTIMA = 'REGULADOR', 'ultima_verificacion'
    tipo = serializers.SerializerMethodField()
    # Anotada por la vista (los sitios no la guardan como campo)
    fecha_ultima_verificacion = serializers.DateTimeField(source='ultima_verificacion', read_only=True, default=None)
    alimentador_codigo = serializers.CharField(source='alimentador.codigo', read_only=True)
    subestacion_codigo = serializers.CharField(
        source='alimentador.subestacion.codigo', read_only=True
    )
    subestacion_nombre = serializers.CharField(
        source='alimentador.subestacion.nombre', read_only=True, default=''
    )
    componente_id = serializers.SerializerMethodField()
    elementos = serializers.SerializerMethodField()

    class Meta:
        model = Sitio
        geo_field = 'ubicacion_base'
        fields = (
            'id', 'id_sitio', 'cod_sitio', 'tipo',
            'alimentador_codigo', 'subestacion_codigo', 'subestacion_nombre',
            'configuracion_banco', 'capacidad_a', 'estado_general',
            'componente_id', 'elementos', 'fecha_ultima_verificacion', 'proxima_inspeccion', 'dias_inspeccion',
            'agencia_id',
        )

    def get_tipo(self, obj):
        return 'REGULADOR'

    def get_componente_id(self, obj):
        # Usa el prefetch de la vista (evita una consulta por sitio)
        componentes = list(obj.componentes.all())
        return str(componentes[0].id) if componentes else None

    def get_elementos(self, obj):
        componentes = list(obj.componentes.all())
        if not componentes:
            return []
        return ElementoEquipoSerializer(componentes[0].elementos.all(), many=True).data


# =====================================================
# ALTA DE EQUIPOS DESDE LA PWA (solo jefes / supervisores)
# =====================================================

class AlimentadorSerializer(serializers.ModelSerializer):
    """Lista para elegir el alimentador al dar de alta un equipo (se guarda para usar sin señal)."""
    subestacion_codigo = serializers.CharField(source='subestacion.codigo', read_only=True)
    subestacion_nombre = serializers.CharField(source='subestacion.nombre', read_only=True, default='')

    class Meta:
        model = Alimentador
        fields = ('codigo', 'subestacion_codigo', 'subestacion_nombre')


class AltaEnCampoSerializer(serializers.ModelSerializer):
    """
    Lo mínimo para que el equipo aparezca en el mapa: alimentador y ubicación
    (GPS del celular). Quién lo cargó lo pone el servidor; cuándo, el celular
    (puede llegar más tarde si se cargó sin señal).
    """
    alimentador = serializers.SlugRelatedField(slug_field='codigo', queryset=Alimentador.objects.all())
    gps_latitud = serializers.FloatField(write_only=True, min_value=-90, max_value=90)
    gps_longitud = serializers.FloatField(write_only=True, min_value=-180, max_value=180)
    cargado_en = serializers.DateTimeField(required=False)
    client_uuid = serializers.UUIDField(required=False)

    campos_alta = ('client_uuid', 'alimentador', 'gps_latitud', 'gps_longitud', 'cargado_en')
    campo_ubicacion = None

    def validate_cargado_en(self, valor):
        # Un reloj del celular adelantado no puede dejar una fecha futura
        return min(valor, timezone.now())

    def validate(self, attrs):
        lat, lng = attrs.pop('gps_latitud'), attrs.pop('gps_longitud')
        attrs[self.campo_ubicacion] = Point(lng, lat, srid=4326)
        usuario = self.context['request'].user
        attrs['cargado_por'] = usuario
        attrs['cargado_por_nombre'] = usuario.get_full_name() or usuario.username
        attrs.setdefault('cargado_en', timezone.now())
        return attrs


class AltaEquipoETCSerializer(AltaEnCampoSerializer):
    campo_ubicacion = 'ubicacion'

    class Meta:
        model = EquipoETC
        fields = ('nro_equipo', 'estado_seccionador') + AltaEnCampoSerializer.campos_alta
        # La unicidad la controla validate_nro_equipo, con un mensaje más claro
        extra_kwargs = {'nro_equipo': {'validators': []}}

    def validate_nro_equipo(self, valor):
        valor = valor.strip()
        if not valor:
            raise serializers.ValidationError('Indicá el número del equipo.')
        if EquipoETC.objects.filter(nro_equipo__iexact=valor).exists():
            raise serializers.ValidationError(f'Ya existe el ETC {valor}.')
        return valor


CANDADO_NUMERO_SITIO = 7301   # número cualquiera, solo identifica este candado


class AltaSitioSerializer(AltaEnCampoSerializer):
    """Sitio con su regulador: el código SIT-NNN lo asigna el servidor."""
    campo_ubicacion = 'ubicacion_base'

    class Meta:
        model = Sitio
        fields = ('cod_sitio', 'configuracion_banco') + AltaEnCampoSerializer.campos_alta

    def validate_cod_sitio(self, valor):
        valor = valor.strip().upper()
        if valor and Sitio.objects.filter(cod_sitio__iexact=valor).exists():
            raise serializers.ValidationError(f'Ya existe un sitio con el código {valor}.')
        return valor

    @transaction.atomic
    def create(self, validated_data):
        # Candado de PostgreSQL hasta el fin de la transacción: dos altas a la vez
        # no pueden tomar el mismo número
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [CANDADO_NUMERO_SITIO])
        numeros = [int(c[4:]) for c in Sitio.objects.filter(id_sitio__regex=r'^SIT-\d+$')
                   .values_list('id_sitio', flat=True)]
        id_sitio = f'SIT-{max(numeros, default=0) + 1:03d}'
        sitio = Sitio.objects.create(id_sitio=id_sitio, **validated_data)
        # El regulador: sin él no se puede verificar desde la PWA
        Componente.objects.create(id_componente=f'COMP-{id_sitio}', sitio=sitio)
        return sitio
