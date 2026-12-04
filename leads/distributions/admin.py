from django.contrib import admin
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.urls import path
from django.utils.decorators import method_decorator
from django.utils.html import format_html_join
from django.views.decorators.http import require_GET

from .audit_export import build_roulette_audit_xls
from .roulette_audit import actor_label, describe_event, source_label

from .models import LandingPageDistribution
from .models import CampaignFacebookDistribution
from .models import ProvisionalDistribution
from .models import WhatsappDistributionUser
from .models import FeatureFlagDistribution
from .models import LeadTransferLog
from .models import LeadDeletionLog
from .models import CentralRouletteSchedule
from .models import RouletteControlEvent
from .models import TACycleAudit
from .models import DistributionRuntimeConfig
from clients.models import User
from distributions.concurrency import DistributionBusy
from .forms import CentralRouletteScheduleForm
from .schedule import ScheduleConflict, update_central_schedule
from .ta_audit_export import (
    build_ta_audit_xls,
    delivery_time,
    operator_label,
)
from .lead_deletion_export import build_lead_deletion_xls

class LandingPageDistributionAdmin(admin.ModelAdmin):
	list_display = ['name', 'url', 'token', 'central', 'company']

class CampaignFacebookDistributionAdmin(admin.ModelAdmin):
	list_display = ['name', 'central', 'company', 'fbid']

class FeatureFlagDistributionAdmin(admin.ModelAdmin):
	list_display = ['key', 'enabled', 'description', 'updated_at']
	list_editable = ['enabled']
	list_filter = ['enabled']
	search_fields = ['key', 'description']
	readonly_fields = ['updated_at']

class LeadTransferLogAdmin(admin.ModelAdmin):
    list_display = ['lead', 'event_kind', 'source', 'reason_code', 'round_number', 'transfer_type', 'from_user', 'to_user', 'to_company', 'performed_by', 'created_date']
    list_filter = ['event_kind', 'source', 'reason_code', 'transfer_type', 'created_date']
    date_hierarchy = 'created_date'
    search_fields = ['lead__name', 'from_user__first_name', 'to_user__first_name', 'performed_by__first_name']


