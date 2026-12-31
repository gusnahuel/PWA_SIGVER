"""
SIGVER - Serializers de Operaciones
"""
import json
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework_gis.serializers import GeometryField

from apps.inventario.models import ElementoEquipo, EquipoETC, Personal, Sitio
from apps.usuarios.permisos import filtrar_personal_por_rol
from . import estado_red, firma, geo, reclamos
from .models import (
    EnsayoPAT, HistorialReclamo, ItemInspeccion, LecturaPAT, LecturaUnidad, MedicionTermografia,
    PuntoInspeccionTermografia, Reclamo, RespuestaInspeccion, TipoFallaETC, Verificacion, VerificacionETC,
)

VALORES_NULOS = ('', 'null', 'undefined', 'None')


class ResponsableField(serializers.PrimaryKeyRelatedField):
    """Acepta 'null'/'undefined' (lo que envía FormData cuando falta el valor) como vacío."""

    def __init__(self, **kwargs):
        kwargs.setdefault('queryset', Personal.objects.all())
        kwargs.setdefault('required', False)
        kwargs.setdefault('allow_null', True)
        super().__init__(**kwargs)

    def validate_empty_values(self, data):
        if data in VALORES_NULOS:
            return (True, None)
        return super().validate_empty_values(data)


class TipoFallaETCSerializer(serializers.ModelSerializer):
    class Meta:
        model = TipoFallaETC
        fields = '__all__'


class PersonalSerializer(serializers.ModelSerializer):
    class Meta:
        model = Personal
        fields = ('id', 'id_personal', 'nombre_completo', 'cargo')


class ResponsableDesdeUsuarioMixin:
    """
    Asigna el responsable a partir del usuario autenticado, para que nadie
    pueda registrar verificaciones a nombre de otra persona.
    Los supervisores/administradores pueden indicarlo explícitamente.
    La agencia es siempre la del responsable (no la elige el celular).
    """

    def _resolver_responsable(self, attrs):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        personal = getattr(user, 'personal', None) if user else None

        puede_elegir = bool(user and user.is_authenticated and user.es_supervisor)
        elegido = attrs.get('responsable')
        if personal is not None and not (puede_elegir and elegido):
            attrs['responsable'] = personal
        elif elegido is not None and elegido != personal:
            # Solo personal activo de su alcance (el mismo que ve en el admin):
            # un supervisor no carga verificaciones a nombre de otra zona.
            if not elegido.activo:
                raise serializers.ValidationError({
                    'responsable': f'{elegido.nombre_completo} está dado de baja.'})
            if not filtrar_personal_por_rol(user, Personal.objects.filter(pk=elegido.pk)).exists():
                raise serializers.ValidationError({
                    'responsable': f'{elegido.nombre_completo} no pertenece a tus agencias.'})

        if not attrs.get('responsable'):
            raise serializers.ValidationError({
                'responsable': 'Tu usuario no tiene una ficha de Personal asociada. '
                               'Pedí al administrador que la vincule.'
            })
        attrs['agencia_responsable'] = attrs['responsable'].agencia
        return attrs


def datos_multipart(serializer, data, campos_json=(), listas=()):
    """
    La PWA envía multipart/form-data (por las fotos) con los datos anidados como
    texto JSON. DRF ignora en silencio las listas anidadas en un QueryDict:
    se pasa a un dict normal (conservando las `listas` con valores repetidos,
    como las fallas) y se decodifican los `campos_json`.
    Un número que el técnico dejó vacío llega como '': con el QueryDict DRF lo
    toma como «sin dato», con el dict no (rechazaría la verificación entera,
    también las que esperan en la cola sin señal). Se hace lo mismo acá.
    """
    if hasattr(data, 'getlist'):
        data = {key: (data.getlist(key) if key in listas else data.get(key)) for key in data.keys()}
        for nombre, campo in serializer.fields.items():
            if data.get(nombre) == '' and campo.allow_null and not getattr(campo, 'allow_blank', False):
                data[nombre] = None
    else:
        data = dict(data)
    for campo in campos_json:
        valor = data.get(campo)
        if isinstance(valor, str):
            try:
                data[campo] = json.loads(valor) if valor.strip() else []
            except json.JSONDecodeError:
                raise serializers.ValidationError({campo: 'JSON inválido.'})
    return data


class ItemInspeccionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ItemInspeccion
        fields = ('id', 'codigo', 'tipo_equipo', 'grupo', 'descripcion', 'orden')


class RespuestaInspeccionSerializer(serializers.Serializer):
    # Se aceptan ítems desactivados: la verificación pudo guardarse sin señal antes del cambio
    item = serializers.PrimaryKeyRelatedField(queryset=ItemInspeccion.objects.all())
    resultado = serializers.ChoiceField(choices=RespuestaInspeccion.RESULTADO)
    observacion = serializers.CharField(max_length=300, required=False, allow_blank=True)


class InspeccionMixin:
    """Lista de chequeo: cada ítem una vez y del tipo de equipo que se verifica."""
    TIPO_INSPECCION = None        # 'REGULADOR' o 'ETC'
    CAMPO_INSPECCION = None       # FK de RespuestaInspeccion hacia esta verificación

    def _validar_inspeccion(self, attrs):
        respuestas = attrs.get('inspeccion') or []
        items = [r['item'] for r in respuestas]
        if len({i.pk for i in items}) != len(items):
            raise serializers.ValidationError({'inspeccion': 'Hay un ítem respondido dos veces.'})
        ajenos = [i.codigo for i in items if i.tipo_equipo != self.TIPO_INSPECCION]
        if ajenos:
            raise serializers.ValidationError({
                'inspeccion': f'Ítems de otro tipo de equipo: {", ".join(ajenos)}.'})

    def _guardar_inspeccion(self, verificacion, respuestas):
        RespuestaInspeccion.objects.bulk_create(
            RespuestaInspeccion(**{self.CAMPO_INSPECCION: verificacion}, **r) for r in respuestas
        )


class DatosDeCampoMixin(serializers.Serializer):
    """
    Lo que el servidor controla de toda verificación que llega del celular:
    - la fecha (el reloj del celular puede estar mal),
    - el GPS: arma el punto y, al guardar, mide la distancia al equipo; con
      GPS, «ubicación coincide» lo decide esa distancia y no el técnico,
    - la coherencia reclamo/prioridad.
    """
    # Una verificación puede esperar varios días en la cola sin señal, pero no meses
    ANTIGUEDAD_MAXIMA = timedelta(days=60)
    TOLERANCIA_RELOJ = timedelta(minutes=10)

    gps_latitud = serializers.FloatField(write_only=True, required=False, min_value=-90, max_value=90)
    gps_longitud = serializers.FloatField(write_only=True, required=False, min_value=-180, max_value=180)
    gps_precision_m = serializers.FloatField(write_only=True, required=False, min_value=0)

    def _validar_fecha(self, attrs):
        fecha = attrs.get('fecha_verificacion')
        ahora = timezone.now()
        if fecha and fecha > ahora + self.TOLERANCIA_RELOJ:
            raise serializers.ValidationError({
                'fecha_verificacion': 'La fecha es posterior a la actual: revisá la fecha y hora del celular.'})
        if fecha and fecha < ahora - self.ANTIGUEDAD_MAXIMA:
            raise serializers.ValidationError({
                'fecha_verificacion': 'La verificación tiene más de 60 días: revisá la fecha y hora del celular.'})

    def _resolver_gps(self, attrs):
        lat, lng = attrs.pop('gps_latitud', None), attrs.pop('gps_longitud', None)
        precision = attrs.pop('gps_precision_m', None)
        if (lat is None) != (lng is None):
            raise serializers.ValidationError({'gps_latitud': 'Enviá latitud y longitud juntas.'})
        if lat is not None:
            attrs['ubicacion_capturada'] = geo.punto_gps(lat, lng)
            attrs['precision_gps_m'] = round(precision) if precision is not None else None

    @staticmethod
    def _exigir_reclamo(attrs, motivo):
        """Falla grave: el reclamo es obligatorio, con prioridad alta como mínimo."""
        attrs['requiere_reclamo'] = True
        if reclamos.ORDEN_PRIORIDAD.get(attrs.get('prioridad') or 'BAJA', 1) < reclamos.ORDEN_PRIORIDAD['ALTA']:
            attrs['prioridad'] = 'ALTA'
        attrs['_reclamo_obligatorio'] = motivo

    @staticmethod
    def _normalizar_reclamo(attrs):
        if not attrs.get('requiere_reclamo'):
            attrs['prioridad'] = ''

    def _guardar_distancia(self, verificacion, queryset, campo):
        metros = geo.distancia_m(queryset, campo, verificacion.ubicacion_capturada)
        if metros is not None:
            verificacion.distancia_equipo_m = metros
            verificacion.ubicacion_coincide = geo.coincide(metros)
            verificacion.save(update_fields=['distancia_equipo_m', 'ubicacion_coincide'])


