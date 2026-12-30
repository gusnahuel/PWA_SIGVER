"""
SIGVER - Admin de Inventario
"""
from django.contrib import admin
from django.contrib.gis.admin import GISModelAdmin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from apps.operaciones.excel import ExportarExcelMixin
from apps.operaciones.historial import historial_etc, historial_regulador
from apps.operaciones.models import Verificacion, VerificacionETC
from apps.operaciones.plan_inspeccion import (
    con_ultima_verificacion_sitio, dias_por_tipo, filtro_vencidos, proxima_inspeccion,
)
from apps.usuarios.permisos import filtrar_personal_por_rol, filtrar_verificaciones_por_rol

from .models import (
    SeccionRegional, Agencia, Personal,
    SubEstacion, Alimentador, Sitio,
    Componente, ElementoEquipo, EquipoETC,
)


@admin.register(SeccionRegional)
class SeccionRegionalAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'nombre')
    search_fields = ('codigo', 'nombre')


@admin.register(Agencia)
class AgenciaAdmin(admin.ModelAdmin):
    list_display = ('id_seccion', 'nombre', 'seccion_regional')
    list_filter = ('seccion_regional',)
    search_fields = ('id_seccion', 'nombre')


class CargaEnCampoAdmin:
    """Quién y cuándo dio de alta el equipo desde la PWA (no se edita)."""
    campos_carga = ('cargado_por_nombre', 'cargado_en')

    def get_readonly_fields(self, request, obj=None):
        return tuple(super().get_readonly_fields(request, obj)) + self.campos_carga

    def save_model(self, request, obj, form, change):
        # Un alta hecha en el admin también queda registrada
        if not change and not obj.cargado_por_id:
            obj.cargado_por = request.user
            obj.cargado_por_nombre = request.user.get_full_name() or request.user.username
            obj.cargado_en = timezone.now()
        super().save_model(request, obj, form, change)


class CargadoEnCampoFilter(admin.SimpleListFilter):
    title = 'origen'
    parameter_name = 'origen'

    def lookups(self, request, model_admin):
        return (('campo', 'Cargado en el sistema'), ('planilla', 'Importado de planillas'))

    def queryset(self, request, queryset):
        if self.value() == 'campo':
            return queryset.filter(cargado_en__isnull=False)
        if self.value() == 'planilla':
            return queryset.filter(cargado_en__isnull=True)
        return queryset


class AccesoPWAFilter(admin.SimpleListFilter):
    title = 'acceso a la app'
    parameter_name = 'acceso'

    def lookups(self, request, model_admin):
        return (('si', 'Puede ingresar'), ('no', 'Sin usuario'))

    def queryset(self, request, queryset):
        if self.value() == 'si':
            return queryset.filter(usuario__isnull=False)
        if self.value() == 'no':
            return queryset.filter(usuario__isnull=True)
        return queryset


@admin.register(Personal)
class PersonalAdmin(admin.ModelAdmin):
    list_display = ('id_personal', 'nombre_completo', 'agencia', 'activo', 'puede_ingresar', 'usuario')
    list_filter = (AccesoPWAFilter, 'agencia', 'activo', 'tipo_participacion')
    list_select_related = ('agencia', 'usuario')
    search_fields = ('id_personal', 'nombre_completo', 'correo')
    autocomplete_fields = ('usuario',)

    @admin.display(boolean=True, description='Puede ingresar')
    def puede_ingresar(self, obj):
        return obj.tiene_acceso

    def get_queryset(self, request):
        # El supervisor administra el personal de sus agencias
        return filtrar_personal_por_rol(request.user, super().get_queryset(request))

    def get_readonly_fields(self, request, obj=None):
        # Vincular una ficha con un usuario da acceso al sistema: solo admin_eam
        if not request.user.es_admin_eam:
            return ('usuario',)
        return ()


@admin.register(SubEstacion)
class SubEstacionAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'nombre', 'tipo', 'seccion_regional')
    list_filter = ('tipo', 'seccion_regional')
    list_select_related = ('seccion_regional',)
    search_fields = ('codigo', 'nombre')


@admin.register(Alimentador)
class AlimentadorAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'subestacion')
    list_filter = ('subestacion',)
    list_select_related = ('subestacion',)
    search_fields = ('codigo', 'subestacion__nombre')


