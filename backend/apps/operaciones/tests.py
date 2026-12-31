"""
SIGVER - Tests de Operaciones (verificaciones, sincronización offline y reclamos)
"""
import io
import json
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta

from django.contrib.admin.sites import site as admin_site
from django.contrib.gis.geos import Point
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.inventario.models import (
    Agencia, Alimentador, Componente, ElementoEquipo, EquipoETC, Personal, SeccionRegional, SubEstacion,
    Sitio,
)
from apps.usuarios.models import Usuario
from . import avisos, firma, reclamos
from .models import (
    EnsayoPAT, ItemInspeccion, LecturaPAT, LecturaUnidad, MedicionTermografia, PlanInspeccion,
    PuntoInspeccionTermografia,
    Aviso, Reclamo, RespuestaInspeccion, TipoFallaETC, Verificacion, VerificacionETC, nivel_termografico,
)


class BaseSigverTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        seccion = SeccionRegional.objects.create(nombre='Test Sección', codigo='TST')
        cls.agencia = Agencia.objects.create(id_seccion='TST/01', nombre='Agencia Test', seccion_regional=seccion)
        cls.otra_agencia = Agencia.objects.create(id_seccion='TST/02', nombre='Otra', seccion_regional=seccion)
        sub = SubEstacion.objects.create(codigo='TSTSE')
        alim = Alimentador.objects.create(codigo='TSTSE_01', subestacion=sub)
        cls.sitio = Sitio.objects.create(
            id_sitio='SIT-TST-1', alimentador=alim, agencia=cls.agencia,
            ubicacion_base=Point(-56.2, -27.1),
        )
        cls.componente = Componente.objects.create(id_componente='COMP-TST-1', sitio=cls.sitio)
        cls.equipo = EquipoETC.objects.create(nro_equipo='TST-99', alimentador=alim, ubicacion=Point(-56.2, -27.1))
        cls.punto, _ = PuntoInspeccionTermografia.objects.get_or_create(
            id_punto='P-TST', defaults={'fase': 'R', 'tipo_elemento': 'Bushing', 'lado_conexion': 'Fuente'},
        )

        cls.tecnico = Usuario.objects.create_user('tecnico', password='x', rol='tecnico_campo')
        cls.personal_tecnico = Personal.objects.create(
            id_personal='PER-T1', nombre_completo='Técnico Uno', agencia=cls.agencia, usuario=cls.tecnico,
        )
        cls.otro_tecnico = Usuario.objects.create_user('tecnico2', password='x', rol='tecnico_campo')
        cls.personal_otro = Personal.objects.create(
            id_personal='PER-T2', nombre_completo='Técnico Dos', agencia=cls.otra_agencia, usuario=cls.otro_tecnico,
        )
        cls.supervisor = Usuario.objects.create_user('super', password='x', rol='supervisor_zona')
        cls.supervisor.agencias_asignadas.add(cls.agencia)
        cls.consulta = Usuario.objects.create_user('consulta', password='x', rol='consulta')
        cls.sin_personal = Usuario.objects.create_user('huerfano', password='x', rol='tecnico_campo')

    def cliente(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def datos_regulador(self, **extra):
        datos = {
            'id_verificacion': f'VERIF-REG-{uuid.uuid4().hex[:8]}',
            'client_uuid': str(uuid.uuid4()),
            'componente': str(self.componente.id),
            'fecha_verificacion': timezone.now().isoformat(),
            'estado_sitio': 'NORMAL',
            'requiere_reclamo': 'false',
            'prioridad': '',
        }
        datos.update(extra)
        return datos


class VerificacionReguladorTests(BaseSigverTest):
    url = '/api/operaciones/verificaciones/'

    def test_multipart_guarda_termografias_y_pat(self):
        """Antes, las listas anidadas enviadas como JSON en FormData se descartaban en silencio."""
        termos = [{
            'id_medicion': 'TERM-TST-1', 'punto': 'P-TST', 'fecha_hora': timezone.now().isoformat(),
            'temperatura_punto_c': 45.5, 'temperatura_ambiente_c': 30, 'delta_temperatura_c': 15.5,
            'nivel_termografico': 'Nivel 1',
        }]
        ensayos = [{
            'id_ensayo': 'PAT-TST-1', 'fecha_ensayo': timezone.now().isoformat(), 'resultado': 'CONFORME',
            'condicion_suelo': 'Seco',
            'lecturas': [
                {'id_lectura': 'LECT-TST-1', 'tipo_lectura': 'MEDICION', 'distancia_m': 10, 'valor_ohm': 4.2},
                {'id_lectura': 'LECT-TST-2', 'tipo_lectura': 'MEDICION', 'distancia_m': 20, 'valor_ohm': 5.1},
            ],
        }]
        datos = self.datos_regulador(
            mediciones_termografia=json.dumps(termos), ensayos_pat=json.dumps(ensayos),
        )
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)

        verif = Verificacion.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual(verif.sitio, self.sitio)
        self.assertEqual(MedicionTermografia.objects.filter(verificacion=verif).count(), 1)
        ensayo = EnsayoPAT.objects.get(verificacion=verif)
        self.assertEqual(LecturaPAT.objects.filter(ensayo=ensayo).count(), 2)

    def test_reenvio_con_mismo_client_uuid_es_idempotente(self):
        datos = self.datos_regulador()
        c = self.cliente(self.tecnico)
        self.assertEqual(c.post(self.url, datos, format='multipart').status_code, 201)
        res = c.post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Verificacion.objects.filter(client_uuid=datos['client_uuid']).count(), 1)

    def test_error_anidado_no_deja_registros_a_medias(self):
        termos = [{'id_medicion': 'TERM-X', 'punto': 'NO-EXISTE', 'fecha_hora': timezone.now().isoformat()}]
        datos = self.datos_regulador(mediciones_termografia=json.dumps(termos))
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertFalse(Verificacion.objects.filter(client_uuid=datos['client_uuid']).exists())

    def test_responsable_se_toma_del_usuario_autenticado(self):
        datos = self.datos_regulador(responsable=str(self.personal_otro.id))
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        verif = Verificacion.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual(verif.responsable, self.personal_tecnico)
        self.assertEqual(verif.agencia_responsable, self.agencia)

    def test_responsable_null_en_formdata(self):
        datos = self.datos_regulador(responsable='null')
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)

    def test_usuario_sin_personal_recibe_error_claro(self):
        res = self.cliente(self.sin_personal).post(self.url, self.datos_regulador(), format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('responsable', res.data)

    def test_rol_consulta_no_puede_crear(self):
        res = self.cliente(self.consulta).post(self.url, self.datos_regulador(), format='multipart')
        self.assertEqual(res.status_code, 403)

    def test_verificaciones_no_se_pueden_borrar_por_api(self):
        datos = self.datos_regulador()
        c = self.cliente(self.tecnico)
        c.post(self.url, datos, format='multipart')
        verif = Verificacion.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual(c.delete(f'{self.url}{verif.id}/').status_code, 405)

    def test_reclamo_automatico(self):
        datos = self.datos_regulador(requiere_reclamo='true', prioridad='ALTA')
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        reclamo = Reclamo.objects.get(id_reclamo=f"REC-REG-{datos['id_verificacion']}")
        self.assertEqual(reclamo.prioridad, 'ALTA')
        self.assertEqual(reclamo.agencia_responsable, self.sitio.agencia)
        # Nace sin técnico: lo asigna el supervisor (quien verifica no siempre repara)
        self.assertIsNone(reclamo.responsable_asignado)
        self.assertEqual(reclamo.estado, 'ABIERTO')
        self.assertEqual(reclamo.verificacion.id_verificacion, datos['id_verificacion'])
        self.assertEqual(reclamo.historial.get().usuario, self.tecnico)


class VerificacionETCTests(BaseSigverTest):
    url = '/api/operaciones/verificaciones-etc/'

    def test_crear_actualiza_estado_del_equipo(self):
        datos = {
            'id_verificacion': 'VERIF-ETC-TST', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'true', 'observaciones': 'x', 'requiere_reclamo': 'false', 'prioridad': '',
        }
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.equipo.refresh_from_db()
        self.assertTrue(self.equipo.tiene_problema_actual)
        self.assertIsNotNone(self.equipo.fecha_ultima_verificacion)
        self.assertEqual(VerificacionETC.objects.get(client_uuid=datos['client_uuid']).responsable,
                         self.personal_tecnico)

    def test_reclamo_de_etc_queda_vinculado_al_equipo(self):
        datos = {
            'id_verificacion': 'VERIF-ETC-REC', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'true', 'observaciones': 'x', 'requiere_reclamo': 'true', 'prioridad': 'ALTA',
        }
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        reclamo = Reclamo.objects.get(id_reclamo='REC-ETC-VERIF-ETC-REC')
        self.assertEqual(reclamo.equipo_etc, self.equipo)
        self.assertEqual(reclamo.verificacion_etc.client_uuid, uuid.UUID(datos['client_uuid']))
        self.assertEqual(self.equipo.reclamos.count(), 1)
        entrada = reclamo.historial.get()
        self.assertEqual((entrada.estado_nuevo, entrada.usuario), ('ABIERTO', self.tecnico))


class ReclamoPermisosTests(BaseSigverTest):
    url = '/api/operaciones/reclamos/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.reclamo_propio = Reclamo.objects.create(
            id_reclamo='REC-1', descripcion='a', agencia_responsable=cls.agencia,
            responsable_asignado=cls.personal_tecnico,
        )
        cls.reclamo_ajeno = Reclamo.objects.create(
            id_reclamo='REC-2', descripcion='b', agencia_responsable=cls.otra_agencia,
            responsable_asignado=cls.personal_otro,
        )

    def ids(self, res):
        return {r['id_reclamo'] for r in res.data['results']}

    def test_tecnico_solo_ve_sus_reclamos(self):
        res = self.cliente(self.tecnico).get(self.url)
        self.assertEqual(self.ids(res), {'REC-1'})

    def test_supervisor_ve_los_de_su_agencia(self):
        res = self.cliente(self.supervisor).get(self.url)
        self.assertEqual(self.ids(res), {'REC-1'})

    def test_supervisor_ve_los_que_no_tienen_agencia(self):
        Reclamo.objects.create(id_reclamo='REC-SIN', descripcion='c')
        res = self.cliente(self.supervisor).get(self.url)
        self.assertEqual(self.ids(res), {'REC-1', 'REC-SIN'})
        # un técnico no los ve si no están asignados a él
        self.assertEqual(self.ids(self.cliente(self.tecnico).get(self.url)), {'REC-1'})

    def test_tecnico_no_puede_resolver_directamente(self):
        # Segregación de funciones: resolver o cerrar es tarea del supervisor
        res = self.cliente(self.tecnico).patch(
            f'{self.url}{self.reclamo_propio.id}/',
            {'estado': 'CERRADO', 'fecha_ejecucion': timezone.now().isoformat()}, format='json',
        )
        self.assertEqual(res.status_code, 403)

    def test_tecnico_no_puede_tocar_reclamo_ajeno(self):
        res = self.cliente(self.tecnico).patch(
            f'{self.url}{self.reclamo_ajeno.id}/', {'estado': 'EN_PROCESO'}, format='json',
        )
        self.assertEqual(res.status_code, 404)

    def test_tecnico_no_puede_cerrar_ni_reasignar(self):
        c = self.cliente(self.tecnico)
        url = f'{self.url}{self.reclamo_propio.id}/'
        self.assertEqual(c.patch(url, {'estado': 'CERRADO'}, format='json').status_code, 403)
        self.assertEqual(
            c.patch(url, {'responsable_asignado': str(self.personal_otro.id)}, format='json').status_code, 403,
        )
        self.assertEqual(c.delete(url).status_code, 405)

    def test_filtro_con_uuid_invalido_no_rompe(self):
        res = self.cliente(self.tecnico).get(self.url + '?responsable_asignado=null')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.ids(res), set())


def imagen_de_prueba(nombre='evidencia.jpg'):
    buffer = io.BytesIO()
    Image.new('RGB', (10, 10), 'blue').save(buffer, format='JPEG')
    return SimpleUploadedFile(nombre, buffer.getvalue(), content_type='image/jpeg')


class ReclamoListaDeLaAppTests(BaseSigverTest):
    """?cerrados_dias=N: la PWA recibe todos los activos y solo los cerrados recientes."""
    url = '/api/operaciones/reclamos/'

    def crear(self, numero, estado='ASIGNADO', cerrado_hace_dias=None):
        reclamo = Reclamo.objects.create(
            id_reclamo=numero, descripcion='x', estado=estado, agencia_responsable=self.agencia,
            responsable_asignado=self.personal_tecnico,
        )
        if cerrado_hace_dias is not None:
            Reclamo.objects.filter(pk=reclamo.pk).update(
                fecha_cierre=timezone.now() - timedelta(days=cerrado_hace_dias))
        return reclamo

    def ids(self, res):
        self.assertEqual(res.status_code, 200, res.data)
        return {r['id_reclamo'] for r in res.data['results']}

    def test_activos_siempre_y_cerrados_solo_recientes(self):
        self.crear('REC-ACTIVO-VIEJO', 'EN_PROCESO')
        Reclamo.objects.filter(id_reclamo='REC-ACTIVO-VIEJO').update(
            fecha_reclamo=timezone.now() - timedelta(days=400))
        self.crear('REC-CERRADO-RECIENTE', 'CERRADO', cerrado_hace_dias=5)
        self.crear('REC-RECHAZADO-VIEJO', 'RECHAZADO', cerrado_hace_dias=90)
        self.crear('REC-CERRADO-VIEJO', 'CERRADO', cerrado_hace_dias=31)

        res = self.cliente(self.supervisor).get(self.url, {'cerrados_dias': 30})
        self.assertEqual(self.ids(res), {'REC-ACTIVO-VIEJO', 'REC-CERRADO-RECIENTE'})

    def test_sin_el_parametro_trae_todos(self):
        # El admin y otros usos de la API no cambian
        self.crear('REC-A')
        self.crear('REC-C', 'CERRADO', cerrado_hace_dias=90)
        self.assertEqual(self.ids(self.cliente(self.supervisor).get(self.url)), {'REC-A', 'REC-C'})

    def test_se_combina_con_el_filtro_por_rol(self):
        self.crear('REC-MIO', 'CERRADO', cerrado_hace_dias=1)
        Reclamo.objects.create(id_reclamo='REC-AJENO', descripcion='x', agencia_responsable=self.otra_agencia,
                               responsable_asignado=self.personal_otro)
        res = self.cliente(self.tecnico).get(self.url, {'cerrados_dias': 30})
        self.assertEqual(self.ids(res), {'REC-MIO'})

    def test_valor_invalido_responde_400(self):
        res = self.cliente(self.supervisor).get(self.url, {'cerrados_dias': 'treinta'})
        self.assertEqual(res.status_code, 400)

    def test_los_activos_viejos_no_quedan_fuera_por_la_paginacion(self):
        """Antes la PWA leía solo la primera página (100): el activo más viejo desaparecía."""
        viejo = self.crear('REC-ACTIVO-0000')
        Reclamo.objects.filter(pk=viejo.pk).update(fecha_reclamo=timezone.now() - timedelta(days=365))
        for n in range(100):
            self.crear(f'REC-CERR-{n:04d}', 'CERRADO', cerrado_hace_dias=60)

        primera = self.cliente(self.supervisor).get(self.url, {'cerrados_dias': 30})
        self.assertEqual(self.ids(primera), {'REC-ACTIVO-0000'})
        self.assertIsNone(primera.data['next'])


class ConEvidenciaTests(BaseSigverTest):
    """Base: un reclamo en proceso y cómo enviarlo a validación con la foto (fotos en una carpeta temporal)."""
    url = '/api/operaciones/reclamos/'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls._media)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.reclamo = Reclamo.objects.create(
            id_reclamo='REC-VAL', descripcion='x', agencia_responsable=self.agencia,
            responsable_asignado=self.personal_tecnico, estado='EN_PROCESO',
        )
        self.detalle = f'{self.url}{self.reclamo.id}/'

    def enviar_a_validacion(self, user=None, **extra):
        datos = {
            'estado': 'PENDIENTE_VALIDACION',
            'observaciones_cierre': 'Se ajustó la conexión',
            'fecha_ejecucion': timezone.now().isoformat(),
            'foto_evidencia_despues': imagen_de_prueba(),
        }
        datos.update(extra)
        datos = {k: v for k, v in datos.items() if v is not None}
        return self.cliente(user or self.tecnico).patch(self.detalle, datos, format='multipart')


