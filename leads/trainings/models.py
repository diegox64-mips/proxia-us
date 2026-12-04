from django.db import models
from django.db.models import signals
from django.db.models.signals import pre_save
from django.db.models.signals import pre_delete
from django.db.models.signals import post_delete

from django.core.cache import cache
from django.dispatch import receiver

from clients.models import User

def after_save_modules(sender, instance, **kwargs):
    cache.delete('training.modules.imob')
    cache.delete('training.modules.broker')

def after_save_training(sender, instance, **kwargs):
    cache.delete(f"training.module.{str(instance.module.pk)}")\



TRAINING_TYPE = (
    ('imob', 'Imobiliaria'),
    ('broker', 'Corretor')
)

class Module(models.Model):
    title = models.CharField(max_length=255)
    order = models.IntegerField(null=True, blank=True)
    training_type = models.CharField(max_length=255, choices=TRAINING_TYPE, default='', null=True, blank=True)

    def __str__(self):
        return self.title
    
    @property
    def order_module(self):
        return int(self.order / 10)
    
    class Meta:
        verbose_name = 'Modulo'
        verbose_name_plural = 'Modulos'
        ordering = ['order']
    
    @classmethod
    def modules_broker(cls):
        modules = cache.get("training.modules.broker")
        if not modules:
            modules = Module.objects.filter(training_type="imob")
            cache.set("training.modules.broker", modules, timeout=3600)

        return modules

class Training(models.Model):
    module = models.ForeignKey(Module, on_delete=models.CASCADE)
    title = models.CharField(max_length=255)
    midia = models.CharField(max_length=255)
    description = models.TextField(null=True, blank=True)
    users_complete = models.ManyToManyField(User, blank=True)
    order = models.IntegerField(null=True, blank=True)
    
    def __str__(self):
        return self.title
    
    class Meta:
        verbose_name = 'Treinamento'
        verbose_name_plural = 'Treinamentos'
        ordering = ['order']

    @classmethod
    def get_all_trainings(cls):
        trainings = cache.get("trainings.all")
        if not trainings:
            trainings = Training.objects.all()
            cache.set("trainings.all", trainings, timeout=3600)

        return trainings
signals.post_save.connect(after_save_training, sender=Training)

class TrainingMaterials(models.Model):
    training = models.ForeignKey(Training, on_delete=models.CASCADE)
    name = models.CharField(max_length=255, null=True, blank=True)
    url = models.CharField(max_length=255)

    def __str__(self):
        return self.name
    
    class Meta:
        verbose_name = 'Material do Treinamento'
        verbose_name_plural = 'Materias dos Treinamentos'
        ordering = ['url']


def clear_training_cache_all():
    cache.delete('training.all')

@receiver(pre_save, sender=Training)
def invalidate_treining_cache_save(sender, instance, **kwargs):
    clear_training_cache_all()