class InspeccionVencidaFilter(admin.SimpleListFilter):
    """Equipos sin verificar o con la inspección vencida según el plan."""
    title = 'inspección'
    parameter_name = 'inspeccion'

    def lookups(self, request, model_admin):
        return [('vencida', 'Vencida o sin verificar'), ('al_dia', 'Al día')]

    def queryset(self, request, queryset):
        if self.value() not in ('vencida', 'al_dia'):
            return queryset
        vencidos = filtro_vencidos(self.model_admin_campo, dias_por_tipo()[self.model_admin_tipo])
        return queryset.filter(vencidos) if self.value() == 'vencida' else queryset.exclude(vencidos)


class VencidaSitios(InspeccionVencidaFilter):
    model_admin_campo, model_admin_tipo = 'ultima_verificacion', 'REGULADOR'


class VencidaETC(InspeccionVencidaFilter):
    model_admin_campo, model_admin_tipo = 'fecha_ultima_verificacion', 'ETC'


class ProximaInspeccionAdmin:
    """Columna «Próxima inspección»: en rojo si venció o nunca se verificó."""
    campo_ultima = tipo_plan = None

    def changelist_view(self, request, extra_context=None):
        self._dias = dias_por_tipo()[self.tipo_plan]
        return super().changelist_view(request, extra_context)

    @admin.display(description='Próxima inspección')
    def proxima(self, obj):
        dias = getattr(self, '_dias', None) or dias_por_tipo()[self.tipo_plan]
        fecha = proxima_inspeccion(getattr(obj, self.campo_ultima), dias)
        if fecha is None:
            return format_html('<span class="sg-badge sg-sitio-critico">{}</span>', 'Nunca verificado')
        if fecha < timezone.localdate():
            return format_html('<span class="sg-badge sg-sitio-critico">Vencida ({})</span>', fecha.strftime('%d/%m/%Y'))
        return fecha.strftime('%d/%m/%Y')

    def proxima_excel(self, obj):
        """Para la exportación: la fecha, o «Nunca verificado»."""
        dias = getattr(self, '_dias', None) or dias_por_tipo()[self.tipo_plan]
        return proxima_inspeccion(getattr(obj, self.campo_ultima), dias) or 'Nunca verificado'

    @admin.action(description='Exportar a Excel', permissions=['view'])
    def exportar_excel(self, request, queryset):
        self._dias = dias_por_tipo()[self.tipo_plan]
        return super().exportar_excel(request, queryset)


class HistorialEquipoAdmin:
    """
    «Historial»: la evolución del equipo visita a visita (gráficos y tabla).
    Las verificaciones que se muestran respetan el alcance por rol.
    """
    tipo_historial = None   # 'REGULADOR' o 'ETC'

    def get_urls(self):
        nombre = f'{self.opts.app_label}_{self.opts.model_name}_historial'
        propias = [path('<uuid:pk>/historial/', self.admin_site.admin_view(self.vista_historial), name=nombre)]
        return propias + super().get_urls()

    def vista_historial(self, request, pk):
        if not self.has_view_permission(request):
            raise PermissionDenied
        equipo = get_object_or_404(self.model, pk=pk)
        if self.tipo_historial == 'ETC':
            qs = VerificacionETC.objects.filter(equipo_etc=equipo)
            filas, graficos = historial_etc(filtrar_verificaciones_por_rol(request.user, qs))
            nombre = f'ETC {equipo.nro_equipo}'
        else:
            qs = Verificacion.objects.filter(sitio=equipo)
            filas, graficos = historial_regulador(filtrar_verificaciones_por_rol(request.user, qs))
            nombre = f'Regulador {equipo.id_sitio}'
        contexto = {
            **self.admin_site.each_context(request),
            'title': f'Historial · {nombre}',
            'opts': self.opts,
            'equipo': equipo,
            'nombre': nombre,
            'tipo': self.tipo_historial,
            'filas': filas,
            'graficos': graficos,
        }
        return TemplateResponse(request, 'admin/inventario/historial.html', contexto)

    @admin.display(description='Historial')
    def historial(self, obj):
        if not obj.pk:
            return '—'
        url = reverse(f'admin:{self.opts.app_label}_{self.opts.model_name}_historial', args=[obj.pk])
        return format_html('<a href="{}"><i class="fas fa-chart-line" aria-hidden="true"></i> Ver historial</a>', url)


