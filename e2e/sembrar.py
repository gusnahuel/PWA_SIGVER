"""Datos de las pruebas en el navegador: un sitio con su regulador, un ETC y dos usuarios."""
from django.contrib.gis.geos import Point

from apps.inventario.models import (
    Agencia, Alimentador, Componente, ElementoEquipo, EquipoETC, Personal, SeccionRegional, Sitio, SubEstacion,
)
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
EquipoETC.objects.create(nro_equipo='ETC-E2E', alimentador=alimentador, ubicacion=Point(-57.61, -25.31))
tecnico = Usuario.objects.create_user('tec_e2e', password=CLAVE, rol='tecnico_campo')
Personal.objects.create(id_personal='PER-E2E', nombre_completo='Técnico E2E', agencia=agencia, usuario=tecnico)
supervisor = Usuario.objects.create_user('sup_e2e', password=CLAVE, rol='supervisor_zona')
supervisor.agencias_asignadas.add(agencia)
