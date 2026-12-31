"""
SIGVER - Avisos del supervisor para la app (apps/operaciones/avisos.py los arma).

GET  /api/operaciones/avisos/       los no leídos (los últimos 30) y cuántos son
POST /api/operaciones/avisos/leer/  {"ids": [..]} o {"todos": true}
"""
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import avisos
from .avisos import nombre_equipo

MAXIMO = 30


class AvisosView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        pendientes = avisos.no_leidos(request.user).select_related(
            'reclamo__equipo_etc', 'reclamo__componente__sitio')
        lista = list(pendientes[:MAXIMO])
        return Response({
            'no_leidos': pendientes.count() if len(lista) == MAXIMO else len(lista),
            'avisos': [{
                'id': a.id, 'tipo': a.tipo, 'urgente': a.urgente, 'titulo': a.titulo, 'detalle': a.detalle,
                'creado': a.creado, 'reclamo': str(a.reclamo_id), 'id_reclamo': a.reclamo.id_reclamo,
                'equipo': nombre_equipo(a.reclamo),
            } for a in lista],
        })


class LeerAvisosView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        pendientes = request.user.avisos.filter(leido__isnull=True)
        if not request.data.get('todos'):
            ids = [i for i in request.data.get('ids') or [] if str(i).isdigit()]
            pendientes = pendientes.filter(id__in=ids)
        return Response({'leidos': pendientes.update(leido=timezone.now())})
