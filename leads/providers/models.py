from __future__ import unicode_literals

import os
import uuid

from django.core.cache import cache
from django.db import models
from django.db.models import signals
from django.conf import settings

from chats.models import Context

from clients.models import User
from clients.models import Central
from clients.models import Company


def invalidate_facebook_companie(sender, instance, **kwargs):
    if instance.company != None:
        cache.delete(f"providers.facebook.company.{instance.company.pk}.first")


class FacebookProvider(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    responsible = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE)
    token = models.CharField(max_length=255, null=True, blank=True)
    page_token = models.CharField(max_length=255, null=True, blank=True)
    page_id = models.CharField(max_length=255, null=True, blank=True)
    page_name = models.CharField(max_length=255, null=True, blank=True)
    
    # Novos campos para CAPI
    pixel_id = models.CharField(max_length=255, null=True, blank=True)
    capi_token = models.CharField(max_length=500, null=True, blank=True)  # Token de acesso para CAPI
    
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    @classmethod
    def get_facebook_first_by_companie(cls, user):
        # data = cache.get(f"providers.facebook.company.{user.company.pk}.first")
        # if not data:
        if user.role == "centrais":
         data = FacebookProvider.objects.filter(central=user.central, company__isnull=True, responsible__isnull=True, token__isnull=False).first()
        elif user.role == "clientes":
         data = FacebookProvider.objects.filter(central=user.central, company=user.company, responsible__isnull=True, token__isnull=False).first()
        else:
            data = FacebookProvider.objects.filter(central=user.central, company=user.company, responsible=user, token__isnull=False).first()
            
            # if data:
            #     cache.set(f"providers.facebook.company.{user.company.pk}.first", data, timeout=None)
        return data

    class Meta:
        verbose_name = 'Facebook'
        verbose_name_plural = 'Facebooks'
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['central', 'company', 'responsible']),
            models.Index(fields=['central', 'company']),
            models.Index(fields=['central']),
            models.Index(fields=['company']),
            models.Index(fields=['responsible']),
            models.Index(fields=['page_id'])
        ]

signals.post_save.connect(invalidate_facebook_companie, sender=FacebookProvider)


class ImportLeads(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    responsible = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    csv = models.CharField(max_length=255)
    file_type = models.CharField(max_length=30, null=True, blank=True)
    provider = models.CharField(max_length=30, null=True, blank=True)
    imported = models.BooleanField(default=False)
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = 'Importar Lead'
        verbose_name_plural = 'Importar Leads'
        ordering = ['-created_date']

class Webhook(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    url = models.TextField(null=False, blank=False)
    authentication = models.BooleanField(default=1)
    
    def __str__(self):
        return self.url

    class Meta:
        verbose_name = 'Webhook'
        verbose_name_plural = 'Webhooks'
        ordering = ['-url']

class PushNotificationToken(models.Model):
    DEVICE_TOKEN = (
        ('android', 'Android'),
        ('ios', 'iOS')
    )

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    token = models.CharField(max_length=255)
    endpoint = models.TextField(null=True, blank=True)
    device_type = models.CharField(max_length=255, choices=DEVICE_TOKEN, default='', null=True, blank=True)

    def __str__(self):
        return self.token

    class Meta:
        verbose_name = 'PushNotificationToken'
        verbose_name_plural = 'PushNotificationTokens'
        ordering = ['user']
        indexes = [
            models.Index(fields=['user', 'device_type']),
            models.Index(fields=['user']),
            models.Index(fields=['device_type'])
        ]

class Notifications(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    central = models.ForeignKey(Central, null=True, blank=True, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE)
    title = models.CharField(max_length=255)
    description = models.CharField(max_length=255)
    link = models.CharField(max_length=255, null=True, blank=True,)
    not_type = models.CharField(max_length=255)
    read = models.BooleanField(default=0)
    publish_date = models.DateTimeField(null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title

    class Meta:
        verbose_name = 'Notificacao'
        verbose_name_plural = 'Notificacoes'
        ordering = ['-created_date']

class WhatsappProvider(models.Model):
    WAA_STATUS = (
        ('ACTIVATING', 'Activating'),
        ('BLOCKED', 'Blocked'),
        ('DISCONNECTED', 'Disconnected'),
        ('ACTIVE', 'Active'),
    )

    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    number = models.CharField(max_length=255)
    status = models.CharField(max_length=30, choices=WAA_STATUS, default='', null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.number

    class Meta:
        verbose_name = 'Whatsapp Provider'
        verbose_name_plural = 'Whatsapp Provider'
        ordering = ['-created_date']

