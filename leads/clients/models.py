# -*- coding: utf-8 -*-

from __future__ import unicode_literals

import uuid
import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import models
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db.models import signals
from django.utils.functional import cached_property
from django.utils import timezone
from leads import settings
from django.contrib.auth.models import User as DjangoUser


US_TIME_ZONES = (
    ('America/New_York', 'Eastern Time'),
    ('America/Chicago', 'Central Time'),
    ('America/Denver', 'Mountain Time'),
    ('America/Phoenix', 'Arizona (no daylight saving time)'),
    ('America/Los_Angeles', 'Pacific Time'),
    ('America/Anchorage', 'Alaska Time'),
    ('America/Adak', 'Aleutian Time'),
    ('Pacific/Honolulu', 'Hawaii Time'),
    ('America/Puerto_Rico', 'Puerto Rico Time'),
    ('Pacific/Guam', 'Guam Time'),
    ('Pacific/Pago_Pago', 'American Samoa Time'),
)


def validate_time_zone(value):
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, TypeError):
        raise ValidationError('Selecione um fuso horário IANA válido.')


def after_save_user(sender, instance, **kwargs):
    user = sender.objects.get(username=instance.username)
    if len(instance.password)<50:
        user.set_password(instance.password)
        user.save()
    cache.delete(f"user.{user.pk}")
    cache.delete(f"user.role.{user.pk}")

def invalidate_central_companies(sender, instance, **kwargs):
    cache.delete(f"central.companies.list.{instance.central.pk}")


class ModulePermission(models.Model):
    name = models.CharField(max_length=255)
    key = models.CharField(max_length=255)
    description = models.TextField(null=True, blank=True)

    def __str__(self):
        return self.key

    class Meta:
        verbose_name = 'Modulo de permissão'
        verbose_name_plural = 'Modulos de permisões'
        ordering = ['name']
        indexes = [
            models.Index(fields=['key'])
        ]

class Central(models.Model):
    TYPE = (
        ('b2b', 'B2B'),
        ('b2c', 'B2C'),
        ('custom', 'CUSTOM')
    )

    name = models.CharField(max_length=255)
    active = models.BooleanField(default=1)
    duplicate_lead_filter_enabled = models.BooleanField(
        default=True,
        verbose_name="Ativar filtro de duplicidade de leads",
        help_text=(
            "Bloqueia telefone ou e-mail repetido na mesma equipe, entre "
            "leads ativos dentro da janela configurada. Meta Ads e CSV "
            "Facebook são sempre liberados."
        ),
    )
    netiv_reject_invalid_name_enabled = models.BooleanField(
        default=False,
        verbose_name="Descartar entradas NETIV sem nome válido",
        help_text=(
            "Ignora entradas NETIV cujo nome esteja vazio ou contenha "
            "somente números e formatação de telefone. Não cria nem "
            "atualiza o lead. Não afeta outros canais."
        ),
    )
    conditions = models.TextField(null=True, blank=True)
    on_duty = models.BooleanField(default=0)
    type = models.CharField(max_length=255, choices=TYPE, default='', null=True, blank=True)
    logo = models.CharField(max_length=255, null=True, blank=True)
    campaign_on_duty = models.BooleanField(default=0)
    landingpages_on_duty = models.BooleanField(default=0)
    max_user = models.IntegerField(default=1)
    modules = models.ManyToManyField(ModulePermission, blank=True)
    can_delete_lead = models.BooleanField(default=0)
    can_export_reports = models.BooleanField(default=1)
    schedule_report_refresh_enabled = models.BooleanField(
        default=False, verbose_name='Atualizar relatório de agendamentos automaticamente',
    )
    schedule_report_refresh_seconds = models.PositiveIntegerField(
        default=60,
        validators=[MinValueValidator(5), MaxValueValidator(86400)],
        verbose_name='Intervalo de atualização (segundos)',
        help_text='Use 5 a 86400 segundos. Exemplos: 60 = 1 minuto; '
                  '3600 = 1 hora; 86400 = 24 horas.',
    )
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)
    default_netiv_company = models.ForeignKey(
        'Company', null=True, blank=True, on_delete=models.SET_NULL,
        related_name="central_default_netiv",
        verbose_name="Equipe padrão para leads NETIV sem mapeamento",
        help_text="Leads do NETIV cujo empreendimento não está vinculado a nenhuma equipe cairão nesta equipe"
    )

    def __str__(self):
        return self.name
    
    @property
    def total_user_central(self):
        return User.objects.exclude(groups__name__in=["credito", "contrato", "centrais"]).filter(central=self).count()

    @classmethod
    def getCompaniesFromCentral(cls, central):
        # companies = cache.get(f"central.companies.list.{central.pk}")
        # if not companies:
        companies = Company.objects.filter(central=central, active=True).order_by('name')
        cache.set(f"central.companies.list.{central.pk}", companies, timeout=None)

        return companies
    
    @property
    def get_modules(self):
        modules = ""
        for m in self.modules.all():
            modules += m.key + ","
        return modules

    @classmethod
    def get_proxia(cls):
        companie = cache.get("central.companies.proxia")
        if not companie:
            companie = Central.objects.get(name="PROXIA 2.0")
            cache.set("central.companies.proxia", companie, timeout=None)
        
        return companie

    @property
    def is_proxia_central(self):
        if self.name == "PROXIA 2.0":
            return True
        return False

    class Meta:
        verbose_name = 'Central'
        verbose_name_plural = 'Centrais'
        ordering = ['name']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    schedule_report_refresh_seconds__gte=5,
                    schedule_report_refresh_seconds__lte=86400,
                ),
                name='central_schedule_report_refresh_range',
            ),
        ]

