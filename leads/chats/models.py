from __future__ import unicode_literals
import hashlib
from datetime import datetime

from django.db import models, transaction
from django.core.exceptions import ValidationError
from django.db.models.expressions import BaseExpression
from django.db.models import signals
from django.db.models import Q
from django.utils import timezone
from clients.models import Central
from clients.models import Company
from clients.models import User
from chats.acquisition import (
    ACQUISITION_CHANNEL_CHOICES,
    classify_acquisition_channel,
)

from django.core.cache import cache
from django.db.models import signals

from datetime import date


class ContextQuerySet(models.QuerySet):
    OWNERSHIP_FIELDS = {"company", "company_id", "responsible", "responsible_id"}
    IMMUTABLE_FIELDS = {"strategic_origin", "acquisition_channel"}
    MONOTONIC_FIELDS = {"strategic_transferred", "manual_distribution_protected"}

    def update(self, **kwargs):
        requested = set(kwargs)
        if "strategic_origin" in requested:
            raise ValidationError("A origem estratégica não pode ser alterada.")
        if "acquisition_channel" in requested:
            raise ValidationError("O canal de aquisição não pode ser alterado.")
        for field in requested & self.MONOTONIC_FIELDS:
            if kwargs[field] is not True and not (
                isinstance(kwargs[field], BaseExpression)
                and field == "manual_distribution_protected"
            ):
                raise ValidationError("A proteção não pode ser removida por update().")
        sensitive_fields = {
            "condition", "condition_id", "end_condition", "end_condition_id",
        }
        guarded = self.OWNERSHIP_FIELDS | self.MONOTONIC_FIELDS | sensitive_fields
        if not requested & guarded:
            return super().update(**kwargs)
        if any(isinstance(value, BaseExpression) for value in kwargs.values()):
            raise ValidationError("Atualizações de carteira exigem valores explícitos.")

        aliases = {
            "company": "company_id",
            "responsible": "responsible_id",
        }
        changes = {}
        for field, value in kwargs.items():
            normalized = aliases.get(field, field)
            if normalized in changes:
                raise ValidationError("Campo de carteira informado mais de uma vez.")
            if normalized in {"company_id", "responsible_id"}:
                value = getattr(value, "pk", value)
                if value is not None and type(value) is not int:
                    raise ValidationError("ID de carteira inválido.")
            changes[normalized] = value

        from clients.models import Company
        from distributions.models import LeadTAState, ManualRouletteDistribution

        database = self.db
        context_ids = list(self.order_by("pk").values_list("pk", flat=True))
        with transaction.atomic(using=database):
            rows = list(
                self.model._base_manager.using(database).filter(
                    pk__in=context_ids,
                ).values("pk", "company_id", "central_id", "responsible_id")
            )
            central_ids = {row["central_id"] for row in rows}
            list(Central.objects.using(database).filter(
                pk__in=central_ids,
            ).order_by("pk").select_for_update().values_list("pk", flat=True))
            if "company_id" in changes:
                target_company = changes["company_id"]
                company_ids = {
                    row["company_id"] for row in rows if row["company_id"]
                }
                if target_company:
                    company_ids.add(target_company)
                companies = {
                    company.pk: company
                    for company in Company.objects.using(database).filter(
                        pk__in=company_ids,
                    ).order_by("pk").select_for_update()
                }
                for row in rows:
                    if target_company and (
                        target_company not in companies
                        or companies[target_company].central_id != row["central_id"]
                    ):
                        raise ValidationError("A equipe precisa pertencer à Central do lead.")
            else:
                company_ids = {
                    row["company_id"] for row in rows if row["company_id"]
                }
                list(Company.objects.using(database).filter(
                    pk__in=company_ids,
                ).order_by("pk").select_for_update().values_list("pk", flat=True))
            list(ManualRouletteDistribution.objects.using(database).filter(
                company_id__in=company_ids,
            ).order_by("company_id").select_for_update().values_list("pk", flat=True))
            locked = list(
                self.model._base_manager.using(database).filter(
                    pk__in=context_ids,
                ).order_by("pk").select_for_update()
            )
            list(LeadTAState.objects.using(database).filter(
                lead_id__in=context_ids,
            ).order_by("lead_id").select_for_update().values_list("pk", flat=True))

            from chats.automation_protection import sensitive_reasons

            changed_count = 0
            for context in locked:
                if not self.filter(pk=context.pk).exists():
                    continue
                if sensitive_reasons(context):
                    if requested & self.OWNERSHIP_FIELDS:
                        raise ValidationError(
                            "Lead com reserva, documentação ou status Comprou não pode ser movido automaticamente."
                        )
                differs = any(
                    getattr(context, field) != value
                    for field, value in changes.items()
                    if field in {"company_id", "responsible_id"}
                )
                if differs and context.manual_distribution_protected:
                    raise ValidationError(
                        "Lead protegido por transferência manual."
                    )
                updates = dict(changes)
                if differs:
                    updates["assignment_revision"] = context.assignment_revision + 1
                    updates["assigned_at"] = timezone.now()
                    updates["strategic_transferred"] = True
                affected = models.QuerySet.update(
                    self.filter(pk=context.pk), **updates,
                )
                changed_count += affected
                if requested & sensitive_fields:
                    context.refresh_from_db(
                        using=database,
                        fields=["condition_id", "end_condition_id"],
                    )
                    reasons = sensitive_reasons(context)
                    state = LeadTAState.objects.using(database).filter(
                        lead=context, status="waiting",
                    ).first()
                    if reasons and state:
                        from distributions.strategic import _cancel_state_locked

                        _cancel_state_locked(
                            context, state, source="ta",
                            code="sensitive_case",
                            description="Automação bloqueada por reserva, anexo ou COMPROU.",
                        )
            if not changed_count and requested & self.MONOTONIC_FIELDS:
                return super().update(**kwargs)
            return changed_count