class LeadDeletionLogAdmin(admin.ModelAdmin):
    change_list_template = 'admin/distributions/leaddeletionlog/change_list.html'
    list_display = [
        'created_date', 'lead_name', 'phone', 'central_name', 'company_name',
        'actor_display', 'source',
    ]
    list_filter = [
        'source', 'created_date',
        ('central', admin.RelatedOnlyFieldListFilter),
        ('company', admin.RelatedOnlyFieldListFilter),
    ]
    list_select_related = ['central', 'company', 'responsible', 'deleted_by']
    date_hierarchy = 'created_date'
    search_fields = [
        'lead_name', 'phone', 'email', 'central_name', 'company_name',
        'responsible_name', 'deleted_by_name', 'deleted_by_username',
        'lead_id_snapshot__exact',
    ]
    readonly_fields = [
        'created_date', 'central', 'company', 'lead', 'lead_id_snapshot',
        'central_name', 'company_name', 'lead_name', 'phone', 'email',
        'responsible', 'responsible_name', 'deleted_by', 'deleted_by_name',
        'deleted_by_username', 'source',
    ]
    fields = readonly_fields
    actions = None
    list_per_page = 50

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if request.user.is_superuser:
            return queryset
        platform_user = User.objects.filter(pk=request.user.pk).first()
        if platform_user is None:
            return queryset.none()
        if platform_user.role == 'centrais' and platform_user.central_id:
            return queryset.filter(central_id=platform_user.central_id)
        if platform_user.role == 'clientes' and platform_user.company_id:
            return queryset.filter(
                central_id=platform_user.central_id,
                company_id=platform_user.company_id,
            )
        return queryset.none()

    @admin.display(description='Excluído por', ordering='deleted_by_name')
    def actor_display(self, obj):
        if obj.deleted_by_username and obj.deleted_by_username != obj.deleted_by_name:
            return '{} ({})'.format(obj.deleted_by_name or 'Usuário', obj.deleted_by_username)
        return obj.deleted_by_name or obj.deleted_by_username or 'Não registrado'

    def get_urls(self):
        return [
            path(
                'exportar/',
                self.admin_site.admin_view(self.export_xls),
                name='distributions_leaddeletionlog_export',
            ),
        ] + super().get_urls()

    @method_decorator(require_GET)
    def export_xls(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        changelist = self.get_changelist_instance(request)
        queryset = changelist.queryset.select_related(
            'central', 'company', 'responsible', 'deleted_by',
        )
        return build_lead_deletion_xls(queryset)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(LandingPageDistribution, LandingPageDistributionAdmin)
admin.site.register(CampaignFacebookDistribution, CampaignFacebookDistributionAdmin)
admin.site.register(ProvisionalDistribution)
admin.site.register(WhatsappDistributionUser)
admin.site.register(FeatureFlagDistribution, FeatureFlagDistributionAdmin)
admin.site.register(LeadTransferLog, LeadTransferLogAdmin)
admin.site.register(LeadDeletionLog, LeadDeletionLogAdmin)


@admin.register(DistributionRuntimeConfig)
class DistributionRuntimeConfigAdmin(admin.ModelAdmin):
    list_display = (
        '__str__', 'web_lock_timeout_ms', 'worker_lock_timeout_ms',
        'statement_timeout_ms', 'worker_batch_size', 'worker_round_seconds',
        'updated_at',
    )
    readonly_fields = ('updated_at',)
    fields = (
        'web_lock_timeout_ms', 'worker_lock_timeout_ms',
        'statement_timeout_ms', 'worker_batch_size', 'worker_round_seconds',
        'updated_at',
    )

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return (
            self.has_module_permission(request)
            and not DistributionRuntimeConfig.objects.exists()
        )

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CentralRouletteSchedule)
class CentralRouletteScheduleAdmin(admin.ModelAdmin):
    form = CentralRouletteScheduleForm
    list_display = ('central', 'weekdays_display', 'starts_at', 'ends_at', 'version')
    list_select_related = ('central',)
    search_fields = ('central__name',)
    ordering = ('central__name',)
    fields = (
        'central', 'starts_at', 'ends_at', 'weekdays', 'expected_version',
    )

    @admin.display(description='Dias da semana')
    def weekdays_display(self, obj):
        from .schedule import WEEKDAY_LABELS

        return ', '.join(
            WEEKDAY_LABELS[day] for day in sorted(obj.weekdays)
        ) or 'Sem agenda'

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        expected_version = form.cleaned_data.get('expected_version')
        if expected_version is None:
            raise ScheduleConflict
        updated = update_central_schedule(
            central_id=obj.central_id,
            actor=request.user,
            starts_at=form.cleaned_data['starts_at'],
            ends_at=form.cleaned_data['ends_at'],
            weekdays=form.cleaned_data['weekdays'],
            expected_version=expected_version,
        )
        obj.pk = updated.pk
        obj.version = updated.version

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        try:
            return super().changeform_view(
                request, object_id, form_url, extra_context,
            )
        except ScheduleConflict:
            messages.error(
                request,
                'A agenda foi alterada em outra sessão. Recarregue e tente novamente.',
            )
            return HttpResponseRedirect('../')
        except DistributionBusy:
            messages.warning(
                request,
                'A agenda está sendo usada agora. Aguarde e tente novamente.',
            )
            return HttpResponseRedirect('../')


