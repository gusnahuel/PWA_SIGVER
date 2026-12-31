"""Datos de las pruebas en el navegador: un sitio con su regulador, un ETC con un reclamo y dos usuarios.

Además, un reclamo vencido sin técnico (sin equipo, para no tocar el mapa): el aviso para el supervisor.
"""
from datetime import timedelta

from django.contrib.gis.geos import Point
from django.utils import timezone

from apps.inventario.models import (
    Agencia, Alimentador, Componente, ElementoEquipo, EquipoETC, Personal, SeccionRegional, Sitio, SubEstacion,
)
from apps.operaciones.models import Reclamo
from apps.usuarios.models import Usuario

CLAVE = 'Clave-e2e-123'
seccion = SeccionRegional.objects.create(nombre='Sección E2E', codigo='E2E')
agencia = Agencia.objects.create(id_seccion='E2E/01', nombre='Agencia E2E', seccion_regional=seccion)
alimentador = Alimentador.objects.create(codigo='E2ESE_01', subestacion=SubEstacion.objects.create(codigo='E2ESE'))
sitio = Sitio.objects.create(id_sitio='SIT-E2E', alimentador=alimentador, agencia=agencia,
                             ubicacion_base=Point(-57.6, -25.3))
componente = Componente.objects.create(id_componente='COMP-E2E', sitio=sitio)
for fase in 'RST':
    ElementoEquipo.objects.create(componente=componente, identificador_elemento=f'Fase {fase}',
                                  marca='COOPER', numero_serie=f'E2E-{fase}')
etc = EquipoETC.objects.create(nro_equipo='ETC-E2E', alimentador=alimentador, ubicacion=Point(-57.61, -25.31))
tecnico = Usuario.objects.create_user('tec_e2e', password=CLAVE, rol='tecnico_campo')
personal = Personal.objects.create(id_personal='PER-E2E', nombre_completo='Técnico E2E', agencia=agencia,
                                   usuario=tecnico)
Reclamo.objects.create(id_reclamo='REC-E2E', equipo_etc=etc, descripcion='No responde al telemando',
                       prioridad='ALTA', estado='ASIGNADO', agencia_responsable=agencia,
                       responsable_asignado=personal, fecha_limite=timezone.now() + timedelta(days=2))
supervisor = Usuario.objects.create_user('sup_e2e', password=CLAVE, rol='supervisor_zona')
supervisor.agencias_asignadas.add(agencia)
Reclamo.objects.create(id_reclamo='REC-E2E-VENCIDO', descripcion='Poste inclinado', prioridad='MEDIA',
                       estado='ABIERTO', agencia_responsable=agencia,
                       fecha_limite=timezone.now() - timedelta(days=1))
