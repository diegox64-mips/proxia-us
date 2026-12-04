from __future__ import unicode_literals

import uuid

from django.db import models
from django.db.models import signals
from django.core.cache import cache

from clients.models import Central, Company, User
from chats.models import Context


class SaleManagerAssignment(models.Model):
    """
    Armazena o gestor responsável atribuído a uma venda.
    
    Permite que a diretoria selecione qual gestor da equipe
    será responsável por acompanhar cada venda realizada.
    """
    lead = models.OneToOneField(
        Context,
        on_delete=models.CASCADE,
        related_name='manager_assignment',
        verbose_name='Lead/Venda'
    )
    assigned_manager = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        limit_choices_to={'groups__name': 'clientes'},
        related_name='managed_sales',
        verbose_name='Gestor Atribuído'
    )
    assigned_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='manager_assignments_made',
        verbose_name='Atribuído por'
    )
    assigned_at = models.DateTimeField(auto_now=True, verbose_name='Data de Atribuição')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Criado em')
    
    class Meta:
        verbose_name = 'Atribuição de Gestor'
        verbose_name_plural = 'Atribuições de Gestores'
        ordering = ['-assigned_at']
        indexes = [
            models.Index(fields=['lead']),
            models.Index(fields=['assigned_manager']),
        ]
    
    def __str__(self):
        if self.assigned_manager:
            return f"{self.lead.name} → {self.assigned_manager.first_name}"
        return f"{self.lead.name} → Sem gestor"

def invalidate_docType_cache(sender, instance, **kwargs):
    cache.delete("salesmanagement.documents_types.list")

class Empreendimento(models.Model):
    COMERCIAL_STATUS = (
        ('lancamento', 'Lançamento'),
        ('em_obra', 'Em Obra'),
        ('pronto', 'Pronto'),
        ('aluguel', 'Aluguel')
    )
    WORK_STATUS = (
        ('construcao', 'Em construção'),
        ('pronto', 'Pronto')
    )
    WORK_STATUS = (
        ('construcao', 'Em construção'),
        ('pronto', 'Pronto')
    )

    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    social_reason = models.CharField(max_length=255)
    registration_id = models.CharField(max_length=255, null=True, blank=True)
    logo = models.CharField(max_length=255, null=True, blank=True)
    logo_construtora = models.CharField(max_length=255, null=True, blank=True)
    image_url = models.CharField(max_length=255, null=True, blank=True)
    is_active = models.BooleanField(default=0)
    comercial_status = models.CharField(max_length=255, choices=COMERCIAL_STATUS, default='', null=True, blank=True)
    work_status = models.CharField(max_length=255, choices=WORK_STATUS, default='', null=True, blank=True)
    pickup = models.CharField(max_length=255, null=True, blank=True)
    segment = models.CharField(max_length=255, null=True, blank=True)
    construction_type = models.CharField(max_length=255, null=True, blank=True)
    address = models.CharField(max_length=255, null=True, blank=True)
    neighborhood = models.CharField(max_length=255, null=True, blank=True)
    address_number = models.CharField(max_length=255, null=True, blank=True)
    state = models.CharField(max_length=255, null=True, blank=True)
    city = models.CharField(max_length=255, null=True, blank=True)
    details = models.TextField(null=True, blank=True)
    characteristics = models.TextField(null=True, blank=True)
    is_deleted = models.BooleanField(default=0)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)
    netiv_id = models.IntegerField(
        null=True,
        blank=True,
        verbose_name="ID no NETIV",
        help_text="ID do empreendimento correspondente no sistema NETIV (preenchido automaticamente)"
    )

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = 'Empreendimento'
        verbose_name_plural = 'Empreendimentos'
        ordering = ['name']