class ReclamoValidacionTests(ConEvidenciaTests):
    """Flujo: el técnico envía el trabajo a validación con foto; el supervisor cierra en el admin."""

    def test_tecnico_envia_a_validacion_con_foto(self):
        res = self.enviar_a_validacion()
        self.assertEqual(res.status_code, 200, res.data)
        self.reclamo.refresh_from_db()
        self.assertEqual(self.reclamo.estado, 'PENDIENTE_VALIDACION')
        self.assertEqual(self.reclamo.observaciones_cierre, 'Se ajustó la conexión')
        self.assertTrue(self.reclamo.foto_evidencia_despues)
        self.assertIsNotNone(self.reclamo.fecha_ejecucion)

    def test_evidencia_cargada_sin_senal_anota_la_hora_del_celular(self):
        # La hora oficial es la del servidor; la del celular queda en el historial
        res = self.enviar_a_validacion(capturado_sin_senal='2026-12-09T14:05:00-03:00')
        self.assertEqual(res.status_code, 200, res.data)
        self.reclamo.refresh_from_db()
        self.assertEqual(self.reclamo.estado, 'PENDIENTE_VALIDACION')
        detalle = self.reclamo.historial.last().detalle
        self.assertIn('sin señal', detalle)
        self.assertIn('09/12/2026 14:05', detalle)

    def test_evidencia_con_senal_no_anota_hora_del_celular(self):
        self.enviar_a_validacion()
        self.assertNotIn('sin señal', self.reclamo.historial.last().detalle)

    def test_sin_foto_se_rechaza(self):
        res = self.enviar_a_validacion(foto_evidencia_despues=None)
        self.assertEqual(res.status_code, 400)
        self.assertIn('foto_evidencia_despues', res.data)
        self.reclamo.refresh_from_db()
        self.assertEqual(self.reclamo.estado, 'EN_PROCESO')

    def test_tecnico_no_modifica_reclamo_cerrado(self):
        self.reclamo.estado = 'CERRADO'
        self.reclamo.save()
        res = self.enviar_a_validacion()
        self.assertEqual(res.status_code, 403)

    def test_admin_valida_y_cierra(self):
        self.enviar_a_validacion()
        otro = Reclamo.objects.create(id_reclamo='REC-ABIERTO', descripcion='y', agencia_responsable=self.agencia)
        admin_user = Usuario.objects.create_superuser('jefe_admin', password='x')
        request = RequestFactory().post('/admin/')
        request.user = admin_user
        request._messages = type('M', (), {'add': lambda *a, **k: None})()
        modelo_admin = admin_site._registry[Reclamo]

        modelo_admin.validar_y_cerrar(request, Reclamo.objects.filter(id__in=[self.reclamo.id, otro.id]))

        self.reclamo.refresh_from_db()
        otro.refresh_from_db()
        self.assertEqual(self.reclamo.estado, 'CERRADO')
        self.assertIsNotNone(self.reclamo.fecha_cierre)
        self.assertEqual(self.reclamo.validado_por, admin_user)
        self.assertEqual(otro.estado, 'ABIERTO')  # solo se cierran los pendientes de validación
        ultimo = self.reclamo.historial.last()
        self.assertEqual((ultimo.estado_anterior, ultimo.estado_nuevo, ultimo.usuario),
                         ('PENDIENTE_VALIDACION', 'CERRADO', admin_user))


