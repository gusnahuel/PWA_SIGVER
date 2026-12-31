"""
SIGVER - Modelos Operativos
Verificaciones, mediciones, ensayos y reclamos.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.contrib.gis.db import models as gis_models
from django.db import models
from django.utils import timezone


# =====================================================
# CATÁLOGO DE FALLAS (ETC)
# =====================================================

class TipoFallaETC(models.Model):
    """Las 26 fallas predeterminadas del manual de ETC."""
    codigo = models.CharField(max_length=10, unique=True, help_text='Ej: F01')
    numero = models.PositiveSmallIntegerField(unique=True, help_text='1 a 26')
    descripcion = models.CharField(max_length=300)
    gravedad = models.CharField(
        max_length=10,
        choices=[
            ('BAJA', 'Baja'),
            ('MEDIA', 'Media'),
            ('ALTA', 'Alta'),
            ('CRITICA', 'Crítica'),
        ],
        default='MEDIA',
    )
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Tipo de Falla ETC'
        verbose_name_plural = 'Tipos de Falla ETC'
        ordering = ['numero']

    def __str__(self):
        return f"F{self.numero:02d} - {self.descripcion[:60]}"


# =====================================================
# PLAN DE INSPECCIÓN (frecuencia)
# =====================================================

class PlanInspeccion(models.Model):
    """Cada cuántos días se inspecciona cada tipo de equipo. Se ajusta desde el admin al manual."""
    TIPO_EQUIPO = [('REGULADOR', 'Regulador'), ('ETC', 'ETC')]
    tipo_equipo = models.CharField('equipo', max_length=10, choices=TIPO_EQUIPO, unique=True)
    dias_entre_inspecciones = models.PositiveSmallIntegerField(
        'días entre inspecciones', validators=[MinValueValidator(1), MaxValueValidator(3650)])

    class Meta:
        verbose_name = 'Plan de inspección'
        verbose_name_plural = 'Planes de inspección'
        ordering = ['tipo_equipo']

    def __str__(self):
        return f'{self.get_tipo_equipo_display()}: cada {self.dias_entre_inspecciones} días'

    @classmethod
    def dias(cls, tipo):
        plan = cls.objects.filter(tipo_equipo=tipo).values_list('dias_entre_inspecciones', flat=True).first()
        return plan or cls.DIAS_POR_DEFECTO[tipo]

    DIAS_POR_DEFECTO = {'REGULADOR': 180, 'ETC': 90}


# =====================================================
# LISTA DE CHEQUEO (inspección visual)
# =====================================================

class ItemInspeccion(models.Model):
    """
    Ítem de la lista de chequeo de una verificación (inspección visual).
    Es un catálogo: se ajusta desde el admin al manual de la ANDE sin tocar código.
    Un ítem desactivado ya no se pregunta, pero sus respuestas anteriores se conservan.
    """
    TIPO_EQUIPO = [('REGULADOR', 'Regulador'), ('ETC', 'ETC')]
    codigo = models.CharField(max_length=10, unique=True, help_text='Ej: R-T01')
    tipo_equipo = models.CharField('equipo', max_length=10, choices=TIPO_EQUIPO)
    grupo = models.CharField(max_length=60, help_text='Agrupa los ítems en la app. Ej: Tanque')
    descripcion = models.CharField('descripción', max_length=200,
                                   help_text='Redactado de forma que «conforme» sea el estado correcto')
    orden = models.PositiveSmallIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Ítem de inspección'
        verbose_name_plural = 'Ítems de inspección'
        ordering = ['tipo_equipo', 'orden', 'codigo']

    def __str__(self):
        return f'{self.codigo} - {self.descripcion[:60]}'


# =====================================================
# VERIFICACIÓN DE REGULADORES
# =====================================================

class FirmaElectronica(models.Model):
    """
    Firma electrónica de la verificación (apps/operaciones/firma.py): quién la
    envió, la huella de los datos y la conformidad del supervisor.
    """
    huella = models.CharField(max_length=64, blank=True, editable=False,
                              help_text='SHA-256 de los datos al recibirla')
    firmada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, editable=False,
                                    on_delete=models.SET_NULL, related_name='%(class)s_firmadas')
    firmada_en = models.DateTimeField(null=True, blank=True, editable=False)
    conforme_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, editable=False,
                                     on_delete=models.SET_NULL, related_name='%(class)s_conformes')
    conforme_en = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        abstract = True


class Verificacion(FirmaElectronica):
    """Verificación completa de un regulador (formato Excel)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    id_verificacion = models.CharField(max_length=50, unique=True)

    sitio = models.ForeignKey(
        'inventario.Sitio',
        on_delete=models.PROTECT,
        related_name='verificaciones',
    )
    componente = models.ForeignKey(
        'inventario.Componente',
        on_delete=models.PROTECT,
        related_name='verificaciones',
    )

    fecha_verificacion = models.DateTimeField()
    responsable = models.ForeignKey(
        'inventario.Personal',
        on_delete=models.PROTECT,
        related_name='verificaciones',
    )
    agencia_responsable = models.ForeignKey(
        'inventario.Agencia',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='verificaciones_responsable',
    )

    # Ubicación capturada
    ubicacion_capturada = gis_models.PointField(geography=True, null=True, blank=True)
    precision_gps_m = models.PositiveIntegerField(
        null=True, blank=True, help_text='Precisión informada por el GPS del celular',
    )
    distancia_equipo_m = models.PositiveIntegerField(
        null=True, blank=True, help_text='Distancia al equipo, calculada por el servidor',
    )
    COINCIDE = [
        ('SI', 'Sí'),
        ('APROXIMADA', 'Aproximada'),
        ('NO', 'No'),
    ]
    ubicacion_coincide = models.CharField(max_length=15, choices=COINCIDE, blank=True)

    # Datos de la verificación
    TIPO_CONTROL = [
        ('CONTROL_UNICO', 'Control Único'),
        ('CONTROL_INDIVIDUAL', 'Control Individual'),
        ('NO_APLICA', 'No Aplica'),
    ]
    tipo_control_verificado = models.CharField(max_length=30, choices=TIPO_CONTROL, blank=True)

    TIPO_BANCO = [
        ('DELTA_CERRADO', 'Delta Cerrado'),
        ('DELTA_ABIERTO', 'Delta Abierto'),
        ('MONOFASICO', 'Monofásico'),
    ]
    tipo_banco_verificado = models.CharField(max_length=30, choices=TIPO_BANCO, blank=True)

    valla_perimetral = models.BooleanField(null=True, blank=True)
    es_hibrido = models.BooleanField(null=True, blank=True)
    configuracion_observada = models.CharField(max_length=200, blank=True)

    ESTADO_SITIO = [
        ('NORMAL', 'Normal'),
        ('OBSERVADO', 'Observado'),
        ('CRITICO', 'Crítico'),
        ('FUERA_SERVICIO', 'Fuera de Servicio'),
    ]
    estado_sitio = models.CharField(max_length=20, choices=ESTADO_SITIO, blank=True)

    # Estado del regulador y de su control en esta visita (hoja Componentes del Excel).
    # La última verificación los copia al Componente (estado_red.por_verificacion_regulador).
    ESTADO_COMPONENTE = [
        ('OPERATIVO', 'Operativo'),
        ('OPERATIVO_OBS', 'Operativo con observaciones'),
        ('FUERA_SERVICIO', 'Fuera de servicio'),
    ]
    estado_componente = models.CharField('estado del regulador', max_length=20,
                                         choices=ESTADO_COMPONENTE, blank=True)
    observaciones_componente = models.TextField('observaciones del regulador', blank=True)
    estado_control = models.CharField('estado del control', max_length=30, blank=True,
                                      help_text='Lo escribe el técnico. Ej: OK, sin señal 4G.')
    observaciones_control = models.TextField('observaciones del control', blank=True)

    observaciones_control_unico = models.TextField(blank=True)
    observaciones = models.TextField(blank=True)

    # Ajustes del control (con control individual, los de las unidades suelen ser
    # iguales; si no, se marca «distintos» y se detalla en las observaciones)
    tension_referencia_v = models.DecimalField(
        'tensión de referencia (V)', max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('90')), MaxValueValidator(Decimal('140'))],
        help_text='En la base de 120 V del control')
    ancho_banda_v = models.DecimalField(
        'ancho de banda (V)', max_digits=3, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0.5')), MaxValueValidator(Decimal('10'))])
    temporizacion_s = models.PositiveSmallIntegerField(
        'temporización (s)', null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(600)])
    AJUSTES = [
        ('CONFORMES', 'Coinciden con los aprobados'),
        ('DISTINTOS', 'Distintos de los aprobados'),
        ('NO_VERIFICADOS', 'No se pudieron comparar'),
    ]
    ajustes_control = models.CharField('ajustes del control', max_length=15, choices=AJUSTES, blank=True)
    # Lo que muestra el control en el momento de la visita
    tension_salida_v = models.DecimalField(
        'tensión de salida (V)', max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('90')), MaxValueValidator(Decimal('140'))],
        help_text='En la base de 120 V del control')
    corriente_carga_a = models.DecimalField(
        'corriente de carga (A)', max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('5000'))])
    PRUEBA_FUNCIONAL = [
        ('OK', 'Subió y bajó, volvió a automático'),
        ('FALLA', 'No respondió'),
        ('NO_REALIZADA', 'No se hizo'),
    ]
    prueba_funcional = models.CharField(
        'prueba funcional', max_length=15, choices=PRUEBA_FUNCIONAL, blank=True,
        help_text='Subir y bajar un paso en manual y volver a automático')
    nro_orden_trabajo = models.CharField('N.º de orden de trabajo', max_length=50, blank=True)
    # Maniobra y seguridad
    nro_consignacion = models.CharField('N.º de consignación', max_length=50, blank=True)
    autorizado_por_cod = models.CharField('autorizado por (COD)', max_length=100, blank=True,
                                          help_text='Operador del centro de operaciones que autorizó el trabajo')
    analisis_seguridad = models.BooleanField('análisis de trabajo seguro hecho', null=True, blank=True)
    # Más ajustes del control
    compensacion_r_v = models.DecimalField(
        'compensación R (V)', max_digits=3, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('-24')), MaxValueValidator(Decimal('24'))],
        help_text='Compensación de caída de línea, parte resistiva')
    compensacion_x_v = models.DecimalField(
        'compensación X (V)', max_digits=3, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('-24')), MaxValueValidator(Decimal('24'))],
        help_text='Compensación de caída de línea, parte reactiva')
    LIMITADOR = [('HABILITADO', 'Habilitado'), ('DESHABILITADO', 'Deshabilitado')]
    limitador_tension = models.CharField('limitador de tensión', max_length=15, choices=LIMITADOR, blank=True)
    limite_superior_v = models.DecimalField(
        'límite superior (V)', max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('90')), MaxValueValidator(Decimal('140'))])
    limite_inferior_v = models.DecimalField(
        'límite inferior (V)', max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('90')), MaxValueValidator(Decimal('140'))])
    FLUJO_INVERSO = [
        ('BLOQUEO_DIRECTO', 'Bloqueo directo'),
        ('BLOQUEO_INVERSO', 'Bloqueo inverso'),
        ('BIDIRECCIONAL', 'Bidireccional'),
        ('NEUTRO_INACTIVO', 'Neutro inactivo'),
        ('COGENERACION', 'Cogeneración'),
        ('OTRO', 'Otro'),
    ]
    flujo_inverso = models.CharField('modo ante flujo inverso', max_length=20, choices=FLUJO_INVERSO, blank=True)
    factor_potencia = models.DecimalField(
        'factor de potencia', max_digits=3, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('-1')), MaxValueValidator(Decimal('1'))])
    demanda_maxima_a = models.DecimalField(
        'demanda máxima (A)', max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('5000'))])

    # Condiciones de la termografía (un ΔT con poca carga subestima el problema)
    termografia_carga_pct = models.PositiveSmallIntegerField(
        'carga durante la termografía (%)', null=True, blank=True, validators=[MaxValueValidator(200)],
        help_text='Respecto de la corriente nominal')
    CIELO = [('SOLEADO', 'Soleado'), ('NUBLADO', 'Nublado'), ('NOCHE', 'De noche')]
    termografia_cielo = models.CharField('cielo', max_length=10, choices=CIELO, blank=True)
    VIENTO = [('CALMO', 'Calmo'), ('MODERADO', 'Moderado'), ('FUERTE', 'Fuerte')]
    termografia_viento = models.CharField('viento', max_length=10, choices=VIENTO, blank=True)

    # Fotos
    foto_frontal = models.ImageField(upload_to='verificaciones/frontal/%Y/%m/', null=True, blank=True)
    foto_entorno = models.ImageField(upload_to='verificaciones/entorno/%Y/%m/', null=True, blank=True)
    foto_control_unico = models.ImageField(upload_to='verificaciones/control/%Y/%m/', null=True, blank=True)

    # Reclamo
    requiere_reclamo = models.BooleanField(default=False)
    prioridad = models.CharField(
        max_length=10,
        choices=[
            ('BAJA', 'Baja'),
            ('MEDIA', 'Media'),
            ('ALTA', 'Alta'),
            ('CRITICA', 'Crítica'),
        ],
        blank=True,
    )

    # Offline
    client_uuid = models.UUIDField(unique=True)
    synced_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Verificación de Regulador'
        verbose_name_plural = 'Verificaciones de Reguladores'
        ordering = ['-fecha_verificacion']
        indexes = [
            models.Index(fields=['componente', '-fecha_verificacion']),
            models.Index(fields=['responsable', '-fecha_verificacion']),
            models.Index(fields=['-fecha_verificacion']),
        ]

    def __str__(self):
        return f"Verificación {self.id_verificacion}"


