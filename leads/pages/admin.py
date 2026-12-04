from datetime import date, timedelta

from django.contrib import admin
from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils.html import format_html

from pages.models import NetivConfig, NetivSyncLog
from pages.models import NetivSyncIssue

# FeatureFlag é registrado em distributions/admin.py via proxy model
# para aparecer no grupo "Distribuição de Leads" do Django Admin.


@admin.register(NetivConfig)
class NetivConfigAdmin(admin.ModelAdmin):
    """
    Configuração de como o model NetivConfig aparece no Django Admin.
    
    Este é um Singleton — só pode existir 1 registro no banco.
    O formulário é organizado em seções claras para facilitar a edição.
    """

    # list_display: quais colunas aparecem na lista de registros
    # Como é Singleton (1 registro só), essa lista aparece com 1 linha
    list_display = [
        'netiv_central',
        'netiv_api_url',
        'netiv_frontend_url',
        'netiv_fallback_url',
        'sso_timeout_seconds',
        'sso_secret_preview',
        'updated_at',
    ]

    autocomplete_fields = ['netiv_central']

    # Campos que aparecem no formulário de edição, organizados em seções
    fieldsets = (
        ('🎯 Central Receptora', {
            'fields': ('netiv_central',),
            'description': (
                'Selecione qual Central do sistema vai RECEBER os leads e empreendimentos vindos do Netiv. '
                'Em produção, selecione <b>Houses PROXIA</b>. Este campo é obrigatório para o sync funcionar.'
            ),
        }),
        ('🔗 URLs do Netiv', {
            'fields': (
                'netiv_api_url',
                'netiv_frontend_url',
                'netiv_fallback_url',
            ),
            'description': 'Configure as URLs do backend e frontend do Netiv. A URL de fallback é usada quando o SSO falha.'
        }),
        ('⏱️ Configuração SSO', {
            'fields': (
                'sso_timeout_seconds',
                'sso_shared_secret',
            ),
            'description': 'Tempo de espera (em segundos) para a resposta do SSO. Se excedido, o sistema usa a URL de fallback. O Shared Secret é a chave usada para assinar os JWTs entre Django e Netiv.'
        }),
        ('📊 Informações', {
            'fields': (
                'updated_at',
            ),
            'classes': ('collapse',),  # Seção colapsada por padrão
            'description': 'Data da última atualização das configurações.'
        }),
    )

    # Campos somente leitura
    readonly_fields = ['updated_at']

    @admin.display(description='SSO Secret')
    def sso_secret_preview(self, obj):
        """Mostra preview truncado do secret na lista."""
        s = obj.sso_shared_secret
        if not s:
            return '(usando env var)'
        return f'{s[:8]}…{s[-4:]}' if len(s) > 12 else '***'

    def has_add_permission(self, request):
        """
        Controla se o botão "Adicionar" aparece.
        
        Lógica: se já existe 1 registro no banco, retorna False
        (esconde o botão). Isso impede que alguém crie um segundo
        registro por engano. Afinal, é Singleton — só 1 é permitido.
        """
        return not NetivConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        """
        Controla se o botão "Deletar" aparece.
        
        Retorna False sempre — não queremos que ninguém apague
        a configuração. Se apagarem, o sistema perde as URLs
        e teria que usar as variáveis de ambiente como fallback.
        """
        return False

    change_form_template = 'admin/pages/netivconfig_change_form.html'

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                'sync-enterprises/',
                self.admin_site.admin_view(self.sync_enterprises_view),
                name='netivconfig-sync-enterprises'
            ),
            path(
                'sync-leads/',
                self.admin_site.admin_view(self.sync_leads_view),
                name='netivconfig-sync-leads'
            ),
        ]
        return custom_urls + urls

    def sync_enterprises_view(self, request):
        """
        View para sincronizar empreendimentos do NETIV.
        Cria um NetivSyncLog e dispara a task Celery.
        """
        from pages.tasks import sync_netiv_enterprises_on_demand

        log = NetivSyncLog.objects.create(
            sync_type='enterprises',
            triggered_by=request.user,
            triggered_source='admin',
            status='running',
        )

        sync_netiv_enterprises_on_demand.delay(log.id)

        messages.success(
            request,
            f'Sincronização de empreendimentos iniciada (Log #{log.id}). '
            'Acompanhe o resultado em "Logs de Sincronização Netiv".'
        )
        return redirect('..')

    def sync_leads_view(self, request):
        """
        View para sincronizar leads do NETIV.
        GET: mostra formulário com filtros.
        POST: cria NetivSyncLog e dispara task Celery.
        """
        from clients.models import NetivEnterprise
        from pages.tasks import sync_netiv_leads_on_demand

        if request.method == 'POST':
            date_from = request.POST.get('date_from')
            date_to = request.POST.get('date_to')
            enterprise_id = request.POST.get('enterprise_id')

            # Validar datas
            if not date_from or not date_to:
                messages.error(request, 'Datas inicial e final são obrigatórias.')
                return redirect('.')

            # Buscar empreendimento se selecionado
            enterprise = None
            enterprise_netiv_id = None
            if enterprise_id and enterprise_id != 'all':
                try:
                    enterprise = NetivEnterprise.objects.get(pk=enterprise_id)
                    enterprise_netiv_id = enterprise.netiv_id
                except NetivEnterprise.DoesNotExist:
                    pass

            log = NetivSyncLog.objects.create(
                sync_type='leads',
                triggered_by=request.user,
                triggered_source='admin',
                status='running',
                enterprise_filter=enterprise,
                date_from=date_from,
                date_to=date_to,
            )

            sync_netiv_leads_on_demand.delay(
                log.id,
                date_from,
                date_to,
                enterprise_netiv_id
            )

            messages.success(
                request,
                f'Sincronização de leads iniciada (Log #{log.id}). '
                'Acompanhe o resultado em "Logs de Sincronização Netiv".'
            )
            return redirect('../..')

        # GET: mostrar formulário
        enterprises = NetivEnterprise.objects.all().order_by('name')
        yesterday = (date.today() - timedelta(days=1)).isoformat()

        context = {
            **self.admin_site.each_context(request),
            'title': 'Sincronizar Leads do NETIV',
            'enterprises': enterprises,
            'default_date': yesterday,
            'opts': self.model._meta,
        }
        return render(request, 'admin/pages/netivconfig_sync_leads_form.html', context)

    def changelist_view(self, request, extra_context=None):
        """
        Override da changelist para redirecionar direto ao formulário de edição.
        Como é Singleton, não faz sentido mostrar a lista com 1 item.
        """
        try:
            config = NetivConfig.get()
        except Exception:
            return redirect(reverse(
                'admin:pages_netivconfig_add',
                urlconf=getattr(request, 'urlconf', None),
                current_app=self.admin_site.name,
            ))
        return redirect(reverse(
            'admin:pages_netivconfig_change',
            args=(config.pk,),
            urlconf=getattr(request, 'urlconf', None),
            current_app=self.admin_site.name,
        ))


