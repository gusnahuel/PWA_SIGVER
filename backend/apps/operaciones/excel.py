"""
SIGVER - Exportación a Excel (.xlsx)

Cada listado del admin que se puede exportar declara sus columnas en
`columnas_excel`: pares (encabezado, valor). El valor es la ruta de un campo
(«sitio.agencia.nombre»), el nombre de un método del admin o una función que
recibe el objeto. Para un campo con opciones se exporta el texto que ve el
usuario («Crítico»), no la clave.

La acción exporta lo seleccionado dentro de lo que el usuario puede ver: el
mismo alcance por rol que el listado.
"""
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from django.contrib import admin
from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

TIPO_XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
ANCHO_MAXIMO = 60
COLOR_ENCABEZADO = PatternFill('solid', fgColor='002F6C')   # --ande-blue (tokens.css)


def valor_de(obj, ruta):
    """Sigue «a.b.c» sobre el objeto; con opciones, el texto visible."""
    if callable(ruta):
        return ruta(obj)
    *camino, ultimo = ruta.split('.')
    for parte in camino:
        obj = getattr(obj, parte, None)
        if obj is None:
            return None
    mostrar = getattr(obj, f'get_{ultimo}_display', None)
    return mostrar() if mostrar else getattr(obj, ultimo, None)


def celda(valor):
    """Lo que Excel entiende: fechas sin zona (en la hora local), números, Sí/No."""
    if isinstance(valor, datetime):
        return timezone.localtime(valor).replace(tzinfo=None) if timezone.is_aware(valor) else valor
    if isinstance(valor, bool):
        return 'Sí' if valor else 'No'
    if isinstance(valor, Decimal):
        return float(valor)
    if valor is None or isinstance(valor, (int, float, str, date)):
        return valor
    return str(valor)


def libro(hojas):
    """hojas: [(título, encabezados, filas)]. Devuelve el .xlsx en bytes."""
    wb = Workbook()
    wb.remove(wb.active)
    for titulo, encabezados, filas in hojas:
        ws = wb.create_sheet(titulo[:31])   # Excel no admite títulos más largos
        ws.append(list(encabezados))
        for fila in filas:
            ws.append([celda(v) for v in fila])
        for c in ws[1]:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = COLOR_ENCABEZADO
            c.alignment = Alignment(vertical='center', wrap_text=True)
        ws.freeze_panes = 'A2'
        if ws.max_row > 1:
            ws.auto_filter.ref = ws.dimensions
        for i, columna in enumerate(ws.iter_cols(), start=1):
            for c in columna[1:]:
                if isinstance(c.value, datetime):
                    c.number_format = 'DD/MM/YYYY HH:MM'
                elif isinstance(c.value, date):
                    c.number_format = 'DD/MM/YYYY'
            largo = max((len(str(c.value)) for c in columna if c.value is not None), default=8)
            ws.column_dimensions[get_column_letter(i)].width = min(max(largo, 8) + 2, ANCHO_MAXIMO)
    salida = BytesIO()
    wb.save(salida)
    return salida.getvalue()


def respuesta_xlsx(nombre, hojas):
    """Descarga «nombre_2026-12-30.xlsx»."""
    respuesta = HttpResponse(libro(hojas), content_type=TIPO_XLSX)
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}_{timezone.localdate():%Y-%m-%d}.xlsx"'
    return respuesta


class ExportarExcelMixin:
    """
    Acción «Exportar a Excel» para un ModelAdmin con `columnas_excel`.
    El admin la nombra en `actions` (Django solo toma las de la clase final).
    """
    columnas_excel = ()
    nombre_excel = 'sigver'

    def queryset_excel(self, queryset):
        """Para agregar select_related/prefetch_related o anotaciones."""
        return queryset

    @admin.action(description='Exportar a Excel', permissions=['view'])
    def exportar_excel(self, request, queryset):
        encabezados = [encabezado for encabezado, _ in self.columnas_excel]
        # Como en list_display, una ruta puede ser también el nombre de un método del admin
        rutas = [getattr(self, ruta) if isinstance(ruta, str) and callable(getattr(self, ruta, None)) else ruta
                 for _, ruta in self.columnas_excel]
        filas = ([valor_de(obj, ruta) for ruta in rutas] for obj in self.queryset_excel(queryset))
        return respuesta_xlsx(self.nombre_excel, [(str(self.model._meta.verbose_name_plural).capitalize(),
                                                   encabezados, filas)])
