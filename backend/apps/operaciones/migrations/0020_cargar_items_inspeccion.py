"""
Migración de datos: lista de chequeo inicial de la inspección visual.

Es una propuesta basada en la práctica habitual de mantenimiento de
reguladores de tensión y equipos telecomandados, a confirmar con el manual de
operaciones de la ANDE. Se ajusta desde el admin (Ítems de inspección) sin
tocar código.

En el ETC no se repite lo que ya está en el catálogo de fallas (puerta sin
cerradura F10, sin puesta a tierra F13, cable umbilical F14, insectos F15).
"""

from django.db import migrations

ITEMS = [
    # Regulador
    ('R-T01', 'REGULADOR', 'Tanque', 'Nivel de aceite correcto'),
    ('R-T02', 'REGULADOR', 'Tanque', 'Sin fugas de aceite'),
    ('R-T03', 'REGULADOR', 'Tanque', 'Tanque sin corrosión ni golpes'),
    ('R-T04', 'REGULADOR', 'Tanque', 'Válvula de alivio de presión sin actuar'),
    ('R-A01', 'REGULADOR', 'Aisladores y descargadores', 'Bushings sin fisuras, contaminación ni marcas de descarga'),
    ('R-A02', 'REGULADOR', 'Aisladores y descargadores', 'Descargadores en buen estado'),
    ('R-A03', 'REGULADOR', 'Aisladores y descargadores', 'Desconectador de los descargadores sin actuar'),
    ('R-B01', 'REGULADOR', 'Seccionadores de bypass', 'Posición correcta: bypass abierto, seccionadores del equipo cerrados'),
    ('R-B02', 'REGULADOR', 'Seccionadores de bypass', 'Contactos y aisladores de los seccionadores en buen estado'),
    ('R-P01', 'REGULADOR', 'Puesta a tierra', 'Bajadas a tierra del tanque completas y conectadas'),
    ('R-P02', 'REGULADOR', 'Puesta a tierra', 'Puesta a tierra del gabinete de control conectada'),
    ('R-P03', 'REGULADOR', 'Puesta a tierra', 'Puesta a tierra de los descargadores conectada'),
    ('R-C01', 'REGULADOR', 'Gabinete de control', 'Gabinete cerrado, con cerradura y sellado'),
    ('R-C02', 'REGULADOR', 'Gabinete de control', 'Sin humedad ni insectos en el gabinete'),
    ('R-C03', 'REGULADOR', 'Gabinete de control', 'Cable de control sin daños'),
    ('R-E01', 'REGULADOR', 'Estructura y sitio', 'Plataforma y postes sin fisuras ni inclinación'),
    ('R-E02', 'REGULADOR', 'Estructura y sitio', 'Vegetación controlada'),
    ('R-E03', 'REGULADOR', 'Estructura y sitio', 'Señalización de peligro presente'),
    ('R-E04', 'REGULADOR', 'Estructura y sitio', 'Valla perimetral en buen estado'),
    # ETC
    ('E-M01', 'ETC', 'Mecánica', 'Indicador de posición visible y coincide con el estado'),
    ('E-M02', 'ETC', 'Mecánica', 'Palanca de disparo manual en posición normal'),
    ('E-M03', 'ETC', 'Mecánica', 'Presión de gas SF6 correcta'),
    ('E-G01', 'ETC', 'Gabinete', 'Sin humedad en el gabinete'),
    ('E-X01', 'ETC', 'Aisladores y conexiones', 'Bushings y aisladores sin fisuras ni marcas de descarga'),
    ('E-X02', 'ETC', 'Aisladores y conexiones', 'Descargadores en buen estado'),
    ('E-X03', 'ETC', 'Aisladores y conexiones', 'Conexiones sin signos de calentamiento'),
    ('E-S01', 'ETC', 'Sitio', 'Vegetación a distancia segura'),
    ('E-S02', 'ETC', 'Sitio', 'Señalización de peligro presente'),
]


def cargar_items(apps, schema_editor):
    ItemInspeccion = apps.get_model('operaciones', 'ItemInspeccion')
    for orden, (codigo, tipo, grupo, descripcion) in enumerate(ITEMS, start=1):
        ItemInspeccion.objects.update_or_create(
            codigo=codigo,
            defaults={'tipo_equipo': tipo, 'grupo': grupo, 'descripcion': descripcion,
                      'orden': orden * 10, 'activo': True},
        )


def revertir_items(apps, schema_editor):
    ItemInspeccion = apps.get_model('operaciones', 'ItemInspeccion')
    ItemInspeccion.objects.filter(codigo__in=[c for c, *_ in ITEMS], respuestas__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('operaciones', '0019_inspeccion_y_mediciones'),
    ]

    operations = [
        migrations.RunPython(cargar_items, revertir_items),
    ]