class DecimalRedondeado(serializers.DecimalField):
    """
    Decimal que redondea los decimales de más en lugar de rechazarlos.
    Una lectura de 105,555 Ω o 45,25 °C con un decimal de más no debe hacer
    rechazar la verificación entera, que ya está guardada en el celular y no
    se puede corregir desde la app. Los valores fuera de rango sí se rechazan.
    """

    def validate_precision(self, value):
        if self.decimal_places is not None:
            value = value.quantize(Decimal(1).scaleb(-self.decimal_places), rounding=ROUND_HALF_UP)
        return super().validate_precision(value)


class VerificacionETCSerializer(InspeccionMixin, ResponsableDesdeUsuarioMixin, DatosDeCampoMixin,
                                serializers.ModelSerializer):
    ubicacion_capturada = GeometryField(read_only=True)
    responsable = ResponsableField()
    inspeccion = RespuestaInspeccionSerializer(many=True, required=False, write_only=True)
    TIPO_INSPECCION = 'ETC'
    CAMPO_INSPECCION = 'verificacion_etc'
    serializer_field_mapping = {
        **serializers.ModelSerializer.serializer_field_mapping,
        models.DecimalField: DecimalRedondeado,   # tensión de la batería
    }

    class Meta:
        model = VerificacionETC
        fields = '__all__'
        read_only_fields = ('synced_at', 'agencia_responsable', 'precision_gps_m', 'distancia_equipo_m')

    def to_internal_value(self, data):
        return super().to_internal_value(datos_multipart(self, data, campos_json=('inspeccion',), listas=('fallas',)))

    def validate(self, attrs):
        self._validar_fecha(attrs)
        self._resolver_gps(attrs)
        self._validar_telemando(attrs)
        self._validar_inspeccion(attrs)
        self._fallas_automaticas(attrs)
        fallas = attrs.get('fallas') or []
        if fallas or attrs.get('resultado_telemando') == 'FALLA':
            attrs['tiene_inconveniente'] = True   # con fallas o telemando fallido hay inconveniente
        criticas = [f for f in fallas if f.gravedad == 'CRITICA']
        if criticas:
            self._exigir_reclamo(attrs, 'falla de gravedad crítica: '
                                 + ', '.join(f'F{f.numero:02d}' for f in criticas))
        self._normalizar_reclamo(attrs)
        return self._resolver_responsable(attrs)

    # Lo medido que ya es una falla del catálogo: se agrega aunque el técnico no la marque,
    # así el mapa, los reclamos y las estadísticas por falla la cuentan
    FALLA_DISCORDANCIA, FALLA_TELEMANDO, FALLA_BATERIA = 18, 19, 22

    def _fallas_automaticas(self, attrs):
        numeros = []
        campo, scada = attrs.get('posicion_campo'), attrs.get('posicion_scada')
        if campo and scada and campo != scada:
            numeros.append(self.FALLA_DISCORDANCIA)
        if attrs.get('resultado_telemando') == 'FALLA':
            numeros.append(self.FALLA_TELEMANDO)
        if attrs.get('test_bateria') == 'FALLA':
            numeros.append(self.FALLA_BATERIA)
        if not numeros:
            return
        fallas = list(attrs.get('fallas') or [])
        ya = {f.pk for f in fallas}
        fallas += [f for f in TipoFallaETC.objects.filter(numero__in=numeros, activo=True) if f.pk not in ya]
        attrs['fallas'] = fallas

    @staticmethod
    def _validar_telemando(attrs):
        """Sin prueba no hay resultado; con prueba, el resultado es obligatorio."""
        if attrs.get('prueba_telemando') in ('', 'NO_REALIZADA', None):
            attrs['resultado_telemando'] = ''
        elif not attrs.get('resultado_telemando'):
            raise serializers.ValidationError({
                'resultado_telemando': 'Indicá si el equipo respondió a la prueba de telemando.'})

    @transaction.atomic
    def create(self, validated_data):
        obligatorio = validated_data.pop('_reclamo_obligatorio', None)
        respuestas = validated_data.pop('inspeccion', [])
        verificacion = super().create(validated_data)
        verificacion._reclamo_obligatorio = obligatorio
        self._guardar_inspeccion(verificacion, respuestas)
        self._guardar_distancia(verificacion, EquipoETC.objects.filter(pk=verificacion.equipo_etc_id), 'ubicacion')

        # Primero el reclamo (nuevo o el que ya estaba abierto) y después el
        # estado del equipo en el mapa, que tiene en cuenta los reclamos abiertos
        firma.firmar(verificacion, self.context['request'].user)
        if verificacion.requiere_reclamo:
            reclamos.registrar_falla(self.context['request'].user, verificacion)
        estado_red.por_verificacion_etc(verificacion)
        return verificacion


