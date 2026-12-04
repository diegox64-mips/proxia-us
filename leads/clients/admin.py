import json

from django import forms
from django.contrib import admin
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.utils.html import format_html

from .models import Company
from .models import User
from distributions.concurrency import (
    DistributionBusy,
    distribution_transaction,
    lock_central_shared,
)
from .models import Central
from .models import AutomaticDistributionUser
from .models import AutomaticDistributionCompany
from clients.models import TermsAndConditionsAccept
from clients.models import ModulePermission
from clients.models import WorkspaceHistory
from clients.models import NetivEnterprise

class AdminUserForm(forms.ModelForm):
    class Meta:
        model = User
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        groups = self.fields.get('groups')
        if groups:
            current_is_receptionist = (
                self.instance.pk
                and self.instance.groups.filter(name='recepcionistas').exists()
            )
            groups.queryset = (
                Group.objects.all()
                if current_is_receptionist
                else Group.objects.exclude(name='recepcionistas')
            )

    def clean_groups(self):
        groups = self.cleaned_data['groups']
        profile_groups = groups.filter(name__in=[
            'centrais', 'clientes', 'operadores', 'recepcionistas',
            'credito', 'contrato', 'vendas',
        ])
        current_is_receptionist = (
            self.instance.pk
            and self.instance.groups.filter(name='recepcionistas').exists()
        )
        if groups.filter(name='recepcionistas').exists():
            if not current_is_receptionist:
                raise ValidationError(
                    'O Django Admin não pode atribuir o perfil Recepcionista a outro usuário.',
                )
            company = self.cleaned_data.get('company')
            central = self.cleaned_data.get('central')
            if (
                not company
                or not central
                or company.central_id != central.pk
                or profile_groups.count() != 1
            ):
                raise ValidationError(
                    'A Recepcionista precisa pertencer a uma company da mesma Central.',
                )
        elif current_is_receptionist and profile_groups.count() != 1:
            raise ValidationError(
                'Selecione exatamente um novo perfil para a Recepcionista.',
            )
        return groups


class CentralAdmin(admin.ModelAdmin):
    list_display = [
        'name', 'active', 'duplicate_lead_filter_enabled',
        'netiv_reject_invalid_name_enabled', 'on_duty',
        'campaign_on_duty', 'landingpages_on_duty', 'default_netiv_company',
    ]
    list_filter = [
        'duplicate_lead_filter_enabled',
        'netiv_reject_invalid_name_enabled',
        'active',
    ]
    search_fields = ['name']
    fieldsets = [
        (None, {
            'fields': (
                'name', 'active', 'conditions', 'on_duty', 'type', 'logo',
                'campaign_on_duty', 'landingpages_on_duty', 'max_user',
                'modules', 'can_delete_lead', 'can_export_reports',
                'default_netiv_company',
            ),
        }),
        ('Bloqueios de entrada de leads', {
            'fields': (
                'duplicate_lead_filter_enabled',
                'netiv_reject_invalid_name_enabled',
            ),
        }),
        ('Relatório de Agendamentos', {
            'fields': (
                'schedule_report_refresh_enabled',
                'schedule_report_refresh_seconds',
            ),
        }),
    ]

class CompanyAdminForm(forms.ModelForm):
    redistribution_expected_version = forms.IntegerField(
        required=False,
        widget=forms.HiddenInput,
    )

    class Meta:
        model = Company
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial['redistribution_expected_version'] = (
            self.instance.redistribution_version if self.instance.pk else 0
        )