class Block(models.Model):
    empreendimento = models.ForeignKey(Empreendimento, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = 'Bloco'
        verbose_name_plural = 'Blocos'
        ordering = ['name']

class Unit(models.Model):
    STATUS = (
        ('ativa', 'Ativa'),
        ('reservada', 'Reservada'),
        ('vendida', 'Vendida'),
        ('desativada', 'Desativada')        
    )
    empreendimento = models.ForeignKey(Empreendimento, on_delete=models.CASCADE)
    block = models.ForeignKey(Block, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    number = models.IntegerField()
    floor = models.CharField(max_length=255)
    total_area = models.DecimalField(max_digits=10, decimal_places=2)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    average_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=255, choices=STATUS, default='ativa')
    characteristics = models.CharField(max_length=255, null=True, blank=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = 'Unidade'
        verbose_name_plural = 'Unidades'
        ordering = ['name']

class Document(models.Model):
    DOC_TYPE = (
        ('planta', 'Planta'),
        ('foto', 'Foto'),
        ('documento', 'Documento'),   
        ('booking', 'Booking'),   
        ('tabela', 'Tabela'),
        ('contract', 'Contrato')           
    )
    empreendimento = models.ForeignKey(Empreendimento, on_delete=models.CASCADE)
    doc_type = models.CharField(max_length=255, choices=DOC_TYPE, default='documento')
    source = models.CharField(max_length=255)
    name = models.CharField(max_length=255, null=True, blank=True)

    def __str__(self):
        return self.doc_type
    
    class Meta:
        verbose_name = 'Documento / Planta'
        verbose_name_plural = 'Documentos / Plantas'
        ordering = ['doc_type']

class Reservation(models.Model):
    STATUS = (
        ('in_progress', 'Aguardando Aprovação'),
        ('approved', 'Reserva Aprovada'),
        ('expired', 'Reserva Expirada'),
        ('rejected', 'Reserva Rejeitada')
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE)
    lead = models.ForeignKey(Context, on_delete=models.CASCADE)
    status = models.CharField(max_length=255, choices=STATUS, default='in_progress')  
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)
    approved_date = models.DateTimeField(null=True, blank=True)
    rejected_date = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return str(self.id)

    def save(self, *args, **kwargs):
        from chats.automation_protection import protect_sensitive_write
        with protect_sensitive_write(self.lead_id, kwargs.get("using") or self._state.db or "default"):
            return super().save(*args, **kwargs)
    
    class Meta:
        verbose_name = 'Reserva'
        verbose_name_plural = 'Reservas'
        ordering = ['unit']

class DocumentationAnalysis(models.Model):
    STATUS = (
        ('waiting_documents', 'Esperando Documentação'),
        ('in_progress', 'Análise em Andamento'),
        ('approved', 'Análise Aprovada'),
        ('approved_wexception', 'Análise Aprovada com Exceção'),
        ('conditioned', 'Condicionada'),
        ('rejected', 'Análise Rejeitada')
    )
    PAYMENT_TYPE = (
        ('in_cash', 'À Vista'),
        ('direct_incorp', 'Direto para Incorporadora'),
        ('financing', 'Financiamento')
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    responsible = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True)
    # Vínculo permanente da análise com o lead, independente das reservas.
    # Permite que a documentação sobreviva mesmo se todas as reservas forem excluídas.
    lead = models.ForeignKey(
        Context,
        on_delete=models.CASCADE,
        null=True, blank=True,
        related_name='documentation_analyses',
        verbose_name='Lead',
    )
    # Changed from ForeignKey to ManyToManyField to support multiple reservations
    reservations = models.ManyToManyField(Reservation, through='AnalysisReservation')
    # Keep the original reservation field for backward compatibility.
    # SET_NULL para que excluir uma Reservation NÃO destrua a análise.
    reservation = models.ForeignKey(Reservation, on_delete=models.SET_NULL, null=True, blank=True, related_name='legacy_analysis')
    status = models.CharField(max_length=255, choices=STATUS, default='waiting_documents')
    payment_type = models.CharField(max_length=255, choices=PAYMENT_TYPE, default='financing')
    client_name = models.CharField(max_length=255, null=True, blank=True)
    renda_total = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    status_solicitacao = models.CharField(max_length=255, null=True, blank=True)
    eligibilidade = models.CharField(max_length=255, null=True, blank=True)
    classificacao = models.CharField(max_length=255, null=True, blank=True)
    observacoes = models.TextField(null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)
    updated_date = models.DateTimeField(null=True, blank=True)
    

    def __str__(self):
        return str(self.id)
    
    @property
    def is_approved(self):
        if self.status == "approved" or self.status == "conditioned" or self.status == "approved_wexception":
            return True
        return False
    
    class Meta:
        verbose_name = 'Analise Documentacional'
        verbose_name_plural = 'Analises Documentacionais'
        ordering = ['id']


class AnalysisReservation(models.Model):
    """Intermediate model to store reservation-specific information within an analysis"""
    analysis = models.ForeignKey(DocumentationAnalysis, on_delete=models.CASCADE)
    reservation = models.ForeignKey(Reservation, on_delete=models.CASCADE)
    is_primary = models.BooleanField(default=False, help_text="Primary reservation for this analysis")
    created_date = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return str(self.reservation.unit.name)
    
    class Meta:
        verbose_name = 'Análise-Reserva'
        verbose_name_plural = 'Análises-Reservas'
        unique_together = ['analysis', 'reservation']

class BidderPAC(models.Model):
    documentation = models.ForeignKey(DocumentationAnalysis, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    phone = models.CharField(max_length=255)
    email = models.CharField(max_length=255, null=True, blank=True)
    classification = models.CharField(max_length=255, null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return str(self.name)
    
    class Meta:
        verbose_name = 'Proponente da PAC'
        verbose_name_plural = 'Proponentes da PAC'
        ordering = ['name']

class DocumentType(models.Model):
    name = models.CharField(max_length=255)

    def __str__(self):
        return str(self.name)

    @classmethod
    def get_documentsType(cls):
        queryset = cache.get("salesmanagement.documents_types.list")
        if not queryset:
            queryset = cls.objects.order_by("name")
            if queryset:
                cache.set("salesmanagement.documents_types.list", queryset, timeout=None)
       
        return queryset
    
    class Meta:
        verbose_name = 'Tipo do Documento'
        verbose_name_plural = 'Tipo dos Documentos'
        
signals.post_save.connect(invalidate_docType_cache, sender=DocumentType)

class LeadDocuments(models.Model):
    STATUS = (
        ('waiting_analysis', 'Esperando Análise'),
        ('document_accepted', 'Documento Aceito'),
        ('document_rejected', 'Documento Rejeitado')
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bidder = models.ForeignKey(BidderPAC, on_delete=models.CASCADE)
    document = models.CharField(max_length=255)
    source = models.CharField(max_length=255)
    doc_type = models.ForeignKey(DocumentType, on_delete=models.CASCADE, null=True, blank=True)
    status = models.CharField(max_length=255, choices=STATUS, default='waiting_analysis')
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return str(self.id)

    def save(self, *args, **kwargs):
        from chats.automation_protection import protect_sensitive_write
        analysis = self.bidder.documentation
        lead_id = analysis.lead_id or (
            analysis.reservation.lead_id if analysis.reservation_id else None
        )
        if lead_id:
            with protect_sensitive_write(lead_id, kwargs.get("using") or self._state.db or "default"):
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)
    
    class Meta:
        verbose_name = 'Documento do Lead'
        verbose_name_plural = 'Documentação dos Leads'
        ordering = ['bidder']

class ProposalSimulation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reservation = models.ForeignKey(Reservation, on_delete=models.CASCADE)
    url = models.CharField(max_length=255)
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.reservation.lead.name

    class Meta:
        verbose_name = 'Simulação de Proposta'
        verbose_name_plural = 'Simulações de Propostas'
        ordering = ['-created_date']

class Proposal(models.Model):
    STATUS = (
        ('in_revision', 'Esperando Revisão do Gestor'),
        ('approved_by_manager', 'Aprovada pelo Gestor'),
        ('approved', 'Aceita pelo Cliente'),
        ('simulation', 'Em simulação'),
        ('rejected', 'Rejeitada pelo Cliente')
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reservation = models.ForeignKey(Reservation, on_delete=models.CASCADE)
    valor_imovel = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    registro = models.CharField(max_length=255, null=True, blank=True)
    entrada = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    mensal = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    anuais = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    semestrais = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    outros = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    valor_total_venda = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    valor_total_comissao = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    valor_avaliacao = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    custos_banco = models.TextField(null=True, blank=True)
    observations = models.TextField(null=True, blank=True)  
    created_date = models.DateTimeField(auto_now_add=True)
    pdf = models.CharField(max_length=255, null=True, blank=True)
    status = models.CharField(max_length=255, choices=STATUS, default='in_revision')

    def __str__(self):
        return str(self.id)
    
    class Meta:
        verbose_name = 'Proposta'
        verbose_name_plural = 'Propostas'
        ordering = ['reservation']

class ProposalValues(models.Model):
    STATUS = (
        ('monthly', 'Mensais'),
        ('annual', 'Anuais'),
        ('semiannual', 'Semestral')
    )

    proposal = models.ForeignKey(Proposal, on_delete=models.CASCADE)
    total_value = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    payment_date = models.DateTimeField()
    individual_value = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    min_value = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    instalment_quantity = models.IntegerField(null=True, blank=True)
    payment_type = models.CharField(max_length=255, choices=STATUS, default='monthly')  

    def __str__(self):
        return str(self.proposal.id)
    
    @property
    def get_type(self):
        if self.payment_type == "monthly":
            return "Mensal"
        if self.payment_type == "annual":
            return "Anual"
        if self.payment_type == "semiannual":
            return "Semestral"
        if self.status == "approved" or self.status == "conditioned" or self.status == "approved_wexception":
            return True
        return False
    
    class Meta:
        verbose_name = 'Parcelas da proposta'
        verbose_name_plural = 'Parcelas da proposta'
        ordering = ['proposal']

class ProposalMinimumViability(models.Model):
    empreendimento = models.ForeignKey(Empreendimento, on_delete=models.CASCADE)
    parametro_min_entrada_chaves = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    qtd_parcelas = models.IntegerField(null=True, blank=True)
    intercalada = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    comprometimento_renda = models.IntegerField(null=True, blank=True)

    def __str__(self):
        return str(self.id)
    
    class Meta:
        verbose_name = 'Viabilidade Mínima Proposta'
        verbose_name_plural = 'Viabilidade mínima das Propostas'
        ordering = ['empreendimento']

class Contract(models.Model):
    STATUS = (
        ('created', 'Aguardando Documentos'),
        ('waiting_signature', 'Esperando Disparo de Assinaturas'),
        ('signatures_sent', 'Assinaturas Enviadas'),
        ('signed', 'Assinado'),
        ('rejected', 'Rejeitada pelo Cliente')
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    proposal = models.ForeignKey(Proposal, on_delete=models.CASCADE)
    status = models.CharField(max_length=255, choices=STATUS, default='created')  
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return str(self.id)
    
    class Meta:
        verbose_name = 'Contrato'
        verbose_name_plural = 'Contratos'
        ordering = ['id']

class ContractDocuments(models.Model):
    TYPE = (
        ('client_uploaded', 'Assinatura'),
        ('central_uploaded', 'Contrato')
    )
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE)
    model = models.ForeignKey(Document, null=True, blank=True, on_delete=models.CASCADE)
    url = models.CharField(max_length=255)  
    doc_type = models.CharField(max_length=255, choices=TYPE, default='central_uploaded')  
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.url
    
    class Meta:
        verbose_name = 'Documento do Contrato'
        verbose_name_plural = 'Documentos do Contrato'
        ordering = ['url']
        
class SaleStatus(models.Model):
    """
    Gerencia o status de uma venda, associado a um Lead (Context).
    """
    STATUS_CHOICES = (
        ('APROVADO', 'Aprovado'),
        ('EM_EDICAO', 'Em Edição'),
        ('DEVOLVIDO', 'Devolvido'),
        ('DISTRATO', 'Distrato'),
        ('SICAQ_FUTURO', 'SICAQ Futuro'),
        ('EM_ANALISE', 'ANÁLISE SUP.'),
    )

    sale = models.OneToOneField(
        Context,
        on_delete=models.CASCADE,
        related_name='sale_status_record',
        verbose_name='Venda (Lead)'
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='EM_ANALISE',
        verbose_name='Status'
    )
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_sales_statuses',
        verbose_name='Atualizado por'
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Criado em')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Atualizado em')

    class Meta:
        verbose_name = 'Status da Venda'
        verbose_name_plural = 'Status das Vendas'
        ordering = ['-updated_at']

    def __str__(self):
        return f"{self.sale.name} - {self.get_status_display()}"


class EmpreendimentoCommissionTable(models.Model):
    empreendimento = models.ForeignKey(Empreendimento, on_delete=models.CASCADE, related_name='commission_tables')
    template_key = models.CharField(max_length=255)
    name = models.CharField(max_length=255)
    comissao_total = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    is_default = models.BooleanField(default=False)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.empreendimento.name})"

    def recalculate_total(self):
        from decimal import Decimal
        total = self.roles.aggregate(total=models.Sum('percentage'))['total'] or Decimal('0.00')
        self.comissao_total = total
        self.save(update_fields=['comissao_total'])

    class Meta:
        verbose_name = 'Tabela de Comissão'
        verbose_name_plural = 'Tabelas de Comissão'
        ordering = ['-is_default', 'name']


class EmpreendimentoCommissionRole(models.Model):
    commission_table = models.ForeignKey(EmpreendimentoCommissionTable, on_delete=models.CASCADE, related_name='roles')
    role_key = models.CharField(max_length=100)
    role_display_name = models.CharField(max_length=100)
    percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0)

    def __str__(self):
        return f"{self.role_display_name}: {self.percentage}%"

    class Meta:
        verbose_name = 'Função da Comissão'
        verbose_name_plural = 'Funções da Comissão'
        ordering = ['pk']


