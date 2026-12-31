"""
Avisa a los supervisores los reclamos que pasaron su plazo.

La app y el admin ya lo revisan cuando alguien mira los avisos; este comando es
para que el correo salga aunque nadie entre (cron, cada hora):

    0 * * * *  docker compose exec -T web python manage.py revisar_avisos
"""
from django.core.management.base import BaseCommand

from apps.operaciones.avisos import revisar_vencidos


class Command(BaseCommand):
    help = 'Avisa a los supervisores los reclamos vencidos (una vez por plazo).'

    def handle(self, *args, **options):
        creados = revisar_vencidos(forzar=True)
        self.stdout.write(f'Avisos de reclamos vencidos creados: {creados}')