class CompanyAdmin(admin.ModelAdmin):
    form = CompanyAdminForm
    list_display = ['name', 'central', 'max_user', 'max_date_plan', 'redistribution', 'active', 'manual_roulette_enabled']
    list_filter = ['manual_roulette_enabled', 'active']
    search_fields = ['name', 'central__name']
    fields = [
        'central', 'name', 'time_zone', 'active', 'manual_roulette_enabled',
        'on_duty', 'campaign_on_duty', 'landingpages_on_duty',
        'whatsapp_on_duty', 'redistribution', 'redistribution_activated_at',
        'max_user', 'max_date_plan',
        'beta', 'is_subscriber', 'can_use_facebook', 'can_delete_lead',
        'can_export_reports', 'can_transfer_leads', 'can_see_lead_history',
        'redistribution_expected_version',
    ]

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        readonly.append('redistribution_activated_at')
        if obj is None:
            readonly.append('redistribution')
        return readonly

    def save_model(self, request, obj, form, change):
        if not change:
            with distribution_transaction(
                'company_admin_create', central_id=obj.central_id,
            ):
                lock_central_shared(obj.central_id)
                return super().save_model(request, obj, form, change)
        previous_central_id = Company.objects.values_list(
            'central_id', flat=True,
        ).get(pk=obj.pk)
        with distribution_transaction(
            'company_admin_change',
            company_id=obj.pk,
            central_id=previous_central_id,
        ):
            for central_id in sorted({previous_central_id, obj.central_id}):
                lock_central_shared(central_id)
            previous = Company.objects.select_for_update(of=('self',)).get(pk=obj.pk)
            if previous.central_id != previous_central_id:
                raise ValidationError('A Central da equipe mudou. Atualize a página.')
            obj.redistribution_activated_at = previous.redistribution_activated_at
            obj.redistribution_version = previous.redistribution_version
            if previous.redistribution != obj.redistribution:
                from distributions.configuration import update_ta_configuration
                from distributions.schedule import can_adjust, central_schedule
                from django.utils import timezone

                if previous.central_id != obj.central_id and not can_adjust(
                    central_schedule(obj.central_id), timezone.now(), obj.time_zone,
                ):
                    raise ValidationError(
                        'Não é permitido ajustar o TA fora do horário programado.',
                    )
                expected_version = form.cleaned_data.get(
                    'redistribution_expected_version',
                )
                if expected_version is None:
                    raise ValidationError('Atualize a página e tente novamente.')
                updated = update_ta_configuration(
                    previous.pk, expected_version, obj.redistribution,
                    request.user,
                )
                obj.redistribution = updated.redistribution
                obj.redistribution_version = updated.redistribution_version
                obj.redistribution_activated_at = updated.redistribution_activated_at
            if previous.central_id != obj.central_id:
                from distributions.models import ManualRouletteDistribution
                from distributions.schedule import can_adjust, central_schedule
                from django.utils import timezone

                roulette = ManualRouletteDistribution.objects.select_for_update().filter(
                    company=previous, is_active=True,
                ).first()
                if roulette and not can_adjust(
                    central_schedule(obj.central_id), timezone.now(), obj.time_zone,
                ):
                    roulette.is_active = False
                    roulette.active_day = None
                    roulette.version += 1
                    roulette.control_generation += 1
                    roulette.save(update_fields=[
                        'is_active', 'active_day', 'version', 'control_generation',
                    ])
            return super().save_model(request, obj, form, change)

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        from distributions.configuration import (
            TAConfigurationConflict,
            TAWindowClosed,
        )

        try:
            return super().changeform_view(
                request, object_id, form_url, extra_context,
            )
        except (TAConfigurationConflict, TAWindowClosed, ValidationError, DistributionBusy) as exc:
            self.message_user(request, str(exc), level='error')
            return HttpResponseRedirect('../')

class AdminUser(admin.ModelAdmin):
    form = AdminUserForm
    # Campos que aparecem no formulário de edição
    fields = [
        'central',
        'company', 
        'first_name', 
        'username', 
        'password', 
        'phone', 
        'groups', 
        'can_receive_phonecall', 
        'is_active', 
        'on_duty', 
        'whatsapp_on_duty', 
        'activate_token', 
        'recover_token'
    ]
    
    # Campos que aparecem na lista
    list_display = [
        'central',
        'first_name', 
        'company', 
        'username', 
        'phone', 
        'is_active', 
        'get_role', 
        'last_login', 
        'workspace'
    ]
    
    search_fields = ['central__name', 'first_name', 'username']

    def save_related(self, request, form, formsets, change):
        with transaction.atomic():
            current = User.objects.select_for_update().get(pk=form.instance.pk)
            current_is_receptionist = current.groups.filter(
                name='recepcionistas',
            ).exists()
            selected_groups = form.cleaned_data.get('groups')
            selected_is_receptionist = bool(
                selected_groups
                and selected_groups.filter(name='recepcionistas').exists()
            )
            if selected_is_receptionist and not current_is_receptionist:
                raise ValidationError(
                    'O Django Admin não pode atribuir o perfil Recepcionista a outro usuário.',
                )
            if selected_is_receptionist and (
                not form.instance.company_id
                or form.instance.company.central_id != form.instance.central_id
            ):
                raise ValidationError(
                    'A Recepcionista precisa pertencer a uma company da mesma Central.',
                )
            return super().save_related(request, form, formsets, change)

    def get_role(self, obj):
        return "\n".join([p.name for p in obj.groups.all()])
    
    # ========== ORGANIZAR FORMULÁRIO EM SEÇÕES ==========
    def get_fieldsets(self, request, obj=None):
        """
        Organiza o formulário em seções com um checkbox para aprovação de vendas.
        
        Este método personaliza a interface do Django Admin para mostrar
        as permissões de forma mais amigável (checkbox ao invés de lista).
        """
        fieldsets = (
            ('Informações Básicas', {
                'fields': ('central', 'company', 'first_name', 'username', 'password')
            }),
            ('Contato', {
                'fields': ('phone', 'can_receive_phonecall')
            }),
            ('Grupos e Acesso', {
                'fields': ('groups', 'is_active', 'on_duty', 'whatsapp_on_duty')
            }),
            ('🔐 Permissões Especiais de Vendas', {
                'fields': ('user_permissions',),
                'description': 'Marque as permissões especiais que este usuário deve ter:'
            }),
            ('Tokens', {
                'fields': ('activate_token', 'recover_token'),
                'classes': ('collapse',),  # Seção colapsada por padrão
            }),
        )
        return fieldsets
    
    # ========== FILTRAR APENAS PERMISSÕES DE VENDAS ==========
    def formfield_for_manytomany(self, db_field, request, **kwargs):
        """
        Customiza o campo de permissões para mostrar apenas as relacionadas a vendas.
        
        Ao invés de mostrar TODAS as permissões do sistema (centenas),
        filtramos para mostrar apenas as 3 que criamos:
        - Pode visualizar dados de vendas
        - Pode editar gestores de vendas
        - Pode aprovar vendas
        """
        if db_field.name == "user_permissions":
            # Filtrar apenas permissões do app 'clients' relacionadas a vendas
            from django.contrib.auth.models import Permission
            kwargs["queryset"] = Permission.objects.filter(
                content_type__app_label='clients',
                codename__in=[
                    'can_view_sale_data',
                    'can_edit_sale_managers',
                    'can_approve_sales'
                ]
            )
            # Widget customizado para mostrar checkboxes em vez de lista
            from django.forms import CheckboxSelectMultiple
            kwargs['widget'] = CheckboxSelectMultiple()
        
        return super().formfield_for_manytomany(db_field, request, **kwargs)

