"""
SIGVER - Registro de errores en archivo (logs/errores.log).

Cada línea dice cuándo, quién (usuario) y en qué pedido (método y dirección)
pasó el problema. Se registran:
  - los errores del servidor (500), con el detalle técnico completo;
  - los envíos rechazados (verificaciones o altas de equipos con datos inválidos).

El middleware recuerda el pedido en curso, así también los avisos de las
vistas (que no reciben el pedido) quedan con el usuario.
"""
import contextvars
import logging

_pedido_actual = contextvars.ContextVar('pedido_actual', default=None)


class PedidoEnCursoMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        marca = _pedido_actual.set(request)
        try:
            return self.get_response(request)
        finally:
            _pedido_actual.reset(marca)


class DatosDelPedidoFilter(logging.Filter):
    """Agrega `usuario` y `pedido` a cada registro (con '-' si no hay pedido)."""

    def filter(self, record):
        request = getattr(record, 'request', None) or _pedido_actual.get()
        if request is None:   # p. ej. un comando de consola
            record.usuario = record.pedido = '-'
            return True
        # DRF autentica el token dentro de la vista y deja el usuario también en el pedido de Django
        usuario = getattr(request, 'user', None)
        record.usuario = usuario.get_username() if getattr(usuario, 'is_authenticated', False) else 'anónimo'
        record.pedido = f'{request.method} {request.get_full_path()}'
        return True
