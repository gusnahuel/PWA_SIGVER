"""
SIGVER - URLs de Inventario
"""
from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import AlimentadorViewSet, EquipoETCViewSet, SitioViewSet


app_name = 'inventario'

router = DefaultRouter()
router.register(r'equipos', EquipoETCViewSet, basename='equipo')
router.register(r'sitios', SitioViewSet, basename='sitio')
router.register(r'alimentadores', AlimentadorViewSet, basename='alimentador')

urlpatterns = [
    path('', include(router.urls)),
]