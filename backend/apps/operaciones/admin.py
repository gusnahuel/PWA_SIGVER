"""
SIGVER - Admin de Operaciones
"""
from django import forms
from django.contrib import admin, messages
from django.contrib.gis.admin import GISModelAdmin
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.utils.formats import date_format
from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.urls import path
from django.shortcuts import get_object_or_404, redirect
from django.utils.html import format_html, format_html_join
from django.urls import reverse
from django.utils import timezone

from apps.inventario.models import Agencia, Personal
from apps.usuarios.permisos import (
    InmutableSalvoAdminEAM, agencias_del_usuario, filtrar_reclamos_por_rol, filtrar_verificaciones_por_rol,
)

from . import avisos, firma, geo, indicadores, indicadores_inspeccion, reclamos
from .excel import ExportarExcelMixin, respuesta_xlsx
from .models import (
    TipoFallaETC, Verificacion, VerificacionETC,
    PuntoInspeccionTermografia, MedicionTermografia,
    EnsayoPAT, LecturaPAT, LecturaUnidad, Reclamo, HistorialReclamo,
    ItemInspeccion, PlanInspeccion, RespuestaInspeccion, Aviso,
)


# =====================================================
# PIEZAS VISUALES (estilos en static/sigver_admin/admin.css)
# =====================================================

def etiqueta(valor, texto, grupo):
    """Etiqueta de color: grupo 'estado', 'prioridad' o 'sitio' + el valor del campo."""
    if not valor:
        return '—'
    return format_html('<span class="sg-badge sg-{}-{}">{}</span>', grupo, valor.lower(), texto)


def galeria(*fotos):
    """Miniaturas clicables de las fotos cargadas (las vacías se omiten)."""
    items = [(titulo, f) for titulo, f in fotos if f]
    if not items:
        return format_html('<span class="sg-muted">{}</span>', 'Sin fotos')
    miniaturas = format_html_join(
        '', '<a class="sg-foto" href="{0}" target="_blank" rel="noopener">'
            '<img src="{0}" alt="{1}" loading="lazy"><span>{1}</span></a>',
        ((f.url, titulo) for titulo, f in items),
    )
    return format_html('<div class="sg-galeria">{}</div>', miniaturas)


def insignia_distancia(metros, ubicacion, precision=None, sin_gps='Sin GPS'):
    """Distancia al equipo con color, precisión y enlace al mapa (verificaciones y reclamos)."""
    if ubicacion is None:
        return format_html('<span class="sg-muted">{}</span>', sin_gps)
    if metros is None:
        cuerpo = format_html('<span class="sg-badge sg-plazo-ok">{}</span>', 'El equipo no tiene coordenadas')
    else:
        clase = {'SI': 'sg-distancia-lugar', 'APROXIMADA': 'sg-distancia-cerca', 'NO': 'sg-distancia-lejos'}[geo.coincide(metros)]
        cuerpo = format_html('<span class="sg-badge {}">{}</span>', clase, geo.texto_distancia(metros))
    if precision is not None:
        cuerpo = format_html('{} <span class="sg-muted">GPS ±{} m</span>', cuerpo, precision)
    return format_html(
        '{0} · <a href="https://www.openstreetmap.org/?mlat={1}&amp;mlon={2}#map=18/{1}/{2}" '
        'target="_blank" rel="noopener">ver en el mapa</a>', cuerpo, f'{ubicacion.y:.6f}', f'{ubicacion.x:.6f}')


def enlace_pdf(tipo, obj, texto='PDF'):
    url = reverse('generar_pdf', args=[tipo, obj.pk])
    return format_html('<a class="sg-btn-pdf" href="{}" target="_blank" rel="noopener">'
                       '<i class="fas fa-file-pdf"></i> {}</a>', url, texto)


class AlcanceVerificacionesMixin:
    """El supervisor ve las verificaciones (y sus mediciones) de sus agencias."""
    prefijo_alcance = ''

    def get_queryset(self, request):
        return filtrar_verificaciones_por_rol(request.user, super().get_queryset(request), self.prefijo_alcance)


@admin.register(TipoFallaETC)
class TipoFallaETCAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'numero', 'descripcion', 'gravedad', 'activo')
    list_filter = ('gravedad', 'activo')
    search_fields = ('codigo', 'descripcion')
    ordering = ('numero',)


@admin.register(PlanInspeccion)
class PlanInspeccionAdmin(admin.ModelAdmin):
    """Frecuencia de inspección: con ella el mapa y el admin marcan los equipos vencidos."""
    list_display = ('tipo_equipo', 'dias_entre_inspecciones')
    list_editable = ('dias_entre_inspecciones',)

    def has_add_permission(self, request):
        # Uno por tipo de equipo (los crea la migración)
        return super().has_add_permission(request) and PlanInspeccion.objects.count() < len(PlanInspeccion.TIPO_EQUIPO)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ItemInspeccion)
class ItemInspeccionAdmin(admin.ModelAdmin):
    """Lista de chequeo de la app: se ajusta al manual sin tocar código."""
    list_display = ('codigo', 'tipo_equipo', 'grupo', 'descripcion', 'orden', 'activo')
    list_editable = ('orden', 'activo')
    list_filter = ('tipo_equipo', 'grupo', 'activo')
    search_fields = ('codigo', 'descripcion', 'grupo')

    def has_delete_permission(self, request, obj=None):
        # Un ítem ya respondido no se borra (perdería el historial): se desactiva
        if obj is not None and obj.respuestas.exists():
            return False
        return super().has_delete_permission(request, obj)


class RespuestaInspeccionInline(InmutableSalvoAdminEAM, admin.TabularInline):
    model = RespuestaInspeccion
    extra = 0
    fields = ('grupo', 'item', 'resultado_badge', 'observacion')
    readonly_fields = ('grupo', 'resultado_badge')
    can_delete = False
    verbose_name_plural = 'Inspección visual'

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('item')

    @admin.display(description='Grupo')
    def grupo(self, obj):
        return obj.item.grupo if obj.pk else ''

    @admin.display(description='Resultado')
    def resultado_badge(self, obj):
        if not obj.pk:
            return ''
        estado = {'CONFORME': 'normal', 'NO_CONFORME': 'critico'}.get(obj.resultado, 'fuera_servicio')
        return etiqueta(estado, obj.get_resultado_display(), 'sitio')


class InspeccionRegulador(RespuestaInspeccionInline):
    fk_name = 'verificacion'


class InspeccionETC(RespuestaInspeccionInline):
    fk_name = 'verificacion_etc'