class ReclamoReglasTests(BaseSigverTest):
    """Máquina de estados de apps/operaciones/reclamos.py, por API y por admin."""
    url = '/api/operaciones/reclamos/'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls._media)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.reclamo = reclamos.crear(None, id_reclamo='REC-R', descripcion='x', agencia_responsable=self.agencia)
        self.detalle = f'{self.url}{self.reclamo.id}/'
        # otro técnico de la misma agencia, para reasignar
        self.personal_tres = Personal.objects.create(
            id_personal='PER-T3', nombre_completo='Técnico Tres', agencia=self.agencia,
        )

    def patch(self, user, datos, formato='json'):
        return self.cliente(user).patch(self.detalle, datos, format=formato)

    def recargar(self):
        self.reclamo.refresh_from_db()
        return self.reclamo

    def llevar_a_validacion(self):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        self.iniciar()
        res = self.patch(self.tecnico, {'estado': 'PENDIENTE_VALIDACION',
                                        'foto_evidencia_despues': imagen_de_prueba()}, 'multipart')
        self.assertEqual(res.status_code, 200, res.data)

    def iniciar(self):
        res = self.patch(self.tecnico, {'estado': 'EN_PROCESO', 'foto_evidencia_antes': imagen_de_prueba('antes.jpg')},
                         'multipart')
        self.assertEqual(res.status_code, 200, res.data)
        return res

    # --- Asignación ---
    def test_asignar_tecnico_pasa_a_asignado_y_registra(self):
        res = self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        self.assertEqual(res.status_code, 200, res.data)
        r = self.recargar()
        self.assertEqual(r.estado, 'ASIGNADO')
        self.assertIsNotNone(r.fecha_asignacion)
        entrada = r.historial.last()
        self.assertEqual((entrada.estado_anterior, entrada.estado_nuevo, entrada.usuario),
                         ('ABIERTO', 'ASIGNADO', self.supervisor))
        self.assertIn('Técnico Uno', entrada.detalle)
        # la respuesta ya trae el historial actualizado
        self.assertEqual(res.data['historial'][-1]['estado_nuevo'], 'ASIGNADO')

    def test_supervisor_no_asigna_tecnico_de_otra_agencia(self):
        res = self.patch(self.supervisor, {'responsable_asignado': str(self.personal_otro.id)})
        self.assertEqual(res.status_code, 400)
        self.assertIn('responsable_asignado', res.data)
        self.assertEqual(self.recargar().estado, 'ABIERTO')

    def test_supervisor_no_manda_reclamo_a_agencia_ajena(self):
        res = self.patch(self.supervisor, {'agencia_responsable': str(self.otra_agencia.id)})
        self.assertEqual(res.status_code, 400)
        self.assertIn('agencia_responsable', res.data)

    def test_sin_agencia_toma_la_del_tecnico(self):
        sin_agencia = Reclamo.objects.create(id_reclamo='REC-SA', descripcion='x')
        res = self.cliente(self.supervisor).patch(
            f'{self.url}{sin_agencia.id}/', {'responsable_asignado': str(self.personal_tecnico.id)}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        sin_agencia.refresh_from_db()
        self.assertEqual(sin_agencia.agencia_responsable, self.agencia)

    def test_reasignar_en_proceso_vuelve_a_asignado(self):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        self.iniciar()
        self.assertEqual(self.recargar().estado, 'EN_PROCESO')
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tres.id)})
        r = self.recargar()
        self.assertEqual((r.estado, r.responsable_asignado), ('ASIGNADO', self.personal_tres))
        # el técnico anterior ya no lo ve
        self.assertEqual(self.patch(self.tecnico, {'estado': 'EN_PROCESO'}).status_code, 404)

    # --- Validación ---
    def test_supervisor_no_cierra_sin_pasar_por_validacion(self):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        res = self.patch(self.supervisor, {'estado': 'CERRADO'})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.recargar().estado, 'ASIGNADO')

    def test_supervisor_no_envia_a_validacion_por_el_tecnico(self):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        res = self.patch(self.supervisor, {'estado': 'PENDIENTE_VALIDACION',
                                           'foto_evidencia_despues': imagen_de_prueba()}, 'multipart')
        self.assertIn(res.status_code, (400, 403))   # ni siquiera el supervisor salta el «iniciar»
        self.assertEqual(self.recargar().estado, 'ASIGNADO')

    def test_validar_registra_quien_y_cuando(self):
        self.llevar_a_validacion()
        r = self.recargar()
        self.assertIsNotNone(r.fecha_ejecucion)
        res = self.patch(self.supervisor, {'estado': 'CERRADO', 'comentario': 'Conforme'})
        self.assertEqual(res.status_code, 200, res.data)
        r = self.recargar()
        self.assertEqual((r.estado, r.validado_por), ('CERRADO', self.supervisor))
        self.assertIsNotNone(r.fecha_validacion)
        self.assertEqual(r.historial.last().comentario, 'Conforme')
        estados = list(r.historial.values_list('estado_nuevo', flat=True))
        self.assertEqual(estados, ['ABIERTO', 'ASIGNADO', 'EN_PROCESO', 'PENDIENTE_VALIDACION', 'CERRADO'])

    def test_devolver_exige_motivo_y_pide_foto_nueva(self):
        self.llevar_a_validacion()
        res = self.patch(self.supervisor, {'estado': 'EN_PROCESO'})
        self.assertEqual(res.status_code, 400)
        self.assertIn('comentario', res.data)
        res = self.patch(self.supervisor, {'estado': 'EN_PROCESO', 'comentario': 'Falta foto del seccionador'})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.recargar().historial.last().comentario, 'Falta foto del seccionador')
        # reenviar sin foto nueva no alcanza, aunque ya haya una anterior
        res = self.patch(self.tecnico, {'estado': 'PENDIENTE_VALIDACION'})
        self.assertEqual(res.status_code, 400)
        self.assertIn('foto_evidencia_despues', res.data)

    def test_tecnico_no_toca_lo_que_espera_validacion(self):
        self.llevar_a_validacion()
        res = self.patch(self.tecnico, {'observaciones_cierre': 'cambio'})
        self.assertEqual(res.status_code, 403)

    def test_supervisor_no_reescribe_la_evidencia_ni_el_origen(self):
        self.assertEqual(self.patch(self.supervisor, {'observaciones_cierre': 'otra'}).status_code, 403)
        self.assertEqual(self.patch(self.supervisor, {'origen_reclamo': 'EXTERNO'}).status_code, 403)
        self.assertEqual(self.patch(self.supervisor, {'fecha_cierre': timezone.now().isoformat()}).status_code, 200)
        self.assertIsNone(self.recargar().fecha_cierre)   # campo del sistema: se ignora

    # --- Rechazo, reapertura y borrado ---
    def test_rechazar_exige_motivo(self):
        self.assertEqual(self.patch(self.supervisor, {'estado': 'RECHAZADO'}).status_code, 400)
        res = self.patch(self.supervisor, {'estado': 'RECHAZADO', 'comentario': 'Duplicado de REC-1'})
        self.assertEqual(res.status_code, 200, res.data)
        r = self.recargar()
        self.assertEqual((r.estado, r.motivo_rechazo), ('RECHAZADO', 'Duplicado de REC-1'))
        self.assertIsNotNone(r.fecha_cierre)
        # terminado: el supervisor ya no lo modifica
        self.assertEqual(self.patch(self.supervisor, {'prioridad': 'ALTA'}).status_code, 403)

    def test_solo_admin_eam_reabre(self):
        self.patch(self.supervisor, {'estado': 'RECHAZADO', 'comentario': 'No corresponde'})
        self.assertEqual(self.patch(self.supervisor, {'estado': 'ABIERTO', 'comentario': 'x'}).status_code, 403)
        admin_eam = Usuario.objects.create_user('eam', password='x', rol='admin_eam')
        self.assertEqual(self.patch(admin_eam, {'estado': 'ABIERTO'}).status_code, 400)  # sin motivo
        res = self.patch(admin_eam, {'estado': 'ABIERTO', 'comentario': 'Se rechazó por error'})
        self.assertEqual(res.status_code, 200, res.data)
        r = self.recargar()
        self.assertEqual(r.estado, 'ABIERTO')
        self.assertIsNone(r.fecha_cierre)

    def test_nadie_borra_por_api(self):
        self.assertEqual(self.cliente(self.supervisor).delete(self.detalle).status_code, 405)
        self.assertTrue(Reclamo.objects.filter(pk=self.reclamo.pk).exists())

    # --- Creación manual ---
    def test_supervisor_crea_en_su_zona(self):
        c = self.cliente(self.supervisor)
        res = c.post(self.url, {'descripcion': 'Poste inclinado', 'responsable_asignado': str(self.personal_tecnico.id),
                                'equipo_etc': str(self.equipo.id), 'estado': 'CERRADO'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        nuevo = Reclamo.objects.get(pk=res.data['id'])
        self.assertEqual((nuevo.estado, nuevo.origen_reclamo, nuevo.agencia_responsable),
                         ('ASIGNADO', 'MANUAL', self.agencia))   # el estado pedido se ignora
        self.assertTrue(nuevo.id_reclamo.startswith('REC-MAN-'))
        self.assertEqual(nuevo.historial.get().usuario, self.supervisor)
        res = c.post(self.url, {'descripcion': 'x', 'agencia_responsable': str(self.otra_agencia.id)}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_tecnico_no_crea(self):
        res = self.cliente(self.tecnico).post(self.url, {'descripcion': 'x'}, format='json')
        self.assertEqual(res.status_code, 403)

    # --- Iniciar trabajo (Fase 3) ---
    def test_iniciar_exige_foto_inicial_y_registra_la_hora(self):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        res = self.patch(self.tecnico, {'estado': 'EN_PROCESO'})
        self.assertEqual(res.status_code, 400)
        self.assertIn('foto_evidencia_antes', res.data)
        self.iniciar()
        r = self.recargar()
        self.assertEqual(r.estado, 'EN_PROCESO')
        self.assertIsNotNone(r.fecha_inicio)
        self.assertTrue(r.foto_evidencia_antes)

    def test_no_se_finaliza_sin_iniciar(self):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        res = self.patch(self.tecnico, {'estado': 'PENDIENTE_VALIDACION',
                                        'foto_evidencia_despues': imagen_de_prueba()}, 'multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('iniciá el trabajo', str(res.data))

    def test_supervisor_no_inicia_por_el_tecnico(self):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        self.assertEqual(self.patch(self.supervisor, {'estado': 'EN_PROCESO'}).status_code, 403)

    def test_devuelto_conserva_la_hora_de_inicio(self):
        self.llevar_a_validacion()
        inicio = self.recargar().fecha_inicio
        self.patch(self.supervisor, {'estado': 'EN_PROCESO', 'comentario': 'Repetir'})
        self.assertEqual(self.recargar().fecha_inicio, inicio)

    # --- Supervisor que trabaja en el campo ---
    def test_supervisor_asignado_ejecuta_pero_no_se_valida_a_si_mismo(self):
        ficha = Personal.objects.create(id_personal='PER-S1', nombre_completo='Supervisor Uno',
                                        agencia=self.agencia, usuario=self.supervisor)
        self.patch(self.supervisor, {'responsable_asignado': str(ficha.id)})
        # Inicia y finaliza como cualquier asignado (con las mismas fotos)
        res = self.patch(self.supervisor, {'estado': 'EN_PROCESO',
                                           'foto_evidencia_antes': imagen_de_prueba('antes.jpg')}, 'multipart')
        self.assertEqual(res.status_code, 200, res.data)
        res = self.patch(self.supervisor, {'estado': 'PENDIENTE_VALIDACION',
                                           'foto_evidencia_despues': imagen_de_prueba()}, 'multipart')
        self.assertEqual(res.status_code, 200, res.data)
        # Pero no aprueba su propio trabajo
        res = self.patch(self.supervisor, {'estado': 'CERRADO'})
        self.assertEqual(res.status_code, 403)
        self.assertIn('otro supervisor', str(res.data))
        otro = Usuario.objects.create_user('super2', password='x', rol='supervisor_zona')
        otro.agencias_asignadas.add(self.agencia)
        self.assertEqual(self.patch(otro, {'estado': 'CERRADO'}).status_code, 200)
        self.assertEqual(self.recargar().validado_por, otro)

    def test_quien_no_esta_asignado_recibe_un_mensaje_claro(self):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        res = self.patch(self.supervisor, {'estado': 'EN_PROCESO',
                                           'foto_evidencia_antes': imagen_de_prueba('antes.jpg')}, 'multipart')
        self.assertEqual(res.status_code, 403)
        self.assertIn('asignado a otra persona', str(res.data))

    # --- GPS de la evidencia (Fase 3) ---
    def finalizar(self, **gps):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        self.iniciar()
        datos = {'estado': 'PENDIENTE_VALIDACION', 'foto_evidencia_despues': imagen_de_prueba(), **gps}
        res = self.patch(self.tecnico, datos, 'multipart')
        self.assertEqual(res.status_code, 200, res.data)
        return self.recargar()

    def test_gps_en_el_lugar(self):
        self.reclamo.equipo_etc = self.equipo     # equipo en (-27.1, -56.2)
        self.reclamo.save()
        r = self.finalizar(gps_latitud=-27.1001, gps_longitud=-56.2, gps_precision_m=8.4)
        self.assertLessEqual(r.distancia_evidencia_m, 15)
        self.assertEqual(r.precision_evidencia_m, 8)
        self.assertIn('En el lugar', r.historial.last().detalle)

    def test_gps_lejos_del_equipo(self):
        self.reclamo.componente = self.componente   # sitio en (-27.1, -56.2)
        self.reclamo.save()
        r = self.finalizar(gps_latitud=-27.12, gps_longitud=-56.2)
        self.assertAlmostEqual(r.distancia_evidencia_m, 2215, delta=30)
        self.assertIn('Lejos (2,2 km)', r.historial.last().detalle)

    def test_sin_gps_se_envia_igual_y_queda_anotado(self):
        self.reclamo.equipo_etc = self.equipo
        self.reclamo.save()
        r = self.finalizar()
        self.assertIsNone(r.ubicacion_evidencia)
        self.assertIn('no informó GPS', r.historial.last().detalle)

    def test_gps_suelto_o_incompleto_se_rechaza(self):
        self.patch(self.supervisor, {'responsable_asignado': str(self.personal_tecnico.id)})
        self.iniciar()
        self.assertEqual(self.patch(self.tecnico, {'gps_latitud': -27.1, 'gps_longitud': -56.2}).status_code, 400)
        res = self.patch(self.tecnico, {'estado': 'PENDIENTE_VALIDACION', 'gps_latitud': -27.1,
                                        'foto_evidencia_despues': imagen_de_prueba()}, 'multipart')
        self.assertEqual(res.status_code, 400)

    # --- Admin: formulario ---
    def admin_eam_request(self):
        request = RequestFactory().post('/admin/')
        request.user = Usuario.objects.create_superuser('eam_form', password='x')
        return request

    def test_alta_manual_genera_numero_y_origen(self):
        ma = admin_site._registry[Reclamo]
        request = self.admin_eam_request()
        Formulario = ma.get_form(request, None)
        form = Formulario(data={'descripcion': 'Poste inclinado', 'prioridad': 'ALTA',
                                'equipo_etc': self.equipo.id, 'agencia_responsable': self.agencia.id})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotIn('estado', form.fields)            # lo fija el sistema
        obj = form.save(commit=False)
        request._messages = type('M', (), {'add': lambda *a, **k: None})()
        ma.save_model(request, obj, form, change=False)
        nuevo = Reclamo.objects.get(descripcion='Poste inclinado')
        self.assertTrue(nuevo.id_reclamo.startswith('REC-MAN-'))
        self.assertEqual((nuevo.origen_reclamo, nuevo.estado), ('MANUAL', 'ABIERTO'))
        self.assertIsNotNone(nuevo.fecha_limite)
        self.assertEqual(nuevo.historial.get().estado_nuevo, 'ABIERTO')

    def test_alta_manual_exige_un_solo_equipo(self):
        ma = admin_site._registry[Reclamo]
        Formulario = ma.get_form(self.admin_eam_request(), None)
        sin_equipo = Formulario(data={'descripcion': 'x', 'prioridad': 'ALTA'})
        self.assertFalse(sin_equipo.is_valid())
        dos = Formulario(data={'descripcion': 'x', 'prioridad': 'ALTA', 'equipo_etc': self.equipo.id,
                               'componente': self.componente.id})
        self.assertFalse(dos.is_valid())
        self.assertIn('equipo_etc', dos.errors)

    def test_numero_de_reclamo_y_reasignacion_en_lista(self):
        ma = admin_site._registry[Reclamo]
        request = self.admin_eam_request()
        self.assertIn('id_reclamo', ma.get_readonly_fields(request, self.reclamo))   # ni siquiera admin EAM
        self.patch(self.supervisor, {'estado': 'RECHAZADO', 'comentario': 'Duplicado'})
        self.recargar()
        fila = ma.get_changelist_form(request)(instance=self.reclamo)
        self.assertTrue(fila.fields['responsable_asignado'].disabled)
        self.assertTrue(fila.fields['agencia_responsable'].disabled)

    # --- Admin ---
    def test_admin_usa_las_mismas_reglas(self):
        request = RequestFactory().get('/admin/')
        request.user = self.supervisor
        formulario = admin_site._registry[Reclamo].get_form(request, self.reclamo)
        datos = {f: getattr(self.reclamo, f) for f in ('id_reclamo', 'descripcion', 'origen_reclamo')}
        datos.update(estado='ABIERTO', agencia_responsable=self.agencia.id,
                     responsable_asignado=self.personal_otro.id, requiere_intervencion=True)
        form = formulario(data=datos, instance=self.reclamo)
        self.assertFalse(form.is_valid())
        self.assertIn('responsable_asignado', form.errors)
        # el desplegable de estados solo ofrece lo posible desde «Abierto»
        estados = {v for v, _ in form.fields['estado'].choices}
        self.assertNotIn('CERRADO', estados)
        self.assertNotIn('PENDIENTE_VALIDACION', estados)


class ReclamosDesdeVerificacionTests(BaseSigverTest):
    """Fase 2: sin duplicados, agencia del equipo, plazos y estado del mapa."""
    url_etc = '/api/operaciones/verificaciones-etc/'
    url_reg = '/api/operaciones/verificaciones/'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls._media)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
        super().tearDownClass()

    def verificar_etc(self, falla=True, reclamo=True, prioridad='ALTA', obs='x'):
        datos = {
            'id_verificacion': f'VERIF-{uuid.uuid4().hex[:8]}', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': str(falla).lower(), 'observaciones': obs,
            'requiere_reclamo': str(reclamo).lower(), 'prioridad': prioridad if reclamo else '',
        }
        res = self.cliente(self.tecnico).post(self.url_etc, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.equipo.refresh_from_db()
        return datos

    def cerrar(self, reclamo):
        """Recorrido completo: asignar, el técnico envía la foto, el supervisor valida."""
        reclamos.actualizar(reclamo, self.supervisor, {'responsable_asignado': self.personal_tecnico})
        reclamos.actualizar(reclamo, self.tecnico, {'estado': 'EN_PROCESO',
                                                    'foto_evidencia_antes': imagen_de_prueba('antes.jpg')})
        reclamos.actualizar(reclamo, self.tecnico, {'estado': 'PENDIENTE_VALIDACION',
                                                    'foto_evidencia_despues': imagen_de_prueba()})
        reclamos.actualizar(reclamo, self.supervisor, {'estado': 'CERRADO'})
        reclamo.refresh_from_db()
        return reclamo

    # --- Sin duplicados ---
    def test_segunda_verificacion_suma_al_reclamo_abierto(self):
        self.verificar_etc(prioridad='MEDIA')
        reclamo = self.equipo.reclamos.get()
        limite_original = reclamo.fecha_limite
        segunda = self.verificar_etc(prioridad='CRITICA', obs='sigue chispeando')
        self.assertEqual(self.equipo.reclamos.count(), 1)
        reclamo.refresh_from_db()
        self.assertEqual(reclamo.prioridad, 'CRITICA')
        self.assertLess(reclamo.fecha_limite, limite_original)   # plazo más corto
        entrada = reclamo.historial.last()
        self.assertIn(segunda['id_verificacion'], entrada.detalle)
        self.assertIn('Prioridad: Media → Crítica', entrada.detalle)
        self.assertEqual(entrada.comentario, 'Obs. de campo: sigue chispeando')

    def test_prioridad_menor_no_baja_la_del_reclamo(self):
        self.verificar_etc(prioridad='ALTA')
        self.verificar_etc(prioridad='BAJA')
        self.assertEqual(self.equipo.reclamos.get().prioridad, 'ALTA')

    def test_con_el_reclamo_cerrado_se_crea_uno_nuevo(self):
        self.verificar_etc()
        self.cerrar(self.equipo.reclamos.get())
        self.verificar_etc()
        self.assertEqual(self.equipo.reclamos.count(), 2)
        self.assertEqual(self.equipo.reclamos.filter(estado='ABIERTO').count(), 1)

    # --- Asignación inicial ---
    def test_nace_sin_tecnico_y_el_que_reporto_no_lo_ve(self):
        self.verificar_etc()
        reclamo = self.equipo.reclamos.get()
        self.assertIsNone(reclamo.responsable_asignado)
        res = self.cliente(self.tecnico).get('/api/operaciones/reclamos/')
        self.assertEqual(res.data['results'], [])
        # el supervisor sí, en su bandeja
        res = self.cliente(self.supervisor).get('/api/operaciones/reclamos/')
        self.assertEqual([r['id'] for r in res.data['results']], [str(reclamo.id)])

    def test_equipo_sin_agencia_toma_la_del_tecnico_y_lo_anota(self):
        self.verificar_etc()
        reclamo = self.equipo.reclamos.get()
        self.assertEqual(reclamo.agencia_responsable, self.agencia)
        self.assertIn('no tiene agencia cargada', reclamo.historial.get().detalle)

    def test_equipo_con_agencia_usa_la_suya(self):
        self.sitio.agencia = self.otra_agencia
        self.sitio.save()
        self.equipo.sitio = self.sitio
        self.equipo.save()
        self.verificar_etc()
        reclamo = self.equipo.reclamos.get()
        self.assertEqual(reclamo.agencia_responsable, self.otra_agencia)
        self.assertNotIn('no tiene agencia', reclamo.historial.get().detalle)

    # --- Plazos ---
    def test_plazo_segun_prioridad_y_recalculo(self):
        self.verificar_etc(prioridad='CRITICA')
        reclamo = self.equipo.reclamos.get()
        horas = (reclamo.fecha_limite - reclamo.fecha_reclamo).total_seconds() / 3600
        self.assertAlmostEqual(horas, 24, delta=0.1)
        reclamos.actualizar(reclamo, self.supervisor, {'prioridad': 'BAJA'})
        reclamo.refresh_from_db()
        self.assertEqual((reclamo.fecha_limite - reclamo.fecha_reclamo).days, 30)

    def test_bandeja_de_vencidos(self):
        from .admin import filtrar_bandeja
        self.verificar_etc()
        reclamo = self.equipo.reclamos.get()
        self.assertFalse(filtrar_bandeja(Reclamo.objects.all(), 'vencidos').exists())
        Reclamo.objects.filter(pk=reclamo.pk).update(fecha_limite=timezone.now() - timezone.timedelta(hours=1))
        self.assertTrue(filtrar_bandeja(Reclamo.objects.all(), 'vencidos').exists())

    # --- Mapa ---
    def test_etc_sigue_en_rojo_hasta_cerrar_el_reclamo(self):
        self.verificar_etc()
        self.assertTrue(self.equipo.tiene_problema_actual)
        # visita sin falla, pero el reclamo sigue abierto: no se apaga
        self.verificar_etc(falla=False, reclamo=False)
        self.assertTrue(self.equipo.tiene_problema_actual)
        reclamo = self.cerrar(self.equipo.reclamos.get())
        self.equipo.refresh_from_db()
        self.assertFalse(self.equipo.tiene_problema_actual)
        self.assertIn('deja de figurar con problema', reclamo.historial.last().detalle)

    def test_reabrir_vuelve_a_marcar_el_etc(self):
        self.verificar_etc()
        reclamo = self.cerrar(self.equipo.reclamos.get())
        admin_eam = Usuario.objects.create_user('eam2', password='x', rol='admin_eam')
        reclamos.actualizar(reclamo, admin_eam, {'estado': 'ABIERTO'}, 'Se validó por error')
        self.equipo.refresh_from_db()
        self.assertTrue(self.equipo.tiene_problema_actual)

    def test_regulador_actualiza_el_sitio_y_cerrar_lo_normaliza(self):
        datos = self.datos_regulador(estado_sitio='CRITICO', requiere_reclamo='true', prioridad='CRITICA')
        res = self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.sitio.refresh_from_db()
        self.assertEqual(self.sitio.estado_general, 'CRITICO')
        reclamo = self.cerrar(Reclamo.objects.get(componente=self.componente))
        self.sitio.refresh_from_db()
        self.assertEqual(self.sitio.estado_general, 'NORMAL')
        self.assertIn('pasa a «Normal»', reclamo.historial.last().detalle)

    def test_verificacion_vieja_no_pisa_el_estado_del_sitio(self):
        c = self.cliente(self.tecnico)
        c.post(self.url_reg, self.datos_regulador(estado_sitio='OBSERVADO'), format='multipart')
        vieja = self.datos_regulador(estado_sitio='CRITICO',
                                     fecha_verificacion=(timezone.now() - timezone.timedelta(days=3)).isoformat())
        self.assertEqual(c.post(self.url_reg, vieja, format='multipart').status_code, 201)
        self.sitio.refresh_from_db()
        self.assertEqual(self.sitio.estado_general, 'OBSERVADO')


class IndicadoresTests(BaseSigverTest):
    """Fase 3: indicadores de gestión (apps/operaciones/indicadores.py)."""

    def nuevo(self, **campos):
        datos = dict(id_reclamo=f'REC-{uuid.uuid4().hex[:6]}', descripcion='x',
                     agencia_responsable=self.agencia, prioridad='ALTA')
        datos.update(campos)
        return reclamos.crear(None, **datos)

    def test_tiempos_plazo_devueltos_y_vencidos(self):
        from datetime import timedelta
        from . import indicadores
        ahora = timezone.now()
        # Cerrado en 10 h, ejecutado dentro del plazo (72 h), sin devoluciones
        a = self.nuevo()
        Reclamo.objects.filter(pk=a.pk).update(
            estado='CERRADO', fecha_reclamo=ahora - timedelta(hours=10), fecha_ejecucion=ahora - timedelta(hours=2),
            fecha_limite=ahora + timedelta(hours=62), fecha_validacion=ahora)
        reclamos.registrar(a, None, estado_anterior='EN_PROCESO', estado_nuevo='PENDIENTE_VALIDACION')
        # Cerrado en 30 h, ejecutado fuera de plazo, devuelto una vez
        b = self.nuevo()
        Reclamo.objects.filter(pk=b.pk).update(
            estado='CERRADO', fecha_reclamo=ahora - timedelta(hours=30), fecha_ejecucion=ahora - timedelta(hours=1),
            fecha_limite=ahora - timedelta(hours=5), fecha_validacion=ahora)
        reclamos.registrar(b, None, estado_anterior='EN_PROCESO', estado_nuevo='PENDIENTE_VALIDACION')
        reclamos.registrar(b, None, estado_anterior='PENDIENTE_VALIDACION', estado_nuevo='EN_PROCESO')
        # Vencido sin terminar, en otra agencia
        c = self.nuevo(agencia_responsable=self.otra_agencia)
        Reclamo.objects.filter(pk=c.pk).update(estado='ASIGNADO', fecha_limite=ahora - timedelta(hours=1))
        # Fuera del período de 30 días
        d = self.nuevo()
        Reclamo.objects.filter(pk=d.pk).update(fecha_reclamo=ahora - timedelta(days=60))

        ind = indicadores.calcular(Reclamo.objects.all(), '30', ahora=ahora)
        total = ind['total']
        self.assertEqual((total['recibidos'], total['cerrados']), (3, 2))
        self.assertEqual(total['tiempo_medio'], timedelta(hours=20))
        self.assertEqual(total['pct_en_plazo'], 50)
        self.assertEqual(total['pct_devueltos'], 50)
        self.assertEqual(ind['vencidos_ahora'], 1)
        alta = next(p for p in ind['por_prioridad'] if p['clave'] == 'ALTA')
        self.assertAlmostEqual(alta['uso_del_plazo'], 20 / 72)
        self.assertFalse(alta['excede_plazo'])
        agencias = {a['nombre']: a for a in ind['por_agencia']}
        self.assertEqual(agencias['Otra']['vencidos'], 1)
        self.assertEqual(agencias['Agencia Test']['cerrados'], 2)
        self.assertEqual(indicadores.calcular(Reclamo.objects.all(), 'todo', ahora=ahora)['total']['recibidos'], 4)

    def test_pagina_respeta_el_alcance_del_supervisor(self):
        self.nuevo()
        self.nuevo(agencia_responsable=self.otra_agencia)
        self.client.force_login(self.supervisor)
        res = self.client.get(reverse('admin:operaciones_reclamo_indicadores') + '?periodo=todo')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['ind']['total']['recibidos'], 1)
        self.client.force_login(self.tecnico)   # sin acceso al admin
        self.assertEqual(self.client.get(reverse('admin:operaciones_reclamo_indicadores')).status_code, 302)

    def test_texto_duracion(self):
        from datetime import timedelta
        from .indicadores import texto_duracion
        self.assertEqual(texto_duracion(timedelta(days=3, hours=4)), '3 d 4 h')
        self.assertEqual(texto_duracion(timedelta(hours=5, minutes=20)), '5 h')
        self.assertEqual(texto_duracion(timedelta(seconds=10)), '1 min')
        self.assertEqual(texto_duracion(None), '—')


class VerificacionDatosDeCampoTests(BaseSigverTest):
    """Auditoría: alcance por rol, datos que decide el servidor y coherencia."""
    url_etc = '/api/operaciones/verificaciones-etc/'
    url_reg = '/api/operaciones/verificaciones/'

    def etc(self, user=None, **extra):
        datos = {
            'id_verificacion': f'VERIF-{uuid.uuid4().hex[:8]}', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'false', 'observaciones': '', 'requiere_reclamo': 'false', 'prioridad': '',
        }
        datos.update(extra)
        return self.cliente(user or self.tecnico).post(self.url_etc, datos, format='multipart')

    def ids(self, res):
        return {v['id_verificacion'] for v in res.data['results']}

    # --- Alcance por rol ---
    def test_cada_rol_ve_solo_lo_suyo(self):
        propia = self.etc().data['id_verificacion']
        ajena = self.etc(self.otro_tecnico).data['id_verificacion']   # técnico de otra agencia
        self.assertEqual(self.ids(self.cliente(self.tecnico).get(self.url_etc)), {propia})
        self.assertEqual(self.ids(self.cliente(self.supervisor).get(self.url_etc)), {propia})
        self.assertEqual(self.ids(self.cliente(self.consulta).get(self.url_etc)), {propia, ajena})
        self.assertEqual(self.cliente(self.sin_personal).get(self.url_etc).data['results'], [])

    def test_personal_solo_el_propio_para_el_tecnico(self):
        res = self.cliente(self.tecnico).get('/api/operaciones/personal/')
        self.assertEqual([p['id_personal'] for p in res.data['results']], ['PER-T1'])
        res = self.cliente(self.supervisor).get('/api/operaciones/personal/')
        self.assertNotIn('PER-T2', [p['id_personal'] for p in res.data['results']])

    def test_pdf_de_otra_zona_no_se_descarga(self):
        ajena = VerificacionETC.objects.get(client_uuid=self.etc(self.otro_tecnico).data['client_uuid'])
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get(reverse('generar_pdf', args=['etc', ajena.id])).status_code, 404)

    # --- Lo decide el servidor ---
    def test_la_agencia_es_la_del_tecnico(self):
        res = self.etc(agencia_responsable=str(self.otra_agencia.id))
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(VerificacionETC.objects.get(client_uuid=res.data['client_uuid']).agencia_responsable,
                         self.agencia)

    def test_fecha_del_celular_adelantada_o_muy_vieja(self):
        futura = (timezone.now() + timezone.timedelta(hours=2)).isoformat()
        res = self.etc(fecha_verificacion=futura)
        self.assertEqual(res.status_code, 400)
        self.assertIn('fecha_verificacion', res.data)
        vieja = (timezone.now() - timezone.timedelta(days=90)).isoformat()
        self.assertEqual(self.etc(fecha_verificacion=vieja).status_code, 400)
        # unos días en la cola sin señal es normal
        self.assertEqual(self.etc(fecha_verificacion=(timezone.now() - timezone.timedelta(days=5)).isoformat())
                         .status_code, 201)

    def test_gps_cerca_decide_que_coincide(self):
        res = self.etc(gps_latitud='-27.1002', gps_longitud='-56.2', gps_precision_m='6.7', ubicacion_coincide='NO')
        self.assertEqual(res.status_code, 201, res.data)
        v = VerificacionETC.objects.get(client_uuid=res.data['client_uuid'])
        self.assertLessEqual(v.distancia_equipo_m, 30)
        self.assertEqual((v.ubicacion_coincide, v.precision_gps_m), ('SI', 7))
        self.assertIsNotNone(v.ubicacion_capturada)

    def test_gps_lejos_no_coincide_aunque_diga_que_si(self):
        datos = self.datos_regulador(gps_latitud='-27.2', gps_longitud='-56.2', ubicacion_coincide='SI')
        res = self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        v = Verificacion.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual(v.ubicacion_coincide, 'NO')
        self.assertAlmostEqual(v.distancia_equipo_m, 11077, delta=50)

    def test_sin_gps_queda_lo_declarado(self):
        res = self.etc(ubicacion_coincide='APROXIMADA')
        v = VerificacionETC.objects.get(client_uuid=res.data['client_uuid'])
        self.assertEqual((v.ubicacion_coincide, v.distancia_equipo_m), ('APROXIMADA', None))

    # --- Coherencia ---
    def test_fallas_implican_inconveniente_y_prioridad_sin_reclamo_se_limpia(self):
        from .models import TipoFallaETC
        leve = TipoFallaETC.objects.create(codigo='FT1', numero=91, descripcion='leve', gravedad='BAJA')
        res = self.etc(fallas=[leve.id], prioridad='ALTA')
        v = VerificacionETC.objects.get(client_uuid=res.data['client_uuid'])
        self.assertTrue(v.tiene_inconveniente)
        self.assertEqual((v.requiere_reclamo, v.prioridad), (False, ''))

    def test_falla_critica_obliga_a_reclamar(self):
        from .models import TipoFallaETC
        grave = TipoFallaETC.objects.create(codigo='FT2', numero=92, descripcion='grave', gravedad='CRITICA')
        res = self.etc(fallas=[grave.id], tiene_inconveniente='true', requiere_reclamo='false')
        self.assertEqual(res.status_code, 201, res.data)
        reclamo = self.equipo.reclamos.get()
        self.assertEqual(reclamo.prioridad, 'ALTA')
        self.assertIn('falla de gravedad crítica: F92', reclamo.historial.get().detalle)

    def test_sitio_fuera_de_servicio_obliga_a_reclamar(self):
        datos = self.datos_regulador(estado_sitio='FUERA_SERVICIO', requiere_reclamo='false')
        self.assertEqual(self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart').status_code, 201)
        reclamo = Reclamo.objects.get(componente=self.componente)
        self.assertEqual(reclamo.prioridad, 'ALTA')
        self.assertIn('sitio fuera de servicio', reclamo.historial.get().detalle)


class InformePDFTests(BaseSigverTest):
    def test_pdf_requiere_usuario_staff(self):
        url = reverse('generar_pdf', args=['etc', uuid.uuid4()])
        res = self.client.get(url)
        self.assertEqual(res.status_code, 302)  # redirige al login del admin

    def test_pdf_inexistente_da_404(self):
        staff = Usuario.objects.create_user('staff', password='x', rol='supervisor_zona')
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse('generar_pdf', args=['etc', uuid.uuid4()])).status_code, 404)
        self.assertEqual(self.client.get(reverse('generar_pdf', args=['otro', uuid.uuid4()])).status_code, 404)


class MedicionesTests(BaseSigverTest):
    """Niveles termográficos (regla del Excel) y datos completos del ensayo PAT."""
    url = '/api/operaciones/verificaciones/'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls._media)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
        super().tearDownClass()

    def test_regla_de_niveles(self):
        casos = {-5: 'Nivel 1', 0: 'Nivel 1', 10: 'Nivel 1', 10.5: 'Nivel 2', 11: 'Nivel 2', 20: 'Nivel 2',
                 21: 'Nivel 3', 40: 'Nivel 3', 40.1: 'Nivel 4', 80: 'Nivel 4', None: ''}
        for delta, nivel in casos.items():
            self.assertEqual(nivel_termografico(delta), nivel, delta)

    def test_el_servidor_calcula_delta_y_nivel(self):
        termos = [{
            'id_medicion': 'TERM-NIV-1', 'punto': 'P-TST', 'fecha_hora': timezone.now().isoformat(),
            'temperatura_punto_c': 75, 'temperatura_ambiente_c': 30, 'observaciones': 'conector oxidado',
            # lo que mande el celular no cuenta
            'delta_temperatura_c': 1, 'nivel_termografico': 'Nivel 1',
        }]
        datos = self.datos_regulador(mediciones_termografia=json.dumps(termos))
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        m = MedicionTermografia.objects.get(id_medicion='TERM-NIV-1')
        self.assertEqual((m.delta_temperatura_c, m.nivel_termografico, m.observaciones),
                         (45, 'Nivel 4', 'conector oxidado'))

    def test_ensayo_pat_con_foto_temperatura_y_validacion(self):
        ensayos = [{
            'id_ensayo': 'PAT-FOTO-1', 'fecha_ensayo': timezone.now().isoformat(), 'resultado': 'PENDIENTE',
            'condicion_suelo': 'Húmedo', 'metodo_pat': 'Método 62%', 'temperatura_ambiente_c': 23,
            'observaciones': 'promedio 105 Ω',
            'lecturas': [
                {'id_lectura': 'LECT-F-1', 'tipo_lectura': 'MEDICION', 'distancia_m': 20, 'valor_ohm': 106},
                {'id_lectura': 'LECT-F-2', 'tipo_lectura': 'VALIDACION', 'distancia_m': 20, 'valor_ohm': 105},
            ],
        }]
        datos = self.datos_regulador(ensayos_pat=json.dumps(ensayos), **{'foto_pat_PAT-FOTO-1': imagen_de_prueba()})
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        e = EnsayoPAT.objects.get(id_ensayo='PAT-FOTO-1')
        self.assertTrue(e.foto)
        self.assertEqual((e.temperatura_ambiente_c, e.observaciones), (23, 'promedio 105 Ω'))
        self.assertEqual(set(e.lecturas.values_list('tipo_lectura', flat=True)), {'MEDICION', 'VALIDACION'})

    def test_foto_pat_que_no_es_imagen_se_rechaza(self):
        ensayos = [{'id_ensayo': 'PAT-MALA', 'fecha_ensayo': timezone.now().isoformat(), 'lecturas': []}]
        archivo = SimpleUploadedFile('x.jpg', b'no soy una imagen', content_type='image/jpeg')
        datos = self.datos_regulador(ensayos_pat=json.dumps(ensayos), **{'foto_pat_PAT-MALA': archivo})
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertFalse(Verificacion.objects.filter(client_uuid=datos['client_uuid']).exists())