class ContextManager(models.Manager.from_queryset(ContextQuerySet)):
    pass

def invalidate_interestArea_cache(sender, instance, **kwargs):
    cache.delete("chat.interestarea.list")

def invalidate_schedule_cache(sender, instance, **kwargs):
    cache.delete(f"schedule.{instance.pk}")
    cache.delete(f"schedule.lead.{instance.lead.pk}")

def invalidate_history_cache(sender, instance, **kwargs):
    cache.delete(f"chat.history.{instance.lead.pk}")

def invalidate_context_messages(sender, instance, **kwargs):
    cache.delete(f"chat.message.{instance.context.pk}")

def invalidate_conditions_cache(sender, instance, **kwargs):
    cache.delete("status_by_flow")
    cache.delete("all_status")
    cache.delete("evolve_status")

FLOW = (
    ('top', 'Topo'),
    ('mid', 'Meio'),
    ('end', 'Fim')
)

INTEREST_AREA = (
    ('apartamento', 'Apartamento'),
    ('casa', 'Casa'),
    ('lote', 'Lote'),
    ('aluguel', 'Aluguel')
)

class InterestArea(models.Model):
    name = models.CharField(max_length=255)
    area = models.CharField(max_length=255, choices=INTEREST_AREA, default='', null=True, blank=True)
    status = models.BooleanField(default=0)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    @classmethod
    def get_interestAreas(cls):
        queryset = cache.get("chat.interestarea.list")
        if not queryset:
            queryset = cls.objects.filter(status=True).order_by("area")
            if queryset:
                cache.set("chat.interestarea.list", queryset, timeout=None)
       
        return queryset

    class Meta:
        verbose_name = 'Area de Interesse'
        verbose_name_plural = 'Areas de Interesse'
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['area']),
            models.Index(fields=['status'])
        ]

signals.post_save.connect(invalidate_interestArea_cache, sender=InterestArea)