# =====================================================
# VERIFICACIÓN DE ETC
# =====================================================

class VerificacionETC(FirmaElectronica):
    """Verificación simplificada de un ETC (1 foto + falla opcional)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    id_verificacion = models.CharField(max_length=50, unique=True)

    equipo_etc = models.ForeignKey(
        'inventario.EquipoETC',
        on_delete=models.PROTECT,
        related_name='verificaciones',
    )

    fecha_verificacion = models.DateTimeField()
    responsable = models.ForeignKey(
        'inventario.Personal',
        on_delete=models.PROTECT,
        related_name='verificaciones_etc',
    )
    agencia_responsable = models.ForeignKey(
        'inventario.Agencia',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='verificaciones_etc',
    )

    ubicacion_capturada = gis_models.PointField(geography=True, null=True, blank=True)
    precision_gps_m = models.PositiveIntegerField(
        null=True, blank=True, help_text='Precisión informada por el GPS del celular',
    )
    distancia_equipo_m = models.PositiveIntegerField(
        null=True, blank=True, help_text='Distancia al equipo, calculada por el servidor',
    )

    tiene_inconveniente = models.BooleanField(default=False)
    fallas = models.ManyToManyField(
        TipoFallaETC,
        blank=True,
        related_name='verificaciones',
        help_text='Seleccione una o más fallas'
    )
    observaciones = models.TextField(blank=True)
        
    COINCIDE = [
        ('SI', 'Sí'),
        ('APROXIMADA', 'Aproximada'),
        ('NO', 'No'),
    ]
    ubicacion_coincide = models.CharField(max_length=15, choices=COINCIDE, blank=True)
    
    requiere_reclamo = models.BooleanField(default=False)
    prioridad = models.CharField(
        max_length=10,
        choices=[
            ('BAJA', 'Baja'),
            ('MEDIA', 'Media'),
            ('ALTA', 'Alta'),
            ('CRITICA', 'Crítica'),
        ],
        blank=True
    )
    foto = models.ImageField(upload_to='verificaciones_etc/%Y/%m/', null=True, blank=True)

    # Estado operativo y prueba de telemando (vacío: no se registró)
    MODO = [('REMOTO', 'Remoto'), ('LOCAL', 'Local')]
    modo_operacion = models.CharField('modo de operación', max_length=10, choices=MODO, blank=True,
                                      help_text='En «local» el centro de operaciones no lo puede telecomandar')
    RECIERRE = [('HABILITADO', 'Habilitado'), ('BLOQUEADO', 'Bloqueado'), ('NO_APLICA', 'No aplica')]
    recierre = models.CharField(max_length=10, choices=RECIERRE, blank=True)
    PRUEBA = [
        ('APERTURA_CIERRE', 'Apertura y cierre'),
        ('SOLO_LECTURA', 'Solo lectura de estado'),
        ('NO_REALIZADA', 'No se hizo'),
    ]
    prueba_telemando = models.CharField('prueba de telemando', max_length=15, choices=PRUEBA, blank=True)
    RESULTADO_PRUEBA = [('OK', 'Respondió bien'), ('FALLA', 'Falló')]
    resultado_telemando = models.CharField('resultado del telemando', max_length=5,
                                           choices=RESULTADO_PRUEBA, blank=True)
    operador_cod = models.CharField('operador del COD', max_length=100, blank=True,
                                    help_text='Quién confirmó la prueba desde el centro de operaciones')
    tension_bateria_v = models.DecimalField(
        'tensión de la batería (V)', max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('60'))])
    tension_auxiliar_v = models.DecimalField(
        'tensión auxiliar (V)', max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('300'))],
        help_text='Del transformador de potencial que alimenta el control')

    # Comunicaciones (las fallas F01 a F17 dicen que hay problema; esto dice cuánto)
    TECNOLOGIA = [
        ('LTE', '4G / LTE'), ('3G', '3G'), ('2G', '2G'),
        ('SATELITAL', 'Satelital'), ('FIBRA', 'Fibra óptica'), ('RADIO', 'Radio'),
    ]
    tecnologia_com = models.CharField('tecnología de comunicación', max_length=10, choices=TECNOLOGIA, blank=True)
    operadora = models.CharField(max_length=30, blank=True)
    senal_dbm = models.SmallIntegerField(
        'nivel de señal (dBm)', null=True, blank=True,
        validators=[MinValueValidator(-140), MaxValueValidator(0)])

    # Control y desgaste
    version_firmware = models.CharField('versión de firmware', max_length=30, blank=True)
    contador_operaciones = models.PositiveIntegerField(
        'contador de operaciones', null=True, blank=True, validators=[MaxValueValidator(99_999_999)])
    desgaste_contactos_pct = models.DecimalField(
        'desgaste de contactos (%)', max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('100'))],
        help_text='El que informa el control (reconectadores)')
    foto_control = models.ImageField('foto del panel del control', upload_to='verificaciones_etc/control/%Y/%m/',
                                     null=True, blank=True)
    nro_orden_trabajo = models.CharField('N.º de orden de trabajo', max_length=50, blank=True)
    # Maniobra y seguridad
    nro_consignacion = models.CharField('N.º de consignación', max_length=50, blank=True)
    autorizado_por_cod = models.CharField('autorizado por (COD)', max_length=100, blank=True,
                                          help_text='Operador del centro de operaciones que autorizó el trabajo')
    analisis_seguridad = models.BooleanField('análisis de trabajo seguro hecho', null=True, blank=True)

    # Posición y protecciones
    POSICION = [('CERRADO', 'Cerrado'), ('ABIERTO', 'Abierto')]
    posicion_campo = models.CharField('posición en campo', max_length=10, choices=POSICION, blank=True)
    posicion_scada = models.CharField('posición en el SCADA', max_length=10, choices=POSICION, blank=True,
                                      help_text='La que ve el COD. Si no coincide con la de campo: falla F18')
    HABILITACION = [('HABILITADA', 'Habilitada'), ('BLOQUEADA', 'Bloqueada'), ('NO_APLICA', 'No aplica')]
    proteccion = models.CharField('protección', max_length=10, choices=HABILITACION, blank=True)
    falla_tierra = models.CharField('protección de falla a tierra', max_length=10, choices=HABILITACION, blank=True)
    AJUSTES = [
        ('CONFORMES', 'Coinciden con el estudio de coordinación'),
        ('DISTINTOS', 'Distintos del estudio'),
        ('NO_VERIFICADOS', 'No se compararon'),
    ]
    ajustes_proteccion = models.CharField('ajustes de protección', max_length=15, choices=AJUSTES, blank=True)

    # Batería: además de la tensión, su edad y el test del control
    bateria_fecha_instalacion = models.DateField('batería instalada en', null=True, blank=True)
    TEST = [('OK', 'Pasó'), ('FALLA', 'Falló'), ('NO_REALIZADO', 'No se hizo')]
    test_bateria = models.CharField('test de batería', max_length=15, choices=TEST, blank=True)

    # Registro de eventos del control
    registro_eventos_descargado = models.BooleanField('se descargó el registro de eventos', null=True, blank=True)
    ultimo_evento = models.CharField('último evento registrado', max_length=200, blank=True)

    # Termografía de las conexiones (el punto más caliente)
    termografia_punto = models.CharField('punto más caliente', max_length=100, blank=True)
    termografia_delta_c = models.DecimalField(
        'ΔT del punto más caliente (°C)', max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('200'))])

    foto_placa = models.ImageField('foto de la placa', upload_to='verificaciones_etc/placa/%Y/%m/',
                                   null=True, blank=True)
    foto_gabinete = models.ImageField('foto del gabinete abierto', upload_to='verificaciones_etc/gabinete/%Y/%m/',
                                      null=True, blank=True)

    @property
    def nivel_termografia(self):
        return nivel_termografico(self.termografia_delta_c)

    client_uuid = models.UUIDField(unique=True)
    synced_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Verificación de ETC'
        verbose_name_plural = 'Verificaciones de ETC'
        ordering = ['-fecha_verificacion']
        indexes = [
            models.Index(fields=['equipo_etc', '-fecha_verificacion']),
        ]

    def __str__(self):
        return f"Verificación ETC {self.id_verificacion}"


# =====================================================
# LECTURAS DE CADA UNIDAD DEL REGULADOR
# =====================================================

class LecturaUnidad(models.Model):
    """
    Lo que se lee en cada unidad del banco en una visita: contador de
    operaciones, posición del tap, arrastradores y modo del control.
    Los datos de placa están en ElementoEquipo; esto cambia en cada visita.
    """
    TAP_MAXIMO = 16
    VALIDAR_TAP = [MinValueValidator(-TAP_MAXIMO), MaxValueValidator(TAP_MAXIMO)]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    verificacion = models.ForeignKey(Verificacion, on_delete=models.CASCADE, related_name='lecturas_unidades')
    # PROTECT: borrar una unidad con lecturas perdería su historial de operaciones
    elemento = models.ForeignKey('inventario.ElementoEquipo', on_delete=models.PROTECT,
                                 related_name='lecturas', verbose_name='unidad')
    contador_operaciones = models.PositiveIntegerField(
        'contador de operaciones', null=True, blank=True, validators=[MaxValueValidator(99_999_999)])
    posicion_tap = models.SmallIntegerField(
        'posición del tap', null=True, blank=True, validators=VALIDAR_TAP,
        help_text='De -16 (16 bajar) a +16 (16 subir); 0 es neutro')
    tap_maximo = models.SmallIntegerField('arrastrador máximo', null=True, blank=True, validators=VALIDAR_TAP)
    tap_minimo = models.SmallIntegerField('arrastrador mínimo', null=True, blank=True, validators=VALIDAR_TAP)
    arrastradores_repuestos = models.BooleanField('arrastradores repuestos', null=True, blank=True)
    MODO = [('AUTOMATICO', 'Automático'), ('MANUAL', 'Manual')]
    modo_control = models.CharField('modo del control', max_length=10, choices=MODO, blank=True)

    class Meta:
        verbose_name = 'Lectura de unidad'
        verbose_name_plural = 'Lecturas de unidades'
        ordering = ['elemento__identificador_elemento', 'elemento_id']
        constraints = [
            models.UniqueConstraint(fields=['verificacion', 'elemento'], name='una_lectura_por_unidad'),
        ]
        indexes = [models.Index(fields=['elemento', 'verificacion'])]

    def __str__(self):
        return f'{self.elemento} en {self.verificacion}'

    @staticmethod
    def texto_tap(valor):
        """0 → «N», 5 → «5 subir», -3 → «3 bajar»."""
        if valor is None:
            return ''
        if valor == 0:
            return 'N'
        return f'{abs(valor)} {"subir" if valor > 0 else "bajar"}'

    def lectura_anterior(self):
        """La lectura de la misma unidad en la visita previa (para comparar)."""
        return (LecturaUnidad.objects
                .filter(elemento_id=self.elemento_id,
                        verificacion__fecha_verificacion__lt=self.verificacion.fecha_verificacion)
                .order_by('-verificacion__fecha_verificacion').first())

    def operaciones_desde_anterior(self):
        anterior = self.lectura_anterior()
        if anterior is None or anterior.contador_operaciones is None or self.contador_operaciones is None:
            return None
        return self.contador_operaciones - anterior.contador_operaciones


class RespuestaInspeccion(models.Model):
    """Respuesta a un ítem de la lista de chequeo en una verificación (regulador o ETC)."""
    RESULTADO = [
        ('CONFORME', 'Conforme'),
        ('NO_CONFORME', 'No conforme'),
        ('NO_APLICA', 'No aplica'),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    verificacion = models.ForeignKey(Verificacion, null=True, blank=True, on_delete=models.CASCADE,
                                     related_name='inspeccion')
    verificacion_etc = models.ForeignKey(VerificacionETC, null=True, blank=True, on_delete=models.CASCADE,
                                         related_name='inspeccion')
    item = models.ForeignKey(ItemInspeccion, on_delete=models.PROTECT, related_name='respuestas',
                             verbose_name='ítem')
    resultado = models.CharField(max_length=12, choices=RESULTADO)
    observacion = models.CharField('observación', max_length=300, blank=True)

    class Meta:
        verbose_name = 'Respuesta de inspección'
        verbose_name_plural = 'Respuestas de inspección'
        ordering = ['item__orden', 'item__codigo']
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(verificacion__isnull=False, verificacion_etc__isnull=True)
                           | models.Q(verificacion__isnull=True, verificacion_etc__isnull=False)),
                name='respuesta_de_una_sola_verificacion'),
            models.UniqueConstraint(fields=['verificacion', 'item'], name='un_item_por_verificacion'),
            models.UniqueConstraint(fields=['verificacion_etc', 'item'], name='un_item_por_verificacion_etc'),
        ]

    def __str__(self):
        return f'{self.item.codigo}: {self.get_resultado_display()}'


# =====================================================
# MEDICIONES: TERMOGRAFÍA
# =====================================================

class PuntoInspeccionTermografia(models.Model):
    """Catálogo genérico de puntos de inspección termográfica."""
    id_punto = models.CharField(max_length=20, unique=True, help_text='Ej: P-001')

    FASE = [('R', 'R'), ('S', 'S'), ('T', 'T')]
    fase = models.CharField(max_length=1, choices=FASE)

    TIPO_ELEMENTO = [
        ('Seccionador_ByPass', 'Seccionador ByPass'),
        ('Seccionador_Equipo_LadoLinea', 'Seccionador Lado Línea'),
        ('Seccionador_Equipo_LadoEquipo', 'Seccionador Lado Equipo'),
        ('Bushing', 'Bushing'),
        ('Conector_Descargador_Linea', 'Conector Descargador Línea'),
        ('Conector_Descargador_Regulador', 'Conector Descargador Regulador'),
        ('Otros', 'Otros'),
    ]
    tipo_elemento = models.CharField(max_length=50, choices=TIPO_ELEMENTO)

    LADO = [
        ('Fuente', 'Fuente'),
        ('Carga', 'Carga'),
        ('Comun', 'Común'),
        ('N/A', 'N/A'),
    ]
    lado_conexion = models.CharField(max_length=20, choices=LADO)

    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Punto de Inspección Termográfica'
        verbose_name_plural = 'Puntos de Inspección Termográfica'
        ordering = ['id_punto']

    def __str__(self):
        return f"{self.id_punto} - {self.fase} - {self.get_tipo_elemento_display()}"


# Nivel termográfico según ΔT = temperatura del punto - ambiente (°C).
# Regla del Excel de levantamiento: ≤10 Nivel 1, 11-20 Nivel 2, 21-40 Nivel 3, >40 Nivel 4.
# Un valor con decimales entre dos tramos pasa al nivel siguiente (10,5 °C -> Nivel 2).
TOPES_NIVEL_TERMOGRAFICO = ((10, 'Nivel 1'), (20, 'Nivel 2'), (40, 'Nivel 3'))


def nivel_termografico(delta):
    if delta is None:
        return ''
    for tope, nivel in TOPES_NIVEL_TERMOGRAFICO:
        if delta <= tope:
            return nivel
    return 'Nivel 4'


class MedicionTermografia(models.Model):
    """Medición termográfica realizada en un punto específico."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    id_medicion = models.CharField(max_length=50, unique=True)

    verificacion = models.ForeignKey(
        Verificacion,
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name='mediciones_termografia',
    )
    componente = models.ForeignKey(
        'inventario.Componente',
        on_delete=models.CASCADE,
        related_name='mediciones_termografia',
    )
    punto = models.ForeignKey(
        PuntoInspeccionTermografia,
        null=True, blank=True,
        on_delete=models.PROTECT,
    )

    fecha_hora = models.DateTimeField()
    corriente_a = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    fase_seleccion = models.CharField(max_length=10, blank=True)
    tipo_elemento_seleccion = models.CharField(max_length=50, blank=True)
    lado_conexion_seleccion = models.CharField(max_length=20, blank=True)
    temperatura_ambiente_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    temperatura_punto_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    delta_temperatura_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)

    NIVEL = [
        ('Nivel 1', 'Nivel 1'),
        ('Nivel 2', 'Nivel 2'),
        ('Nivel 3', 'Nivel 3'),
        ('Nivel 4', 'Nivel 4'),
    ]
    nivel_termografico = models.CharField(
        max_length=20, choices=NIVEL, blank=True,
        help_text='Se calcula solo con las dos temperaturas: ΔT ≤10 °C Nivel 1, ≤20 Nivel 2, ≤40 Nivel 3, >40 Nivel 4.')
    observaciones = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Medición de Termografía'
        verbose_name_plural = 'Mediciones de Termografía'
        ordering = ['-fecha_hora']

    def __str__(self):
        return f"Medición {self.id_medicion}"

    def save(self, *args, **kwargs):
        # ΔT y nivel salen de las temperaturas: no se cargan a mano
        if self.temperatura_punto_c is not None and self.temperatura_ambiente_c is not None:
            self.delta_temperatura_c = Decimal(self.temperatura_punto_c) - Decimal(self.temperatura_ambiente_c)
            self.nivel_termografico = nivel_termografico(self.delta_temperatura_c)
        super().save(*args, **kwargs)