class EstadoReguladorTests(BaseSigverTest):
    """Estado del regulador y de su control: queda en la verificación y la última lo pasa al Componente."""
    url = '/api/operaciones/verificaciones/'

    def enviar(self, cuando, **extra):
        datos = self.datos_regulador(fecha_verificacion=cuando.isoformat(), **extra)
        res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        return Verificacion.objects.get(client_uuid=datos['client_uuid'])

    def test_se_guarda_y_pasa_al_regulador(self):
        v = self.enviar(timezone.now(), estado_componente='OPERATIVO_OBS',
                        observaciones_componente='descargador fase S averiado',
                        estado_control='sin señal 4G', observaciones_control='no se alcanza desde el suelo')
        self.assertEqual(v.get_estado_componente_display(), 'Operativo con observaciones')
        self.componente.refresh_from_db()
        self.assertEqual(
            (self.componente.estado_componente, self.componente.observaciones_componente,
             self.componente.estado_control, self.componente.observaciones_control),
            ('Operativo con observaciones', 'descargador fase S averiado',
             'sin señal 4G', 'no se alcanza desde el suelo'))

    def test_una_verificacion_atrasada_no_pisa_la_mas_nueva(self):
        ahora = timezone.now()
        self.enviar(ahora, estado_componente='FUERA_SERVICIO', estado_control='sin comunicación')
        # llega después desde la cola sin señal, pero se hizo antes
        self.enviar(ahora - timezone.timedelta(days=2), estado_componente='OPERATIVO', estado_control='OK')
        self.componente.refresh_from_db()
        self.assertEqual((self.componente.estado_componente, self.componente.estado_control),
                         ('Fuera de servicio', 'sin comunicación'))

    def test_fuera_de_servicio_no_obliga_a_reclamar(self):
        v = self.enviar(timezone.now(), estado_componente='FUERA_SERVICIO')
        self.assertFalse(v.requiere_reclamo)

    def test_sin_datos_del_regulador_no_borra_lo_anterior(self):
        self.enviar(timezone.now() - timezone.timedelta(hours=1), estado_componente='OPERATIVO', estado_control='OK')
        self.enviar(timezone.now())   # app vieja: no manda estos campos
        self.componente.refresh_from_db()
        self.assertEqual(self.componente.estado_control, 'OK')


class EquiposDelBancoTests(BaseSigverTest):
    """Datos de placa de cada unidad del banco, cargados con la verificación del regulador."""
    url = '/api/operaciones/verificaciones/'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls._media)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
        super().tearDownClass()

    def enviar(self, elementos, datos=None, **archivos):
        datos = datos or self.datos_regulador(elementos=json.dumps(elementos), **archivos)
        return self.cliente(self.tecnico).post(self.url, datos, format='multipart'), datos

    def test_crea_unidades_con_fotos(self):
        uid = str(uuid.uuid4())
        res, _ = self.enviar(
            [{'id': uid, 'clave': uid, 'identificador_elemento': 'Unidad 1', 'marca': 'TOSHIBA',
              'modelo': 'TIPO_B', 'numero_serie': 'E09341', 'estado_elemento': 'Operativo'}],
            **{f'foto_elemento_{uid}_placa': imagen_de_prueba(), f'foto_elemento_{uid}_equipo': imagen_de_prueba()})
        self.assertEqual(res.status_code, 201, res.data)
        e = ElementoEquipo.objects.get(pk=uid)
        self.assertEqual((e.componente, e.marca, e.numero_serie), (self.componente, 'TOSHIBA', 'E09341'))
        self.assertTrue(e.foto_placa and e.foto_equipo)
        self.assertFalse(e.foto_control)

    def test_corrige_una_unidad_sin_borrar_sus_fotos(self):
        e = ElementoEquipo.objects.create(componente=self.componente, marca='COOPER', numero_serie='X1',
                                          foto_placa=imagen_de_prueba())
        res, _ = self.enviar([{'id': str(e.pk), 'clave': 'a1', 'marca': 'COOPER', 'numero_serie': 'X12'}])
        self.assertEqual(res.status_code, 201, res.data)
        e.refresh_from_db()
        self.assertEqual(e.numero_serie, 'X12')
        self.assertTrue(e.foto_placa)
        self.assertEqual(ElementoEquipo.objects.count(), 1)

    def test_reenvio_desde_la_cola_no_duplica(self):
        uid = str(uuid.uuid4())
        unidad = [{'id': uid, 'clave': 'u1', 'marca': 'TOSHIBA'}]
        res, datos = self.enviar(unidad)
        self.assertEqual(res.status_code, 201, res.data)
        res, _ = self.enviar(unidad, datos=datos)   # mismo client_uuid
        self.assertEqual(res.status_code, 200)
        # y una verificación nueva que vuelve a mandar la misma unidad la corrige, no la duplica
        res, _ = self.enviar([{'id': uid, 'clave': 'u1', 'marca': 'TOSHIBA', 'modelo': 'TIPO_B'}])
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(ElementoEquipo.objects.filter(pk=uid).values_list('modelo', flat=True).get(), 'TIPO_B')
        self.assertEqual(ElementoEquipo.objects.count(), 1)

    def test_no_toca_unidades_de_otro_regulador(self):
        otro_sitio = Sitio.objects.create(id_sitio='SIT-OTRO', alimentador=self.sitio.alimentador)
        otro = Componente.objects.create(id_componente='COMP-OTRO', sitio=otro_sitio)
        ajena = ElementoEquipo.objects.create(componente=otro, marca='COOPER')
        res, _ = self.enviar([{'id': str(ajena.pk), 'clave': 'x', 'marca': 'HACKEADO'}])
        self.assertEqual(res.status_code, 400)
        ajena.refresh_from_db()
        self.assertEqual(ajena.marca, 'COOPER')

    def test_los_sitios_muestran_sus_unidades(self):
        ElementoEquipo.objects.create(componente=self.componente, marca='TOSHIBA', foto_placa=imagen_de_prueba())
        res = self.cliente(self.tecnico).get('/api/inventario/sitios/')
        self.assertEqual(res.status_code, 200)
        sitio = next(f for f in res.data['features'] if f['id'] == str(self.sitio.pk) or
                     f['properties'].get('id_sitio') == self.sitio.id_sitio)
        self.assertEqual([(e['marca'], e['fotos']) for e in sitio['properties']['elementos']], [('TOSHIBA', 1)])