class MedicionesSerializer(serializers.ModelSerializer):
    """Base de las mediciones de campo: decimales redondeados (ver DecimalRedondeado)."""
    serializer_field_mapping = {
        **serializers.ModelSerializer.serializer_field_mapping,
        models.DecimalField: DecimalRedondeado,
    }


class MedicionTermografiaSerializer(MedicionesSerializer):
    # El frontend envía el código del punto ("P-001") en lugar del ID numérico
    punto = serializers.SlugRelatedField(
        slug_field='id_punto',
        queryset=PuntoInspeccionTermografia.objects.all(),
    )

    class Meta:
        model = MedicionTermografia
        fields = ('id_medicion', 'punto', 'fecha_hora', 'corriente_a',
                  'temperatura_ambiente_c', 'temperatura_punto_c',
                  'delta_temperatura_c', 'nivel_termografico', 'observaciones')
        # Los calcula el servidor con las temperaturas (MedicionTermografia.save)
        read_only_fields = ('delta_temperatura_c', 'nivel_termografico')
        extra_kwargs = {'corriente_a': {'min_value': Decimal(0)}}


class PuntoInspeccionTermografiaSerializer(serializers.ModelSerializer):
    class Meta:
        model = PuntoInspeccionTermografia
        fields = '__all__'


class LecturaPATSerializer(MedicionesSerializer):
    class Meta:
        model = LecturaPAT
        fields = ('id_lectura', 'tipo_lectura', 'distancia_m', 'valor_ohm', 'observaciones')
        # Una resistencia negativa es un error de carga
        extra_kwargs = {'valor_ohm': {'min_value': Decimal(0)}}


class EnsayoPATSerializer(MedicionesSerializer):
    lecturas = LecturaPATSerializer(many=True, required=False)

    class Meta:
        model = EnsayoPAT
        fields = ('id_ensayo', 'fecha_ensayo', 'metodo_pat', 'equipo_medicion',
                  'temperatura_ambiente_c', 'condicion_suelo', 'tierra_medida', 'desconectada', 'resultado',
                  'observaciones', 'lecturas')


class HistorialReclamoSerializer(serializers.ModelSerializer):
    class Meta:
        model = HistorialReclamo
        fields = ('fecha', 'usuario_nombre', 'estado_anterior', 'estado_nuevo', 'detalle', 'comentario')