# =====================================================
# MEDICIONES: PAT (Puesta a Tierra)
# =====================================================

class EnsayoPAT(models.Model):
    """Ensayo de Puesta a Tierra (PAT)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    id_ensayo = models.CharField(max_length=50, unique=True)

    verificacion = models.ForeignKey(
        Verificacion,
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name='ensayos_pat',
    )
    componente = models.ForeignKey(
        'inventario.Componente',
        on_delete=models.CASCADE,
        related_name='ensayos_pat',
    )

    fecha_ensayo = models.DateTimeField()
    metodo_pat = models.CharField(max_length=50, blank=True, help_text='Ej: Metodo_62%')
    equipo_medicion = models.CharField(max_length=100, blank=True)
    temperatura_ambiente_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    condicion_suelo = models.CharField(max_length=30, blank=True, help_text='Ej: Húmedo / Seco')
    TIERRA = [
        ('TANQUE', 'Tanque del regulador'), ('DESCARGADORES', 'Descargadores'),
        ('CONTROL', 'Gabinete de control'), ('NEUTRO', 'Neutro'), ('MALLA', 'Malla del sitio'),
        ('OTRA', 'Otra'),
    ]
    tierra_medida = models.CharField('tierra medida', max_length=15, choices=TIERRA, blank=True)
    desconectada = models.BooleanField('desconectada del sistema al medir', null=True, blank=True)

    RESULTADO = [
        ('CONFORME', 'Conforme'),
        ('NO_CONFORME', 'No Conforme'),
        ('PENDIENTE', 'Pendiente Análisis'),
    ]
    resultado = models.CharField(max_length=20, choices=RESULTADO, blank=True)

    foto = models.ImageField(upload_to='ensayos_pat/%Y/%m/', null=True, blank=True)
    observaciones = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Ensayo PAT'
        verbose_name_plural = 'Ensayos PAT'
        ordering = ['-fecha_ensayo']

    def __str__(self):
        return f"Ensayo PAT {self.id_ensayo}"


class LecturaPAT(models.Model):
    """Lectura individual de un ensayo PAT (distancia + valor en Ohm)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    id_lectura = models.CharField(max_length=50, unique=True)

    ensayo = models.ForeignKey(
        EnsayoPAT,
        on_delete=models.CASCADE,
        related_name='lecturas',
    )

    TIPO = [
        ('MEDICION', 'Medición'),
        ('VALIDACION', 'Validación'),
    ]
    tipo_lectura = models.CharField(max_length=15, choices=TIPO)
    distancia_m = models.PositiveIntegerField(help_text='Distancia en metros')
    valor_ohm = models.DecimalField(max_digits=10, decimal_places=2)
    observaciones = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Lectura PAT'
        verbose_name_plural = 'Lecturas PAT'
        ordering = ['ensayo', 'distancia_m']

    def __str__(self):
        return f"{self.get_tipo_lectura_display()} @ {self.distancia_m}m = {self.valor_ohm}Ω"


