from uuid import uuid4

from django.contrib import admin
from django.core.exceptions import PermissionDenied

from .models import (
    Context,
    Message,
    LeadSchedule,
    Condition,
    ImportantDate,
    VisitBookingEvent,
    VisitBookingCredit,
    CampaignFilterOption,
)
from chats.models import InterestArea
from chats.visit_booking import save_schedule
from distributions.lead_deletion import delete_leads_with_log

class MessageAdminInline(admin.StackedInline):
	model = Message
	extra = 0
	fields = ['content', 'internal', 'message_type', 'media']

class ContextAdmin(admin.ModelAdmin):
	list_display = ['name', 'central', 'company', 'condition', 'provider', 'status', 'responsible', 'first_response', 'created_date']
	list_filter = ['condition', 'created_date']
	search_fields = ['central__name', 'company__name', 'source', 'name', 'phone', 'provider']
	inlines = [
		MessageAdminInline,
	]
	readonly_fields = ('created_date',)
	fields = ['central', 'company', 'provider', 'status', 'condition', 'top_condition', 'mid_condition', 'end_condition', 'responsible', 'interest_area', 'source', 'campaign', 'name', 'phone', 'email', 'first_response', 'created_date', 'imported', 'date_of_sale', 'selling_price', 'rating']

	def delete_model(self, request, obj):
		delete_leads_with_log(
			Context.objects.filter(pk=obj.pk), request.user, 'admin',
		)

	def delete_queryset(self, request, queryset):
		delete_leads_with_log(queryset, request.user, 'admin')

class ConditionAdmin(admin.ModelAdmin):
	list_display = ['name', 'flow']

class InterestAreaAdmin(admin.ModelAdmin):
	list_display = ['name', 'area']

class LeadScheduleAdmin(admin.ModelAdmin):
    list_display = ['central', 'company', 'name', 'schedule_type', 'publish_at']

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.is_history:
            return [field.name for field in obj._meta.fields]
        return super().get_readonly_fields(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj and obj.is_history:
            return False
        return super().has_delete_permission(request, obj)

    def delete_model(self, request, obj):
        if obj.is_history:
            raise PermissionDenied('Agendamentos históricos são somente leitura.')
        return super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        if queryset.filter(archived_at__isnull=False).exists():
            raise PermissionDenied('Agendamentos históricos são somente leitura.')
        return super().delete_queryset(request, queryset)

    def name(self, object):
        return object.lead.name

    def save_model(self, request, obj, form, change):
        if change and LeadSchedule.objects.filter(
            pk=obj.pk,
            archived_at__isnull=False,
        ).exists():
            raise PermissionDenied('Agendamentos históricos são somente leitura.')
        state = VisitBookingCredit.objects.filter(
            lead_id=obj.lead_id,
        ).values_list('revision', flat=True).first() or 0
        schedule, _, _, _ = save_schedule(
            lead_id=obj.lead_id,
            schedule_id=obj.pk if change else None,
            create_new=not change,
            actor=request.user,
            source='admin',
            operation_id=uuid4(),
            expected_revision=state,
            values={
                'schedule_type': obj.schedule_type or 'common',
                'publish_at': obj.publish_at,
                'finished': obj.finished,
            },
        )
        obj.pk = schedule.pk
        obj.refresh_from_db()

class ImportantDateAdmin(admin.ModelAdmin):
	list_display = ['central', 'company', 'name', 'publish_at']

admin.site.register(Context, ContextAdmin)
admin.site.register(Condition, ConditionAdmin)
admin.site.register(LeadSchedule, LeadScheduleAdmin)
admin.site.register(InterestArea, InterestAreaAdmin)
admin.site.register(ImportantDate, ImportantDateAdmin)


@admin.register(VisitBookingEvent)
class VisitBookingEventAdmin(admin.ModelAdmin):
    list_display = (
        'lead_id', 'source', 'kind', 'actor_name', 'responsible_name',
        'credited_name', 'scheduled_before', 'scheduled_after',
        'affects_credit', 'recorded_at',
    )
    list_filter = ('source', 'kind', 'affects_credit', 'reactivation')
    search_fields = ('actor_name', 'responsible_name', 'credited_name')
    readonly_fields = [field.name for field in VisitBookingEvent._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(VisitBookingCredit)
class VisitBookingCreditAdmin(admin.ModelAdmin):
    list_display = ('lead_id', 'central_id', 'revision', 'current_event', 'has_legacy')
    list_filter = ('has_legacy',)
    readonly_fields = [field.name for field in VisitBookingCredit._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

@admin.register(CampaignFilterOption)
class CampaignFilterOptionAdmin(admin.ModelAdmin):
    list_display = (
        'label', 'central', 'any_terms', 'required_terms', 'order', 'active',
    )
    list_editable = ('order', 'active')
    list_filter = ('central', 'active')
    search_fields = ('label', 'any_terms', 'required_terms')