@admin.register(NetivSyncLog)
class NetivSyncLogAdmin(admin.ModelAdmin):
    """
    Admin readonly para visualizar histórico de sincronizações.
    """
    list_display = [
        'id',
        'sync_type',
        'status',
        'triggered_by',
        'triggered_source',
        'enterprise_filter',
        'date_from',
        'date_to',
        'created_count',
        'skipped_duplicates',
        'skipped_no_map',
        'failed_count',
        'warning_count',
        'processed_count',
        'started_at',
        'finished_at',
    ]

    list_filter = ['sync_type', 'status', 'triggered_source', 'started_at']
    search_fields = ['triggered_by__username', 'enterprise_filter__name']
    ordering = ['-started_at']

    readonly_fields = [
        'sync_type',
        'triggered_by',
        'triggered_source',
        'status',
        'enterprise_filter',
        'date_from',
        'date_to',
        'created_count',
        'skipped_duplicates',
        'skipped_no_map',
        'error_message',
        'failed_count',
        'warning_count',
        'processed_count',
        'skipped_invalid_name',
        'skipped_other_central',
        'last_page',
        'heartbeat_at',
        'issue_details',
        'started_at',
        'finished_at',
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return True  # Permite qualquer staff deletar logs

    @admin.display(description='Ocorrências detalhadas')
    def issue_details(self, obj):
        return format_html(
            '<a href="{}?sync_log__id__exact={}">Ver erros e advertencias</a>',
            reverse('admin:pages_netivsyncissue_changelist'), obj.pk,
        )


@admin.register(NetivSyncIssue)
class NetivSyncIssueAdmin(admin.ModelAdmin):
    list_display = ['sync_log', 'severity', 'conversation_id', 'page', 'record_index', 'code', 'created_at']
    list_filter = ['severity', 'code']
    list_per_page = 100
    readonly_fields = [
        'sync_log', 'severity', 'conversation_id', 'page', 'record_index',
        'code', 'message', 'created_at',
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