@admin.register(RouletteControlEvent)
class RouletteControlEventAdmin(admin.ModelAdmin):
    change_list_template = 'admin/distributions/roulettecontrolevent/change_list.html'
    list_display = ['created_at', 'central_display', 'company_display', 'actor_display', 'action', 'details_display', 'version']
    list_filter = ['action', 'created_at', ('roulette__company', admin.RelatedOnlyFieldListFilter)]
    search_fields = [
        'roulette__company__name', 'roulette__company__central__name',
        'company_name', 'central_name', 'actor_name', 'actor_username',
        'before_state', 'after_state',
    ]
    list_select_related = ['roulette__company__central']
    date_hierarchy = 'created_at'
    list_per_page = 50
    readonly_fields = [
        'created_at', 'central_display', 'company_display', 'actor_display',
        'action', 'details_display', 'source_display', 'version', 'before_state', 'after_state',
    ]
    fields = readonly_fields

    @admin.display(description='Central', ordering='roulette__company__central__name')
    def central_display(self, obj):
        return obj.central_name or obj.roulette.company.central.name

    @admin.display(description='Equipe', ordering='roulette__company__name')
    def company_display(self, obj):
        return obj.company_name or obj.roulette.company.name

    @admin.display(description='Quem alterou', ordering='actor_name')
    def actor_display(self, obj):
        return actor_label(obj)

    @admin.display(description='O que foi feito')
    def details_display(self, obj):
        return format_html_join('', '<div>{}</div>', ((line,) for line in describe_event(obj)))

    @admin.display(description='Origem')
    def source_display(self, obj):
        return source_label(obj)

    def get_urls(self):
        return [
            path(
                'exportar/',
                self.admin_site.admin_view(self.export_xls),
                name='distributions_roulettecontrolevent_export',
            ),
        ] + super().get_urls()

    @method_decorator(require_GET)
    def export_xls(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        changelist = self.get_changelist_instance(request)
        queryset = changelist.queryset.select_related('roulette__company__central')
        return build_roulette_audit_xls(queryset)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class TACycleCompanyFilter(admin.SimpleListFilter):
    title = "Empresa"
    parameter_name = "company_name"

    def lookups(self, request, model_admin):
        names = model_admin.get_queryset(request).order_by().values_list(
            "company_name", flat=True,
        ).distinct()
        return [(name, name) for name in names]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(company_name=self.value())
        return queryset


@admin.register(TACycleAudit)
class TACycleAuditAdmin(admin.ModelAdmin):
    change_list_template = "admin/distributions/tacycleaudit/change_list.html"
    list_display = (
        "company_name", "lead_name", "phone",
        "operator_01", "operator_02", "operator_03",
        "started_at", "status",
    )
    list_filter = ("status", "started_at", TACycleCompanyFilter)
    search_fields = ("company_name", "lead_name", "phone")
    date_hierarchy = "started_at"
    list_per_page = 50
    actions = None
    readonly_fields = (
        "company_name", "central_name", "lead_name", "phone",
        "lead_id_snapshot", "cycle_id", "started_at", "closed_at",
        "status", "closure_reason", "timeline",
    )
    fields = readonly_fields

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if request.user.is_superuser:
            return queryset
        if request.user.role == "centrais" and request.user.central_id:
            return queryset.filter(central_id=request.user.central_id)
        if request.user.role == "clientes" and request.user.company_id:
            return queryset.filter(
                central_id=request.user.central_id,
                company_id=request.user.company_id,
            )
        return queryset.none()

    @admin.display(description="Corretor 01")
    def operator_01(self, obj):
        return operator_label(obj, 1) or "-"

    @admin.display(description="Corretor 02")
    def operator_02(self, obj):
        return operator_label(obj, 2) or "-"

    @admin.display(description="Corretor 03")
    def operator_03(self, obj):
        return operator_label(obj, 3) or "-"

    @admin.display(description="Movimentações do ciclo")
    def timeline(self, obj):
        lines = []
        for number in (1, 2, 3):
            if str(number) not in obj.deliveries:
                continue
            timestamp = delivery_time(obj, number)
            lines.append("Corretor {:02d}: {} - {}".format(
                number, operator_label(obj, number),
                timestamp.strftime("%d/%m/%Y %H:%M:%S") if timestamp else "-",
            ))
        if obj.closed_at:
            lines.append("{} - {} - {}".format(
                obj.closed_at.strftime("%d/%m/%Y %H:%M:%S"),
                obj.get_status_display(), obj.closure_reason,
            ))
        return format_html_join(
            "", "<div>{}</div>", ((line,) for line in lines),
        ) if lines else "Sem entregas neste ciclo."

    def get_urls(self):
        return [
            path(
                "exportar/",
                self.admin_site.admin_view(self.export_xls),
                name="distributions_tacycleaudit_export",
            ),
        ] + super().get_urls()

    @method_decorator(require_GET)
    def export_xls(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        changelist = self.get_changelist_instance(request)
        return build_ta_audit_xls(changelist.queryset)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False