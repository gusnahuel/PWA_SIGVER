"""
SIGVER - Pruebas de inventario: importación del informe de ANDE y alta de equipos desde la PWA.
"""
import tempfile
import uuid
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase
from openpyxl import Workbook
from rest_framework.test import APIClient

from apps.usuarios.models import Usuario
from .models import Alimentador, Componente, EquipoETC, SeccionRegional, Sitio, SubEstacion


def informe_de_prueba(ruta):
    """Misma forma que la hoja TAVRIDA: departamento, estación, alimentadores, cerrado/abierto."""
    wb = Workbook()
    ws = wb.active
    filas = [
        ['DEPARTAMENTO DE ITAPUA'],
        [],
        ['SUBESTACION HOHENAU'],
        [None, 'ALIMENTADOR', 'NUMERO ETC', None, None, 'NUMERO ETC'],
        [None, None, 'CERRADO', None, None, 'ABIERTO'],
        [None, 'HOE_01', 42219, None, None, 42220],
        [None, 'TOTAL_HOE', 1, None, None, 1],
        ['DEPARTAMENTO DE ÑEEMBUCU'],
        ['ESTACION VILLALBIN'],
        [None, 'ALIMENTADOR', 'NUMERO ETC', None, None, 'NUMERO ETC'],
        [None, None, 'CERRADO', None, None, 'ABIERTO'],
        [None, 'VIN_01', 50001],
        ['ESTACION/SUBESTACION', 'NUMERO ETC'],
        ['DEPARTAMENTO DE ITAPUA'],
        ['ENCARNACION ', 35],
    ]
    for f in filas:
        ws.append(f)
    wb.save(ruta)


class ImportarInformeAndeTests(TestCase):
    def setUp(self):
        self.enc = SeccionRegional.objects.get_or_create(codigo='ENC', defaults={'nombre': 'Encarnación'})[0]
        self.pil = SeccionRegional.objects.get_or_create(codigo='PIL', defaults={'nombre': 'Pilar'})[0]
        vin = SubEstacion.objects.create(codigo='VIN')
        alim = Alimentador.objects.create(codigo='VIN_01', subestacion=vin)
        EquipoETC.objects.create(nro_equipo='50001', alimentador=alim, estado_seccionador='ABIERTO')
        self.dir = tempfile.TemporaryDirectory()
        self.ruta = Path(self.dir.name) / 'informe.xlsx'
        informe_de_prueba(self.ruta)

    def tearDown(self):
        self.dir.cleanup()

    def importar(self, *extra):
        salida = StringIO()
        call_command('importar_informe_ande', str(self.ruta), *extra, stdout=salida)
        return salida.getvalue()

    def test_carga_nombres_tipo_seccion_y_alimentadores(self):
        self.importar()
        vin = SubEstacion.objects.get(codigo='VIN')
        self.assertEqual((vin.nombre, vin.tipo, vin.seccion_regional), ('Villalbín', 'ESTACION', self.pil))
        self.assertEqual(str(vin), 'Villalbín (VIN)')
        hoe = SubEstacion.objects.get(codigo='HOE')
        self.assertEqual((hoe.nombre, hoe.tipo, hoe.seccion_regional), ('Hohenau', 'SUBESTACION', self.enc))
        self.assertTrue(Alimentador.objects.filter(codigo='HOE_01', subestacion=hoe).exists())

    def test_los_etc_solo_se_informan(self):
        salida = self.importar()
        self.assertIn('Faltan en el sistema: 2 (42219, 42220)', salida)
        self.assertIn('50001: sistema ABIERTO → informe CERRADO', salida)
        self.assertFalse(EquipoETC.objects.filter(nro_equipo='42219').exists())
        self.assertEqual(EquipoETC.objects.get(nro_equipo='50001').estado_seccionador, 'ABIERTO')

    def test_dry_run_no_guarda(self):
        self.importar('--dry-run')
        self.assertFalse(SubEstacion.objects.filter(codigo='HOE').exists())
        self.assertEqual(SubEstacion.objects.get(codigo='VIN').nombre, '')


