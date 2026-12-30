"""
SIGVER - Configuración de las pruebas en el navegador (e2e/correr.sh)
Como producción en lo que el navegador nota (DEBUG apagado, estáticos de
collectstatic servidos por nginx), pero por HTTP en 127.0.0.1 y con carpetas
temporales para los estáticos y las fotos.
"""
import os

from .dev import *  # noqa: F401,F403

DEBUG = False
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
STATIC_ROOT = os.environ['SIGVER_E2E_ESTATICOS']
MEDIA_ROOT = os.environ['SIGVER_E2E_FOTOS']