class ReclamoSerializer(serializers.ModelSerializer):
    """
    Lectura completa del reclamo con su historial. Las escrituras las valida
    apps/operaciones/reclamos.py (la vista no llama a serializer.save()).
    """
    historial = HistorialReclamoSerializer(many=True, read_only=True)
    equipo_nro = serializers.CharField(source='equipo_etc.nro_equipo', read_only=True, default=None)
    # Motivo del cambio (devolver, rechazar, reabrir). No es un campo del modelo: va al historial.
    comentario = serializers.CharField(write_only=True, required=False, allow_blank=True)
    # GPS del celular al enviar la evidencia; el servidor arma el punto y mide la distancia
    gps_latitud = serializers.FloatField(write_only=True, required=False, min_value=-90, max_value=90)
    gps_longitud = serializers.FloatField(write_only=True, required=False, min_value=-180, max_value=180)
    gps_precision_m = serializers.FloatField(write_only=True, required=False, min_value=0)
    ubicacion_evidencia = GeometryField(read_only=True)
    # Hora del celular cuando la evidencia se cargó sin señal y llegó después desde
    # la cola. No reemplaza las horas oficiales (las pone el servidor): va al historial.
    capturado_sin_senal = serializers.DateTimeField(write_only=True, required=False)

    class Meta:
        model = Reclamo
        fields = '__all__'
        # Los completa el sistema según el cambio de estado
        read_only_fields = ('fecha_reclamo', 'fecha_limite', 'fecha_asignacion', 'fecha_inicio',
                            'fecha_ejecucion', 'fecha_cierre', 'validado_por', 'fecha_validacion',
                            'motivo_rechazo', 'precision_evidencia_m', 'distancia_evidencia_m')
        extra_kwargs = {'id_reclamo': {'required': False}}

    def validate(self, attrs):
        lat, lng = attrs.pop('gps_latitud', None), attrs.pop('gps_longitud', None)
        precision = attrs.pop('gps_precision_m', None)
        if (lat is None) != (lng is None):
            raise serializers.ValidationError({'gps_latitud': 'Enviá latitud y longitud juntas.'})
        if lat is not None:
            attrs['ubicacion_evidencia'] = geo.punto_gps(lat, lng)
            attrs['precision_evidencia_m'] = round(precision) if precision is not None else None
        return attrs


def imagen_subida(archivo, descripcion):
    """Valida que el archivo subido sea una imagen (las fotos que viajan fuera del JSON)."""
    try:
        return serializers.ImageField().to_internal_value(archivo)
    except (serializers.ValidationError, DjangoValidationError):
        raise serializers.ValidationError({'fotos': f'La foto {descripcion} no es una imagen válida.'})


class ElementoEnVerificacionSerializer(serializers.Serializer):
    """
    Datos de placa de una unidad del banco, cargados durante la verificación.
    `id`: lo genera el celular; si la unidad ya existe se corrige, si no se crea
    con ese id (así un reenvío desde la cola no la duplica).
    `clave`: identifica sus fotos, que llegan aparte como foto_elemento_<clave>_<equipo|placa|control>.
    """
    id = serializers.UUIDField()
    clave = serializers.RegexField(r'^[A-Za-z0-9_-]{1,60}$')
    identificador_elemento = serializers.CharField(max_length=100, required=False, allow_blank=True)
    marca = serializers.CharField(max_length=100, required=False, allow_blank=True)
    modelo = serializers.CharField(max_length=100, required=False, allow_blank=True)
    numero_serie = serializers.CharField(max_length=100, required=False, allow_blank=True)
    estado_elemento = serializers.CharField(max_length=30, required=False, allow_blank=True)
    observaciones = serializers.CharField(required=False, allow_blank=True)


class LecturaUnidadSerializer(serializers.Serializer):
    """
    Lectura de una unidad del banco en esta visita. `elemento` es el id de la
    unidad: una ya cargada o una que llega en esta misma verificación.
    """
    TAP = {'min_value': -LecturaUnidad.TAP_MAXIMO, 'max_value': LecturaUnidad.TAP_MAXIMO,
           'required': False, 'allow_null': True}
    elemento = serializers.UUIDField()
    contador_operaciones = serializers.IntegerField(min_value=0, max_value=99_999_999,
                                                    required=False, allow_null=True)
    posicion_tap = serializers.IntegerField(**TAP)
    tap_maximo = serializers.IntegerField(**TAP)
    tap_minimo = serializers.IntegerField(**TAP)
    arrastradores_repuestos = serializers.BooleanField(required=False, allow_null=True)
    modo_control = serializers.ChoiceField(choices=LecturaUnidad.MODO, required=False, allow_blank=True)

    def validate(self, attrs):
        minimo, maximo, actual = attrs.get('tap_minimo'), attrs.get('tap_maximo'), attrs.get('posicion_tap')
        if minimo is not None and maximo is not None and minimo > maximo:
            raise serializers.ValidationError({'tap_minimo': 'El arrastrador mínimo es mayor que el máximo.'})
        if actual is not None and ((minimo is not None and actual < minimo)
                                   or (maximo is not None and actual > maximo)):
            raise serializers.ValidationError({
                'posicion_tap': 'La posición del tap queda fuera de los arrastradores.'})
        return attrs