class Condition(models.Model):
    name = models.CharField(max_length=255)
    flow = models.CharField(max_length=255, choices=FLOW, default='', null=True, blank=True)
    status = models.BooleanField(default=0)
    tip = models.TextField(null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name
    
    @classmethod
    def get_status_by_flow(cls):
        queryset = cache.get("status_by_flow")
        if not queryset:
            queryset = {
                "top": cls.objects.filter(flow="top", status=True).exclude(name="Evoluiram"),
                "mid": cls.objects.filter(flow="mid", status=True).exclude(name="Evoluiram"),
                "end": cls.objects.filter(flow="end", status=True).exclude(name="Evoluiram")
            }
            cache.set("status_by_flow", queryset, timeout=None)
        return queryset
    
    @classmethod
    def get_all_status(cls):
        queryset = cache.get("all_status")
        if not queryset:
            queryset = cls.objects.filter(status=True).exclude(name="Evoluiram").order_by("flow")
            cache.set("all_status", queryset, timeout=None)
        
        return queryset
    
    @classmethod
    def get_evolve_status(cls):
        queryset = cache.get("evolve_status")
        if not queryset:
            queryset = {
                "top": cls.objects.filter(name='Evoluiram', flow='top').first(),
                "mid": cls.objects.filter(name='Evoluiram', flow='mid').first(),
                "end": cls.objects.filter(name='Evoluiram', flow='end').first()
            }
            cache.set("evolve_status", queryset, timeout=None)
        
        return queryset

    class Meta:
        verbose_name = 'Status'
        verbose_name_plural = 'Status'
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['name', 'flow', 'status']),
            models.Index(fields=['name', 'flow']),
            models.Index(fields=['name']),
            models.Index(fields=['flow']),
            models.Index(fields=['status']),
        ]

signals.post_save.connect(invalidate_conditions_cache, sender=Condition)

