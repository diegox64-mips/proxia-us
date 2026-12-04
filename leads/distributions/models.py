from __future__ import unicode_literals

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from clients.models import Central
from clients.models import Company
from clients.models import User

from chats.models import Context

from pages.models import FeatureFlag

from django.core.cache import cache
from django.db.models import signals


class FeatureFlagDistribution(FeatureFlag):
    """
    Proxy do model FeatureFlag (definido em pages) para exibi-lo no
    grupo "Distribuição de Leads" do Django Admin sem duplicar a tabela.
    """

    class Meta:
        proxy = True
        app_label = 'distributions'
        verbose_name = "Feature Flag"
        verbose_name_plural = "Feature Flags"

def invalidate_campaign_company(sender, instance, **kwargs):
    if instance.company != None:
        cache.delete(f"campaigns.company.{instance.company.pk}")


class LandingPageDistribution(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    url = models.CharField(max_length=255)
    token = models.CharField(max_length=100, null=True, blank=True, unique=True)
    base_companies = models.ManyToManyField(Company, blank=True, related_name='base_companies')
    companies = models.ManyToManyField(Company, blank=True, related_name='companies')
    base_users = models.ManyToManyField(User, blank=True, related_name='base_users')
    users = models.ManyToManyField(User, blank=True)

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = self.generate_token()
        super(LandingPageDistribution, self).save(*args, **kwargs)

    def generate_token(self):
        self.token = str(uuid.uuid4())
        return self.token


    def __str__(self):
        return self.name

    class Meta:
        verbose_name = 'Landingpage'
        verbose_name_plural = 'Landingpages'
        ordering = ['name']


class CampaignFacebookDistribution(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    fbid = models.CharField(max_length=255)
    base_companies = models.ManyToManyField(Company, blank=True, related_name='base_fbcompanies')
    companies = models.ManyToManyField(Company, blank=True, related_name='fbcompanies')
    base_users = models.ManyToManyField(User, blank=True, related_name='base_fbusers')
    users = models.ManyToManyField(User, blank=True)

    def __str__(self):
        return self.name

    @classmethod
    def getCampaign_by_company(cls, company):
        campaigns = cache.get(f"campaigns.company.{company}")
        if not campaigns:
            campaigns = cls.objects.filter(company__pk=company)
            if campaigns:
                cache.set(f"campaigns.company.{company}", campaigns, timeout=None)

        return campaigns

    class Meta:
        verbose_name = 'Campanha Facebook'
        verbose_name_plural = 'Campanhas Facebook'
        ordering = ['name']

signals.post_save.connect(invalidate_campaign_company, sender=CampaignFacebookDistribution)

class ProvisionalDistribution(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    base_companies = models.ManyToManyField(Company, blank=True, related_name='base_provisional_companies')
    companies = models.ManyToManyField(Company, blank=True, related_name='provisional_companies')
    base_users = models.ManyToManyField(User, blank=True, related_name='base_provisional_users')
    users = models.ManyToManyField(User, blank=True)

    def __str__(self):
        return self.central.name

    class Meta:
        verbose_name = 'Distribuição Provisória'
        verbose_name_plural = 'Distribuições Provisórias'
        ordering = ['central__name']

# signals.post_save.connect(invalidate_campaign_company, sender=CampaignFacebookDistribution)


class ManualRouletteDistribution(models.Model):
    company = models.OneToOneField(Company, on_delete=models.CASCADE)
    is_active = models.BooleanField(
        default=False,
        verbose_name='Distribuição ativa'
    )
    activated_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Ativada em'
    )
    next_position = models.PositiveIntegerField(default=1)
    starts_at = models.TimeField(null=True, blank=True)
    ends_at = models.TimeField(null=True, blank=True)
    weekdays = models.JSONField(default=list, blank=True)
    active_day = models.DateField(null=True, blank=True, editable=False)
    version = models.PositiveBigIntegerField(default=0, editable=False)
    priorities_revision = models.PositiveBigIntegerField(default=1, editable=False)
    control_generation = models.PositiveBigIntegerField(default=0, editable=False)
    takeover_at = models.DateTimeField(null=True, blank=True, editable=False)
    delivery_marker_reset_at = models.DateTimeField(
        null=True, blank=True, editable=False,
    )

    def clean(self):
        from django.core.exceptions import ValidationError

        if not self.pk:
            return

        priorities = list(self.priorities.select_related('operator'))
        invalid = [
            priority.operator
            for priority in priorities
            if priority.operator and (
                priority.operator.company_id != self.company_id
                or not priority.operator.groups.filter(name='operadores').exists()
                or not priority.operator.is_active
            )
        ]
        if invalid:
            raise ValidationError('As prioridades devem conter apenas corretores ativos da mesma company.')
        positions = [priority.position for priority in priorities]
        if any(position < 1 for position in positions) or len(positions) != len(set(positions)):
            raise ValidationError('As posições devem ser números positivos e únicos.')
        if priorities and self.next_position not in range(1, len(priorities) + 1):
            raise ValidationError('A próxima posição está fora do ciclo configurado.')

    def __str__(self):
        return 'Roleta manual - {}'.format(self.company.name)

    class Meta:
        verbose_name = 'Roleta Manual'
        verbose_name_plural = 'Roletas Manuais'


class CentralRouletteSchedule(models.Model):
    central = models.OneToOneField(
        Central,
        on_delete=models.PROTECT,
        related_name='roulette_schedule',
        verbose_name='Central',
    )
    starts_at = models.TimeField('Início programado', null=True, blank=True)
    ends_at = models.TimeField('Parada programada', null=True, blank=True)
    weekdays = models.JSONField('Dias da semana', default=list, blank=True)
    version = models.PositiveBigIntegerField(default=0, editable=False)

    def clean(self):
        super().clean()
        from distributions.schedule import validate_schedule

        validate_schedule(self.starts_at, self.ends_at, self.weekdays)

    def __str__(self):
        return self.central.name

    class Meta:
        verbose_name = 'Agenda de funcionamento'
        verbose_name_plural = 'Agendas de funcionamento'
        ordering = ['central__name']


class ManualRoulettePriority(models.Model):
    roulette = models.ForeignKey(
        ManualRouletteDistribution,
        on_delete=models.CASCADE,
        related_name='priorities',
    )
    position = models.PositiveIntegerField()
    operator = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    is_current = models.BooleanField(default=True)

    class Meta:
        ordering = ['position']
        constraints = [
            models.UniqueConstraint(
                fields=['roulette', 'position'],
                name='unique_roulette_priority_position',
            ),
        ]


class RouletteControlEvent(models.Model):
    class Action(models.TextChoices):
        START = 'start', 'Roleta iniciada'
        STOP = 'stop', 'Roleta parada'
        PRIORITIES = 'priorities', 'Prioridades salvas'
        SCHEDULE = 'schedule', 'Agenda alterada'
        TA_CONFIGURATION = 'ta_configuration', 'Tempo de atendimento alterado'
        MIGRATION_STOP = 'migration_stop', 'Roleta parada pela migração'

    class Source(models.TextChoices):
        CRM = 'crm', 'Tela da roleta'
        ADMIN = 'admin', 'Django Admin'
        MIGRATION = 'migration', 'Migração'
        UNKNOWN = 'unknown', 'Não registrada'

    roulette = models.ForeignKey(
        ManualRouletteDistribution, on_delete=models.PROTECT,
        related_name='control_events',
    )
    action = models.CharField('Ação', max_length=32, choices=Action.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='+', verbose_name='Autor',
    )
    actor_name = models.CharField('Nome do autor no momento', max_length=255, blank=True)
    actor_username = models.CharField('Login do autor no momento', max_length=150, blank=True)
    company_name = models.CharField('Equipe no momento', max_length=255, blank=True)
    central_name = models.CharField('Central no momento', max_length=255, blank=True)
    source = models.CharField('Origem', max_length=16, choices=Source.choices, default=Source.UNKNOWN)
    before_state = models.JSONField('Antes', null=True, blank=True)
    after_state = models.JSONField('Depois', null=True, blank=True)
    visible_in_roulette_summary = models.BooleanField(default=False, editable=False)
    version = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField('Data e hora', auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        verbose_name = 'Histórico da roleta'
        verbose_name_plural = 'Histórico da roleta'


class WhatsappDistributionUser(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    base_users = models.ManyToManyField(User, blank=True, related_name='base_wppusers')
    users = models.ManyToManyField(User, blank=True)
    name = models.CharField(max_length=255, null=True, blank=True)

    def __str__(self):
        return self.central.name

    class Meta:
        verbose_name = 'Distribuicao Whatsapp - Usuario'
        verbose_name_plural = 'Distribuicao Whatsapp - Usuarios'
        ordering = ['central']
        indexes = [
            models.Index(fields=['central', 'company']),
            models.Index(fields=['central']),
            models.Index(fields=['company']),
        ]


class LeadTransferLog(models.Model):
    TRANSFER_TYPE_CHOICES = [
        ('operator', 'Operador'),
        ('company', 'Empresa'),
        ('pool', 'Pool/Gestor'),
    ]

    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.SET_NULL)
    lead = models.ForeignKey(Context, on_delete=models.CASCADE, related_name='transfers')
    from_user = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='transfers_sent'
    )
    to_user = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='transfers_received'
    )
    to_company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='transfers_received'
    )
    performed_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='transfers_performed'
    )
    transfer_type = models.CharField(
        max_length=20,
        choices=TRANSFER_TYPE_CHOICES,
        default='operator'
    )
    event_kind = models.CharField(max_length=24, default='movement')
    source = models.CharField(max_length=32, blank=True)
    reason_code = models.CharField(max_length=48, blank=True)
    reason = models.CharField(max_length=255, blank=True)
    cycle_id = models.UUIDField(null=True, blank=True)
    round_number = models.PositiveSmallIntegerField(null=True, blank=True)
    control_generation = models.PositiveBigIntegerField(null=True, blank=True)
    operation_key = models.CharField(
        max_length=180, null=True, blank=True, unique=True,
    )
    created_date = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = 'Log de Transferência de Lead'
        verbose_name_plural = 'Logs de Transferência de Leads'
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['lead', 'to_user', 'created_date']),
            models.Index(fields=['to_user', 'created_date']),
            models.Index(fields=['central', 'created_date']),
        ]