class MedicionTermografiaInline(InmutableSalvoAdminEAM, admin.TabularInline):
    model = MedicionTermografia
    extra = 0
    fields = ('id_medicion', 'punto', 'fecha_hora', 'temperatura_punto_c', 'nivel_termografico')
    readonly_fields = ('id_medicion',)
    can_delete = False


class EnsayoPATInline(InmutableSalvoAdminEAM, admin.TabularInline):
    model = EnsayoPAT
    extra = 0
    fields = ('id_ensayo', 'fecha_ensayo', 'tierra_medida', 'metodo_pat', 'resultado')
    readonly_fields = ('id_ensayo',)
    can_delete = False
    show_change_link = True  # las lecturas se ven dentro del ensayo


class LecturaUnidadInline(InmutableSalvoAdminEAM, admin.TabularInline):
    model = LecturaUnidad
    extra = 0
    fields = ('elemento', 'contador_operaciones', 'operaciones', 'tap', 'arrastradores',
              'arrastradores_repuestos', 'modo_control')
    readonly_fields = ('operaciones', 'tap', 'arrastradores')
    can_delete = False
    verbose_name_plural = 'Lecturas de las unidades'

    @admin.display(description='Desde la visita anterior')
    def operaciones(self, obj):
        diferencia = obj.operaciones_desde_anterior() if obj.pk else None
        if diferencia is None:
            return '—'
        if diferencia < 0:
            return 'El contador bajó: ¿se cambió el control?'
        return f'+{diferencia} operaciones'

    @admin.display(description='Tap')
    def tap(self, obj):
        return LecturaUnidad.texto_tap(obj.posicion_tap) or '—'

    @admin.display(description='Arrastradores (mín. / máx.)')
    def arrastradores(self, obj):
        if obj.tap_minimo is None and obj.tap_maximo is None:
            return '—'
        return f'{LecturaUnidad.texto_tap(obj.tap_minimo) or "?"} / {LecturaUnidad.texto_tap(obj.tap_maximo) or "?"}'


class FirmaAdminMixin:
    """Firma electrónica (apps/operaciones/firma.py): estado de la huella y conformidad del supervisor."""

    @admin.display(description='Firma electrónica')
    def firma_electronica(self, obj):
        situacion = firma.estado(obj)
        if situacion == firma.SIN_FIRMA:
            return 'Recibida antes de la firma electrónica (sin huella).'
        estado_txt = ('<span class="sg-badge sg-sitio-normal">Los datos no cambiaron desde la firma</span>'
                      if situacion == firma.INTEGRA else
                      '<span class="sg-badge sg-sitio-critico">Atención: los datos cambiaron después de la firma</span>')
        conforme = (format_html('{} · {}', firma.nombre(obj.conforme_por), date_format(
            timezone.localtime(obj.conforme_en), 'd/m/Y H:i')) if obj.conforme_en else 'Pendiente')
        return format_html(
            '{}<br><b>Firmada por:</b> {} · {}<br><b>Huella:</b> <code>{}</code> <small>({})</small>'
            '<br><b>Conformidad del supervisor:</b> {}',
            format_html(estado_txt), firma.nombre(obj.firmada_por),
            date_format(timezone.localtime(obj.firmada_en), 'd/m/Y H:i'),
            firma.huella_corta(obj.huella), obj.huella, conforme)

    def has_conformidad_permission(self, request):
        return request.user.es_supervisor

    @admin.action(description='Dar conformidad (firma del supervisor)', permissions=['conformidad'])
    def dar_conformidad(self, request, queryset):
        dadas, rechazadas = 0, []
        for verificacion in queryset:
            error = firma.dar_conformidad(verificacion, request.user)
            if error:
                rechazadas.append(f'{verificacion.id_verificacion}: {error}')
            else:
                dadas += 1
        if dadas:
            self.message_user(request, f'Conformidad registrada en {dadas} verificación(es).', messages.SUCCESS)
        for texto in rechazadas:
            self.message_user(request, f'Sin conformidad — {texto}.', messages.WARNING)