class Context(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    provider = models.CharField(max_length=255)
    status = models.CharField(max_length=1)
    condition = models.ForeignKey(Condition, null=True, blank=True, on_delete=models.CASCADE)
    top_condition = models.ForeignKey(Condition, null=True, blank=True, related_name='top_condition', on_delete=models.CASCADE)
    mid_condition = models.ForeignKey(Condition, null=True, blank=True, related_name='mid_condition', on_delete=models.CASCADE)
    end_condition = models.ForeignKey(Condition, null=True, blank=True, related_name='end_condition', on_delete=models.CASCADE)
    responsible = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE)
    interest_area = models.ForeignKey(InterestArea, null=True, blank=True, on_delete=models.CASCADE)
    source = models.CharField(max_length=255, null=True, blank=True)
    campaign = models.CharField(max_length=255, null=True, blank=True)
    name = models.CharField(max_length=255, null=True, blank=True)
    phone = models.CharField(max_length=255, null=True, blank=True, db_index=True)
    email = models.CharField(max_length=255, null=True, blank=True)
    selling_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    first_response = models.DateTimeField(null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)
    strategic_origin = models.CharField(
        max_length=16,
        choices=[
            ('unknown', 'Desconhecida'),
            ('meta', 'Meta'),
            ('imported', 'Importação'),
            ('manual', 'Cadastro manual'),
            ('netiv', 'NETIV'),
        ],
        default='unknown',
        editable=False,
    )
    acquisition_channel = models.CharField(
        max_length=20,
        choices=ACQUISITION_CHANNEL_CHOICES,
        default='',
        blank=True,
        editable=False,
        verbose_name='Canal de Aquisição',
    )
    strategic_transferred = models.BooleanField(default=False, editable=False)
    manual_distribution_protected = models.BooleanField(default=False, editable=False)
    assignment_revision = models.PositiveBigIntegerField(default=0, editable=False)
    assigned_at = models.DateTimeField(null=True, blank=True, editable=False)
    neighborhood = models.CharField(max_length=255, null=True, blank=True)
    city = models.CharField(max_length=255, null=True, blank=True)
    age = models.CharField(max_length=4, null=True, blank=True)
    type_income = models.CharField(max_length=255, null=True, blank=True)
    total_income = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    enterprise = models.CharField(max_length=255, null=True, blank=True)
    imported = models.BooleanField(default=False)
    doc_pend = models.CharField(max_length=10, null=True, blank=True)
    tipologia = models.CharField(max_length=10, null=True, blank=True)
    lazer = models.CharField(max_length=100, null=True, blank=True)
    irf = models.CharField(max_length=10, null=True, blank=True)
    target = models.CharField(max_length=100, null=True, blank=True)
    rating = models.CharField(max_length=100, null=True, blank=True, default="1")
    date_of_sale = models.DateTimeField(null=True, blank=True)
    
    # ========== NOVOS CAMPOS PARA DADOS DA VENDA ==========
    sale_broker_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="Nome do Corretor")
    sale_manager_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="Nome do Gerente")
    sale_square_meters = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, verbose_name="Metragem (m²)")
    sale_acquisition_channel = models.CharField(max_length=255, null=True, blank=True, verbose_name="Canal de Aquisição")
    sale_approved = models.BooleanField(default=False, verbose_name="Venda Aprovada")
    sale_approved_by = models.ForeignKey(User, null=True, blank=True, related_name='approved_sales', on_delete=models.SET_NULL, verbose_name="Aprovado por")
    sale_approved_date = models.DateTimeField(null=True, blank=True, verbose_name="Data de Aprovação")
    sale_commission_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name="Percentual de Comissão (%)")
    sale_commission_value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name="Commission Value")
    selected_commission_table = models.ForeignKey(
        'salesmanagement.EmpreendimentoCommissionTable',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='selected_sales',
        verbose_name='Tabela de Comissão Selecionada'
    )

    objects = ContextManager()

    @classmethod
    def from_db(cls, db, field_names, values, **kwargs):
        instance = super().from_db(db, field_names, values, **kwargs)
        tracked = {"company_id", "responsible_id", "assignment_revision"}
        if tracked.issubset(field_names):
            instance._loaded_assignment = (
                instance.company_id, instance.responsible_id,
                instance.assignment_revision,
            )
        return instance
    # =====================================================

    # ========== CAMPOS VENDA FIFTY E CLOSER ==========
    sale_is_fifty = models.BooleanField(default=False, verbose_name="Venda Fifty")
    sale_fifty_observation = models.TextField(null=True, blank=True, verbose_name="Observação Venda Fifty")
    sale_is_closer = models.BooleanField(default=False, verbose_name="Venda Closer")
    sale_closer_observation = models.TextField(null=True, blank=True, verbose_name="Observação Venda Closer")
    
    SALE_STATUS_CHOICES = [
        ('em_analise', 'ANÁLISE SUP.'),
        ('aprovada', 'APROVADA'),
        ('editar', 'EDITAR'),
        ('devolvida', 'DEVOLVIDA'),
        ('distrato', 'DISTRATO'),
        ('sicaq_futuro', 'SICAQ FUTURO'),
    ]
    
    sale_status = models.CharField(max_length=20, choices=SALE_STATUS_CHOICES, default='em_analise', null=True, blank=True, verbose_name="Status da Venda")
    
    sale_status_updated_by = models.ForeignKey('clients.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='sale_status_updated', verbose_name="Status atualizado por")
    
    sale_status_updated_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Data de alteração do status'
    )    
    
    # ========== CAMPOS DE RASTREAMENTO NETIV ==========
    netiv_conversation_id = models.BigIntegerField(
        null=True, 
        blank=True, 
        unique=True, 
        db_index=True,
        verbose_name="ID da Conversa no Netiv"
    )
    netiv_contact_id = models.BigIntegerField(
        null=True, 
        blank=True, 
        db_index=True,
        verbose_name="ID do Contato no Netiv"
    )
    do_not_redistribute = models.BooleanField(
        default=False, 
        db_index=True,
        verbose_name="Não Redistribuir (Proteção Netiv)"
    )
    # =====================================================    
    
    @property
    def get_TA(self):
        if self.first_response is not None:
            seconds = (self.first_response - self.created_date).total_seconds()
            hours = seconds / 3600;
            seconds %= 3600
            minutes = seconds / 60
            seconds = seconds % 60
            return str(int(hours)) + 'h ' + str(int(minutes)) + 'm '
        return "N/A"
    
    @property
    def leads_seconds(self):
        if self.first_response is not None:
            return int((self.first_response - self.created_date).total_seconds())
        return 0
    
    def getTA_redistribution(self, date_value):
        return int((date_value - self.created_date).total_seconds())
        
    @property
    def lead_campaign(self):
        if self.campaign:
            return self.campaign
        return "N/A"
    
    def __str__(self):
        return self.source

    def save(self, *args, **kwargs):
        sensitive_locked = kwargs.pop("_sensitive_locked", False)
        manual_ta_admission = kwargs.pop("_manual_ta_admission", False)
        if self.pk and not self._state.adding and not sensitive_locked:
            condition_ids = [
                pk for pk in (self.condition_id, self.end_condition_id) if pk
            ]
            from django.db.models.functions import Lower, Trim
            if condition_ids and Condition.objects.filter(pk__in=condition_ids).annotate(
                normalized_name=Lower(Trim("name")),
            ).filter(normalized_name="comprou").exists():
                from chats.automation_protection import protect_sensitive_write
                with protect_sensitive_write(self.pk, kwargs.get("using") or self._state.db or "default"):
                    return self.save(*args, _sensitive_locked=True, **kwargs)
        if self.phone:
            from chats.duplicate_lead import normalize_phone
            self.phone = normalize_phone(self.phone)
        if self._state.adding:
            self.acquisition_channel = classify_acquisition_channel(self)
        if self.pk and not self._state.adding:
            database = kwargs.get("using") or self._state.db or "default"
            stored = type(self)._base_manager.using(database).filter(
                pk=self.pk,
            ).values(
                "company_id", "responsible_id", "assignment_revision",
                "strategic_origin", "acquisition_channel",
                "strategic_transferred",
                "manual_distribution_protected",
            ).first()
            if stored:
                update_fields = kwargs.get("update_fields")
                writes_all_fields = update_fields is None
                current_assignment = (stored["company_id"], stored["responsible_id"])
                proposed_assignment = (self.company_id, self.responsible_id)
                assignment_changes = current_assignment != proposed_assignment
                loaded_assignment = getattr(self, "_loaded_assignment", None)
                if (
                    writes_all_fields
                    and loaded_assignment is not None
                    and loaded_assignment[:2] != current_assignment
                ):
                    raise ValidationError("A carteira do lead mudou; recarregue antes de salvar.")
                if assignment_changes:
                    if loaded_assignment is None or loaded_assignment != (
                        stored["company_id"], stored["responsible_id"],
                        stored["assignment_revision"],
                    ):
                        raise ValidationError("A carteira do lead mudou; recarregue antes de salvar.")
                    self.assignment_revision = stored["assignment_revision"] + 1
                    self.assigned_at = timezone.now()
                    self.strategic_transferred = True
                    if update_fields is not None:
                        kwargs["update_fields"] = set(update_fields) | {
                            "assignment_revision", "assigned_at",
                            "strategic_transferred",
                        }
                if "strategic_origin" in self.get_deferred_fields():
                    self.strategic_origin = stored["strategic_origin"]
                elif self.strategic_origin != stored["strategic_origin"]:
                    raise ValidationError("A origem estratégica é imutável.")
                if "acquisition_channel" in self.get_deferred_fields():
                    self.acquisition_channel = stored["acquisition_channel"]
                elif self.acquisition_channel != stored["acquisition_channel"]:
                    raise ValidationError("O canal de aquisição é imutável.")
                if stored["strategic_transferred"] and not self.strategic_transferred:
                    raise ValidationError("A proteção de transferência não pode ser removida.")
                if (
                    stored["manual_distribution_protected"]
                    and not self.manual_distribution_protected
                    and not (
                        manual_ta_admission and assignment_changes
                        and self.responsible_id is not None
                    )
                ):
                    raise ValidationError("A proteção manual não pode ser removida.")
                if update_fields is not None and not assignment_changes:
                    update_fields = set(update_fields)
                    if "strategic_transferred" in update_fields:
                        self.strategic_transferred = (
                            stored["strategic_transferred"]
                            or self.strategic_transferred
                        )
                    if "manual_distribution_protected" in update_fields and not manual_ta_admission:
                        self.manual_distribution_protected = (
                            stored["manual_distribution_protected"]
                            or self.manual_distribution_protected
                        )
                    kwargs["update_fields"] = update_fields
        super(Context, self).save(*args, **kwargs)
        self._loaded_assignment = (
            self.company_id, self.responsible_id, self.assignment_revision,
        )

    class Meta:
        verbose_name = 'Contexto'
        verbose_name_plural = 'Contextos'
        ordering = ('status', '-created_date')
        indexes = [
            models.Index(fields=['central', 'company', 'responsible']),
            models.Index(fields=['central', 'responsible']),
            models.Index(fields=['company', 'responsible']),
            models.Index(fields=['central', 'company']),
            models.Index(fields=['central']),
            models.Index(fields=['company']),
            models.Index(fields=['responsible']),
            models.Index(fields=['netiv_conversation_id']),
            models.Index(fields=['netiv_contact_id']),
            models.Index(fields=['do_not_redistribute'])
        ]