class LeadDeletionLog(models.Model):
    SOURCE_CHOICES = [
        ('chat', 'Tela do lead'),
        ('bulk', 'Exclusão em massa'),
        ('admin', 'Django Admin'),
    ]

    central = models.ForeignKey(
        Central, null=True, blank=True, on_delete=models.SET_NULL,
    )
    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.SET_NULL,
    )
    lead = models.ForeignKey(
        Context, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='deletion_logs',
    )
    lead_id_snapshot = models.PositiveBigIntegerField()
    central_name = models.CharField(max_length=255)
    company_name = models.CharField('Empresa', max_length=255, blank=True)
    lead_name = models.CharField('Lead', max_length=255, blank=True)
    phone = models.CharField('Telefone', max_length=255, blank=True)
    email = models.CharField('E-mail', max_length=255, blank=True)
    responsible = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+',
    )
    responsible_name = models.CharField('Responsável no momento', max_length=255, blank=True)
    deleted_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='lead_deletions_performed',
    )
    deleted_by_name = models.CharField('Excluído por', max_length=255, blank=True)
    deleted_by_username = models.CharField('Login de quem excluiu', max_length=150, blank=True)
    source = models.CharField('Origem', max_length=32, choices=SOURCE_CHOICES)
    created_date = models.DateTimeField('Data da exclusão', auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = 'Log de Exclusão de Lead'
        verbose_name_plural = 'Logs de Exclusão de Leads'
        ordering = ['-created_date', '-pk']
        indexes = [
            models.Index(fields=['central', 'created_date']),
            models.Index(fields=['company', 'created_date']),
            models.Index(fields=['deleted_by', 'created_date']),
        ]

    def __str__(self):
        return '{} - {}'.format(self.lead_name or self.lead_id_snapshot, self.deleted_by_name)


class LeadTAState(models.Model):
    STATUS_CHOICES = [
        ('waiting', 'Aguardando TA'),
        ('completed', 'Concluído'),
        ('cancelled', 'Cancelado'),
    ]
    AUTHORITY_CHOICES = [
        ('roulette', 'Roleta'),
        ('legacy', 'Distribuição configurada'),
    ]

    lead = models.OneToOneField(
        Context, on_delete=models.CASCADE, related_name='ta_state',
    )
    company = models.ForeignKey(Company, on_delete=models.PROTECT)
    cycle_id = models.UUIDField(default=uuid.uuid4, editable=False)
    revision = models.PositiveBigIntegerField(default=0)
    authority = models.CharField(max_length=16, choices=AUTHORITY_CHOICES, default='legacy')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='waiting')
    generation = models.PositiveBigIntegerField(default=0)
    deliveries = models.PositiveSmallIntegerField(default=0)
    owner_id_snapshot = models.PositiveBigIntegerField(null=True, blank=True)
    assignment_revision = models.PositiveBigIntegerField(default=0)
    admitted_on = models.DateField()
    origin_snapshot = models.CharField(max_length=16)
    queue_kind = models.CharField(max_length=24, blank=True)
    queue_id = models.PositiveBigIntegerField(null=True, blank=True)
    position = models.PositiveIntegerField(null=True, blank=True)
    priorities_revision = models.PositiveBigIntegerField(default=0)
    delivered_at = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    minutes = models.PositiveIntegerField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(deliveries__lte=3),
                name='ta_state_max_deliveries',
            ),
        ]
        indexes = [
            models.Index(fields=['company', 'status', 'due_at']),
        ]


