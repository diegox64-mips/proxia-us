from django.contrib import admin

from trainings.models import Module
from trainings.models import Training
from trainings.models import TrainingMaterials
    
class ModuleAdmin(admin.ModelAdmin):
    list_display = ['title', 'order', 'training_type']

class TrainingAdmin(admin.ModelAdmin):
    list_display = ['title', 'module', 'order', 'get_type']
    search_fields = ['title', 'module']
    list_filter = ['module',  'module__training_type']

    def get_type(self, obj):
        if obj.module.training_type == "broker":
            return "Corretor"
        return "Imobiliaria"

class TrainingMaterialsAdmin(admin.ModelAdmin):
    list_display = ['url']

admin.site.register(Module, ModuleAdmin)
admin.site.register(Training, TrainingAdmin)
admin.site.register(TrainingMaterials, TrainingMaterialsAdmin)