class Message(models.Model):
    content = models.TextField()
    internal = models.BooleanField(blank=True, default=False)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE)
    context = models.ForeignKey(Context, on_delete=models.CASCADE)
    message_type = models.CharField(max_length=255, null=True, blank=True, default="string")
    media = models.CharField(max_length=255, null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return self.content

    def save(self, *args, **kwargs):
        if self.context_id and (
            self.media or self.message_type in {
                "media", "image", "video", "audio", "document", "file",
            }
        ):
            from chats.automation_protection import protect_sensitive_write
            with protect_sensitive_write(self.context_id, kwargs.get("using") or self._state.db or "default"):
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)


    @classmethod
    def get_message_by_lead(cls, lead):
        # Sem cache: a leitura do cache já era descartada (sempre consultava o
        # banco), mas o cache.set gravava todas as mensagens no Redis sem
        # expiração a cada chat aberto, com chave pelo NOME do lead
        # (str(lead)) — lead sem nome derrubava o chat com 500 e as chaves
        # nunca eram invalidadas (o signal apaga por pk).
        return cls.objects.filter(context=lead).order_by('created_date')
    
    class Meta:
        verbose_name = 'Mensagem'
        verbose_name_plural = 'Mensagens'
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['context'])
        ]

class ScheduleOutcome(models.TextChoices):
    UNKNOWN = 'unknown', 'Não determinado'
    PENDING = 'pending', 'Pendente'
    COMPLETED = 'completed', 'Realizado'
    CANCELLED = 'cancelled', 'Cancelado'
    NO_SHOW = 'no_show', 'Não aconteceu'


