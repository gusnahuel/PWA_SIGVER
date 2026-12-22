"""
SIGVER - Acceso protegido a las fotos subidas (MEDIA).

Las fotos de verificaciones, ensayos, reclamos y unidades de regulador solo se
ven desde el admin. Antes nginx las servía en /media/ sin pedir sesión: con un
enlace filtrado cualquiera podía abrirlas. Ahora:

1. nginx pasa /media/ a Django;
2. Django exige un usuario staff, busca a qué registro pertenece el archivo y
   aplica el mismo alcance por rol que el admin (un supervisor no ve fotos de
   otras zonas);
3. si corresponde, responde con X-Accel-Redirect y nginx entrega el archivo
   desde una ubicación `internal` (sin cargar a gunicorn con la descarga).

Con DEBUG (runserver o Django directo en el puerto 8000) se entrega con
FileResponse, porque no hay nginx delante.
"""
import mimetypes
from urllib.parse import quote

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.utils._os import safe_join

from apps.inventario.models import ElementoEquipo
from apps.usuarios.permisos import filtrar_reclamos_por_rol, filtrar_verificaciones_por_rol

from .models import EnsayoPAT, Reclamo, Verificacion, VerificacionETC

# Ubicación interna de nginx que sirve MEDIA_ROOT (ver nginx/sigver-app.conf)
PREFIJO_INTERNO = '/media-protegida/'


def _alcance_verificacion(prefijo=''):
    return lambda user, qs: filtrar_verificaciones_por_rol(user, qs, prefijo)


# (modelo, campos con fotos, filtro por rol). Las unidades de regulador son
# inventario: todo el staff las ve en el admin, igual que acá.
DUENOS_DE_FOTOS = [
    (Verificacion, ('foto_frontal', 'foto_entorno', 'foto_control_unico'), _alcance_verificacion()),
    (VerificacionETC, ('foto',), _alcance_verificacion()),
    (EnsayoPAT, ('foto',), _alcance_verificacion('verificacion__')),
    (Reclamo, ('foto_evidencia_antes', 'foto_evidencia_despues'), filtrar_reclamos_por_rol),
    (ElementoEquipo, ('foto_equipo', 'foto_placa', 'foto_control'), lambda user, qs: qs),
]


def puede_ver_archivo(user, ruta):
    """True si `ruta` es la foto de algún registro que el usuario puede ver."""
    for modelo, campos, alcance in DUENOS_DE_FOTOS:
        filtro = Q()
        for campo in campos:
            filtro |= Q(**{campo: ruta})
        qs = modelo.objects.filter(filtro)
        if qs.exists():
            return alcance(user, qs).exists()
    return False


@staff_member_required
def servir_media(request, ruta):
    if not puede_ver_archivo(request.user, ruta):
        # 404 y no 403: no confirmar que el archivo existe
        raise Http404('Archivo no encontrado.')

    if settings.DEBUG:
        try:
            completo = safe_join(settings.MEDIA_ROOT, ruta)
            respuesta = FileResponse(open(completo, 'rb'))
        except (OSError, ValueError):
            raise Http404('Archivo no encontrado.')
    else:
        respuesta = HttpResponse()
        respuesta['X-Accel-Redirect'] = PREFIJO_INTERNO + quote(ruta)
        respuesta['Content-Type'] = mimetypes.guess_type(ruta)[0] or 'application/octet-stream'
    # Datos personales y de la red: que no queden en cachés compartidas
    respuesta['Cache-Control'] = 'private, max-age=3600'
    return respuesta