class VerificacionSerializer(InspeccionMixin, ResponsableDesdeUsuarioMixin, DatosDeCampoMixin,
                             serializers.ModelSerializer):
    sitio = serializers.PrimaryKeyRelatedField(queryset=Sitio.objects.all(), required=False)
    responsable = ResponsableField()
    mediciones_termografia = MedicionTermografiaSerializer(many=True, required=False)
    ensayos_pat = EnsayoPATSerializer(many=True, required=False)
    elementos = ElementoEnVerificacionSerializer(many=True, required=False, write_only=True)
    lecturas_unidades = LecturaUnidadSerializer(many=True, required=False, write_only=True)
    inspeccion = RespuestaInspeccionSerializer(many=True, required=False, write_only=True)
    TIPO_INSPECCION = 'REGULADOR'
    CAMPO_INSPECCION = 'verificacion'
    serializer_field_mapping = {
        **serializers.ModelSerializer.serializer_field_mapping,
        models.DecimalField: DecimalRedondeado,   # ajustes del control
    }

    CAMPOS_ANIDADOS = ('mediciones_termografia', 'ensayos_pat', 'elementos', 'lecturas_unidades', 'inspeccion')
    FOTOS_ELEMENTO = ('equipo', 'placa', 'control')

    class Meta:
        model = Verificacion
        fields = '__all__'
        read_only_fields = ('synced_at', 'agencia_responsable', 'precision_gps_m', 'distancia_equipo_m')

    ubicacion_capturada = GeometryField(read_only=True)
    ESTADOS_CON_RECLAMO = {'CRITICO': 'sitio en estado crítico', 'FUERA_SERVICIO': 'sitio fuera de servicio'}

    def to_internal_value(self, data):
        return super().to_internal_value(datos_multipart(self, data, campos_json=self.CAMPOS_ANIDADOS))

    def validate(self, attrs):
        if not attrs.get('sitio'):
            componente = attrs.get('componente')
            if not componente:
                raise serializers.ValidationError({'sitio': 'Debe enviar sitio o componente.'})
            attrs['sitio'] = componente.sitio
        componente = attrs.get('componente')
        if componente is not None and componente.sitio_id != attrs['sitio'].pk:
            # Si no, la verificación cambiaría el estado de otro sitio en el mapa
            raise serializers.ValidationError({
                'componente': f'El regulador {componente} no pertenece al sitio {attrs["sitio"]}.'})
        self._validar_fecha(attrs)
        self._resolver_gps(attrs)
        self._validar_elementos(attrs)
        self._validar_lecturas(attrs)
        self._validar_inspeccion(attrs)
        inferior, superior = attrs.get('limite_inferior_v'), attrs.get('limite_superior_v')
        if inferior is not None and superior is not None and inferior >= superior:
            raise serializers.ValidationError({
                'limite_inferior_v': 'El límite inferior tiene que ser menor que el superior.'})
        if attrs.get('estado_sitio') in self.ESTADOS_CON_RECLAMO:
            self._exigir_reclamo(attrs, self.ESTADOS_CON_RECLAMO[attrs['estado_sitio']])
        self._normalizar_reclamo(attrs)
        return self._resolver_responsable(attrs)

    def _validar_elementos(self, attrs):
        """Solo se cargan unidades del regulador que se está verificando."""
        ids = {e['id'] for e in attrs.get('elementos') or []}
        if not ids:
            return
        componente = attrs.get('componente')
        if componente is None:
            raise serializers.ValidationError({'elementos': 'Los equipos del banco necesitan el regulador.'})
        if ElementoEquipo.objects.filter(id__in=ids).exclude(componente=componente).exists():
            raise serializers.ValidationError({'elementos': 'Hay una unidad que no pertenece a este regulador.'})

    def _validar_lecturas(self, attrs):
        """Cada lectura, de una unidad de este regulador y una sola vez."""
        lecturas = attrs.get('lecturas_unidades') or []
        if not lecturas:
            return
        componente = attrs.get('componente')
        if componente is None:
            raise serializers.ValidationError({'lecturas_unidades': 'Las lecturas necesitan el regulador.'})
        ids = [lectura['elemento'] for lectura in lecturas]
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError({'lecturas_unidades': 'Hay dos lecturas de la misma unidad.'})
        validos = {e['id'] for e in attrs.get('elementos') or []}
        validos |= set(componente.elementos.filter(id__in=ids).values_list('id', flat=True))
        if set(ids) - validos:
            raise serializers.ValidationError({
                'lecturas_unidades': 'Hay una lectura de una unidad que no pertenece a este regulador.'})

    def _guardar_elementos(self, componente, elementos_data):
        archivos = self.context['request'].FILES
        for numero, datos in enumerate(elementos_data, start=1):
            datos = dict(datos)
            pk, clave = datos.pop('id'), datos.pop('clave')
            for que in self.FOTOS_ELEMENTO:
                archivo = archivos.get(f'foto_elemento_{clave}_{que}')
                if archivo:
                    datos[f'foto_{que}'] = imagen_subida(archivo, f'de la unidad {numero} ({que})')
            elemento = componente.elementos.filter(pk=pk).first() or ElementoEquipo(pk=pk, componente=componente)
            for campo, valor in datos.items():
                setattr(elemento, campo, valor)
            elemento.save()

    @transaction.atomic
    def create(self, validated_data):
        mediciones_data = validated_data.pop('mediciones_termografia', [])
        ensayos_data = validated_data.pop('ensayos_pat', [])
        elementos_data = validated_data.pop('elementos', [])
        lecturas_unidades = validated_data.pop('lecturas_unidades', [])
        respuestas = validated_data.pop('inspeccion', [])
        obligatorio = validated_data.pop('_reclamo_obligatorio', None)

        verificacion = super().create(validated_data)
        verificacion._reclamo_obligatorio = obligatorio
        self._guardar_distancia(verificacion, Sitio.objects.filter(pk=verificacion.sitio_id), 'ubicacion_base')

        for med_data in mediciones_data:
            MedicionTermografia.objects.create(
                verificacion=verificacion,
                componente=verificacion.componente,
                **med_data,
            )

        archivos = self.context['request'].FILES
        for ensayo_data in ensayos_data:
            lecturas_data = ensayo_data.pop('lecturas', [])
            # La foto de cada ensayo llega aparte (el ensayo viaja como JSON): foto_pat_<id_ensayo>
            foto = archivos.get(f"foto_pat_{ensayo_data['id_ensayo']}")
            if foto:
                ensayo_data['foto'] = imagen_subida(foto, 'del ensayo PAT')
            ensayo = EnsayoPAT.objects.create(
                verificacion=verificacion,
                componente=verificacion.componente,
                **ensayo_data,
            )
            LecturaPAT.objects.bulk_create(
                LecturaPAT(ensayo=ensayo, **lectura) for lectura in lecturas_data
            )

        if elementos_data and verificacion.componente_id:
            self._guardar_elementos(verificacion.componente, elementos_data)
        # Después de las unidades: una lectura puede ser de una unidad recién agregada
        LecturaUnidad.objects.bulk_create(
            LecturaUnidad(verificacion=verificacion, elemento_id=lectura.pop('elemento'), **lectura)
            for lectura in lecturas_unidades
        )
        self._guardar_inspeccion(verificacion, respuestas)
        firma.firmar(verificacion, self.context['request'].user)

        if verificacion.requiere_reclamo:
            reclamos.registrar_falla(self.context['request'].user, verificacion)
        estado_red.por_verificacion_regulador(verificacion)
        return verificacion