class LeadScheduleQuerySet(models.QuerySet):
    def active(self):
        return self.filter(archived_at__isnull=True)

    def historical(self):
        return self.filter(archived_at__isnull=False)


class LeadSchedule(models.Model):
    central = models.ForeignKey(Central, null=True, blank=True, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    lead = models.ForeignKey(Context, on_delete=models.CASCADE)
    schedule_type = models.CharField(max_length=255, null=True, blank=True)
    finished = models.BooleanField(default=0)
    outcome = models.CharField(
        max_length=16,
        choices=ScheduleOutcome.choices,
        default=ScheduleOutcome.UNKNOWN,
    )
    completion_recorded_at = models.DateTimeField(null=True, blank=True)
    creator_user_id = models.PositiveBigIntegerField(null=True, blank=True)
    creator_name = models.CharField(max_length=255, blank=True)
    creator_central_id = models.PositiveBigIntegerField(null=True, blank=True)
    creator_company_id = models.PositiveBigIntegerField(null=True, blank=True)
    creator_is_operator = models.BooleanField(null=True, blank=True)
    creator_source = models.CharField(max_length=32, blank=True)
    creator_confidence = models.CharField(max_length=16, default='unknown')
    publish_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True, editable=False)
    previous_schedule = models.OneToOneField(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='next_schedule',
        editable=False,
    )
    ticket_snapshot = models.JSONField(null=True, blank=True, editable=False)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    objects = LeadScheduleQuerySet.as_manager()

    @property
    def is_history(self):
        return self.archived_at is not None

    def __str__(self):
        return self.lead.name
    
    def save(self, *args, **kwargs):
        if not self.schedule_type:
            self.schedule_type = "common"
        super(LeadSchedule, self).save(*args, **kwargs)
    
    @classmethod
    def get_schedule_by_lead(cls, lead):
        schedule = cache.get(f"schedule.lead.{str(lead.pk)}")
        if not schedule:
            schedule = cls.objects.active().filter(lead=lead, schedule_type="common").first()
            if schedule:
                cache.add(f"schedule.lead.{str(lead.pk)}", schedule, timeout=None) 
        return schedule
        
    @classmethod
    def get_schedule_by_id(cls, pk):
        schedule = cache.get(f"schedule.{str(pk)}")
        if not schedule:
            schedule = LeadSchedule.objects.active().filter(pk=pk).first()
            if schedule:
                cache.set(f"schedule.{str(pk)}", schedule, timeout=None)  
        return schedule

    class Meta:
        verbose_name = 'Agendamento'
        verbose_name_plural = 'Agendamentos'
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['central', 'company', 'lead']),
            models.Index(fields=['central', 'company']),
            models.Index(fields=['central']),
            models.Index(fields=['company']),
            models.Index(fields=['lead']),
            models.Index(
                fields=['lead', 'schedule_type', 'archived_at'],
                name='schedule_active_lookup_idx',
            ),
        ]