class JefeDeDepartamentoTests(BaseSigverTest):
    """Supervisor sin agencias asignadas: opera las tres regionales (jefes del departamento)."""
    url = '/api/operaciones/reclamos/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.jefe = Usuario.objects.create_user('jefe', password='x', rol='supervisor_zona')
        # Personal del departamento: sin agencia
        cls.personal_depto = Personal.objects.create(id_personal='PER-D1', nombre_completo='Funcionario Regional')
        for i, agencia in enumerate((cls.agencia, cls.otra_agencia, None)):
            Reclamo.objects.create(id_reclamo=f'REC-J{i}', descripcion='x', agencia_responsable=agencia)

    def test_ve_los_reclamos_de_todas_las_agencias(self):
        res = self.cliente(self.jefe).get(self.url)
        self.assertEqual({r['id_reclamo'] for r in res.data['results']}, {'REC-J0', 'REC-J1', 'REC-J2'})

    def test_ve_las_verificaciones_de_todos(self):
        for tecnico in (self.tecnico, self.otro_tecnico):
            res = self.cliente(tecnico).post('/api/operaciones/verificaciones/', self.datos_regulador(), format='multipart')
            self.assertEqual(res.status_code, 201, res.data)
        res = self.cliente(self.jefe).get('/api/operaciones/verificaciones/')
        self.assertEqual(res.data['count'], 2)

    def test_asigna_cualquier_agencia_y_personal_del_departamento(self):
        reclamo = Reclamo.objects.get(id_reclamo='REC-J1')
        res = self.cliente(self.jefe).patch(f'{self.url}{reclamo.id}/', {
            'agencia_responsable': str(self.agencia.id),
            'responsable_asignado': str(self.personal_depto.id),
        }, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        reclamo.refresh_from_db()
        self.assertEqual((reclamo.agencia_responsable, reclamo.responsable_asignado, reclamo.estado),
                         (self.agencia, self.personal_depto, 'ASIGNADO'))

    def test_un_supervisor_con_agencias_sigue_limitado(self):
        res = self.cliente(self.supervisor).get(self.url)
        self.assertEqual({r['id_reclamo'] for r in res.data['results']}, {'REC-J0', 'REC-J2'})


class EnvioSimultaneoTests(BaseSigverTest):
    """Dos envíos del mismo client_uuid al mismo tiempo: el segundo no da error 500."""
    url = '/api/operaciones/verificaciones-etc/'

    def test_carrera_de_reenvio_devuelve_la_existente(self):
        from unittest import mock

        from .serializers import VerificacionETCSerializer

        datos = {
            'id_verificacion': 'VERIF-ETC-CARRERA', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'false', 'observaciones': '', 'requiere_reclamo': 'false', 'prioridad': '',
        }
        validar = VerificacionETCSerializer.is_valid
        carrera = {'pendiente': True}

        def validar_y_perder_la_carrera(serializer, *args, **kwargs):
            valido = validar(serializer, *args, **kwargs)
            if carrera.pop('pendiente', False):
                # Otro request con los mismos datos se guarda justo después de esta validación
                otro = VerificacionETCSerializer(data=serializer.initial_data, context=serializer.context)
                validar(otro, raise_exception=True)
                otro.save()
            return valido

        with mock.patch.object(VerificacionETCSerializer, 'is_valid', validar_y_perder_la_carrera):
            res = self.cliente(self.tecnico).post(self.url, datos, format='multipart')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(VerificacionETC.objects.filter(client_uuid=datos['client_uuid']).count(), 1)


class FotosProtegidasTests(BaseSigverTest):
    """Las fotos de /media/ solo las ve el staff que puede ver el registro."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls._media)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        datos = {
            'id_verificacion': 'VERIF-ETC-FOTO', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'false', 'observaciones': '', 'requiere_reclamo': 'false', 'prioridad': '',
            'foto': imagen_de_prueba('equipo.jpg'),
        }
        res = self.cliente(self.tecnico).post('/api/operaciones/verificaciones-etc/', datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.verificacion = VerificacionETC.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual(self.verificacion.agencia_responsable, self.agencia)
        self.url = '/media/' + self.verificacion.foto.name

    def test_sin_sesion_redirige_al_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_tecnico_no_entra_al_admin_ni_ve_fotos(self):
        self.client.force_login(self.tecnico)
        self.assertEqual(self.client.get(self.url).status_code, 302)

    @override_settings(DEBUG=True)
    def test_supervisor_de_la_zona_ve_la_foto(self):
        self.client.force_login(self.supervisor)
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(b''.join(res.streaming_content).startswith(b'\xff\xd8'))  # JPEG
        self.assertIn('private', res['Cache-Control'])

    @override_settings(DEBUG=False)
    def test_en_produccion_la_entrega_nginx(self):
        self.client.force_login(self.supervisor)
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['X-Accel-Redirect'], '/media-protegida/' + self.verificacion.foto.name)
        self.assertEqual(res['Content-Type'], 'image/jpeg')
        self.assertEqual(res.content, b'')

    def test_supervisor_de_otra_zona_no_la_ve(self):
        otro = Usuario.objects.create_user('super_otro', password='x', rol='supervisor_zona')
        otro.agencias_asignadas.add(self.otra_agencia)
        self.client.force_login(otro)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    @override_settings(DEBUG=True)
    def test_archivo_sin_registro_o_fuera_de_media_da_404(self):
        self.client.force_login(Usuario.objects.create_superuser('root_media', password='x'))
        self.assertEqual(self.client.get('/media/verificaciones_etc/no-existe.jpg').status_code, 404)
        self.assertEqual(self.client.get('/media/../config/settings/base.py').status_code, 404)
        self.assertEqual(self.client.get('/media/%2e%2e/manage.py').status_code, 404)


class RevisionExternaTests(BaseSigverTest):
    """Observaciones de la revisión externa: coherencia de datos y permisos de la API."""
    url_reg = '/api/operaciones/verificaciones/'
    url_etc = '/api/operaciones/verificaciones-etc/'
    url_rec = '/api/operaciones/reclamos/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.otro_sitio = Sitio.objects.create(
            id_sitio='SIT-TST-2', alimentador=cls.sitio.alimentador, agencia=cls.otra_agencia,
            ubicacion_base=Point(-56.3, -27.2),
        )
        # Personal del departamento: sin agencia, atiende cualquiera
        cls.personal_depto = Personal.objects.create(id_personal='PER-DEP', nombre_completo='Jefe Depto')

    def datos_etc(self, **extra):
        datos = {
            'id_verificacion': f'VERIF-ETC-{uuid.uuid4().hex[:8]}', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'false', 'observaciones': '', 'requiere_reclamo': 'false', 'prioridad': '',
        }
        datos.update(extra)
        return datos

    # #3: sitio y regulador tienen que coincidir
    def test_regulador_de_otro_sitio_se_rechaza(self):
        datos = self.datos_regulador(sitio=str(self.otro_sitio.pk))
        res = self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('componente', res.data)
        self.assertFalse(Verificacion.objects.filter(client_uuid=datos['client_uuid']).exists())

    def test_sitio_y_regulador_que_coinciden_se_aceptan(self):
        datos = self.datos_regulador(sitio=str(self.sitio.pk))
        res = self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)

    # #5: decimales de más se redondean; valores imposibles se rechazan
    def test_decimales_de_mas_se_redondean(self):
        termos = [{'id_medicion': 'TERM-DEC', 'punto': 'P-TST', 'fecha_hora': timezone.now().isoformat(),
                   'temperatura_punto_c': 45.255, 'temperatura_ambiente_c': 30.004, 'corriente_a': 120.125}]
        ensayos = [{'id_ensayo': 'PAT-DEC', 'fecha_ensayo': timezone.now().isoformat(), 'resultado': 'CONFORME',
                    'temperatura_ambiente_c': 25.555,
                    'lecturas': [{'id_lectura': 'LECT-DEC', 'tipo_lectura': 'MEDICION',
                                  'distancia_m': 20, 'valor_ohm': 105.555}]}]
        datos = self.datos_regulador(mediciones_termografia=json.dumps(termos), ensayos_pat=json.dumps(ensayos))
        res = self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        medicion = MedicionTermografia.objects.get(id_medicion='TERM-DEC')
        self.assertEqual(str(medicion.temperatura_punto_c), '45.26')
        self.assertEqual(str(medicion.corriente_a), '120.13')
        self.assertEqual(str(LecturaPAT.objects.get(id_lectura='LECT-DEC').valor_ohm), '105.56')
        self.assertEqual(str(EnsayoPAT.objects.get(id_ensayo='PAT-DEC').temperatura_ambiente_c), '25.56')

    def test_valores_negativos_se_rechazan(self):
        lectura = {'id_lectura': 'LECT-NEG', 'tipo_lectura': 'MEDICION', 'distancia_m': -5, 'valor_ohm': 4}
        ensayos = [{'id_ensayo': 'PAT-NEG', 'fecha_ensayo': timezone.now().isoformat(), 'resultado': 'CONFORME',
                    'lecturas': [lectura]}]
        c = self.cliente(self.tecnico)
        res = c.post(self.url_reg, self.datos_regulador(ensayos_pat=json.dumps(ensayos)), format='multipart')
        self.assertEqual(res.status_code, 400)
        lectura.update(distancia_m=5, valor_ohm=-1)
        res = c.post(self.url_reg, self.datos_regulador(ensayos_pat=json.dumps(ensayos)), format='multipart')
        self.assertEqual(res.status_code, 400)

    # #7: el supervisor solo carga a nombre de personal de su alcance
    def test_supervisor_no_carga_a_nombre_de_otra_zona(self):
        supervisor = self.supervisor
        Personal.objects.create(id_personal='PER-SUP', nombre_completo='Sup', agencia=self.agencia,
                                usuario=supervisor)
        c = self.cliente(supervisor)
        res = c.post(self.url_etc, self.datos_etc(responsable=str(self.personal_otro.id)), format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('responsable', res.data)
        res = c.post(self.url_etc, self.datos_etc(responsable=str(self.personal_tecnico.id)), format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(VerificacionETC.objects.get(pk=res.data['id']).responsable, self.personal_tecnico)

    def test_supervisor_no_elige_personal_dado_de_baja(self):
        Personal.objects.create(id_personal='PER-SUP2', nombre_completo='Sup', agencia=self.agencia,
                                usuario=self.supervisor)
        baja = Personal.objects.create(id_personal='PER-BAJA', nombre_completo='De baja', agencia=self.agencia,
                                       activo=False)
        res = self.cliente(self.supervisor).post(self.url_etc, self.datos_etc(responsable=str(baja.id)),
                                                 format='multipart')
        self.assertEqual(res.status_code, 400)

    def test_reclamo_por_api_exige_equipo(self):
        c = self.cliente(self.supervisor)
        res = c.post(self.url_rec, {'descripcion': 'Sin equipo'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('equipo_etc', res.data)
        res = c.post(self.url_rec, {'descripcion': 'Los dos', 'equipo_etc': str(self.equipo.id),
                                    'componente': str(self.componente.id)}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_supervisor_no_carga_campos_de_admin_eam(self):
        res = self.cliente(self.supervisor).post(self.url_rec, {
            'descripcion': 'x', 'equipo_etc': str(self.equipo.id), 'agencia_responsable': str(self.agencia.id),
            'origen_reclamo': 'VERIFICACION', 'id_reclamo': 'REC-ETC-FALSO', 'observaciones_cierre': 'listo',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        nuevo = Reclamo.objects.get(pk=res.data['id'])
        self.assertEqual(nuevo.origen_reclamo, 'MANUAL')
        self.assertTrue(nuevo.id_reclamo.startswith('REC-MAN-'))
        self.assertFalse(nuevo.observaciones_cierre)

    def test_admin_eam_si_carga_el_origen(self):
        eam = Usuario.objects.create_user('eam_rev', password='x', rol='admin_eam')
        res = self.cliente(eam).post(self.url_rec, {
            'descripcion': 'x', 'equipo_etc': str(self.equipo.id), 'origen_reclamo': 'EXTERNO',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(Reclamo.objects.get(pk=res.data['id']).origen_reclamo, 'EXTERNO')

    # #8: un reenvío de algo que ya llegó no vuelve como rechazado
    def test_reenvio_fuera_del_alcance_devuelve_200(self):
        datos = self.datos_etc()
        self.assertEqual(self.cliente(self.tecnico).post(self.url_etc, datos, format='multipart').status_code, 201)
        # El supervisor deja de tener esa agencia: el registro queda fuera de su alcance
        otro = Usuario.objects.create_user('super_rev', password='x', rol='supervisor_zona')
        otro.agencias_asignadas.add(self.otra_agencia)
        res = self.cliente(otro).post(self.url_etc, datos, format='multipart')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(set(res.data), {'id', 'client_uuid'})   # sin datos de otra zona
        self.assertEqual(VerificacionETC.objects.filter(client_uuid=datos['client_uuid']).count(), 1)

    # #9: el personal del departamento (sin agencia) se puede asignar
    def test_supervisor_crea_reclamo_para_personal_sin_agencia(self):
        res = self.cliente(self.supervisor).post(self.url_rec, {
            'descripcion': 'x', 'equipo_etc': str(self.equipo.id), 'agencia_responsable': str(self.agencia.id),
            'responsable_asignado': str(self.personal_depto.id),
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(Reclamo.objects.get(pk=res.data['id']).responsable_asignado, self.personal_depto)

    def test_supervisor_asigna_personal_sin_agencia(self):
        reclamo = Reclamo.objects.create(id_reclamo='REC-DEP', descripcion='x', agencia_responsable=self.agencia,
                                         equipo_etc=self.equipo)
        res = self.cliente(self.supervisor).patch(f'{self.url_rec}{reclamo.id}/', {
            'responsable_asignado': str(self.personal_depto.id)}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        reclamo.refresh_from_db()
        self.assertEqual((reclamo.responsable_asignado, reclamo.estado), (self.personal_depto, 'ASIGNADO'))
        # Personal de otra agencia sigue sin poder asignarse
        res = self.cliente(self.supervisor).patch(f'{self.url_rec}{reclamo.id}/', {
            'responsable_asignado': str(self.personal_otro.id)}, format='json')
        self.assertEqual(res.status_code, 400)


class LecturasDelControlTests(BaseSigverTest):
    """Contador, tap y arrastradores por unidad; ajustes del control; telemando y batería del ETC."""
    url_reg = '/api/operaciones/verificaciones/'
    url_etc = '/api/operaciones/verificaciones-etc/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.unidad = ElementoEquipo.objects.create(componente=cls.componente, identificador_elemento='Fase R')

    def lectura(self, **extra):
        datos = {'elemento': str(self.unidad.id), 'contador_operaciones': 15230, 'posicion_tap': 3,
                 'tap_maximo': 8, 'tap_minimo': -2, 'arrastradores_repuestos': True, 'modo_control': 'AUTOMATICO'}
        datos.update(extra)
        return datos

    def enviar(self, lecturas, cuando=None, **extra):
        datos = self.datos_regulador(lecturas_unidades=json.dumps(lecturas), **extra)
        if cuando:
            datos['fecha_verificacion'] = cuando.isoformat()
        return self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')

    def datos_etc(self, **extra):
        datos = {
            'id_verificacion': f'VERIF-ETC-{uuid.uuid4().hex[:8]}', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'false', 'observaciones': '', 'requiere_reclamo': 'false', 'prioridad': '',
        }
        datos.update(extra)
        return datos

    # --- Regulador ---
    def test_lectura_y_ajustes_se_guardan(self):
        res = self.enviar([self.lectura()], tension_referencia_v='122.55', ancho_banda_v='2', temporizacion_s='45',
                          ajustes_control='CONFORMES')
        self.assertEqual(res.status_code, 201, res.data)
        v = Verificacion.objects.get(client_uuid=res.data['client_uuid'])
        self.assertEqual(str(v.tension_referencia_v), '122.6')   # decimales de más: se redondea
        self.assertEqual((v.ancho_banda_v, v.temporizacion_s, v.ajustes_control), (2, 45, 'CONFORMES'))
        lectura = v.lecturas_unidades.get()
        self.assertEqual((lectura.contador_operaciones, lectura.posicion_tap, lectura.tap_maximo,
                          lectura.tap_minimo, lectura.modo_control), (15230, 3, 8, -2, 'AUTOMATICO'))

    def test_lectura_de_unidad_nueva_en_la_misma_verificacion(self):
        nueva = str(uuid.uuid4())
        elementos = [{'id': nueva, 'clave': nueva, 'marca': 'TOSHIBA'}]
        datos = self.datos_regulador(elementos=json.dumps(elementos),
                                     lecturas_unidades=json.dumps([self.lectura(elemento=nueva)]))
        res = self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(LecturaUnidad.objects.get().elemento.marca, 'TOSHIBA')

    def test_lectura_de_unidad_ajena_se_rechaza(self):
        otro = Componente.objects.create(id_componente='COMP-AJENO', sitio=self.sitio)
        ajena = ElementoEquipo.objects.create(componente=otro)
        for elemento in (str(ajena.id), str(uuid.uuid4())):
            res = self.enviar([self.lectura(elemento=elemento)])
            self.assertEqual(res.status_code, 400)
            self.assertIn('lecturas_unidades', res.data)
        self.assertFalse(Verificacion.objects.exists())

    def test_dos_lecturas_de_la_misma_unidad_se_rechazan(self):
        res = self.enviar([self.lectura(), self.lectura()])
        self.assertEqual(res.status_code, 400)
        self.assertIn('lecturas_unidades', res.data)

    def test_tap_imposible_o_fuera_de_los_arrastradores_se_rechaza(self):
        for mal in ({'posicion_tap': 17}, {'tap_minimo': 5, 'tap_maximo': 2},
                    {'posicion_tap': 9, 'tap_maximo': 8}, {'contador_operaciones': -1}):
            res = self.enviar([self.lectura(**mal)])
            self.assertEqual(res.status_code, 400, mal)
        self.assertFalse(Verificacion.objects.exists())

    def test_ajustes_fuera_de_rango_se_rechazan(self):
        res = self.enviar([], tension_referencia_v='180')
        self.assertEqual(res.status_code, 400)
        self.assertIn('tension_referencia_v', res.data)

    def test_sin_lecturas_sigue_funcionando(self):
        # Las verificaciones guardadas sin señal con la versión anterior de la app no traen lecturas
        res = self.cliente(self.tecnico).post(self.url_reg, self.datos_regulador(), format='multipart')
        self.assertEqual(res.status_code, 201, res.data)

    def test_operaciones_desde_la_visita_anterior(self):
        hace_un_mes = timezone.now() - timedelta(days=30)
        self.assertEqual(self.enviar([self.lectura(contador_operaciones=15000)], cuando=hace_un_mes).status_code, 201)
        self.assertEqual(self.enviar([self.lectura(contador_operaciones=15230)]).status_code, 201)
        ultima = LecturaUnidad.objects.get(contador_operaciones=15230)
        self.assertEqual(ultima.operaciones_desde_anterior(), 230)
        self.assertIsNone(LecturaUnidad.objects.get(contador_operaciones=15000).operaciones_desde_anterior())

    def test_el_mapa_muestra_el_ultimo_contador(self):
        self.enviar([self.lectura(contador_operaciones=15000)], cuando=timezone.now() - timedelta(days=30))
        self.enviar([self.lectura(contador_operaciones=15230)])
        res = self.cliente(self.tecnico).get('/api/inventario/sitios/')
        sitio = next(f for f in res.data['features'] if f['id'] == str(self.sitio.id))
        self.assertEqual(sitio['properties']['elementos'][0]['ultimo_contador'], 15230)

    def test_el_acta_muestra_las_lecturas(self):
        self.enviar([self.lectura(contador_operaciones=15000)], cuando=timezone.now() - timedelta(days=30))
        res = self.enviar([self.lectura(contador_operaciones=15230, modo_control='MANUAL')],
                          ajustes_control='DISTINTOS', tension_referencia_v='120')
        v = Verificacion.objects.get(client_uuid=res.data['client_uuid'])
        from .views import _lecturas_del_acta
        fila = _lecturas_del_acta(v)[0]
        self.assertEqual((fila['unidad'], fila['diferencia'], fila['tap'], fila['arrastradores'], fila['manual']),
                         ('Fase R', '+230', '3 subir', '2 bajar / 8 subir', True))
        self.client.force_login(self.supervisor)
        pdf = self.client.get(reverse('generar_pdf', args=['regulador', v.id]))
        self.assertEqual(pdf.status_code, 200)
        admin = self.client.get(reverse('admin:operaciones_verificacion_change', args=[v.pk]))
        self.assertContains(admin, '+230 operaciones')
        self.assertContains(admin, 'Distintos de los aprobados')

    # --- ETC ---
    def test_etc_telemando_y_bateria_se_guardan(self):
        datos = self.datos_etc(modo_operacion='REMOTO', recierre='HABILITADO', prueba_telemando='APERTURA_CIERRE',
                               resultado_telemando='OK', operador_cod='Operador COD', tension_bateria_v='24.75')
        res = self.cliente(self.tecnico).post(self.url_etc, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        v = VerificacionETC.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual((v.modo_operacion, v.resultado_telemando, str(v.tension_bateria_v)), ('REMOTO', 'OK', '24.8'))
        self.assertFalse(v.tiene_inconveniente)

    def test_etc_telemando_fallido_marca_inconveniente(self):
        datos = self.datos_etc(prueba_telemando='APERTURA_CIERRE', resultado_telemando='FALLA')
        res = self.cliente(self.tecnico).post(self.url_etc, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertTrue(VerificacionETC.objects.get(client_uuid=datos['client_uuid']).tiene_inconveniente)

    def test_etc_prueba_sin_resultado_se_rechaza(self):
        res = self.cliente(self.tecnico).post(self.url_etc, self.datos_etc(prueba_telemando='SOLO_LECTURA'),
                                              format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('resultado_telemando', res.data)

    def test_etc_sin_prueba_no_guarda_resultado(self):
        datos = self.datos_etc(prueba_telemando='NO_REALIZADA', resultado_telemando='FALLA')
        res = self.cliente(self.tecnico).post(self.url_etc, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        v = VerificacionETC.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual(v.resultado_telemando, '')
        self.assertFalse(v.tiene_inconveniente)

    def test_etc_bateria_fuera_de_rango_se_rechaza(self):
        res = self.cliente(self.tecnico).post(self.url_etc, self.datos_etc(tension_bateria_v='75'), format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('tension_bateria_v', res.data)

    def test_etc_acta_con_telemando(self):
        datos = self.datos_etc(modo_operacion='LOCAL', prueba_telemando='SOLO_LECTURA', resultado_telemando='OK',
                               tension_bateria_v='12.1')
        self.cliente(self.tecnico).post(self.url_etc, datos, format='multipart')
        v = VerificacionETC.objects.get(client_uuid=datos['client_uuid'])
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get(reverse('generar_pdf', args=['etc', v.id])).status_code, 200)


class InspeccionYMedicionesTests(BaseSigverTest):
    """Lista de chequeo (regulador y ETC), mediciones del control y del ETC, y datos del ensayo PAT."""
    url_reg = '/api/operaciones/verificaciones/'
    url_etc = '/api/operaciones/verificaciones-etc/'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls._media)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
        super().tearDownClass()

    def item(self, codigo):
        return ItemInspeccion.objects.get(codigo=codigo)   # los carga la migración 0020

    def respuestas(self, *pares):
        return json.dumps([{'item': self.item(c).pk, 'resultado': r, 'observacion': o} for c, r, o in pares])

    def datos_etc(self, **extra):
        datos = {
            'id_verificacion': f'VERIF-ETC-{uuid.uuid4().hex[:8]}', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'false', 'observaciones': '', 'requiere_reclamo': 'false', 'prioridad': '',
        }
        datos.update(extra)
        return datos

    def test_catalogo_por_tipo_de_equipo(self):
        res = self.cliente(self.tecnico).get('/api/operaciones/items-inspeccion/')
        self.assertEqual(res.status_code, 200)
        tipos = {i['tipo_equipo'] for i in res.data}
        self.assertEqual(tipos, {'REGULADOR', 'ETC'})
        ItemInspeccion.objects.filter(codigo='R-T01').update(activo=False)
        res = self.cliente(self.tecnico).get('/api/operaciones/items-inspeccion/')
        self.assertNotIn('R-T01', [i['codigo'] for i in res.data])

    def test_regulador_guarda_inspeccion_y_mediciones(self):
        datos = self.datos_regulador(
            inspeccion=self.respuestas(('R-T01', 'CONFORME', ''), ('R-T02', 'NO_CONFORME', 'Fuga en la junta'),
                                       ('R-E04', 'NO_APLICA', '')),
            tension_salida_v='121.35', corriente_carga_a='85.5', prueba_funcional='OK', nro_orden_trabajo='OT-123')
        res = self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        v = Verificacion.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual((str(v.tension_salida_v), str(v.corriente_carga_a), v.prueba_funcional, v.nro_orden_trabajo),
                         ('121.4', '85.5', 'OK', 'OT-123'))
        nc = v.inspeccion.get(resultado='NO_CONFORME')
        self.assertEqual((nc.item.codigo, nc.observacion), ('R-T02', 'Fuga en la junta'))
        self.assertEqual(v.inspeccion.count(), 3)

    def test_item_del_otro_equipo_o_repetido_se_rechaza(self):
        for respuestas in (self.respuestas(('E-M01', 'CONFORME', '')),
                           self.respuestas(('R-T01', 'CONFORME', ''), ('R-T01', 'NO_CONFORME', ''))):
            res = self.cliente(self.tecnico).post(self.url_reg, self.datos_regulador(inspeccion=respuestas),
                                                  format='multipart')
            self.assertEqual(res.status_code, 400)
            self.assertIn('inspeccion', res.data)
        self.assertFalse(Verificacion.objects.exists())

    def test_item_desactivado_despues_de_guardar_sin_senal_se_acepta(self):
        respuestas = self.respuestas(('R-T01', 'CONFORME', ''))
        ItemInspeccion.objects.filter(codigo='R-T01').update(activo=False)
        res = self.cliente(self.tecnico).post(self.url_reg, self.datos_regulador(inspeccion=respuestas),
                                              format='multipart')
        self.assertEqual(res.status_code, 201, res.data)

    def test_etc_guarda_inspeccion_mediciones_y_fallas_multiples(self):
        f1, f2 = TipoFallaETC.objects.filter(gravedad='BAJA')[:2]
        datos = self.datos_etc(
            inspeccion=self.respuestas(('E-M01', 'CONFORME', ''), ('E-M03', 'NO_APLICA', '')),
            tecnologia_com='LTE', operadora='Tigo', senal_dbm='-95', tension_auxiliar_v='220.4',
            version_firmware='1.2.3', contador_operaciones='412', desgaste_contactos_pct='12.55',
            nro_orden_trabajo='OT-9', foto_control=imagen_de_prueba('panel.jpg'), fallas=[f1.pk, f2.pk])
        res = self.cliente(self.tecnico).post(self.url_etc, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        v = VerificacionETC.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual((v.tecnologia_com, v.operadora, v.senal_dbm, str(v.tension_auxiliar_v), v.version_firmware,
                          v.contador_operaciones, str(v.desgaste_contactos_pct), v.nro_orden_trabajo),
                         ('LTE', 'Tigo', -95, '220.4', '1.2.3', 412, '12.6', 'OT-9'))
        self.assertTrue(v.foto_control)
        self.assertEqual(v.fallas.count(), 2)   # las fallas repetidas en el multipart siguen llegando todas
        self.assertEqual(v.inspeccion.count(), 2)

    def test_etc_valores_imposibles_se_rechazan(self):
        for campo, valor in (('senal_dbm', '20'), ('desgaste_contactos_pct', '120'), ('tension_auxiliar_v', '400')):
            res = self.cliente(self.tecnico).post(self.url_etc, self.datos_etc(**{campo: valor}), format='multipart')
            self.assertEqual(res.status_code, 400, campo)
            self.assertIn(campo, res.data)

    def test_etc_item_de_regulador_se_rechaza(self):
        res = self.cliente(self.tecnico).post(self.url_etc, self.datos_etc(
            inspeccion=self.respuestas(('R-T01', 'CONFORME', ''))), format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('inspeccion', res.data)

    def test_ensayo_pat_con_tierra_medida(self):
        ensayos = [{'id_ensayo': 'PAT-TIERRA', 'fecha_ensayo': timezone.now().isoformat(), 'resultado': 'CONFORME',
                    'tierra_medida': 'DESCARGADORES', 'desconectada': True,
                    'lecturas': [{'id_lectura': 'L-T', 'tipo_lectura': 'MEDICION', 'distancia_m': 20, 'valor_ohm': 4}]}]
        res = self.cliente(self.tecnico).post(self.url_reg, self.datos_regulador(ensayos_pat=json.dumps(ensayos)),
                                              format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        e = EnsayoPAT.objects.get(id_ensayo='PAT-TIERRA')
        self.assertEqual((e.tierra_medida, e.desconectada), ('DESCARGADORES', True))

    def test_admin_y_acta_muestran_la_inspeccion(self):
        datos = self.datos_regulador(inspeccion=self.respuestas(('R-T02', 'NO_CONFORME', 'Fuga en la junta')),
                                     prueba_funcional='FALLA')
        self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        v = Verificacion.objects.get(client_uuid=datos['client_uuid'])
        self.client.force_login(self.supervisor)
        admin = self.client.get(reverse('admin:operaciones_verificacion_change', args=[v.pk]))
        self.assertContains(admin, 'Fuga en la junta')
        self.assertContains(admin, 'No conforme')
        self.assertEqual(self.client.get(reverse('generar_pdf', args=['regulador', v.id])).status_code, 200)
        etc = self.datos_etc(inspeccion=self.respuestas(('E-M02', 'NO_CONFORME', 'Palanca baja')))
        self.cliente(self.tecnico).post(self.url_etc, etc, format='multipart')
        v_etc = VerificacionETC.objects.get(client_uuid=etc['client_uuid'])
        self.assertContains(self.client.get(reverse('admin:operaciones_verificacionetc_change', args=[v_etc.pk])),
                            'Palanca baja')
        self.assertEqual(self.client.get(reverse('generar_pdf', args=['etc', v_etc.id])).status_code, 200)

    def test_numeros_vacios_se_guardan_sin_dato(self):
        # La app manda '' en los números que el técnico dejó vacíos (y así quedaron en la cola sin señal)
        vacios = {'tension_referencia_v': '', 'ancho_banda_v': '', 'temporizacion_s': '', 'tension_salida_v': '',
                  'corriente_carga_a': ''}
        res = self.cliente(self.tecnico).post(self.url_reg, self.datos_regulador(**vacios), format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        v = Verificacion.objects.get(client_uuid=res.data['client_uuid'])
        self.assertIsNone(v.temporizacion_s)
        vacios = {'tension_bateria_v': '', 'tension_auxiliar_v': '', 'senal_dbm': '', 'contador_operaciones': '',
                  'desgaste_contactos_pct': ''}
        res = self.cliente(self.tecnico).post(self.url_etc, self.datos_etc(**vacios), format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertIsNone(VerificacionETC.objects.get(client_uuid=res.data['client_uuid']).senal_dbm)

    def test_item_respondido_no_se_borra(self):
        self.cliente(self.tecnico).post(self.url_reg, self.datos_regulador(
            inspeccion=self.respuestas(('R-T01', 'CONFORME', ''))), format='multipart')
        from .admin import ItemInspeccionAdmin
        admin_items = ItemInspeccionAdmin(ItemInspeccion, admin_site)
        req = RequestFactory().get('/')
        req.user = Usuario.objects.create_superuser('root', password='x')
        self.assertFalse(admin_items.has_delete_permission(req, self.item('R-T01')))
        self.assertTrue(admin_items.has_delete_permission(req, self.item('R-T02')))
        self.assertTrue(RespuestaInspeccion.objects.exists())


class ManiobraAjustesYPlanTests(BaseSigverTest):
    """Maniobra y seguridad, más ajustes del control, estado del ETC, fallas automáticas y plan de inspección."""
    url_reg = '/api/operaciones/verificaciones/'
    url_etc = '/api/operaciones/verificaciones-etc/'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls._media)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
        super().tearDownClass()

    def datos_etc(self, **extra):
        datos = {
            'id_verificacion': f'VERIF-ETC-{uuid.uuid4().hex[:8]}', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'false', 'observaciones': '', 'requiere_reclamo': 'false', 'prioridad': '',
        }
        datos.update(extra)
        return datos

    def guardar_etc(self, **extra):
        res = self.cliente(self.tecnico).post(self.url_etc, self.datos_etc(**extra), format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        return VerificacionETC.objects.get(client_uuid=res.data['client_uuid'])

    def test_regulador_guarda_ajustes_maniobra_y_condiciones(self):
        datos = self.datos_regulador(
            nro_consignacion='C-77', autorizado_por_cod='Operador Pérez', analisis_seguridad='true',
            compensacion_r_v='3.5', compensacion_x_v='-1.2', limitador_tension='HABILITADO',
            limite_superior_v='126', limite_inferior_v='114', flujo_inverso='COGENERACION',
            factor_potencia='0.92', demanda_maxima_a='140.5',
            termografia_carga_pct='35', termografia_cielo='SOLEADO', termografia_viento='CALMO')
        res = self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        v = Verificacion.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual((v.nro_consignacion, v.autorizado_por_cod, v.analisis_seguridad), ('C-77', 'Operador Pérez', True))
        self.assertEqual((str(v.compensacion_r_v), str(v.compensacion_x_v), v.flujo_inverso, str(v.factor_potencia)),
                         ('3.5', '-1.2', 'COGENERACION', '0.92'))
        self.assertEqual((v.termografia_carga_pct, v.termografia_cielo), (35, 'SOLEADO'))
        self.client.force_login(self.supervisor)
        pdf = self.client.get(reverse('generar_pdf', args=['regulador', v.id]))
        self.assertEqual(pdf.status_code, 200)

    def test_limites_invertidos_o_fuera_de_rango_se_rechazan(self):
        for extra, campo in (({'limite_superior_v': '114', 'limite_inferior_v': '126'}, 'limite_inferior_v'),
                             ({'factor_potencia': '1.5'}, 'factor_potencia'),
                             ({'compensacion_r_v': '30'}, 'compensacion_r_v')):
            res = self.cliente(self.tecnico).post(self.url_reg, self.datos_regulador(**extra), format='multipart')
            self.assertEqual(res.status_code, 400, extra)
            self.assertIn(campo, res.data)

    def test_etc_discordancia_bateria_y_telemando_agregan_sus_fallas(self):
        v = self.guardar_etc(posicion_campo='ABIERTO', posicion_scada='CERRADO', test_bateria='FALLA',
                             prueba_telemando='APERTURA_CIERRE', resultado_telemando='FALLA')
        self.assertTrue(v.tiene_inconveniente)
        self.assertEqual(sorted(v.fallas.values_list('numero', flat=True)), [18, 19, 22])

    def test_etc_falla_ya_marcada_no_se_duplica_y_posiciones_iguales_no_agregan(self):
        f22 = TipoFallaETC.objects.get(numero=22)
        v = self.guardar_etc(posicion_campo='CERRADO', posicion_scada='CERRADO', test_bateria='FALLA', fallas=[f22.pk])
        self.assertEqual(list(v.fallas.values_list('numero', flat=True)), [22])
        v = self.guardar_etc(posicion_campo='CERRADO', posicion_scada='CERRADO', test_bateria='OK')
        self.assertFalse(v.tiene_inconveniente)
        self.assertFalse(v.fallas.exists())

    def test_etc_guarda_estado_bateria_eventos_termografia_y_fotos(self):
        v = self.guardar_etc(
            proteccion='HABILITADA', falla_tierra='BLOQUEADA', ajustes_proteccion='DISTINTOS',
            bateria_fecha_instalacion='2024-03-01', registro_eventos_descargado='true',
            ultimo_evento='Disparo por sobrecorriente 12/11', termografia_punto='Borne fase S',
            termografia_delta_c='22.5', foto_placa=imagen_de_prueba('placa.jpg'),
            foto_gabinete=imagen_de_prueba('gabinete.jpg'), nro_consignacion='C-1', analisis_seguridad='false')
        self.assertEqual((v.proteccion, v.falla_tierra, v.ajustes_proteccion), ('HABILITADA', 'BLOQUEADA', 'DISTINTOS'))
        self.assertEqual(str(v.bateria_fecha_instalacion), '2024-03-01')
        self.assertEqual(v.nivel_termografia, 'Nivel 3')
        self.assertTrue(v.foto_placa and v.foto_gabinete)
        self.assertIs(v.analisis_seguridad, False)
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get(reverse('generar_pdf', args=['etc', v.id])).status_code, 200)
        admin = self.client.get(reverse('admin:operaciones_verificacionetc_change', args=[v.pk]))
        self.assertContains(admin, 'Nivel 3')

    def test_mapa_trae_la_visita_anterior_del_etc(self):
        self.guardar_etc(tension_bateria_v='24.1', senal_dbm='-90', contador_operaciones='400')
        self.guardar_etc(tension_bateria_v='23.5')   # la última no midió señal ni contador
        res = self.cliente(self.tecnico).get('/api/inventario/equipos/')
        props = next(f['properties'] for f in res.data['features'] if f['id'] == str(self.equipo.id))
        self.assertEqual((props['anterior_bateria_v'], props['anterior_senal_dbm'], props['anterior_contador']),
                         ('23.5', -90, 400))

    def test_plan_de_inspeccion_en_el_mapa(self):
        PlanInspeccion.objects.filter(tipo_equipo='ETC').update(dias_entre_inspecciones=30)
        res = self.cliente(self.tecnico).get('/api/inventario/sitios/')
        sitio = next(f['properties'] for f in res.data['features'] if f['id'] == str(self.sitio.id))
        self.assertIsNone(sitio['proxima_inspeccion'])         # nunca verificado
        self.assertIsNone(sitio['fecha_ultima_verificacion'])
        self.cliente(self.tecnico).post(self.url_reg, self.datos_regulador(), format='multipart')
        self.guardar_etc()
        res = self.cliente(self.tecnico).get('/api/inventario/sitios/')
        sitio = next(f['properties'] for f in res.data['features'] if f['id'] == str(self.sitio.id))
        self.assertEqual(sitio['proxima_inspeccion'], str(timezone.localdate() + timedelta(days=180)))
        res = self.cliente(self.tecnico).get('/api/inventario/equipos/')
        etc = next(f['properties'] for f in res.data['features'] if f['id'] == str(self.equipo.id))
        self.assertEqual(etc['proxima_inspeccion'], str(timezone.localdate() + timedelta(days=30)))
        self.assertEqual((etc['dias_inspeccion'], sitio['dias_inspeccion']), (30, 180))

    def test_admin_filtra_inspecciones_vencidas(self):
        res = self.cliente(self.tecnico).post(self.url_reg, self.datos_regulador(), format='multipart')
        Verificacion.objects.filter(client_uuid=res.data['client_uuid']).update(
            fecha_verificacion=timezone.now() - timedelta(days=200))
        admin_user = Usuario.objects.create_superuser('jefe_plan', password='x')
        self.client.force_login(admin_user)
        vencidas = self.client.get(reverse('admin:inventario_sitio_changelist') + '?inspeccion=vencida')
        self.assertContains(vencidas, 'SIT-TST-1')
        self.assertContains(vencidas, 'Vencida')
        PlanInspeccion.objects.filter(tipo_equipo='REGULADOR').update(dias_entre_inspecciones=365)
        al_dia = self.client.get(reverse('admin:inventario_sitio_changelist') + '?inspeccion=al_dia')
        self.assertContains(al_dia, 'SIT-TST-1')
        self.assertEqual(self.client.get(reverse('admin:inventario_equipoetc_changelist') + '?inspeccion=vencida')
                         .status_code, 200)


class IndicadoresHistorialExcelTests(BaseSigverTest):
    """Indicadores de inspección, historial por equipo y exportación a Excel (admin)."""
    url_reg = '/api/operaciones/verificaciones/'
    url_etc = '/api/operaciones/verificaciones-etc/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.unidad = ElementoEquipo.objects.create(componente=cls.componente, identificador_elemento='Fase R')

    def etc(self, dias_atras, **extra):
        datos = {
            'id_verificacion': f'VERIF-ETC-{uuid.uuid4().hex[:8]}', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'tiene_inconveniente': 'false', 'requiere_reclamo': 'false',
            'prioridad': '', 'fecha_verificacion': (timezone.now() - timedelta(days=dias_atras)).isoformat(),
        }
        datos.update(extra)
        res = self.cliente(self.tecnico).post(self.url_etc, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)

    def regulador(self, dias_atras, contador, minimo=-2, maximo=8, **extra):
        lectura = {'elemento': str(self.unidad.id), 'contador_operaciones': contador, 'posicion_tap': 3,
                   'tap_minimo': minimo, 'tap_maximo': maximo, 'modo_control': 'AUTOMATICO'}
        datos = self.datos_regulador(lecturas_unidades=json.dumps([lectura]), **extra)
        datos['fecha_verificacion'] = (timezone.now() - timedelta(days=dias_atras)).isoformat()
        res = self.cliente(self.tecnico).post(self.url_reg, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)

    def falla(self, numero):
        return str(TipoFallaETC.objects.get(numero=numero).pk)

    def no_conforme(self, codigo='R-T02'):
        item = ItemInspeccion.objects.get(codigo=codigo)
        return json.dumps([{'item': item.pk, 'resultado': 'NO_CONFORME', 'observacion': 'Fuga en la junta'}])

    def cargar_historia(self):
        # ETC: la batería baja de visita en visita y dos veces se encontró un problema
        # (la API no acepta verificaciones de más de 60 días)
        self.etc(50, tension_bateria_v='25.1', senal_dbm='-80', contador_operaciones='400', tiene_inconveniente='true',
                 fallas=[self.falla(22)])
        self.etc(20, tension_bateria_v='24.2', senal_dbm='-86', contador_operaciones='412')
        self.etc(2, tension_bateria_v='23.0', senal_dbm='-91', contador_operaciones='430', tiene_inconveniente='true',
                 fallas=[self.falla(22), self.falla(18)])
        # Regulador: el contador sube y los arrastradores llegan al extremo; dos veces con ítems no conformes
        self.regulador(40, 15000, inspeccion=self.no_conforme())
        self.regulador(5, 15800, maximo=16, inspeccion=self.no_conforme())

    def test_indicadores_de_inspeccion(self):
        self.cargar_historia()
        self.client.force_login(self.supervisor)
        res = self.client.get(reverse('admin:operaciones_verificacion_indicadores') + '?periodo=90')
        self.assertEqual(res.status_code, 200)
        ind = res.context['ind']
        # Plan: el regulador (180 días) y el ETC (90) están al día
        self.assertEqual((ind['plan']['reguladores']['al_dia'], ind['plan']['etc']['al_dia']), (1, 1))
        self.assertEqual(ind['plan']['por_subestacion'][0]['nombre'], 'TSTSE')
        self.assertEqual((ind['verificaciones_reguladores'], ind['verificaciones_etc'], ind['con_problemas']),
                         (2, 3, 4))
        self.assertEqual([(i['item__codigo'], i['veces'], i['equipos']) for i in ind['items']], [('R-T02', 2, 1)])
        self.assertEqual([(f['tipofallaetc__codigo'], f['veces']) for f in ind['fallas']][0][1], 2)
        self.assertEqual(sorted((r['tipo'], r['veces']) for r in ind['repetidos']), [('ETC', 2), ('Regulador', 2)])
        self.assertContains(res, 'Equipos que vuelven a fallar')
        # En 30 días ya no se repite nada
        res = self.client.get(reverse('admin:operaciones_verificacion_indicadores') + '?periodo=30')
        self.assertEqual(res.context['ind']['repetidos'], [])

    def test_indicadores_respetan_el_alcance_y_el_plan_vencido(self):
        self.cargar_historia()
        otro = Usuario.objects.create_user('super2', password='x', rol='supervisor_zona')
        otro.agencias_asignadas.add(self.otra_agencia)
        self.client.force_login(otro)
        ind = self.client.get(reverse('admin:operaciones_verificacion_indicadores')).context['ind']
        self.assertEqual((ind['verificaciones'], ind['items'], ind['fallas']), (0, [], []))
        # El plan es de todo el inventario: con 1 día entre inspecciones, el regulador queda vencido
        PlanInspeccion.objects.filter(tipo_equipo='REGULADOR').update(dias_entre_inspecciones=1)
        ind = self.client.get(reverse('admin:operaciones_verificacion_indicadores')).context['ind']
        self.assertEqual((ind['plan']['reguladores']['vencidos'], ind['plan']['reguladores']['pct_al_dia']), (1, 0))

    def test_indicadores_en_excel(self):
        from openpyxl import load_workbook
        self.cargar_historia()
        self.client.force_login(self.supervisor)
        res = self.client.get(reverse('admin:operaciones_verificacion_indicadores') + '?formato=xlsx')
        self.assertEqual(res['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.assertIn('indicadores_inspeccion_', res['Content-Disposition'])
        libro = load_workbook(io.BytesIO(res.content))
        self.assertEqual(libro.sheetnames, ['Cumplimiento del plan', 'Por subestación', 'Ítems no conformes',
                                            'Fallas de los ETC', 'Vuelven a fallar'])
        self.assertEqual([c.value for c in libro['Ítems no conformes'][2]][:1], ['R-T02'])

    def test_historial_etc_y_regulador(self):
        self.cargar_historia()
        self.client.force_login(self.supervisor)
        res = self.client.get(reverse('admin:inventario_equipoetc_historial', args=[self.equipo.pk]))
        self.assertEqual(res.status_code, 200)
        filas = res.context['filas']
        self.assertEqual(len(filas), 3)
        # La más reciente primero, con lo que cambió desde la anterior
        self.assertEqual((str(filas[0]['dif_bateria']), filas[0]['dif_senal'], filas[0]['operaciones']),
                         ('-1.2', -5, 18))
        self.assertIsNone(filas[-1]['dif_bateria'])
        self.assertEqual(len(res.context['graficos']), 3)   # batería, señal y contador
        self.assertContains(res, 'sg-grafico-linea')
        self.assertContains(res, 'Tensión de la batería')

        res = self.client.get(reverse('admin:inventario_sitio_historial', args=[self.sitio.pk]))
        filas = res.context['filas']
        unidad = filas[0]['unidades'][0]
        self.assertEqual((unidad['nombre'], unidad['operaciones'], unidad['al_limite']), ('Fase R', 800, True))
        self.assertEqual(filas[0]['no_conformes'], 1)
        self.assertContains(res, 'al límite')
        # Enlace desde la ficha del equipo
        ficha = self.client.get(reverse('admin:inventario_equipoetc_change', args=[self.equipo.pk]))
        self.assertContains(ficha, reverse('admin:inventario_equipoetc_historial', args=[self.equipo.pk]))

    def test_historial_respeta_el_alcance(self):
        self.cargar_historia()
        otro = Usuario.objects.create_user('super3', password='x', rol='supervisor_zona')
        otro.agencias_asignadas.add(self.otra_agencia)
        self.client.force_login(otro)
        res = self.client.get(reverse('admin:inventario_equipoetc_historial', args=[self.equipo.pk]))
        self.assertEqual((res.status_code, res.context['filas'], res.context['graficos']), (200, [], []))
        self.client.force_login(self.tecnico)   # sin acceso al admin
        res = self.client.get(reverse('admin:inventario_equipoetc_historial', args=[self.equipo.pk]))
        self.assertEqual(res.status_code, 302)

    def test_exportar_a_excel_desde_los_listados(self):
        from openpyxl import load_workbook
        self.cargar_historia()
        self.client.force_login(self.supervisor)

        def exportar(modelo, ids):
            res = self.client.post(reverse(f'admin:{modelo}_changelist'),
                                   {'action': 'exportar_excel', '_selected_action': [str(i) for i in ids]})
            self.assertEqual(res.status_code, 200, modelo)
            hoja = load_workbook(io.BytesIO(res.content)).active
            return [[c.value for c in fila] for fila in hoja.iter_rows()]

        filas = exportar('operaciones_verificacionetc', VerificacionETC.objects.values_list('pk', flat=True))
        encabezados = filas[0]
        self.assertEqual(len(filas), 4)
        ultima = next(f for f in filas[1:] if f[encabezados.index('Batería (V)')] == 23.0)
        self.assertEqual(ultima[encabezados.index('Equipo')], 'TST-99')
        self.assertEqual(ultima[encabezados.index('Con inconveniente')], 'Sí')
        self.assertEqual(sorted(ultima[encabezados.index('Fallas')].split(', ')),
                         sorted(TipoFallaETC.objects.filter(numero__in=(18, 22)).values_list('codigo', flat=True)))
        self.assertIsInstance(ultima[encabezados.index('Fecha')], datetime)

        filas = exportar('operaciones_verificacion', Verificacion.objects.values_list('pk', flat=True))
        self.assertEqual([f[filas[0].index('Ítems no conformes')] for f in filas[1:]], [1, 1])
        self.assertEqual(filas[1][filas[0].index('Estado del sitio')], 'Normal')   # el texto, no la clave

        filas = exportar('inventario_equipoetc', [self.equipo.pk])
        self.assertEqual(filas[0][-1], 'Próxima inspección')
        self.assertIsInstance(filas[1][-1], datetime)   # fecha (Excel la guarda como fecha y hora)

        filas = exportar('inventario_sitio', [self.sitio.pk])
        self.assertEqual(filas[1][0], 'SIT-TST-1')

        reclamo = Reclamo.objects.create(id_reclamo='REC-XLS', equipo_etc=self.equipo, descripcion='Batería',
                                         agencia_responsable=self.agencia)
        filas = exportar('operaciones_reclamo', [reclamo.pk])
        self.assertEqual((filas[1][0], filas[1][1]), ('REC-XLS', 'ETC TST-99'))


class PorVisitarDatosTests(BaseSigverTest):
    """Lo que la app necesita para «Por visitar»: la agencia de cada regulador y las del usuario."""

    def test_perfil_trae_las_agencias(self):
        perfil = self.cliente(self.tecnico).get('/api/usuarios/me/').data
        self.assertEqual(perfil['agencias'], [str(self.agencia.id)])
        self.supervisor.agencias_asignadas.add(self.otra_agencia)
        perfil = self.cliente(self.supervisor).get('/api/usuarios/me/').data
        self.assertEqual(sorted(perfil['agencias']), sorted([str(self.agencia.id), str(self.otra_agencia.id)]))
        # Sin agencias: todo el departamento
        self.assertIsNone(self.cliente(self.consulta).get('/api/usuarios/me/').data['agencias'])

    def test_mapa_trae_la_agencia_del_regulador(self):
        res = self.cliente(self.tecnico).get('/api/inventario/sitios/')
        sitios = res.data['features'] if 'features' in res.data else res.data['results']['features']
        self.assertEqual(str(sitios[0]['properties']['agencia_id']), str(self.agencia.id))


@override_settings(SIGVER_AVISOS_CORREO=True, SIGVER_URL_PUBLICA='https://sigver.test')
class AvisosSupervisorTests(ConEvidenciaTests):
    """Avisos al supervisor: qué se avisa, a quién, y que no se repiten."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.supervisor.email = 'super@ande.test'
        cls.supervisor.save()
        cls.sup_otra = Usuario.objects.create_user('sup_otra', password='x', rol='supervisor_zona',
                                                   email='otra@ande.test')
        cls.sup_otra.agencias_asignadas.add(cls.otra_agencia)
        cls.jefe = Usuario.objects.create_user('jefe', password='x', rol='admin_eam')   # todo el departamento

    def avisados(self, tipo):
        return set(Aviso.objects.filter(tipo=tipo).values_list('usuario__username', flat=True))

    def test_falla_nueva_avisa_a_los_supervisores_de_la_agencia(self):
        from django.core import mail
        datos = self.datos_regulador(requiere_reclamo='true', prioridad='CRITICA', observaciones='Fuga de aceite')
        with self.captureOnCommitCallbacks(execute=True):
            res = self.cliente(self.tecnico).post('/api/operaciones/verificaciones/', datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.avisados('FALLA_NUEVA'), {'super', 'jefe'})   # no el de otra agencia
        aviso = Aviso.objects.get(usuario=self.supervisor)
        self.assertTrue(aviso.urgente)
        self.assertEqual(aviso.titulo, 'Falla nueva en regulador SIT-TST-1 (prioridad crítica)')
        self.assertIn('Técnico Uno', aviso.detalle)
        self.assertIn('Fuga de aceite', aviso.detalle)
        # Correo solo a quien tiene dirección, con el enlace al reclamo
        self.assertEqual([m.to for m in mail.outbox], [['super@ande.test']])
        self.assertTrue(mail.outbox[0].subject.startswith('[SIGVER] URGENTE: Falla nueva'))
        self.assertIn(f'https://sigver.test/admin/operaciones/reclamo/{aviso.reclamo_id}/change/', mail.outbox[0].body)

    def test_falla_repetida_solo_si_sube_la_prioridad(self):
        url = '/api/operaciones/verificaciones/'
        c = self.cliente(self.tecnico)
        c.post(url, self.datos_regulador(requiere_reclamo='true', prioridad='MEDIA'), format='multipart')
        c.post(url, self.datos_regulador(requiere_reclamo='true', prioridad='BAJA'), format='multipart')
        self.assertEqual(self.avisados('FALLA_REPETIDA'), set())
        c.post(url, self.datos_regulador(requiere_reclamo='true', prioridad='ALTA'), format='multipart')
        aviso = Aviso.objects.get(tipo='FALLA_REPETIDA', usuario=self.supervisor)
        self.assertIn('La prioridad subió a alta', aviso.detalle)

    def test_para_validar_y_se_da_por_leido_al_validar(self):
        self.reclamo.agencia_responsable = self.otra_agencia
        self.reclamo.save()
        self.enviar_a_validacion()
        self.assertEqual(self.avisados('PARA_VALIDAR'), {'sup_otra', 'jefe'})
        # Valida uno: el aviso del otro ya no pide nada; el que validó no recibe aviso
        res = self.cliente(self.jefe).patch(self.detalle, {'estado': 'CERRADO'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertFalse(Aviso.objects.filter(leido__isnull=True).exists())

    def test_vencidos_una_vez_por_plazo(self):
        Reclamo.objects.filter(pk=self.reclamo.pk).update(fecha_limite=timezone.now() - timedelta(hours=2))
        self.assertEqual(avisos.revisar_vencidos(forzar=True), 2)   # super y jefe
        self.assertEqual(avisos.revisar_vencidos(forzar=True), 0)
        aviso = Aviso.objects.get(tipo='VENCIDO', usuario=self.supervisor)
        self.assertTrue(aviso.urgente)
        self.assertIn('Técnico Uno', aviso.detalle)
        # Un plazo nuevo que también vence: se vuelve a avisar
        Reclamo.objects.filter(pk=self.reclamo.pk).update(fecha_limite=timezone.now() - timedelta(minutes=5))
        self.assertEqual(avisos.revisar_vencidos(forzar=True), 2)

    def test_api_de_la_app(self):
        Reclamo.objects.filter(pk=self.reclamo.pk).update(fecha_limite=timezone.now() - timedelta(hours=2))
        avisos.revisar_vencidos(forzar=True)
        c = self.cliente(self.supervisor)
        datos = c.get('/api/operaciones/avisos/').data
        self.assertEqual(datos['no_leidos'], 1)
        self.assertEqual(datos['avisos'][0]['equipo'], 'REC-VAL')
        # Nadie marca los avisos de otro
        ajeno = Aviso.objects.get(usuario=self.jefe).id
        self.assertEqual(c.post('/api/operaciones/avisos/leer/', {'ids': [ajeno]}, format='json').data['leidos'], 0)
        self.assertEqual(c.post('/api/operaciones/avisos/leer/', {'todos': True}, format='json').data['leidos'], 1)
        self.assertEqual(c.get('/api/operaciones/avisos/').data['no_leidos'], 0)
        # El técnico no recibe avisos de supervisor
        self.assertEqual(self.cliente(self.tecnico).get('/api/operaciones/avisos/').data['no_leidos'], 0)

    def test_admin_inicio_y_abrir_el_aviso(self):
        Reclamo.objects.filter(pk=self.reclamo.pk).update(fecha_limite=timezone.now() - timedelta(hours=2))
        self.supervisor.is_staff = True
        self.supervisor.save()
        self.client.force_login(self.supervisor)
        res = self.client.get('/admin/')
        self.assertContains(res, 'Avisos sin leer · 1')
        self.assertContains(res, 'Reclamo vencido: REC-VAL')
        aviso = Aviso.objects.get(usuario=self.supervisor)
        self.assertEqual(self.client.get('/admin/operaciones/aviso/').status_code, 200)
        res = self.client.get(f'/admin/operaciones/aviso/{aviso.pk}/abrir/')
        self.assertRedirects(res, f'/admin/operaciones/reclamo/{self.reclamo.pk}/change/', fetch_redirect_response=False)
        aviso.refresh_from_db()
        self.assertIsNotNone(aviso.leido)
        ajeno = Aviso.objects.get(usuario=self.jefe)
        self.assertEqual(self.client.get(f'/admin/operaciones/aviso/{ajeno.pk}/abrir/').status_code, 404)


class FirmaElectronicaTests(ConEvidenciaTests):
    """Firma por usuario, huella de los datos (también las fotos) y conformidad del supervisor."""
    url_etc = '/api/operaciones/verificaciones-etc/'

    def enviar_etc(self, usuario=None, **extra):
        datos = {
            'id_verificacion': f'VERIF-ETC-{uuid.uuid4().hex[:8]}', 'client_uuid': str(uuid.uuid4()),
            'equipo_etc': str(self.equipo.id), 'fecha_verificacion': timezone.now().isoformat(),
            'tiene_inconveniente': 'false', 'observaciones': 'Todo en orden', 'requiere_reclamo': 'false',
            'prioridad': '', 'tension_bateria_v': '24.10', 'foto': imagen_de_prueba('etc.jpg'),
        }
        datos.update(extra)
        res = self.cliente(usuario or self.tecnico).post(self.url_etc, datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        return VerificacionETC.objects.get(client_uuid=datos['client_uuid'])

    def accion_conformidad(self, usuario, *verificaciones):
        request = RequestFactory().post('/admin/')
        request.user = usuario
        mensajes = []
        request._messages = type('M', (), {'add': lambda _s, nivel, texto, *a, **k: mensajes.append(texto)})()
        modelo = type(verificaciones[0])
        admin_site._registry[modelo].dar_conformidad(request, modelo.objects.filter(
            pk__in=[v.pk for v in verificaciones]))
        return mensajes

    def test_queda_firmada_y_cualquier_cambio_altera_la_huella(self):
        verif = self.enviar_etc()
        self.assertEqual(len(verif.huella), 64)
        self.assertEqual(verif.firmada_por, self.tecnico)
        self.assertEqual(firma.estado(verif), firma.INTEGRA)
        # Un dato cambiado después (p. ej., desde el admin)
        VerificacionETC.objects.filter(pk=verif.pk).update(observaciones='Todo en orden.')
        verif.refresh_from_db()
        self.assertEqual(firma.estado(verif), firma.ALTERADA)
        # Volver al dato original devuelve la misma huella: el cálculo es siempre el mismo
        VerificacionETC.objects.filter(pk=verif.pk).update(observaciones='Todo en orden')
        self.assertEqual(firma.estado(verif), firma.INTEGRA)

    def test_una_foto_cambiada_altera_la_huella(self):
        verif = self.enviar_etc()
        with open(verif.foto.path, 'ab') as archivo:
            archivo.write(b'x')
        self.assertEqual(firma.estado(verif), firma.ALTERADA)

    def test_regulador_incluye_mediciones_y_lecturas(self):
        termos = [{'id_medicion': 'TERM-FIR-1', 'punto': 'P-TST', 'fecha_hora': timezone.now().isoformat(),
                   'temperatura_punto_c': 45.5, 'temperatura_ambiente_c': 30, 'delta_temperatura_c': 15.5,
                   'nivel_termografico': 'Nivel 1'}]
        ensayos = [{'id_ensayo': 'PAT-FIR-1', 'fecha_ensayo': timezone.now().isoformat(), 'resultado': 'CONFORME',
                    'condicion_suelo': 'Seco', 'lecturas': [
                        {'id_lectura': 'LECT-FIR-1', 'tipo_lectura': 'MEDICION', 'distancia_m': 10, 'valor_ohm': 4.2}]}]
        datos = self.datos_regulador(mediciones_termografia=json.dumps(termos), ensayos_pat=json.dumps(ensayos))
        res = self.cliente(self.tecnico).post('/api/operaciones/verificaciones/', datos, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        verif = Verificacion.objects.get(client_uuid=datos['client_uuid'])
        self.assertEqual(firma.estado(verif), firma.INTEGRA)
        LecturaPAT.objects.filter(id_lectura='LECT-FIR-1').update(valor_ohm=2.1)
        self.assertEqual(firma.estado(verif), firma.ALTERADA)

    def test_un_reclamo_posterior_no_altera_la_huella(self):
        verif = self.enviar_etc(tiene_inconveniente='true', requiere_reclamo='true', prioridad='ALTA')
        reclamo = verif.reclamos.get()
        reclamo.estado = 'ASIGNADO'
        reclamo.responsable_asignado = self.personal_tecnico
        reclamo.save()
        self.assertEqual(firma.estado(verif), firma.INTEGRA)

    def test_conformidad_del_supervisor(self):
        verif = self.enviar_etc()
        alterada = self.enviar_etc()
        VerificacionETC.objects.filter(pk=alterada.pk).update(observaciones='otra cosa')
        anterior = VerificacionETC.objects.create(
            id_verificacion='VERIF-VIEJA', equipo_etc=self.equipo, fecha_verificacion=timezone.now(),
            responsable=self.personal_tecnico, client_uuid=uuid.uuid4())

        mensajes = self.accion_conformidad(self.supervisor, verif, alterada, anterior)
        verif.refresh_from_db()
        self.assertEqual(verif.conforme_por, self.supervisor)
        self.assertIsNotNone(verif.conforme_en)
        self.assertIn('Conformidad registrada en 1 verificación(es).', mensajes)
        self.assertTrue(any('los datos cambiaron después de la firma' in m for m in mensajes))
        self.assertTrue(any('es anterior a la firma electrónica' in m for m in mensajes))
        self.assertTrue(any('ya tenía la conformidad' in m for m in self.accion_conformidad(self.supervisor, verif)))
        # La conformidad no forma parte de la huella
        self.assertEqual(firma.estado(verif), firma.INTEGRA)

    def test_acta_con_la_firma(self):
        from .views import _firma_del_acta
        verif = self.enviar_etc(usuario=self.supervisor, responsable=str(self.personal_tecnico.pk))
        self.assertEqual(verif.firmada_por, self.supervisor)   # quien la envió, no el responsable
        request = RequestFactory().get('/')
        datos = _firma_del_acta(request, verif)
        self.assertEqual(datos['a_nombre_de'], 'Técnico Uno')
        self.assertEqual(datos['huella_corta'], firma.huella_corta(verif.huella))
        self.assertRegex(datos['huella_corta'], r'^[0-9A-F]{4}(-[0-9A-F]{4}){3}$')
        self.assertTrue(datos['qr'].startswith('data:image/svg+xml'))

        self.supervisor.is_staff = True
        self.supervisor.save()
        self.client.force_login(self.supervisor)
        res = self.client.get(f'/reportes/etc/{verif.pk}/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/pdf')