@admin.register(Sitio)
class SitioAdmin(HistorialEquipoAdmin, ProximaInspeccionAdmin, ExportarExcelMixin, CargaEnCampoAdmin, GISModelAdmin):
    campo_ultima, tipo_plan, tipo_historial = 'ultima_verificacion', 'REGULADOR', 'REGULADOR'
    list_display = ('id_sitio', 'cod_sitio', 'alimentador', 'agencia', 'estado', 'proxima', 'historial',
                    'cargado_por_nombre')
    actions = ('exportar_excel',)
    nombre_excel = 'reguladores'
    columnas_excel = (
        ('Sitio', 'id_sitio'), ('Código', 'cod_sitio'), ('Alimentador', 'alimentador.codigo'),
        ('Subestación', 'alimentador.subestacion.codigo'), ('Agencia', 'agencia.nombre'),
        ('Banco', 'configuracion_banco'), ('Estado', 'estado_general'),
        ('Última verificación', 'ultima_verificacion'), ('Próxima inspección', 'proxima_excel'),
    )

    def queryset_excel(self, queryset):
        return queryset.select_related('alimentador__subestacion', 'agencia')
    list_filter = ('estado_general', VencidaSitios, CargadoEnCampoFilter, 'agencia', 'alimentador__subestacion')
    list_select_related = ('alimentador', 'agencia')
    search_fields = ('id_sitio', 'cod_sitio')
    readonly_fields = ('historial', 'created_at', 'updated_at')
    list_per_page = 25

    def get_queryset(self, request):
        return con_ultima_verificacion_sitio(super().get_queryset(request))

    @admin.display(description='Estado', ordering='estado_general')
    def estado(self, obj):
        if not obj.estado_general:
            return '—'
        return format_html('<span class="sg-badge sg-sitio-{}">{}</span>',
                           obj.estado_general.lower(), obj.get_estado_general_display())


class ElementoEquipoInline(admin.StackedInline):
    """Marca, modelo y serie del componente: se cargan dentro de su ficha."""
    model = ElementoEquipo
    extra = 0


@admin.register(Componente)
class ComponenteAdmin(admin.ModelAdmin):
    list_display = ('id_componente', 'sitio', 'tipo_componente', 'tipo_conexion', 'estado_componente')
    list_filter = ('tipo_componente', 'tipo_conexion', 'estado_componente')
    list_select_related = ('sitio',)
    search_fields = ('id_componente', 'sitio__id_sitio')
    inlines = [ElementoEquipoInline]


@admin.register(ElementoEquipo)
class ElementoEquipoAdmin(admin.ModelAdmin):
    list_display = ('marca', 'modelo', 'numero_serie', 'componente', 'estado_elemento')
    list_filter = ('marca', 'estado_elemento')
    list_select_related = ('componente',)
    search_fields = ('marca', 'modelo', 'numero_serie')


@admin.register(EquipoETC)
class EquipoETCAdmin(HistorialEquipoAdmin, ProximaInspeccionAdmin, ExportarExcelMixin, CargaEnCampoAdmin,
                     admin.ModelAdmin):
    campo_ultima, tipo_plan, tipo_historial = 'fecha_ultima_verificacion', 'ETC', 'ETC'
    list_display = ('nro_equipo', 'alimentador', 'estado_seccionador', 'tiene_problema_actual',
                    'fecha_ultima_verificacion', 'proxima', 'historial', 'cargado_por_nombre')
    actions = ('exportar_excel',)
    nombre_excel = 'equipos_etc'
    columnas_excel = (
        ('Equipo', 'nro_equipo'), ('Alimentador', 'alimentador.codigo'),
        ('Subestación', 'alimentador.subestacion.codigo'), ('Sitio', 'sitio.id_sitio'),
        ('Seccionador', 'estado_seccionador'), ('Con problema', 'tiene_problema_actual'),
        ('Última verificación', 'fecha_ultima_verificacion'),
        ('Próxima inspección', 'proxima_excel'),
    )
    list_filter = ('estado_seccionador', 'tiene_problema_actual', VencidaETC, CargadoEnCampoFilter,
                   'alimentador__subestacion')
    list_select_related = ('alimentador',)
    search_fields = ('nro_equipo',)
    readonly_fields = ('historial', 'created_at', 'updated_at')
    list_per_page = 25

    def queryset_excel(self, queryset):
        return queryset.select_related('alimentador__subestacion', 'sitio')
