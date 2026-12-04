from django.contrib import admin

from providers.models import FacebookProvider, ImportLeads, Notifications
from providers.models import Webhook
from providers.models import PushNotificationToken
from providers.models import Notifications
from providers.models import WhatsappProvider

class FacebookProviderAdmin(admin.ModelAdmin):
	list_display = ['central', 'company', 'page_id', 'page_name']
	search_fields = ['company__name', 'page_id']

class ImportLeadsAdmin(admin.ModelAdmin):
	list_display = ['name', 'imported']

class WebhookAdmin(admin.ModelAdmin):
	list_display = ['url', 'authentication']

class PushNotificationTokenAdmin(admin.ModelAdmin):
	list_display = ['user', 'token', 'device_type']
	search_fields = ['user__first_name']




class WhatsappProviderAdmin(admin.ModelAdmin):
	list_display = ['central', 'company', 'number', 'status'] 

class NotificationsAdmin(admin.ModelAdmin):
	list_display = ['central', 'company', 'user', 'not_type', 'read', 'publish_date']

admin.site.register(FacebookProvider, FacebookProviderAdmin)
admin.site.register(ImportLeads, ImportLeadsAdmin)
admin.site.register(Webhook, WebhookAdmin)
admin.site.register(PushNotificationToken, PushNotificationTokenAdmin)
admin.site.register(Notifications, NotificationsAdmin)
admin.site.register(WhatsappProvider, WhatsappProviderAdmin)