@admin.register(Verificacion)
class VerificacionAdmin(FirmaAdminMixin, ExportarExcelMixin, AlcanceVerificacionesMixin, InmutableSalvoAdminEAM,
                        GISModelAdmin):
    actions = ('dar_conformidad', 'exportar_excel')
    nombre_excel = 'verificaciones_reguladores'
    columnas_excel = (
        ('Verificación', 'id_verificacion'), ('Fecha', 'fecha_verificacion'), ('Sitio', 'sitio.id_sitio'),
        ('Componente', 'componente.id_componente'), ('Alimentador', 'sitio.alimentador.codigo'),
        ('Agencia', 'agencia_responsable.nombre'), ('Técnico', 'responsable.nombre_completo'),
        ('Estado del sitio', 'estado_sitio'), ('Estado del regulador', 'estado_componente'),
        ('Estado del control', 'estado_control'), ('Ítems no conformes', 'cant_no_conformes'),
        ('Ajustes del control', 'ajustes_control'), ('Tensión de referencia (V)', 'tension_referencia_v'),
        ('Ancho de banda (V)', 'ancho_banda_v'), ('Temporización (s)', 'temporizacion_s'),
        ('Compensación R (V)', 'compensacion_r_v'), ('Compensación X (V)', 'compensacion_x_v'),
        ('Limitador', 'limitador_tension'), ('Límite inferior (V)', 'limite_inferior_v'),
        ('Límite superior (V)', 'limite_superior_v'), ('Flujo inverso', 'flujo_inverso'),
        ('Tensión de salida (V)', 'tension_salida_v'), ('Corriente de carga (A)', 'corriente_carga_a'),
        ('Factor de potencia', 'factor_potencia'), ('Demanda máxima (A)', 'demanda_maxima_a'),
        ('Prueba funcional', 'prueba_funcional'), ('Orden de trabajo', 'nro_orden_trabajo'),
        ('Consignación', 'nro_consignacion'), ('Autorizó (COD)', 'autorizado_por_cod'),
        ('Análisis de trabajo seguro', 'analisis_seguridad'), ('Distancia al equipo (m)', 'distancia_equipo_m'),
        ('Requiere reclamo', 'requiere_reclamo'), ('Prioridad', 'prioridad'), ('Observaciones', 'observaciones'),
    )
    list_display = ('id_verificacion', 'sitio', 'fecha_verificacion', 'responsable',
                    'estado', 'requiere_reclamo', 'informe')
    list_filter = ('estado_sitio', 'estado_componente', 'ajustes_control', 'lecturas_unidades__modo_control',
                   'prueba_funcional', 'inspeccion__resultado',
                   'requiere_reclamo', 'agencia_responsable', 'responsable',
                   'tipo_banco_verificado', 'tipo_control_verificado')
    list_select_related = ('sitio', 'componente', 'responsable')
    search_fields = ('id_verificacion', 'sitio__id_sitio', 'componente__id_componente',
                     'responsable__nombre_completo')
    date_hierarchy = 'fecha_verificacion'
    list_per_page = 25
    inlines = [InspeccionRegulador, LecturaUnidadInline, MedicionTermografiaInline, EnsayoPATInline]
    readonly_fields = ('synced_at', 'boton_pdf', 'fotos', 'distancia_gps', 'agencia_responsable', 'firma_electronica')
    fieldsets = (
        ('Identificación', {'fields': ('id_verificacion', 'sitio', 'componente', 'fecha_verificacion',
                                       'responsable', 'agencia_responsable', 'nro_orden_trabajo', 'boton_pdf',
                                       'firma_electronica')}),
        ('Estado del sitio', {'fields': ('estado_sitio', 'tipo_control_verificado', 'tipo_banco_verificado',
                                         'valla_perimetral', 'es_hibrido', 'configuracion_observada',
                                         'observaciones_control_unico', 'observaciones')}),
        ('Regulador y control', {'fields': ('estado_componente', 'observaciones_componente',
                                            'estado_control', 'observaciones_control')}),
        ('Maniobra y seguridad', {'fields': ('nro_consignacion', 'autorizado_por_cod', 'analisis_seguridad')}),
        ('Control', {'fields': ('ajustes_control', 'tension_referencia_v', 'ancho_banda_v', 'temporizacion_s',
                                'compensacion_r_v', 'compensacion_x_v', 'limitador_tension', 'limite_superior_v',
                                'limite_inferior_v', 'flujo_inverso', 'tension_salida_v', 'corriente_carga_a',
                                'factor_potencia', 'demanda_maxima_a', 'prueba_funcional')}),
        ('Condiciones de la termografía', {'fields': ('termografia_carga_pct', 'termografia_cielo',
                                                      'termografia_viento')}),
        ('Fotos', {'fields': ('fotos', 'foto_frontal', 'foto_entorno', 'foto_control_unico')}),
        ('Ubicación GPS', {'fields': ('distancia_gps', 'ubicacion_coincide', 'ubicacion_capturada'),
                           'description': 'Con GPS, «ubicación coincide» lo calcula el servidor según la distancia.'}),
        ('Reclamo', {'fields': ('requiere_reclamo', 'prioridad')}),
        ('Registro', {'fields': ('client_uuid', 'synced_at')}),
    )

    def queryset_excel(self, queryset):
        return queryset.select_related('sitio__alimentador', 'componente', 'agencia_responsable', 'responsable') \
            .annotate(cant_no_conformes=Count('inspeccion', filter=Q(inspeccion__resultado='NO_CONFORME')))

    @admin.display(description='Estado', ordering='estado_sitio')
    def estado(self, obj):
        return etiqueta(obj.estado_sitio, obj.get_estado_sitio_display(), 'sitio')

    # --- Indicadores de inspección (de reguladores y ETC; cuelgan de acá para tener una URL del admin)
    def get_urls(self):
        propias = [path('indicadores/', self.admin_site.admin_view(self.vista_indicadores),
                        name='operaciones_verificacion_indicadores')]
        return propias + super().get_urls()

    def vista_indicadores(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        ind = indicadores_inspeccion.calcular(request.user, request.GET.get('periodo', indicadores.PERIODO_POR_DEFECTO))
        if request.GET.get('formato') == 'xlsx':
            return respuesta_xlsx('indicadores_inspeccion', indicadores_inspeccion.hojas_excel(ind))
        contexto = {
            **self.admin_site.each_context(request),
            'title': 'Indicadores de inspección',
            'opts': self.model._meta,
            'ind': ind,
        }
        return TemplateResponse(request, 'admin/operaciones/verificacion/indicadores.html', contexto)

    @admin.display(description='Informe')
    def informe(self, obj):
        return enlace_pdf('regulador', obj)

    @admin.display(description='Distancia al equipo')
    def distancia_gps(self, obj):
        return insignia_distancia(obj.distancia_equipo_m, obj.ubicacion_capturada, obj.precision_gps_m,
                                  'Sin GPS (ubicación declarada por el técnico)')

    @admin.display(description='Fotos de campo')
    def fotos(self, obj):
        return galeria(('Frontal', obj.foto_frontal), ('Entorno', obj.foto_entorno),
                       ('Control', obj.foto_control_unico))

    @admin.display(description='Informe')
    def boton_pdf(self, obj):
        if obj.pk:
            return enlace_pdf('regulador', obj, 'Descargar informe PDF')
        return 'Se genera al guardar la verificación.'


@admin.register(VerificacionETC)
class VerificacionETCAdmin(FirmaAdminMixin, ExportarExcelMixin, AlcanceVerificacionesMixin, InmutableSalvoAdminEAM,
                           GISModelAdmin):
    actions = ('dar_conformidad', 'exportar_excel')
    nombre_excel = 'verificaciones_etc'
    columnas_excel = (
        ('Verificación', 'id_verificacion'), ('Fecha', 'fecha_verificacion'), ('Equipo', 'equipo_etc.nro_equipo'),
        ('Alimentador', 'equipo_etc.alimentador.codigo'), ('Agencia', 'agencia_responsable.nombre'),
        ('Técnico', 'responsable.nombre_completo'), ('Con inconveniente', 'tiene_inconveniente'),
        ('Fallas', lambda v: ', '.join(f.codigo for f in v.fallas.all())),
        ('Ítems no conformes', 'cant_no_conformes'),
        ('Posición en campo', 'posicion_campo'), ('Posición en el SCADA', 'posicion_scada'),
        ('Modo de operación', 'modo_operacion'), ('Recierre', 'recierre'), ('Protección', 'proteccion'),
        ('Falla a tierra', 'falla_tierra'), ('Prueba de telemando', 'prueba_telemando'),
        ('Resultado del telemando', 'resultado_telemando'), ('Operador COD', 'operador_cod'),
        ('Batería (V)', 'tension_bateria_v'), ('Batería instalada', 'bateria_fecha_instalacion'),
        ('Test de batería', 'test_bateria'), ('Tensión auxiliar (V)', 'tension_auxiliar_v'),
        ('Tecnología', 'tecnologia_com'), ('Operadora', 'operadora'), ('Señal (dBm)', 'senal_dbm'),
        ('Firmware', 'version_firmware'), ('Ajustes de protección', 'ajustes_proteccion'),
        ('Contador de operaciones', 'contador_operaciones'), ('Desgaste de contactos (%)', 'desgaste_contactos_pct'),
        ('Registro de eventos descargado', 'registro_eventos_descargado'), ('Último evento', 'ultimo_evento'),
        ('Termografía: punto', 'termografia_punto'), ('Termografía: ΔT (°C)', 'termografia_delta_c'),
        ('Nivel termográfico', 'nivel_termografia'), ('Orden de trabajo', 'nro_orden_trabajo'),
        ('Consignación', 'nro_consignacion'), ('Autorizó (COD)', 'autorizado_por_cod'),
        ('Análisis de trabajo seguro', 'analisis_seguridad'), ('Distancia al equipo (m)', 'distancia_equipo_m'),
        ('Requiere reclamo', 'requiere_reclamo'), ('Prioridad', 'prioridad'), ('Observaciones', 'observaciones'),
    )

    def queryset_excel(self, queryset):
        return queryset.select_related('equipo_etc__alimentador', 'agencia_responsable', 'responsable') \
            .prefetch_related('fallas') \
            .annotate(cant_no_conformes=Count('inspeccion', filter=Q(inspeccion__resultado='NO_CONFORME')))
    list_display = ('id_verificacion', 'equipo_etc', 'fecha_verificacion', 'responsable',
                    'resultado', 'informe')
    list_filter = ('tiene_inconveniente', 'modo_operacion', 'resultado_telemando', 'tecnologia_com',
                   'inspeccion__resultado', 'test_bateria', 'ajustes_proteccion', 'requiere_reclamo',
                   'agencia_responsable', 'responsable')
    list_select_related = ('equipo_etc', 'responsable')
    search_fields = ('id_verificacion', 'equipo_etc__nro_equipo', 'responsable__nombre_completo')
    date_hierarchy = 'fecha_verificacion'
    list_per_page = 25
    inlines = [InspeccionETC]
    readonly_fields = ('synced_at', 'boton_pdf', 'vista_foto', 'distancia_gps', 'agencia_responsable', 'firma_electronica',
                       'nivel_termografia')
    fieldsets = (
        ('Identificación', {'fields': ('id_verificacion', 'equipo_etc', 'fecha_verificacion',
                                       'responsable', 'agencia_responsable', 'nro_orden_trabajo', 'boton_pdf',
                                       'firma_electronica')}),
        ('Resultado', {'fields': ('tiene_inconveniente', 'fallas', 'observaciones',
                                  'requiere_reclamo', 'prioridad')}),
        ('Maniobra y seguridad', {'fields': ('nro_consignacion', 'autorizado_por_cod', 'analisis_seguridad')}),
        ('Estado operativo y telemando', {'fields': ('posicion_campo', 'posicion_scada', 'modo_operacion',
                                                     'recierre', 'proteccion', 'falla_tierra',
                                                     'prueba_telemando', 'resultado_telemando', 'operador_cod')}),
        ('Alimentación', {'fields': ('tension_bateria_v', 'bateria_fecha_instalacion', 'test_bateria',
                                     'tension_auxiliar_v')}),
        ('Comunicaciones y control', {'fields': ('tecnologia_com', 'operadora', 'senal_dbm', 'version_firmware',
                                                 'ajustes_proteccion', 'contador_operaciones',
                                                 'desgaste_contactos_pct', 'registro_eventos_descargado',
                                                 'ultimo_evento')}),
        ('Termografía de las conexiones', {'fields': ('termografia_punto', 'termografia_delta_c', 'nivel_termografia')}),
        ('Fotos', {'fields': ('vista_foto', 'foto', 'foto_control', 'foto_placa', 'foto_gabinete')}),
        ('Ubicación GPS', {'fields': ('distancia_gps', 'ubicacion_coincide', 'ubicacion_capturada'),
                           'description': 'Con GPS, «ubicación coincide» lo calcula el servidor según la distancia.'}),
        ('Registro', {'fields': ('client_uuid', 'synced_at')}),
    )

    @admin.display(description='Resultado', ordering='tiene_inconveniente')
    def resultado(self, obj):
        if obj.tiene_inconveniente:
            return etiqueta('critico', 'Con inconveniente', 'sitio')
        return etiqueta('normal', 'Sin novedad', 'sitio')

    @admin.display(description='Informe')
    def informe(self, obj):
        return enlace_pdf('etc', obj)

    @admin.display(description='Distancia al equipo')
    def distancia_gps(self, obj):
        return insignia_distancia(obj.distancia_equipo_m, obj.ubicacion_capturada, obj.precision_gps_m,
                                  'Sin GPS (ubicación declarada por el técnico)')

    @admin.display(description='Fotos de campo')
    def vista_foto(self, obj):
        return galeria(('Equipo', obj.foto), ('Panel del control', obj.foto_control), ('Placa', obj.foto_placa),
                       ('Gabinete abierto', obj.foto_gabinete))

    @admin.display(description='Nivel termográfico')
    def nivel_termografia(self, obj):
        return obj.nivel_termografia or '—'

    @admin.display(description='Informe')
    def boton_pdf(self, obj):
        if obj.pk:
            return enlace_pdf('etc', obj, 'Descargar informe PDF')
        return 'Se genera al guardar la verificación.'


@admin.register(PuntoInspeccionTermografia)
class PuntoInspeccionTermografiaAdmin(admin.ModelAdmin):
    list_display = ('id_punto', 'fase', 'tipo_elemento', 'lado_conexion', 'activo')
    list_filter = ('fase', 'tipo_elemento', 'lado_conexion', 'activo')
    search_fields = ('id_punto',)


@admin.register(MedicionTermografia)
class MedicionTermografiaAdmin(AlcanceVerificacionesMixin, InmutableSalvoAdminEAM, admin.ModelAdmin):
    prefijo_alcance = 'verificacion__'
    list_display = ('id_medicion', 'componente', 'punto', 'fecha_hora', 'temperatura_punto_c', 'nivel_termografico')
    list_filter = ('nivel_termografico', 'fecha_hora')
    search_fields = ('id_medicion', 'componente__id_componente')
    date_hierarchy = 'fecha_hora'


class LecturaPATInline(InmutableSalvoAdminEAM, admin.TabularInline):
    model = LecturaPAT
    extra = 0
    fields = ('id_lectura', 'tipo_lectura', 'distancia_m', 'valor_ohm')
    readonly_fields = ('id_lectura',)


@admin.register(EnsayoPAT)
class EnsayoPATAdmin(AlcanceVerificacionesMixin, InmutableSalvoAdminEAM, admin.ModelAdmin):
    prefijo_alcance = 'verificacion__'
    list_display = ('id_ensayo', 'componente', 'fecha_ensayo', 'tierra_medida', 'metodo_pat', 'resultado',
                    'condicion_suelo')
    list_filter = ('resultado', 'tierra_medida', 'condicion_suelo', 'metodo_pat')
    search_fields = ('id_ensayo', 'componente__id_componente')
    date_hierarchy = 'fecha_ensayo'
    inlines = [LecturaPATInline]


@admin.register(LecturaPAT)
class LecturaPATAdmin(AlcanceVerificacionesMixin, InmutableSalvoAdminEAM, admin.ModelAdmin):
    prefijo_alcance = 'ensayo__verificacion__'
    list_display = ('id_lectura', 'ensayo', 'tipo_lectura', 'distancia_m', 'valor_ohm')
    list_filter = ('tipo_lectura',)
    search_fields = ('id_lectura', 'ensayo__id_ensayo')


class BandejaReclamosFilter(admin.SimpleListFilter):
    """Colas de trabajo del supervisor (las mismas que muestra el inicio del admin)."""
    title = 'bandeja de trabajo'
    parameter_name = 'bandeja'
    ESTADOS_ACTIVOS = ('ABIERTO', 'ASIGNADO', 'EN_PROCESO')

    def lookups(self, request, model_admin):
        return (
            ('validar', 'Pendientes de validación'),
            ('vencidos', 'Vencidos (fuera de plazo)'),
            ('sin_agencia', 'Sin agencia'),
            ('sin_tecnico', 'Sin técnico asignado'),
            ('activos', 'Activos (abiertos y en proceso)'),
        )

    def queryset(self, request, queryset):
        return filtrar_bandeja(queryset, self.value())


def filtrar_bandeja(qs, bandeja):
    activos = BandejaReclamosFilter.ESTADOS_ACTIVOS
    if bandeja == 'validar':
        return qs.filter(estado='PENDIENTE_VALIDACION')
    if bandeja == 'vencidos':
        return qs.filter(estado__in=activos, fecha_limite__lt=timezone.now())
    if bandeja == 'sin_agencia':
        return qs.filter(agencia_responsable__isnull=True, estado__in=activos)
    if bandeja == 'sin_tecnico':
        return qs.filter(responsable_asignado__isnull=True, estado__in=activos)
    if bandeja == 'activos':
        return qs.filter(estado__in=activos)
    return qs


class ReclamoAdminForm(forms.ModelForm):
    """
    Valida con las mismas reglas que la API (apps/operaciones/reclamos.py), así
    el error aparece en el formulario en lugar de guardarse algo incoherente.
    """
    usuario = None   # lo fija ReclamoAdmin con el usuario del pedido

    # Lo que se pide al cargar un reclamo a mano (el resto lo completa el sistema)
    CAMPOS_ALTA = ('descripcion', 'prioridad', 'equipo_etc', 'componente',
                   'agencia_responsable', 'responsable_asignado')

    # Qué se puede hacer desde cada estado (ayuda bajo el campo Estado)
    AYUDA_ESTADO = {
        'ABIERTO': 'Para asignarlo elegí el técnico: el estado pasa solo a «Asignado». '
                   'Para descartarlo, «Rechazado» con un comentario.',
        'ASIGNADO': 'El técnico lo inicia desde la app. Podés reasignarlo o rechazarlo con un comentario.',
        'EN_PROCESO': 'El técnico está trabajando y lo envía a validación desde la app, con la foto.',
        'PENDIENTE_VALIDACION': 'Revisá las fotos y la ubicación. Para aprobar elegí «Cerrado»; '
                                'para pedir una corrección, «En proceso» con un comentario.',
        'CERRADO': 'Terminado. Solo admin EAM puede reabrirlo, con un comentario.',
        'RECHAZADO': 'Terminado. Solo admin EAM puede reabrirlo, con un comentario.',
    }

    comentario = forms.CharField(
        label='Comentario o motivo', required=False,
        widget=forms.Textarea(attrs={'rows': 2}),
        help_text='Queda en el historial. Obligatorio para devolver al técnico, rechazar o reabrir.',
    )

    class Meta:
        model = Reclamo
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Los reclamos usan UUID: el id existe antes de guardar, por eso no sirve "instance.pk"
        self.es_nuevo = self.instance._state.adding
        if self.es_nuevo:
            ayudas = {
                'descripcion': 'Qué se observó y dónde. El número, el plazo y el estado los completa el sistema.',
                'equipo_etc': 'Elegí un ETC o un componente de regulador (uno solo).',
                'responsable_asignado': 'Opcional: si lo asignás ahora, el reclamo nace «Asignado».',
            }
            for campo, texto in ayudas.items():
                if campo in self.fields:
                    self.fields[campo].help_text = texto
            if 'componente' in self.fields:
                self.fields['componente'].label = 'Componente de regulador'
            return
        if 'estado' in self.fields:
            # Solo los estados a los que este usuario puede llevarlo desde el actual
            posibles = reclamos.estados_posibles(self.instance, self.usuario)
            self.fields['estado'].choices = [(v, t) for v, t in Reclamo.ESTADO if v in posibles]
            self.fields['estado'].help_text = self.AYUDA_ESTADO.get(self.instance.estado, '')
        # En la lista: no se reasigna lo terminado ni lo que espera validación
        if self.instance.estado in (*reclamos.ESTADOS_FINALES, 'PENDIENTE_VALIDACION'):
            for campo in ('agencia_responsable', 'responsable_asignado'):
                if campo in self.fields:
                    self.fields[campo].disabled = True

    def cambios(self):
        campos_modelo = {f.name for f in Reclamo._meta.fields}
        return {c: self.cleaned_data[c] for c in self.changed_data
                if c in campos_modelo and c in self.cleaned_data}

    def clean(self):
        datos = super().clean()
        try:
            if self.es_nuevo:
                # preparar_nuevo valida lo mismo que la API (equipo, agencias, personal)
                self.datos_nuevos = reclamos.preparar_nuevo(
                    self.usuario, {c: datos.get(c) for c in self.CAMPOS_ALTA})
            else:
                reclamos.planificar(self.instance, self.usuario, self.cambios(), datos.get('comentario', ''))
        except reclamos.ReglaReclamo as e:
            self.add_error(e.campo if e.campo in self.fields else None, e.mensaje)
        return datos


class HistorialReclamoInline(admin.TabularInline):
    """Línea de tiempo del reclamo. Solo lectura: el historial no se edita."""
    model = HistorialReclamo
    extra = 0
    can_delete = False
    ordering = ('fecha', 'id')
    fields = readonly_fields = ('fecha', 'quien', 'cambio', 'detalle_y_comentario')
    verbose_name = 'movimiento'
    verbose_name_plural = 'Historial (quién hizo qué y cuándo)'

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description='Usuario')
    def quien(self, obj):
        return obj.usuario_nombre or '—'

    @admin.display(description='Cambio de estado')
    def cambio(self, obj):
        if not obj.estado_nuevo:
            return '—'
        if not obj.estado_anterior:
            return etiqueta(obj.estado_nuevo, obj.get_estado_nuevo_display(), 'estado')
        return format_html('{} <span class="sg-muted">→</span> {}',
                           etiqueta(obj.estado_anterior, obj.get_estado_anterior_display(), 'estado'),
                           etiqueta(obj.estado_nuevo, obj.get_estado_nuevo_display(), 'estado'))

    @admin.display(description='Detalle')
    def detalle_y_comentario(self, obj):
        # <span> y no <div>: el admin envuelve los campos de solo lectura en un <p>
        partes = format_html_join('', '<span class="sg-historial-linea">{}</span>',
                                  ((linea,) for linea in obj.detalle.splitlines() if linea))
        if obj.comentario:
            partes = format_html('{}<span class="sg-historial-linea sg-historial-comentario">«{}»</span>',
                                 partes, obj.comentario)
        return partes or '—'