class SaleCommissionRole(models.Model):
    """
    Armazena percentuais de comissão CUSTOMIZADOS de uma venda específica.
    Permite que cada venda tenha sua própria distribuição de comissões,
    independente da tabela padrão do empreendimento.
    """
    sale = models.ForeignKey(
        'chats.Context',
        on_delete=models.CASCADE,
        related_name='commission_roles',
        verbose_name='Venda'
    )
    role_key = models.CharField('Chave do Role', max_length=100)
    role_display_name = models.CharField('Nome Exibido', max_length=100)
    percentage = models.DecimalField('Porcentagem (%)', max_digits=5, decimal_places=2, default=0)
    recipient_name = models.CharField(
        'Nome do Responsável',
        max_length=255,
        blank=True,
        default=''
    )

    class Meta:
        verbose_name = 'Role de Comissão da Venda'
        verbose_name_plural = 'Roles de Comissão das Vendas'
        unique_together = ('sale', 'role_key')
        ordering = ['pk']

    def __str__(self):
        return f'{self.role_display_name} - {self.percentage}% (Venda #{self.sale_id})'


class SaleCommissionInstallment(models.Model):
    sale = models.ForeignKey(
        'chats.Context',
        on_delete=models.CASCADE,
        related_name='commission_installments_set',
        verbose_name='Venda',
    )
    number = models.PositiveSmallIntegerField(verbose_name='Número da parcela')
    due_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='Vencimento',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['number']
        unique_together = ('sale', 'number')
        verbose_name = 'Parcela da comissão'
        verbose_name_plural = 'Parcelas da comissão'


class SaleCommissionInstallmentReceivable(models.Model):
    installment = models.ForeignKey(
        SaleCommissionInstallment,
        on_delete=models.CASCADE,
        related_name='receivables',
        verbose_name='Parcela',
    )
    role_key = models.CharField(max_length=100, verbose_name='Chave do responsável')
    role_display_name = models.CharField(max_length=255, verbose_name='Responsável')
    recipient_name = models.CharField(max_length=255, blank=True, default='')
    value = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        verbose_name='Valor',
    )

    class Meta:
        ordering = ['pk']
        unique_together = ('installment', 'role_key')
        verbose_name = 'Recebível da parcela da comissão'
        verbose_name_plural = 'Recebíveis das parcelas da comissão'
