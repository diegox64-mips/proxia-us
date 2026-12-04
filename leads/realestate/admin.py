from django.contrib import admin
from .models import BuyerPreference, CommunicationConsent, DealStageEvent, FollowUpTask, Property, RealEstateDeal


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = ('street_address', 'city', 'state', 'status', 'price_usd', 'company')
    list_filter = ('status', 'state', 'company')
    search_fields = ('street_address', 'city', 'zip_code', 'mls_number')


@admin.register(RealEstateDeal)
class RealEstateDealAdmin(admin.ModelAdmin):
    list_display = ('lead', 'kind', 'stage', 'company', 'assigned_to', 'updated_at')
    list_filter = ('kind', 'stage', 'company')
    search_fields = ('lead__name',)


admin.site.register([BuyerPreference, DealStageEvent, FollowUpTask, CommunicationConsent])