class Company(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    time_zone = models.CharField(
        max_length=64,
        choices=US_TIME_ZONES,
        default='America/New_York',
        validators=[validate_time_zone],
        verbose_name='Fuso horário da equipe',
        help_text='Usado para exibir e interpretar horários locais da equipe.',
    )
    active = models.BooleanField(default=0)
    on_duty = models.BooleanField(default=0)
    campaign_on_duty = models.BooleanField(default=0)
    landingpages_on_duty = models.BooleanField(default=0)
    whatsapp_on_duty = models.BooleanField(default=0)
    manual_roulette_enabled = models.BooleanField(
        default=False,
        verbose_name='Ativar Roleta Manual',
        help_text='Habilita a distribuição por prioridades para esta carteira.'
    )
    redistribution = models.IntegerField(null=True, blank=True)
    redistribution_version = models.PositiveBigIntegerField(default=0, editable=False)
    redistribution_activated_at = models.DateTimeField(
        null=True, blank=True, editable=False,
        verbose_name="TA ativado em",
    )
    max_user = models.IntegerField(default=1)
    max_date_plan = models.DateTimeField(null=True, blank=True)
    beta = models.BooleanField(default=0)
    is_subscriber = models.BooleanField(default=1)
    can_use_facebook = models.BooleanField(default=1)
    can_delete_lead = models.BooleanField(default=0)
    can_export_reports = models.BooleanField(default=1)
    can_transfer_leads = models.BooleanField(default=1)
    can_see_lead_history = models.BooleanField(default=0)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        ta_configuration = kwargs.pop("_ta_configuration", False)
        if self.pk and not self._state.adding and not ta_configuration:
            update_fields = kwargs.get("update_fields")
            if update_fields is None:
                # Unrelated full saves must not overwrite the activation cutoff.
                kwargs["update_fields"] = [
                    field.name for field in self._meta.concrete_fields
                    if not field.primary_key and not field.generated
                    and field.name not in {
                        "redistribution", "redistribution_activated_at", "redistribution_version",
                    }
                    and field.attname not in self.get_deferred_fields()
                ]
            elif "redistribution_activated_at" in update_fields:
                raise ValidationError("A ativacao do TA exige o servico de configuracao.")
        return super().save(*args, **kwargs)

    @property
    def total_user_company(self):
        return User.objects.filter(company=self).count()

    class Meta:
        verbose_name = 'Empresa'
        verbose_name_plural = 'Empresas'
        ordering = ['name']
        indexes = [
            models.Index(fields=['central']),
            models.Index(fields=['name'])
        ]

signals.post_save.connect(invalidate_central_companies, sender=Company)

class User(DjangoUser):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    phone = models.CharField(max_length=20, blank=True, null=True)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    on_duty = models.BooleanField(default=False)
    whatsapp_on_duty = models.BooleanField(default=False)
    tester = models.BooleanField(default=False)
    workspace = models.CharField(max_length=20, blank=True, null=True)
    can_receive_phonecall = models.BooleanField(default=False)
    activate_token = models.CharField(max_length=255, null=True, blank=True)
    recover_token = models.CharField(max_length=255, null=True, blank=True)
    netiv_broker_id = models.IntegerField(
        null=True, blank=True,
        verbose_name="ID do Corretor no Netiv",
        help_text="Preencher com o ID do corretor na tabela corretores do Netiv"
    )
    full_name = models.CharField("Nome Completo", max_length=150, blank=True, null=True)
    
    @classmethod
    def get_team_operators(self):
        return get_user_model().objects.filter(
            company=self.company,
            groups__name='operadores',
            is_active=True
        )
        
    @classmethod
    def getUser_by_id(cls, pk):
        user = cache.get(f"user.{pk}")
        if not user:
            user = User.objects.select_related("central", "company").get(pk=pk)
            cache.set(f"user.{pk}", user, timeout=None)

        return user

    @classmethod
    def getUsers_by_companie(cls, user):
        # users = cache.get(f"users.companie.{user.company.pk}")
        # if not users:
        users = cls.objects.exclude(pk=user.pk).filter(company=user.company, groups__name='operadores', is_active=True).order_by('first_name')
            # if users:
            #     cache.set(f"users.companie.{user.company.pk}", users, timeout=None)
        return users
    
    @property
    def role(self):
        role = cache.get(f"user.role.{self.pk}")
        if not role:
            group_names = {group.name for group in self.groups.all()}
            if 'recepcionistas' in group_names:
                role = "recepcionistas"
            elif 'centrais' in group_names:
                role = "centrais"
            elif 'clientes' in group_names:
                role = "clientes"
            elif 'credito' in group_names:
                role = "credito"
            elif 'contrato' in group_names:
                role = "contrato"
            elif 'vendas' in group_names:
                role = "vendas"
            else:
                role = "operadores"
            cache.set(f"user.role.{self.pk}", role, timeout=None)
        return role

    @property
    def is_central(self):
        if 'centrais' in [g.name for g in self.groups.all()]:
            return True
        return False
    
    @property
    def is_client(self):
        if 'clientes' in [g.name for g in self.groups.all()]:
            return True
        return False
    
    @property
    def is_proxia_user(self):
        if self.central.name == "PROXIA 2.0":
            return True
        return False

    @property
    def get_role(self):
        group_names = {group.name for group in self.groups.all()}
        if 'recepcionistas' in group_names:
            return "recepcionistas"
        if 'centrais' in group_names:
            return "centrais"
        elif 'clientes' in group_names:
            return "clientes"
        elif 'credito' in group_names:
            return "credito"
        return "operadores"

    def last_seen(self):
        # self.username, não self.user.username: self.user é o acessor reverso
        # da herança multi-tabela (auth_user -> clients_user) e fazia 1 query
        # por chamada só para devolver este mesmo usuário.
        return cache.get('seen_%s' % self.username)

    
    def online(self):
        if self.last_seen():
            now = timezone.now()
            if now > self.last_seen() + datetime.timedelta(seconds=settings.USER_ONLINE_TIMEOUT):
                return False
            else:
                return True
        else:
            return False 


    def __str__(self):
        return self.first_name
    
    def save(self, *args, **kwargs):
        if self.phone:
            self.phone = self.phone.replace("(", "").replace(")", "").replace("-", "").replace(".", "").replace(" ", "").strip()
        super(User, self).save(*args, **kwargs)

    class Meta:
        verbose_name = 'Usuario'
        verbose_name_plural = 'Usuarios'
        ordering = ['-date_joined']
        permissions = [
            ("can_view_sale_data", "Pode visualizar dados de vendas"),
            ("can_edit_sale_managers", "Pode editar gestores de vendas"),
            ("can_approve_sales", "Pode aprovar vendas"),
            ("can_use_restricted_status", "Alterar status DEVOLVIDO e EDITAR"),
        ]
        indexes = [
            models.Index(fields=['central', 'company']),
            models.Index(fields=['central']),
            models.Index(fields=['company']),
        ]

signals.post_save.connect(after_save_user, sender=User)

class AutomaticDistributionCompany(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ManyToManyField(Company)

    def __str__(self):
        return self.central.name

    class Meta:
        verbose_name = 'Distribuicao Automatica - Empresa'
        verbose_name_plural = 'Distribuicao Automatica - Empresas'
        ordering = ['central']
        indexes = [
            models.Index(fields=['central'])
        ]

class AutomaticDistributionUser(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    users = models.ManyToManyField(User)

    def __str__(self):
        return self.central.name

    class Meta:
        verbose_name = 'Distribuicao Automatica - Usuario'
        verbose_name_plural = 'Distribuicao Automatica - Usuarios'
        ordering = ['central']
        indexes = [
            models.Index(fields=['central', 'company']),
            models.Index(fields=['central']),
            models.Index(fields=['company']),
        ]

class TermsAndConditionsAccept(models.Model):
    ip = models.CharField(max_length=255)
    browser = models.TextField(null=True, blank=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.user.first_name

    @classmethod
    def checkUser_accept(cls, user):
        check = cache.get(f"user.accept_terms.{user.pk}")
        if not check:
            check = TermsAndConditionsAccept.objects.filter(user=user).first()
            if check:
                cache.set(f"user.accept_terms.{user.pk}", check, timeout=None)
        return check

    class Meta:
        verbose_name = 'Termos e Condições - Aceite'
        verbose_name_plural = 'Termos e Condições - Aceite'
        indexes = [
            models.Index(fields=['user'])
        ]

class WorkspaceHistory(models.Model):
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    workspace = models.CharField(max_length=20)
    created_date = models.DateField(auto_now_add=False)
    
    def __str__(self):
        return f"{self.user.first_name} - {self.workspace}"

    class Meta:
        verbose_name = 'Local de Trabalho - Histórico'
        verbose_name_plural = 'Local de Trabalho - Histórico'
        indexes = [
            models.Index(fields=['central', 'company', 'user']),
            models.Index(fields=['central', 'company']),
            models.Index(fields=['central']),
            models.Index(fields=['company']),
            models.Index(fields=['user'])
        ]


class NetivEnterprise(models.Model):
    """
    Espelho de um empreendimento cadastrado no NETIV (Ana IA).
    A task 'sync_netiv_enterprises_task' roda às 23:50 e preenche esta tabela
    automaticamente via GET /api/service/enterprises.
    O admin entra no Django Admin e vincula cada empreendimento a uma Company.
    """
    central = models.ForeignKey(Central, on_delete=models.CASCADE)
    netiv_id = models.IntegerField(
        unique=True, db_index=True,
        verbose_name="ID no Netiv",
        help_text="Preenchido automaticamente pelo sync."
    )
    name = models.CharField(max_length=255, verbose_name="Nome do Empreendimento")
    slug = models.CharField(max_length=255, blank=True, null=True)
    status = models.CharField(max_length=50, default="ativo")
    tipo = models.CharField(
        max_length=50, blank=True, null=True,
        verbose_name="Tipo (LOTEAMENTO, APARTAMENTO, MCMV)"
    )
    city = models.CharField(max_length=255, blank=True, null=True)
    state_uf = models.CharField(max_length=2, blank=True, null=True)

    # ★ CAMPO MAIS IMPORTANTE — o admin configura via dropdown
    company = models.ForeignKey(
        Company, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="netiv_enterprises",
        verbose_name="Equipe que recebe leads deste empreendimento",
        help_text="Selecione a equipe. Se ficar vazio, usa fallback ou descarta."
    )

    auto_mapped = models.BooleanField(
        default=False,
        verbose_name="Mapeado automaticamente",
        help_text="Indica se a equipe foi atribuída via fuzzy match automático. Admin pode sobrescrever manualmente."
    )

    synced_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        mapped = f" → {self.company.name}" if self.company else " (não mapeado)"
        return f"{self.name}{mapped}"

    class Meta:
        verbose_name = 'Empreendimento Netiv'
        verbose_name_plural = 'Empreendimentos Netiv'
        ordering = ['name']