signals.post_save.connect(invalidate_schedule_cache, sender=LeadSchedule)
signals.post_delete.connect(invalidate_schedule_cache, sender=LeadSchedule)


class VisitBookingEvent(models.Model):
    lead_id = models.PositiveBigIntegerField(db_index=True)
    schedule_id = models.PositiveBigIntegerField(null=True, blank=True)
    central_id = models.PositiveBigIntegerField()
    company_id = models.PositiveBigIntegerField(null=True, blank=True)
    company_name = models.CharField(max_length=255, blank=True)
    actor_user_id = models.PositiveBigIntegerField(null=True, blank=True)
    actor_name = models.CharField(max_length=255, blank=True)
    responsible_user_id = models.PositiveBigIntegerField(null=True, blank=True)
    responsible_name = models.CharField(max_length=255, blank=True)
    credited_user_id = models.PositiveBigIntegerField(null=True, blank=True)
    credited_name = models.CharField(max_length=255, blank=True)
    source = models.CharField(max_length=32)
    kind = models.CharField(max_length=24)
    reason = models.CharField(max_length=48)
    scheduled_before = models.DateTimeField(null=True, blank=True)
    scheduled_after = models.DateTimeField(null=True, blank=True)
    affects_credit = models.BooleanField(default=False)
    reactivation = models.BooleanField(default=False)
    operation_id = models.UUIDField(null=True, blank=True)
    payload_hash = models.CharField(max_length=64, blank=True)
    resulting_revision = models.PositiveBigIntegerField(default=0)
    schema_version = models.PositiveSmallIntegerField(default=2)
    schedule_created = models.BooleanField(null=True, blank=True)
    outcome_before = models.CharField(max_length=16, blank=True)
    outcome_after = models.CharField(max_length=16, blank=True)
    snapshot_before = models.JSONField(null=True, blank=True)
    snapshot_after = models.JSONField(null=True, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-recorded_at', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['central_id', 'source', 'operation_id'],
                name='visit_operation_unique',
            ),
        ]
        indexes = [
            models.Index(
                fields=['central_id', 'lead_id', 'recorded_at'],
                name='visit_event_scope_idx',
            ),
        ]


