from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig


class PlatformAdminSite(AdminSite):
    def get_app_list(self, request, app_label=None):
        app_list = super().get_app_list(request, app_label)
        if app_label is not None:
            return app_list

        for app in app_list:
            if app['app_label'] != 'distributions':
                continue
            roulette_names = {
                'CentralRouletteSchedule',
                'RouletteControlEvent',
                'LeadTransferLog',
                'LeadDeletionLog',
                'DistributionRuntimeConfig',
            }
            roulette_models = [
                model for model in app['models']
                if model['object_name'] in roulette_names
            ]
            if roulette_models:
                app['models'] = [
                    model for model in app['models']
                    if model['object_name'] not in roulette_names
                ]
                app_list.insert(app_list.index(app), {
                    **app,
                    'name': 'ROLETA DE LEADS',
                    'models': roulette_models,
                })
            break
        app_list = [app for app in app_list if app['models']]
        return app_list


class PlatformAdminConfig(AdminConfig):
    default_site = 'leads.admin.PlatformAdminSite'