@admin.register(Reclamo)
class ReclamoAdmin(ExportarExcelMixin, admin.ModelAdmin):
    form = ReclamoAdminForm
    inlines = (HistorialReclamoInline,)
    list_display = ('id_reclamo', 'equipo', 'estado_badge', 'prioridad_badge', 'plazo',
                    'agencia_responsable', 'responsable_asignado')
    # Asignar agencia y técnico desde la lista, sin abrir cada reclamo
    list_editable = ('agencia_responsable', 'responsable_asignado')
    list_filter = (BandejaReclamosFilter, 'estado', 'prioridad', 'origen_reclamo',
                   'agencia_responsable', 'fecha_reclamo')
    list_select_related = ('componente__sitio', 'equipo_etc', 'agencia_responsable', 'responsable_asignado')
    search_fields = ('id_reclamo', 'descripcion', 'componente__id_componente', 'componente__sitio__id_sitio',
                     'equipo_etc__nro_equipo')
    autocomplete_fields = ('componente', 'equipo_etc')
    list_per_page = 25
    actions = ('validar_y_cerrar', 'exportar_excel')
    nombre_excel = 'reclamos'
    columnas_excel = (
        ('Reclamo', 'id_reclamo'),
        ('Equipo', lambda r: f'ETC {r.equipo_etc.nro_equipo}' if r.equipo_etc
         else f'Regulador {r.componente.sitio.id_sitio}' if r.componente else None),
        ('Estado', 'estado'), ('Prioridad', 'prioridad'),
        ('Origen', 'origen_reclamo'), ('Descripción', 'descripcion'), ('Recibido', 'fecha_reclamo'),
        ('Fecha límite', 'fecha_limite'), ('Agencia', 'agencia_responsable.nombre'),
        ('Técnico asignado', 'responsable_asignado.nombre_completo'), ('Asignado', 'fecha_asignacion'),
        ('Trabajo enviado', 'fecha_ejecucion'), ('Validado', 'fecha_validacion'),
        ('Validó', 'validado_por.username'), ('Cerrado', 'fecha_cierre'),
        ('En plazo', lambda r: r.fecha_ejecucion <= r.fecha_limite if r.fecha_ejecucion and r.fecha_limite else None),
        ('Observaciones del cierre', 'observaciones_cierre'), ('Motivo de rechazo', 'motivo_rechazo'),
    )

    def queryset_excel(self, queryset):
        return queryset.select_related('componente__sitio', 'equipo_etc', 'agencia_responsable',
                                       'responsable_asignado', 'validado_por')

    # Campos ocultos a propósito (siguen en la base): requiere_intervencion, resultado
    # y tipo_reclamo no los usa ninguna regla; la foto "antes" se ve en la galería; el
    # origen (verificación, equipo) se muestra resumido y no se edita.
    SECCION_EVIDENCIA = ('Evidencia del técnico', {
        'fields': ('vista_fotos', 'vista_ubicacion', 'observaciones_cierre'),
    })
    fieldsets = (
        ('Gestión', {
            'fields': ('estado', 'comentario', 'prioridad', 'agencia_responsable', 'responsable_asignado'),
        }),
        ('Reclamo', {
            'fields': ('id_reclamo', 'vista_origen', 'descripcion', 'fecha_limite'),
        }),
        ('Seguimiento', {
            'fields': ('vista_seguimiento',),
        }),
    )
    add_fieldsets = (
        ('Nuevo reclamo', {
            'fields': ('descripcion', 'prioridad', 'equipo_etc', 'componente',
                       'agencia_responsable', 'responsable_asignado'),
        }),
    )
    # Una vez creado: el número, el origen y lo que cargó el técnico solo se consultan
    readonly_fields = ('id_reclamo', 'vista_origen', 'descripcion', 'fecha_reclamo', 'fecha_limite',
                       'observaciones_cierre', 'vista_fotos', 'vista_ubicacion', 'vista_seguimiento')

    def get_inlines(self, request, obj):
        return self.inlines if obj is not None else ()   # un reclamo nuevo no tiene historial

    def change_view(self, request, object_id, form_url='', extra_context=None):
        extra_context = {**(extra_context or {}), 'show_save_and_add_another': False}
        return super().change_view(request, object_id, form_url, extra_context)

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return self.add_fieldsets
        if not (obj.foto_evidencia_antes or obj.foto_evidencia_despues):
            return self.fieldsets
        # Con algo que validar, la evidencia va primero; si no, al final
        if obj.estado == 'PENDIENTE_VALIDACION':
            return (self.SECCION_EVIDENCIA, *self.fieldsets)
        return (*self.fieldsets, self.SECCION_EVIDENCIA)

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        campos = self.readonly_fields
        if obj.estado in reclamos.ESTADOS_FINALES:
            campos += ('prioridad', 'agencia_responsable', 'responsable_asignado')
        elif obj.estado == 'PENDIENTE_VALIDACION':
            # Hay que validarlo o devolverlo antes de reasignarlo
            campos += ('agencia_responsable', 'responsable_asignado')
        return campos

    def get_queryset(self, request):
        # Mismo alcance por rol que la API; primero lo que requiere acción.
        # Sin super(): el get_queryset de Django ordena antes de que exista la anotación.
        qs = self.model._default_manager.get_queryset().annotate(orden_bandeja=Case(
            When(estado='PENDIENTE_VALIDACION', then=Value(0)),
            When(estado__in=reclamos.ESTADOS_ACTIVOS, then=Value(1)),
            default=Value(2), output_field=IntegerField(),
        ))
        return filtrar_reclamos_por_rol(request.user, qs.order_by(*self.get_ordering(request)))

    def get_ordering(self, request):
        return ('orden_bandeja', 'fecha_limite', '-fecha_reclamo')

    # --- Indicadores ---
    def get_urls(self):
        propias = [path('indicadores/', self.admin_site.admin_view(self.vista_indicadores),
                        name='operaciones_reclamo_indicadores')]
        return propias + super().get_urls()

    def vista_indicadores(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        base = filtrar_reclamos_por_rol(request.user, Reclamo.objects.all())
        contexto = {
            **self.admin_site.each_context(request),
            'title': 'Indicadores de reclamos',
            'opts': self.model._meta,
            'ind': indicadores.calcular(base, request.GET.get('periodo', indicadores.PERIODO_POR_DEFECTO)),
            'lista_url': 'admin:operaciones_reclamo_changelist',
        }
        return TemplateResponse(request, 'admin/operaciones/reclamo/indicadores.html', contexto)

    # --- Formularios con las reglas del servicio ---
    def _form_del_usuario(self, request):
        return type('ReclamoAdminFormUsuario', (ReclamoAdminForm,), {'usuario': request.user})

    def get_form(self, request, obj=None, **kwargs):
        kwargs['form'] = self._form_del_usuario(request)
        return super().get_form(request, obj, **kwargs)

    def get_changelist_form(self, request, **kwargs):
        kwargs['form'] = self._form_del_usuario(request)
        return super().get_changelist_form(request, **kwargs)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # El supervisor solo ofrece agencias y técnicos de su zona (más los ya cargados,
        # para que la fila no quede inválida si admin EAM asignó a alguien de afuera)
        if not request.user.es_admin_eam and db_field.name in ('agencia_responsable', 'responsable_asignado'):
            mias = agencias_del_usuario(request.user)
            visibles = filtrar_reclamos_por_rol(request.user, Reclamo.objects.all())
            if mias is None:   # opera todo el departamento
                kwargs['queryset'] = (Agencia.objects.all() if db_field.name == 'agencia_responsable'
                                      else Personal.objects.filter(
                                          Q(activo=True) | Q(reclamos_asignados__in=visibles)).distinct())
            elif db_field.name == 'agencia_responsable':
                kwargs['queryset'] = Agencia.objects.filter(
                    Q(id__in=mias) | Q(reclamos_responsable__in=visibles)).distinct()
            else:
                kwargs['queryset'] = Personal.objects.filter(
                    Q(activo=True, agencia_id__in=mias) | Q(reclamos_asignados__in=visibles)).distinct()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        comentario = form.cleaned_data.get('comentario', '')
        if change:
            # No se guarda el objeto del formulario: el cambio lo aplica el servicio
            # (vuelve a validar sobre el estado actual de la base y registra el historial)
            try:
                reclamos.actualizar(obj, request.user, form.cambios(), comentario)
            except reclamos.ReglaReclamo as e:
                # Solo si otro usuario lo cambió entre que se abrió y se guardó el formulario
                request._reclamo_sin_guardar = True
                self.message_user(request, f'No se guardó {obj.id_reclamo}: {e.mensaje}', messages.ERROR)
            return
        # Alta: número, origen, estado y plazo los completa el servicio (preparar_nuevo)
        for campo, valor in form.datos_nuevos.items():
            setattr(obj, campo, valor)
        obj.fecha_limite = reclamos.calcular_fecha_limite(timezone.now(), obj.prioridad)
        super().save_model(request, obj, form, change)
        reclamos.registrar(obj, request.user, estado_nuevo=obj.estado, detalle='Cargado a mano desde el admin')

    def message_user(self, request, message, level=messages.INFO, *args, **kwargs):
        # Si el servicio rechazó el cambio, no mostrar además "se modificó con éxito"
        if getattr(request, '_reclamo_sin_guardar', False) and level == messages.SUCCESS:
            return
        super().message_user(request, message, level, *args, **kwargs)

    def has_delete_permission(self, request, obj=None):
        # Un reclamo no se borra: se rechaza con motivo. Solo admin EAM, para limpiar errores.
        return request.user.es_admin_eam and super().has_delete_permission(request, obj)

    # --- Columnas ---
    @admin.display(description='Equipo', ordering='componente__sitio__id_sitio')
    def equipo(self, obj):
        if obj.equipo_etc:
            return f'ETC {obj.equipo_etc.nro_equipo}'
        return f'Regulador {obj.componente.sitio.id_sitio}' if obj.componente else '—'

    @admin.display(description='Estado', ordering='estado')
    def estado_badge(self, obj):
        return etiqueta(obj.estado, obj.get_estado_display(), 'estado')

    @admin.display(description='Prioridad', ordering='prioridad')
    def prioridad_badge(self, obj):
        return etiqueta(obj.prioridad, obj.get_prioridad_display(), 'prioridad')

    @admin.display(description='Plazo', ordering='fecha_limite')
    def plazo(self, obj):
        if obj.estado not in reclamos.ESTADOS_ACTIVOS or obj.fecha_limite is None:
            return '—'
        restante = obj.fecha_limite - timezone.now()
        if restante.total_seconds() < 0:
            return format_html('<span class="sg-badge sg-plazo-vencido">Vencido hace {}</span>',
                               indicadores.texto_duracion(-restante))
        clase = 'sg-plazo-proximo' if restante.total_seconds() < 86400 else 'sg-plazo-ok'
        return format_html('<span class="sg-badge {}">Vence en {}</span>', clase, indicadores.texto_duracion(restante))

    @admin.display(description='Fotos del técnico')
    def vista_fotos(self, obj):
        return galeria(('Antes (al iniciar)', obj.foto_evidencia_antes),
                       ('Después (trabajo terminado)', obj.foto_evidencia_despues))

    @admin.display(description='Ubicación al enviar')
    def vista_ubicacion(self, obj):
        return insignia_distancia(
            obj.distancia_evidencia_m, obj.ubicacion_evidencia, obj.precision_evidencia_m,
            'Sin GPS' if obj.foto_evidencia_despues else 'Todavía no se envió la evidencia')

    @admin.display(description='Origen')
    def vista_origen(self, obj):
        def enlace(nombre_url, objeto, texto):
            return format_html('<a href="{}">{}</a>', reverse(nombre_url, args=[objeto.pk]), texto)
        partes = []
        if obj.verificacion_etc_id:
            partes.append(format_html('Verificación {}', enlace('admin:operaciones_verificacionetc_change',
                                                               obj.verificacion_etc, obj.verificacion_etc.id_verificacion)))
        elif obj.verificacion_id:
            partes.append(format_html('Verificación {}', enlace('admin:operaciones_verificacion_change',
                                                               obj.verificacion, obj.verificacion.id_verificacion)))
        else:
            partes.append(obj.get_origen_reclamo_display())
        if obj.equipo_etc_id:
            partes.append(enlace('admin:inventario_equipoetc_change', obj.equipo_etc, f'ETC {obj.equipo_etc.nro_equipo}'))
        if obj.componente_id:
            partes.append(enlace('admin:inventario_componente_change', obj.componente,
                                 f'Regulador {obj.componente.sitio.id_sitio} ({obj.componente.id_componente})'))
        return format_html_join(' · ', '{}', ((p,) for p in partes))

    @admin.display(description='Fechas')
    def vista_seguimiento(self, obj):
        """Las fechas del recorrido en una sola tabla (solo las que ocurrieron)."""
        validado = obj.fecha_validacion and format_html(
            '{} <span class="sg-muted">por {}</span>', date_format(timezone.localtime(obj.fecha_validacion),
                                                                    'DATETIME_FORMAT'),
            obj.validado_por.get_full_name() or obj.validado_por.username if obj.validado_por else '—')
        filas = [
            ('Recibido', obj.fecha_reclamo), ('Asignado', obj.fecha_asignacion), ('Iniciado', obj.fecha_inicio),
            ('Enviado a validación', obj.fecha_ejecucion), ('Validado', validado),
            ('Rechazado' if obj.estado == 'RECHAZADO' else 'Cerrado', obj.fecha_cierre),
        ]
        filas = [(t, v if not hasattr(v, 'tzinfo') else date_format(timezone.localtime(v), 'DATETIME_FORMAT'))
                 for t, v in filas if v]
        if obj.estado == 'RECHAZADO' and obj.motivo_rechazo:
            filas.append(('Motivo del rechazo', obj.motivo_rechazo))
        return format_html('<table class="sg-seguimiento">{}</table>',
                           format_html_join('', '<tr><th>{}</th><td>{}</td></tr>', filas))

    @admin.action(description='Validar y cerrar los reclamos seleccionados')
    def validar_y_cerrar(self, request, queryset):
        cerrados, errores = 0, []
        for reclamo in queryset.filter(estado='PENDIENTE_VALIDACION'):
            try:
                reclamos.actualizar(reclamo, request.user, {'estado': 'CERRADO'})
                cerrados += 1
            except reclamos.ReglaReclamo as e:
                errores.append(f'{reclamo.id_reclamo}: {e.mensaje}')
        omitidos = queryset.exclude(estado='PENDIENTE_VALIDACION').count()
        self.message_user(request, f'{cerrados} reclamo(s) validados y cerrados.', messages.SUCCESS)
        if omitidos:
            self.message_user(
                request, f'{omitidos} reclamo(s) omitidos: solo se cierran los pendientes de validación.',
                messages.WARNING,
            )
        for error in errores:
            self.message_user(request, error, messages.ERROR)



@admin.register(Aviso)
class AvisoAdmin(admin.ModelAdmin):
    """Los avisos de cada supervisor: solo los propios, sin cargar ni editar."""
    list_display = ('marca', 'titulo', 'equipo', 'creado', 'leido')
    list_display_links = None
    list_filter = (('leido', admin.EmptyFieldListFilter), 'tipo', 'urgente')
    search_fields = ('titulo', 'detalle', 'reclamo__id_reclamo')
    actions = ('marcar_leidos',)
    list_per_page = 50

    def _puede(self, request):
        return request.user.is_active and request.user.is_staff and request.user.es_supervisor

    def has_module_permission(self, request):
        return self._puede(request)

    def has_view_permission(self, request, obj=None):
        return self._puede(request) and (obj is None or obj.usuario_id == request.user.pk)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        avisos.revisar_vencidos()
        return (super().get_queryset(request).filter(usuario=request.user)
                .select_related('reclamo__equipo_etc', 'reclamo__componente__sitio'))

    @admin.display(description='')
    def marca(self, obj):
        icono = 'fa-exclamation-circle sg-aviso-urgente' if obj.urgente else 'fa-bell'
        return format_html('<i class="fas {}" title="{}"></i>', icono, obj.get_tipo_display())

    @admin.display(description='Equipo')
    def equipo(self, obj):
        return format_html('<a href="{}">{}</a>',
                           reverse('admin:operaciones_aviso_abrir', args=[obj.pk]), avisos.nombre_equipo(obj.reclamo))

    @admin.action(description='Marcar como leídos')
    def marcar_leidos(self, request, queryset):
        n = queryset.filter(leido__isnull=True).update(leido=timezone.now())
        self.message_user(request, f'{n} aviso(s) marcados como leídos.', messages.SUCCESS)

    def get_urls(self):
        propias = [
            path('<int:pk>/abrir/', self.admin_site.admin_view(self.abrir), name='operaciones_aviso_abrir'),
            path('leer-todos/', self.admin_site.admin_view(self.leer_todos), name='operaciones_aviso_leer_todos'),
        ]
        return propias + super().get_urls()

    def abrir(self, request, pk):
        """Marca el aviso como leído y lleva al reclamo."""
        aviso = get_object_or_404(Aviso, pk=pk, usuario=request.user)
        if aviso.leido is None:
            aviso.leido = timezone.now()
            aviso.save(update_fields=['leido'])
        return redirect('admin:operaciones_reclamo_change', aviso.reclamo_id)

    def leer_todos(self, request):
        if request.method != 'POST':
            raise PermissionDenied
        request.user.avisos.filter(leido__isnull=True).update(leido=timezone.now())
        return redirect('admin:index')