class StrategicRouletteAttempt(models.Model):
    roulette = models.ForeignKey(
        ManualRouletteDistribution, null=True, blank=True,
        on_delete=models.PROTECT, related_name='attempts',
    )
    lead = models.ForeignKey(Context, on_delete=models.PROTECT)
    operation_key = models.CharField(max_length=180, unique=True)
    cycle_id = models.UUIDField()
    state_revision = models.PositiveBigIntegerField()
    generation = models.PositiveBigIntegerField(default=0)
    business_day = models.DateField()
    priorities_revision = models.PositiveBigIntegerField(default=0)
    position = models.PositiveIntegerField(null=True, blank=True)
    operator = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    operator_name = models.CharField(max_length=255, blank=True)
    result = models.CharField(max_length=24)
    transfer_log = models.OneToOneField(
        LeadTransferLog, null=True, on_delete=models.PROTECT,
        related_name='distribution_attempt',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(
                fields=['roulette', '-id'],
                condition=models.Q(result='assigned'),
                name='strategic_last_assigned_idx',
            ),
        ]


class TACycleAudit(models.Model):
    STATUS_CHOICES = [
        ("waiting", "Em acompanhamento"),
        ("completed", "Devolvido ao gestor"),
        ("cancelled", "Encerrado"),
        ("superseded", "Substituído pela roleta"),
    ]

    cycle_id = models.UUIDField(unique=True, editable=False)
    central = models.ForeignKey(
        Central, null=True, blank=True, on_delete=models.SET_NULL,
    )
    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.SET_NULL,
    )
    lead = models.ForeignKey(
        Context, null=True, blank=True, on_delete=models.SET_NULL,
    )
    lead_id_snapshot = models.PositiveBigIntegerField()
    central_name = models.CharField(max_length=255)
    company_name = models.CharField("Empresa", max_length=255)
    lead_name = models.CharField("Lead", max_length=255)
    phone = models.CharField("Telefone", max_length=255, blank=True)
    deliveries = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        "Situação", max_length=16, choices=STATUS_CHOICES, default="waiting",
    )
    authority = models.CharField(max_length=16)
    started_at = models.DateTimeField("Início")
    closed_at = models.DateTimeField("Encerramento", null=True, blank=True)
    closure_reason = models.CharField(
        "Motivo do encerramento", max_length=255, blank=True,
    )

    class Meta:
        verbose_name = "Histórico do TA"
        verbose_name_plural = "Histórico do TA"
        ordering = ["-started_at", "-pk"]
        indexes = [
            models.Index(fields=["company", "-started_at"]),
            models.Index(fields=["central", "-started_at"]),
        ]

    def __str__(self):
        return "{} - {}".format(self.company_name, self.lead_name)


