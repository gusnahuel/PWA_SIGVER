"""
SIGVER - Pruebas del registro de errores (config/registro.py).
"""
import logging

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, SimpleTestCase

from apps.usuarios.models import Usuario
from .registro import DatosDelPedidoFilter, PedidoEnCursoMiddleware


def formatear(record):
    DatosDelPedidoFilter().filter(record)
    return logging.Formatter('[%(usuario)s] %(pedido)s | %(message)s').format(record)


def registro(mensaje, **extra):
    record = logging.LogRecord('apps.prueba', logging.WARNING, __file__, 1, mensaje, None, None)
    record.__dict__.update(extra)
    return record


class RegistroDeErroresTests(SimpleTestCase):

    def setUp(self):
        self.request = RequestFactory().post('/api/inventario/equipos/?x=1')
        self.request.user = Usuario(username='rmartinez')

    def test_error_500_lleva_usuario_y_direccion(self):
        # Así llegan los errores de django.request: con el pedido adjunto
        linea = formatear(registro('Internal Server Error', request=self.request))
        self.assertEqual(linea, '[rmartinez] POST /api/inventario/equipos/?x=1 | Internal Server Error')

    def test_aviso_de_una_vista_toma_el_pedido_en_curso(self):
        # Las vistas registran sin pasar el pedido: lo aporta el middleware
        lineas = []

        def vista(request):
            lineas.append(formatear(registro('Alta rechazada')))
            return None

        PedidoEnCursoMiddleware(vista)(self.request)
        self.assertEqual(lineas, ['[rmartinez] POST /api/inventario/equipos/?x=1 | Alta rechazada'])
        # Terminado el pedido, no queda pegado al siguiente registro
        self.assertEqual(formatear(registro('otro')), '[-] - | otro')

    def test_sin_sesion(self):
        self.request.user = AnonymousUser()
        linea = formatear(registro('x', request=self.request))
        self.assertTrue(linea.startswith('[anónimo] POST'))