# =====================================================
# RECLAMOS
# =====================================================

class Reclamo(models.Model):
    """
    Reclamo de mantenimiento con workflow de estados.
    Las reglas de cada cambio (quién, desde qué estado, con qué requisitos)
    están en apps/operaciones/reclamos.py: no modificar el estado a mano.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    id_reclamo = models.CharField('N.º de reclamo', max_length=50, unique=True)

    # Origen: un reclamo de regulador apunta a su verificación y componente;
    # uno de ETC, a su verificación de ETC y al equipo.
    verificacion = models.ForeignKey(
        Verificacion,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='reclamos',
        verbose_name='verificación de regulador',
    )
    componente = models.ForeignKey(
        'inventario.Componente',
        null=True, blank=True,
        on_delete=models.PROTECT,
        related_name='reclamos',
    )
    verificacion_etc = models.ForeignKey(
        VerificacionETC,
        null=True, blank=True,
        on_delete=models.PROTECT,
        related_name='reclamos',
        verbose_name='verificación de ETC',
    )
    equipo_etc = models.ForeignKey(
        'inventario.EquipoETC',
        null=True, blank=True,
        on_delete=models.PROTECT,
        related_name='reclamos',
        verbose_name='equipo ETC',
    )

    fecha_reclamo = models.DateTimeField('recibido', auto_now_add=True)

    ORIGEN = [
        ('VERIFICACION', 'Verificación'),
        ('MANUAL', 'Manual'),
        ('EXTERNO', 'Externo'),
    ]
    origen_reclamo = models.CharField('origen', max_length=20, choices=ORIGEN, default='VERIFICACION')
    descripcion = models.TextField('descripción')
    tipo_reclamo = models.CharField('tipo de reclamo', max_length=100, blank=True)
    prioridad = models.CharField(
        max_length=10,
        choices=[
            ('BAJA', 'Baja'),
            ('MEDIA', 'Media'),
            ('ALTA', 'Alta'),
            ('CRITICA', 'Crítica'),
        ],
        blank=True,
    )

    ESTADO = [
        ('ABIERTO', 'Abierto'),
        ('ASIGNADO', 'Asignado'),
        ('EN_PROCESO', 'En Proceso'),
        ('PENDIENTE_VALIDACION', 'Pendiente de validación'),
        # Cerrado = trabajo validado por el supervisor (antes existía también
        # "Resuelto", con el mismo significado; se unificaron)
        ('CERRADO', 'Cerrado'),
        ('RECHAZADO', 'Rechazado'),
    ]
    # 25: 'PENDIENTE_VALIDACION' tiene 20 caracteres
    estado = models.CharField(max_length=25, choices=ESTADO, default='ABIERTO')

    agencia_responsable = models.ForeignKey(
        'inventario.Agencia',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='reclamos_responsable',
        verbose_name='agencia',
    )
    responsable_asignado = models.ForeignKey(
        'inventario.Personal',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='reclamos_asignados',
        verbose_name='técnico asignado',
    )

    requiere_intervencion = models.BooleanField('requiere intervención', default=True)
    fecha_limite = models.DateTimeField(
        null=True, blank=True, db_index=True,
        verbose_name='plazo', help_text='Fecha límite según la prioridad: crítica 24 h, alta 72 h, media 7 días, baja 30 días.',
    )
    fecha_asignacion = models.DateTimeField('asignado', null=True, blank=True)
    fecha_inicio = models.DateTimeField(
        'iniciado', null=True, blank=True, help_text='Cuándo el técnico empezó el trabajo (con la foto del estado inicial)',
    )
    fecha_ejecucion = models.DateTimeField('enviado a validación', null=True, blank=True)
    fecha_cierre = models.DateTimeField('cerrado', null=True, blank=True)
    validado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='reclamos_validados',
        verbose_name='validado por',
        help_text='Supervisor que aprobó el trabajo del técnico',
    )
    fecha_validacion = models.DateTimeField('validado', null=True, blank=True)
    resultado = models.TextField(blank=True)
    motivo_rechazo = models.TextField('motivo del rechazo', blank=True)
    foto_evidencia_antes = models.ImageField('foto antes', upload_to='reclamos/antes/%Y/%m/', null=True, blank=True)
    foto_evidencia_despues = models.ImageField('foto del trabajo terminado', upload_to='reclamos/despues/%Y/%m/', null=True, blank=True)
    observaciones_cierre = models.TextField('observaciones del técnico', blank=True)

    # Dónde estaba el técnico al enviar la evidencia (prueba de que trabajó en el lugar)
    ubicacion_evidencia = gis_models.PointField(geography=True, null=True, blank=True)
    precision_evidencia_m = models.PositiveIntegerField(
        null=True, blank=True, help_text='Precisión informada por el GPS del celular',
    )
    distancia_evidencia_m = models.PositiveIntegerField(
        null=True, blank=True, help_text='Distancia al equipo, calculada por el servidor',
    )

    class Meta:
        verbose_name = 'Reclamo'
        verbose_name_plural = 'Reclamos'
        ordering = ['-fecha_reclamo']
        indexes = [
            models.Index(fields=['estado', 'prioridad']),
            models.Index(fields=['-fecha_reclamo']),
        ]

    def __str__(self):
        return f"Reclamo {self.id_reclamo} - {self.get_estado_display()}"


class HistorialReclamo(models.Model):
    """
    Bitácora de un reclamo: cada cambio de estado, asignación o dato, con
    quién lo hizo, cuándo y por qué. Solo se agrega; nunca se edita.
    """
    reclamo = models.ForeignKey(Reclamo, on_delete=models.CASCADE, related_name='historial')
    fecha = models.DateTimeField(default=timezone.now, db_index=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    # Copia del nombre: si el usuario se da de baja, el historial sigue diciendo quién fue
    usuario_nombre = models.CharField(max_length=150, blank=True)
    estado_anterior = models.CharField(max_length=25, choices=Reclamo.ESTADO, blank=True)
    estado_nuevo = models.CharField(max_length=25, choices=Reclamo.ESTADO, blank=True)
    detalle = models.TextField(blank=True, help_text='Qué cambió (asignación, prioridad, etc.)')
    comentario = models.TextField(blank=True, help_text='Motivo o nota de quien hizo el cambio')

    class Meta:
        verbose_name = 'Movimiento del reclamo'
        verbose_name_plural = 'Historial del reclamo'
        ordering = ['fecha', 'id']

    def __str__(self):
        return f"{self.reclamo.id_reclamo} · {self.fecha:%d/%m/%Y %H:%M} · {self.usuario_nombre}"


class Aviso(models.Model):
    """
    Aviso para un supervisor: algo de un reclamo que pide su atención
    (lo arma apps/operaciones/avisos.py). Uno por destinatario.
    """
    TIPOS = [
        ('FALLA_NUEVA', 'Falla nueva'),
        ('FALLA_REPETIDA', 'La falla volvió a aparecer'),
        ('PARA_VALIDAR', 'Trabajo para validar'),
        ('VENCIDO', 'Reclamo vencido'),
    ]
    id = models.BigAutoField(primary_key=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='avisos')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    urgente = models.BooleanField(default=False, help_text='Prioridad crítica o alta, o plazo vencido')
    reclamo = models.ForeignKey('Reclamo', on_delete=models.CASCADE, related_name='avisos')
    titulo = models.CharField(max_length=200)
    detalle = models.TextField(blank=True)
    # El mismo hecho no se avisa dos veces a la misma persona (p. ej., el vencimiento)
    clave = models.CharField(max_length=120)
    creado = models.DateTimeField(default=timezone.now, db_index=True)
    leido = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Aviso'
        verbose_name_plural = 'Avisos'
        ordering = ('-creado',)
        constraints = [models.UniqueConstraint(fields=('usuario', 'clave'), name='aviso_unico_por_usuario')]
        indexes = [models.Index(fields=('usuario', 'leido'))]

    def __str__(self):
        return self.titulo