class VisitBookingCredit(models.Model):
    lead_id = models.PositiveBigIntegerField(unique=True)
    central_id = models.PositiveBigIntegerField()
    revision = models.PositiveBigIntegerField(default=0)
    has_legacy = models.BooleanField(default=False)
    current_event = models.ForeignKey(
        VisitBookingEvent,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='current_credits',
    )
    merged_into_lead_id = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=['central_id', 'merged_into_lead_id'],
                name='visit_credit_scope_idx',
            ),
        ]


class ImportantDate(models.Model):
    central = models.ForeignKey(Central, null=True, blank=True, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    name = models.CharField(max_length=255, null=True, blank=True)
    date_type = models.CharField(max_length=255, null=True, blank=True)
    publish_at = models.DateTimeField(null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name
    
    @classmethod
    def get_important_dates(cls):
        dates = cache.get("importantDates")
        if not dates:
            dates = cls.objects.all()
            if dates:
                cache.add("importantDates", dates, timeout=None) 
        return dates

    class Meta:
        verbose_name = 'Data Importante'
        verbose_name_plural = 'Datas Importantes'
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['central', 'company']),
            models.Index(fields=['central']),
            models.Index(fields=['company'])
        ]

# signals.post_save.connect(invalidate_schedule_cache, sender=LeadSchedule)

class ContextHistory(models.Model):
    lead = models.ForeignKey(Context, on_delete=models.CASCADE)
    field = models.CharField(max_length=255, null=True, blank=True)
    change = models.TextField(null=True, blank=True)
    responsible = models.CharField(max_length=255, null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.lead.name if self.lead.name else self.change
    
    @classmethod
    def get_historyes_by_chat_id(cls, pk):
        # if not data:
        data = ContextHistory.objects.filter(lead=pk).order_by('-created_date')
            # if data:
        cache.set(f"chat.history.{str(pk)}", data, timeout=None)
        return data

    class Meta:
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['lead'])
        ]

signals.post_save.connect(invalidate_history_cache, sender=ContextHistory)


class CampaignFilterOption(models.Model):
    central = models.ForeignKey(
        Central, on_delete=models.CASCADE,
        related_name='campaign_filter_options',
    )
    label = models.CharField('Nome no filtro', max_length=60)
    any_terms = models.CharField(
        'Contém qualquer um destes termos', max_length=255,
        help_text='Separe por vírgula. Ex.: panflet, folheto',
    )
    required_terms = models.CharField(
        'E também contém todos estes termos', max_length=255, blank=True,
        help_text='Opcional. Separe por vírgula. Ex.: rua',
    )
    order = models.PositiveSmallIntegerField('Ordem', default=0)
    active = models.BooleanField('Ativo', default=True)

    class Meta:
        verbose_name = 'Opção de campanha do relatório'
        verbose_name_plural = 'Opções de campanha do relatório'
        ordering = ['order', 'label', 'pk']
        constraints = [
            models.UniqueConstraint(
                fields=['central', 'label'],
                name='unique_campaign_filter_option_label',
            ),
        ]

    def __str__(self):
        return self.label

    @property
    def filter_value(self):
        return f'campanha_{self.pk}'

    @staticmethod
    def split_terms(raw):
        return [term.strip() for term in (raw or '').split(',') if term.strip()]

    def clean(self):
        if not self.split_terms(self.any_terms):
            raise ValidationError({'any_terms': 'Informe pelo menos um termo.'})

    def filter_q(self, prefix=''):
        lookup = f'{prefix}campaign__icontains'
        query = Q(pk__in=[])
        for term in self.split_terms(self.any_terms):
            query |= Q(**{lookup: term})
        for term in self.split_terms(self.required_terms):
            query &= Q(**{lookup: term})
        return query