class AltaDeEquiposTests(TestCase):
    """Los jefes agregan ETC y reguladores desde la PWA (con o sin señal)."""

    @classmethod
    def setUpTestData(cls):
        sub = SubEstacion.objects.create(codigo='TST', nombre='Prueba')
        cls.alimentador = Alimentador.objects.create(codigo='TST_01', subestacion=sub)
        cls.jefe = Usuario.objects.create_user('jefe', password='x', rol='supervisor_zona',
                                               first_name='Ana', last_name='Jefa')
        cls.tecnico = Usuario.objects.create_user('tec', password='x', rol='tecnico_campo')
        Sitio.objects.create(id_sitio='SIT-054', alimentador=cls.alimentador)

    def cliente(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def datos_etc(self, **extra):
        return {'nro_equipo': '99001', 'alimentador': 'TST_01', 'estado_seccionador': 'ABIERTO',
                'gps_latitud': -27.3, 'gps_longitud': -55.9, 'client_uuid': str(uuid.uuid4()), **extra}

    def test_jefe_agrega_etc_y_queda_registrado_quien_y_cuando(self):
        res = self.cliente(self.jefe).post('/api/inventario/equipos/', self.datos_etc(
            cargado_en='2026-11-20T10:00:00Z'), format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['geometry']['coordinates'], [-55.9, -27.3])   # GeoJSON del mapa
        etc = EquipoETC.objects.get(nro_equipo='99001')
        self.assertEqual(etc.cargado_por, self.jefe)
        self.assertEqual(etc.cargado_por_nombre, 'Ana Jefa')
        self.assertEqual(etc.cargado_en.isoformat(), '2026-11-20T10:00:00+00:00')
        self.assertEqual(etc.estado_seccionador, 'ABIERTO')

    def test_tecnico_no_puede_agregar(self):
        res = self.cliente(self.tecnico).post('/api/inventario/equipos/', self.datos_etc(), format='json')
        self.assertEqual(res.status_code, 403)
        self.assertFalse(EquipoETC.objects.exists())

    def test_tecnico_sigue_viendo_el_mapa(self):
        self.assertEqual(self.cliente(self.tecnico).get('/api/inventario/equipos/').status_code, 200)
        self.assertEqual(self.cliente(self.tecnico).get('/api/inventario/alimentadores/').status_code, 200)

    def test_reenvio_sin_senal_no_duplica(self):
        datos = self.datos_etc()
        c = self.cliente(self.jefe)
        self.assertEqual(c.post('/api/inventario/equipos/', datos, format='json').status_code, 201)
        self.assertEqual(c.post('/api/inventario/equipos/', datos, format='json').status_code, 200)
        self.assertEqual(EquipoETC.objects.count(), 1)

    def test_numero_repetido_se_rechaza(self):
        c = self.cliente(self.jefe)
        c.post('/api/inventario/equipos/', self.datos_etc(), format='json')
        res = c.post('/api/inventario/equipos/', self.datos_etc(), format='json')   # otro client_uuid
        self.assertEqual(res.status_code, 400)
        self.assertIn('nro_equipo', res.data)

    def test_sin_gps_se_rechaza(self):
        datos = self.datos_etc()
        del datos['gps_latitud'], datos['gps_longitud']
        res = self.cliente(self.jefe).post('/api/inventario/equipos/', datos, format='json')
        self.assertEqual(res.status_code, 400)

    def test_fecha_futura_del_celular_se_corrige(self):
        self.cliente(self.jefe).post('/api/inventario/equipos/', self.datos_etc(
            cargado_en='2099-01-01T00:00:00Z'), format='json')
        self.assertLess(EquipoETC.objects.get().cargado_en.year, 2099)

    def test_jefe_agrega_regulador_con_numero_siguiente_y_componente(self):
        res = self.cliente(self.jefe).post('/api/inventario/sitios/', {
            'cod_sitio': 'rt-tst-01-01', 'alimentador': 'TST_01', 'configuracion_banco': 'DELTA_ABIERTO',
            'gps_latitud': -27.3, 'gps_longitud': -55.9, 'client_uuid': str(uuid.uuid4()),
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        sitio = Sitio.objects.get(id_sitio='SIT-055')
        self.assertEqual(sitio.cod_sitio, 'RT-TST-01-01')
        self.assertEqual(sitio.cargado_por, self.jefe)
        # El regulador ya se puede verificar desde la PWA
        self.assertEqual(res.data['properties']['componente_id'],
                         str(Componente.objects.get(id_componente='COMP-SIT-055').id))