class AutomaticDistributionUserAdmin(admin.ModelAdmin):
	list_display = ['central', 'company']

class TermsAndConditionsAcceptAdmin(admin.ModelAdmin):
    list_display = ["user", "created_date"]

class ModulePermissionAdmin(admin.ModelAdmin):
    list_display = ["name", "key"]

class WorkspaceHistoryAdmin(admin.ModelAdmin):
    fields = ["central", "company", "user", "workspace", 'created_date']
    list_display = ["central", "company", "user", "workspace", 'created_date']
    list_filter = ['created_date']
    search_fields = ['central__name', 'company__name']


class MappingStatusFilter(admin.SimpleListFilter):
    title = 'Mapeamento'
    parameter_name = 'mapping_status'

    def lookups(self, request, model_admin):
        return [
            ('mapped', 'Mapeados'),
            ('unmapped', 'Não mapeados'),
        ]

    def queryset(self, request, queryset):
        if self.value() == 'mapped':
            return queryset.filter(company__isnull=False)
        if self.value() == 'unmapped':
            return queryset.filter(company__isnull=True)
        return queryset


class NetivEnterpriseAdmin(admin.ModelAdmin):
    list_display = ['netiv_id', 'name', 'tipo', 'city', 'state_uf', 'status', 'company_display', 'auto_mapped_display', 'company', 'synced_at']
    list_filter = [MappingStatusFilter, 'status', 'tipo', 'company', 'auto_mapped']
    list_editable = ['company']  # ★ Dropdown editável direto na lista
    search_fields = ['name', 'city']
    readonly_fields = ['netiv_id', 'name', 'slug', 'status', 'tipo', 'city', 'state_uf', 'synced_at']
    list_per_page = 100
    change_list_template = 'admin/netiv_enterprise_changelist.html'

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'company':
            from pages.netiv_utils import get_netiv_central
            central = get_netiv_central()
            if central:
                kwargs['queryset'] = central.company_set.all()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_urls(self):
        from django.urls import path
        urls = super().get_urls()
        return [path('sync/', self.admin_site.admin_view(self.sync_view), name='sync-netiv-enterprises')] + urls

    def company_display(self, obj):
        if obj.company:
            return f"#{obj.company.id} — {obj.company.name}"
        return format_html(
            '<span style="color:#c00;font-weight:bold;">{}</span>',
            '— não mapeado —',
        )
    company_display.short_description = "Company (PROXIA)"
    company_display.admin_order_field = 'company'

    def auto_mapped_display(self, obj):
        if obj.auto_mapped:
            return format_html(
                '<span style="color:#f39c12;font-weight:bold;">{}</span>',
                '(auto)',
            )
        return ""
    auto_mapped_display.short_description = "Auto"

    def sync_view(self, request):
        from django.contrib import messages
        from django.shortcuts import redirect
        from pages.management.commands.sync_netiv_enterprises import Command
        from clients.models import NetivEnterprise

        count_before = NetivEnterprise.objects.count()
        try:
            Command().handle()
            count_after = NetivEnterprise.objects.count()
            new_count = count_after - count_before
            messages.success(request, f"Sincronização concluída: {count_after} empreendimentos ({new_count} novos)")
        except Exception as e:
            messages.error(request, f"Erro ao sincronizar: {e}")
        return redirect('..')

admin.site.register(NetivEnterprise, NetivEnterpriseAdmin)
admin.site.register(AutomaticDistributionCompany)
admin.site.register(AutomaticDistributionUser, AutomaticDistributionUserAdmin)
admin.site.register(Central, CentralAdmin)
admin.site.register(Company, CompanyAdmin)
admin.site.register(User, AdminUser)
admin.site.register(TermsAndConditionsAccept, TermsAndConditionsAcceptAdmin)
admin.site.register(ModulePermission, ModulePermissionAdmin)
admin.site.register(WorkspaceHistory, WorkspaceHistoryAdmin)
admin.site.site_header = 'PROXIA'
