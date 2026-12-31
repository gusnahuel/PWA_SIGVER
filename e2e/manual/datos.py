"""
Datos de más para las capturas del manual (se cargan después de e2e/sembrar.py):
otros equipos alrededor, con estados distintos, y reclamos del técnico en
cada etapa. Las pruebas en el navegador no los usan.
"""
from datetime import timedelta

from django.contrib.gis.geos import Point
from django.core.files.base import ContentFile
from django.utils import timezone

from apps.inventario.models import Agencia, Alimentador, Componente, EquipoETC, Personal, Sitio
from apps.operaciones.models import Reclamo

agencia = Agencia.objects.get(id_seccion='E2E/01')
alimentador = Alimentador.objects.get(codigo='E2ESE_01')
personal = Personal.objects.get(id_personal='PER-E2E')
ahora = timezone.now()

# ETC alrededor: al día, vencidos, uno abierto y uno con problema
for nro, lng, lat, dias, abierto, problema in [
    ('1021', -57.585, -25.292, 5, False, False),
    ('1022', -57.622, -25.318, 12, True, False),
    ('1023', -57.640, -25.290, None, False, False),
    ('1024', -57.575, -25.320, 40, False, True),
    ('1025', -57.600, -25.335, 8, False, False),
]:
    EquipoETC.objects.create(
        nro_equipo=nro, alimentador=alimentador, ubicacion=Point(lng, lat),
        estado_seccionador='ABIERTO' if abierto else 'CERRADO', tiene_problema_actual=problema,
        fecha_ultima_verificacion=ahora - timedelta(days=dias) if dias is not None else None,
    )

# Otro regulador de la agencia
sitio = Sitio.objects.create(id_sitio='SIT-1102', alimentador=alimentador, agencia=agencia,
                             ubicacion_base=Point(-57.615, -25.282), estado_general='OBSERVADO')
Componente.objects.create(id_componente='COMP-1102', sitio=sitio)

# Reclamos del técnico: uno en proceso (para «Finalizar») y uno para validar (supervisor)
etc_1024 = EquipoETC.objects.get(nro_equipo='1024')
Reclamo.objects.create(
    id_reclamo='REC-2026-0412', equipo_etc=etc_1024, descripcion='Batería baja: no completa el telemando',
    prioridad='CRITICA', estado='EN_PROCESO', agencia_responsable=agencia, responsable_asignado=personal,
    fecha_asignacion=ahora - timedelta(hours=5), fecha_inicio=ahora - timedelta(hours=2),
    fecha_limite=ahora + timedelta(hours=19))
validar = Reclamo.objects.create(
    id_reclamo='REC-2026-0398', equipo_etc=EquipoETC.objects.get(nro_equipo='1022'),
    descripcion='Gabinete sin cierre', prioridad='MEDIA', estado='PENDIENTE_VALIDACION',
    agencia_responsable=agencia, responsable_asignado=personal, fecha_asignacion=ahora - timedelta(days=2),
    fecha_ejecucion=ahora - timedelta(hours=3), observaciones_cierre='Se cambió la cerradura del gabinete.',
    fecha_limite=ahora + timedelta(days=3))
with open('../e2e/pruebas/foto.jpg', 'rb') as foto:
    validar.foto_evidencia_despues.save('evidencia.jpg', ContentFile(foto.read()), save=True)
