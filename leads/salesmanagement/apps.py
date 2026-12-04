from __future__ import unicode_literals

from django.apps import AppConfig


class SalesManagementConfig(AppConfig):
    name = 'salesmanagement'
    verbose_name = "Gestão de Vendas"
    default_auto_field = 'django.db.models.AutoField'

    def ready(self):
        import salesmanagement.signals