class DistributionRuntimeConfig(models.Model):
    id = models.PositiveSmallIntegerField(
        primary_key=True, default=1, editable=False,
    )
    web_lock_timeout_ms = models.PositiveIntegerField(
        default=1000,
        validators=[MinValueValidator(100), MaxValueValidator(3000)],
        verbose_name='Espera por lock na web (ms)',
    )
    worker_lock_timeout_ms = models.PositiveIntegerField(
        default=200,
        validators=[MinValueValidator(50), MaxValueValidator(1000)],
        verbose_name='Espera por lock no worker (ms)',
    )
    statement_timeout_ms = models.PositiveIntegerField(
        default=5000,
        validators=[MinValueValidator(1000), MaxValueValidator(10000)],
        verbose_name='Limite por consulta (ms)',
    )
    worker_batch_size = models.PositiveIntegerField(
        default=25,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        verbose_name='Itens por lista da rodada',
    )
    worker_round_seconds = models.PositiveIntegerField(
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(20)],
        verbose_name='Orçamento entre itens (segundos)',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Limites operacionais de distribuição'
        verbose_name_plural = 'Limites operacionais de distribuição'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(id=1),
                name='distribution_runtime_singleton',
            ),
        ]

    def __str__(self):
        return 'Limites operacionais de distribuição'

    def clean(self):
        super().clean()
        if self.statement_timeout_ms is not None and any(
            value is not None and value >= self.statement_timeout_ms
            for value in (
                self.web_lock_timeout_ms, self.worker_lock_timeout_ms,
            )
        ):
            raise ValidationError(
                'A espera por lock deve ser menor que o limite por consulta.'
            )

    def save(self, *args, **kwargs):
        self.pk = 1
        self.full_clean()
        return super().save(*args, **kwargs)