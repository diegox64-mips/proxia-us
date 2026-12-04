from __future__ import unicode_literals

from django.apps import AppConfig


class ClientsConfig(AppConfig):
    name = 'clients'
    verbose_name = "Clientes e Usuários"
    default_auto_field = 'django.db.models.AutoField'

    def ready(self):
        import clients.signals
