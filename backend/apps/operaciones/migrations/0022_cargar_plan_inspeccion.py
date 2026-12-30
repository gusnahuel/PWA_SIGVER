"""
Migración de datos: frecuencia de inspección inicial.

Regulador cada 180 días y ETC cada 90: una propuesta a confirmar con el
manual de operaciones de la ANDE. Se cambia desde el admin (Planes de inspección).
"""

from django.db import migrations

PLANES = {'REGULADOR': 180, 'ETC': 90}


def cargar(apps, schema_editor):
    PlanInspeccion = apps.get_model('operaciones', 'PlanInspeccion')
    for tipo, dias in PLANES.items():
        PlanInspeccion.objects.get_or_create(tipo_equipo=tipo, defaults={'dias_entre_inspecciones': dias})


class Migration(migrations.Migration):

    dependencies = [
        ('operaciones', '0021_maniobra_ajustes_y_plan'),
    ]

    operations = [
        migrations.RunPython(cargar, migrations.RunPython.noop),
    ]
