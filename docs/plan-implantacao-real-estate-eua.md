# Plano de implantação — PROXIA para Real Estate nos EUA

Última revisão: **28/nov/2026**  
Formato: **aulas curtas, uma entrega por vez**  
Estado: **primeira fatia implementada no app `realestate`; localização, integrações externas e migração de legado seguem pendentes**

---

## Como usar este guia

Faça **uma aula por sessão**. Cada aula tem um resultado concreto e um critério de conclusão. Pare quando chegar ao critério; não abra a aula seguinte antes disso.

1. Leia o objetivo e a seção **O que o código já tem**.
2. Faça apenas as alterações listadas naquela aula.
3. Cole cada bloco no caminho indicado; o texto diz quando criar ou substituir o arquivo.
4. Rode os comandos da aula e confira o resultado esperado.
5. Marque a caixa de conclusão e encerre a sessão.

> **Importante:** os blocos de código são uma primeira fatia implementável do novo domínio. Não cole todos de uma vez. As etapas de fuso horário, envio de mensagens e integrações externas têm dependências de dados, produto ou conformidade; este guia identifica quando ainda não é seguro colar uma alteração.

### Meu progresso

- [ ] Aula 0 — preparação segura (backup ainda pendente; migração aplicada foi aditiva)
- [x] Aula 1 — modelos de propriedades, Deal e follow-up
- [x] Aula 2 — transição e auditoria do pipeline
- [x] Aula 3 — ligação à interface e preservação dos cinco pilares
- [ ] Aula 4 — idioma, moeda, endereço e timezone
- [ ] Aula 5 — tarefas e comunicação
- [ ] Aula 6 — busca e matching
- [ ] Aula 7 — compliance
- [ ] Aula 8 — relatórios
- [ ] Aula 9 — copiloto de IA

### Atalhos das aulas

| Aula | Abra esta seção quando for implementar |
|---|---|
| 0 | [Preparar com segurança](#aula-0--preparar-uma-implantação-segura) |
| 1 | [Criar o novo domínio](#aula-1--criar-o-domínio-americano-sem-desmontar-o-proxia) |
| 2 | [Pipeline e auditoria](#aula-2--tornar-o-pipeline-americano-seguro-e-auditável) |
| 3 | [Manter os cinco pilares](#aula-3--preservar-os-cinco-pilares-no-produto) |
| 4 | [Localização e timezone](#aula-4--localização-dos-eua-sem-quebrar-datas-existentes) |
| 5 | [Follow-up e consentimento](#aula-5--follow-up-consentimento-e-mensagens) |
| 6 | [Matching de propriedades](#aula-6--propriedade-comprador-e-matching) |
| 7 | [Compliance](#aula-7--compliance-dentro-dos-fluxos-existentes) |
| 8 | [Métricas](#aula-8--métricas-que-ajudam-uma-equipe-pequena) |
| 9 | [Copiloto de IA](#aula-9--copiloto-de-ia-por-último) |

**Como está agora:** a primeira fatia já foi implementada e testada. Use este guia para entender a arquitetura e planejar as próximas aulas; a Aula 0 continua como requisito antes de qualquer mudança destrutiva de dados.

**Atualização de implementação (28/nov/2026):** as Aulas 1–3 têm uma primeira entrega funcional em `leads/realestate/`: imóveis, criação de oportunidade a partir de lead, pipeline com histórico, tarefas internas, tela `/real-estate/` e escopo por central/equipe. A migração inicial aditiva está aplicada no banco do `docker-compose.proxia.yml`. A captura/distribuição de leads, agenda existente, empreendimentos e equipes foram mantidos. O backup preventivo da Aula 0 fica pendente antes de futuras alterações destrutivas. As Aulas 4–9 ainda não estão concluídas; matching está disponível como serviço interno, e consentimento ainda não autoriza nenhum envio.

## Resumo da implantação

**Manter:** captura e distribuição de leads, agenda de visitas, histórico/follow-up, cadastro de empreendimentos e gestão de equipes.  
**Acrescentar:** propriedades/listings, pipeline de transação americano, tarefas de follow-up, preferências de compradores, consentimento de comunicação e relatórios adequados ao mercado dos EUA.  
**Retirar em etapas:** regras, campos e integrações específicos do Brasil, conforme o [ADR-009](decisions/009-mercado-imobiliario-americano.md) e o [ADR-010](decisions/010-remocao-legado-brasileiro.md).

```mermaid
flowchart LR
  A[Captura de lead] --> B[Contato e distribuição]
  B --> C[Agenda e follow-up]
  C --> D[Perfil do comprador ou vendedor]
  D --> E[Propriedade ou empreendimento]
  E --> F[Visita e oferta]
  F --> G[Contrato e escrow]
  G --> H[Closing]
  B --> T[Equipe e permissões]
  C --> T
  E --> T
```

## Decisões de produto usadas neste plano

Estas escolhas evitam construir dois CRMs incompatíveis:

- O primeiro público é **agente/corretor e equipe pequena**. O MVP não depende de acesso a MLS.
- Uma oportunidade pode ser de comprador ou vendedor. Uma propriedade pode ser uma revenda ou pertencer a um empreendimento/construtora.
- `Empreendimento` continua existindo como conceito do produto. Para revenda, o imóvel pode existir sem empreendimento. Para construtora, comunidades, lotes e plantas continuam organizáveis.
- O fluxo de oferta/closing é novo e separado dos modelos brasileiros de reserva/proposta/contrato. Não reaproveitar seus campos financeiros por semelhança de nome.
- Não copiar código dos repositórios de benchmark. InsulaCRM é referência de comportamento; suas licenças e arquitetura não determinam a arquitetura do PROXIA.

## O que o código já tem

| Capacidade atual | Onde está | Decisão |
|---|---|---|
| Conta, Central, Company, usuário e grupos | `leads/clients/models.py` | Manter como base; mapear nomes e permissões para brokerage/equipes. |
| Lead, conversa, origem e histórico | `leads/chats/models.py`, `leads/chats/acquisition.py` | Manter; adicionar fontes americanas por migração controlada. |
| Distribuição, roleta, TA, locks e auditoria | `leads/distributions/` | Manter o motor; revisar agenda/fuso e rótulos de papéis. |
| Agenda versionada de visitas | `leads/chats/models.py` (`LeadSchedule`) e `leads/chats/visit_booking.py` | Manter; não usar esse modelo como tarefa genérica ou transação. |
| Empreendimento, bloco, unidade, reserva, proposta e contrato | `leads/salesmanagement/models.py` | Manter o inventário de empreendimento; substituir os fluxos brasileiros separadamente. |
| Configuração regional | `leads/leads/settings.py` | Hoje `pt-BR`, `Etc/GMT+3`, `USE_TZ=False`; migrar com plano próprio, não com troca de três linhas. |

O projeto é um monólito Django. Siga [Padrões de arquitetura](architecture/patterns.md): modelos e regras no app de domínio; views e APIs validam e chamam serviços; escopo por Central/Company no servidor.

---

# Aula 0 — Preparar uma implantação segura

**Objetivo:** garantir que a implementação comece sem apagar ou misturar trabalho existente.

### Antes de editar

1. Abra o repositório `PROXIA` e veja `git status`.
2. Preserve todas as alterações locais já existentes. **Não use** `git reset`, `git checkout .`, `git clean` ou restauração em massa para “limpar” o repositório.
3. Faça um backup do banco de desenvolvimento conforme `docs/architecture/development-database.md`.
4. Trabalhe somente com `docker-compose.proxia.yml`.
5. Não habilite chamadas externas no ambiente local: o Compose PROXIA bloqueia a saída de rede por desenho.

```bash
cd /home/sp3ctre/projetos/PROXIA
git status --short
docker compose -f docker-compose.proxia.yml up --build -d
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py check
```

**Concluída quando:** o status foi lido, o backup existe e o `check` termina sem erro. Nenhum arquivo da aplicação foi alterado nesta aula.

---

# Aula 1 — Criar o domínio americano sem desmontar o PROXIA

**Objetivo:** colocar propriedades, oportunidades e tarefas em um app separado. Assim, o legado pode ser removido sem perder leads, agenda, equipes ou empreendimentos.

### 1.1 Criar o app

Na raiz de `PROXIA`, execute:

```bash
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py startapp realestate leads/realestate
```

Confirme que existem `leads/realestate/apps.py` e `leads/realestate/models.py`.

### 1.2 Registrar o app

Em `leads/leads/settings.py`, dentro da lista `INSTALLED_APPS`, **adicione** após `'salesmanagement',`:

```python
    'realestate.apps.RealestateConfig',
```

Em `leads/realestate/apps.py`, substitua o conteúdo pelo bloco abaixo:

```python
from django.apps import AppConfig


class RealestateConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'realestate'
```

### 1.3 Modelos iniciais

Em `leads/realestate/models.py`, **substitua o arquivo recém-criado inteiro** por:

```python
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models


zip_code_validator = RegexValidator(
    regex=r'^\d{5}(-\d{4})?$',
    message='Use ZIP code no formato 12345 ou 12345-6789.',
)


class Property(models.Model):
    class PropertyType(models.TextChoices):
        SINGLE_FAMILY = 'single_family', 'Single-family'
        CONDO = 'condo', 'Condo'
        TOWNHOUSE = 'townhouse', 'Townhouse'
        MULTI_FAMILY = 'multi_family', 'Multi-family'
        LAND = 'land', 'Land'
        OTHER = 'other', 'Other'

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        ACTIVE = 'active', 'Active'
        UNDER_CONTRACT = 'under_contract', 'Under contract'
        CLOSED = 'closed', 'Closed'
        OFF_MARKET = 'off_market', 'Off market'

    central = models.ForeignKey(
        'clients.Central', on_delete=models.PROTECT, related_name='us_properties',
    )
    company = models.ForeignKey(
        'clients.Company', on_delete=models.PROTECT, related_name='us_properties',
    )
    # Opcional: conserva o vínculo com empreendimentos/construtoras.
    development = models.ForeignKey(
        'salesmanagement.Empreendimento',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='us_properties',
    )
    property_type = models.CharField(
        max_length=24, choices=PropertyType.choices, default=PropertyType.OTHER,
    )
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.DRAFT,
    )
    street_address = models.CharField(max_length=255)
    city = models.CharField(max_length=120)
    state = models.CharField(
        max_length=2,
        validators=[RegexValidator(
            regex=r'^[A-Z]{2}$',
            message='Use a sigla postal do estado em duas letras maiúsculas.',
        )],
    )
    zip_code = models.CharField(
        max_length=10, validators=[zip_code_validator], db_index=True,
    )
    county = models.CharField(max_length=120, blank=True)
    bedrooms = models.PositiveSmallIntegerField(null=True, blank=True)
    bathrooms = models.DecimalField(
        max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    square_feet = models.PositiveIntegerField(null=True, blank=True)
    asking_price_usd = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['city', 'street_address']
        indexes = [
            models.Index(fields=['central', 'company', 'status']),
            models.Index(fields=['state', 'zip_code']),
        ]

    def __str__(self):
        return f'{self.street_address}, {self.city}, {self.state} {self.zip_code}'

    def clean(self):
        errors = {}
        if self.company_id and self.central_id:
            if self.company.central_id != self.central_id:
                errors['company'] = 'Company must belong to the selected Central.'
        if self.development_id and self.central_id:
            if self.development.central_id != self.central_id:
                errors['development'] = 'Development must belong to the selected Central.'
        if errors:
            raise ValidationError(errors)


class BuyerPreference(models.Model):
    central = models.ForeignKey(
        'clients.Central', on_delete=models.PROTECT, related_name='buyer_preferences',
    )
    company = models.ForeignKey(
        'clients.Company', on_delete=models.PROTECT, related_name='buyer_preferences',
    )
    lead = models.OneToOneField(
        'chats.Context', on_delete=models.CASCADE, related_name='buyer_preference',
    )
    state = models.CharField(max_length=2, blank=True)
    city = models.CharField(max_length=120, blank=True)
    property_type = models.CharField(
        max_length=24, choices=Property.PropertyType.choices, blank=True,
    )
    min_price_usd = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    max_price_usd = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    min_bedrooms = models.PositiveSmallIntegerField(null=True, blank=True)
    min_square_feet = models.PositiveIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        errors = {}
        if self.company_id and self.central_id:
            if self.company.central_id != self.central_id:
                errors['company'] = 'Company must belong to the selected Central.'
        if self.lead_id and self.central_id and self.company_id:
            if (
                self.lead.central_id != self.central_id
                or self.lead.company_id != self.company_id
            ):
                errors['lead'] = 'Lead must belong to this Central and Company.'
        if (
            self.min_price_usd is not None
            and self.max_price_usd is not None
            and self.min_price_usd > self.max_price_usd
        ):
            errors['max_price_usd'] = 'Maximum price must be at least the minimum price.'
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f'Buyer preferences for lead {self.lead_id}'


class RealEstateDeal(models.Model):
    class Type(models.TextChoices):
        BUYER = 'buyer', 'Buyer representation'
        SELLER = 'seller', 'Seller representation'

    class Stage(models.TextChoices):
        NEW = 'new', 'New'
        QUALIFIED = 'qualified', 'Qualified'
        SHOWING = 'showing', 'Showing'
        OFFER = 'offer', 'Offer'
        UNDER_CONTRACT = 'under_contract', 'Under contract'
        ESCROW = 'escrow', 'Escrow / closing'
        CLOSED_WON = 'closed_won', 'Closed won'
        CLOSED_LOST = 'closed_lost', 'Closed lost'

    class EarnestMoneyStatus(models.TextChoices):
        UNKNOWN = 'unknown', 'Unknown'
        DUE = 'due', 'Due'
        RECEIVED = 'received', 'Received'
        NOT_REQUIRED = 'not_required', 'Not required'

    central = models.ForeignKey(
        'clients.Central', on_delete=models.PROTECT, related_name='us_deals',
    )
    company = models.ForeignKey(
        'clients.Company', on_delete=models.PROTECT, related_name='us_deals',
    )
    lead = models.ForeignKey(
        'chats.Context', on_delete=models.PROTECT, related_name='us_deals',
    )
    property = models.ForeignKey(
        Property, null=True, blank=True,
        on_delete=models.PROTECT, related_name='deals',
    )
    assigned_to = models.ForeignKey(
        'clients.User', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='us_deals',
    )
    deal_type = models.CharField(max_length=12, choices=Type.choices)
    stage = models.CharField(
        max_length=24, choices=Stage.choices, default=Stage.NEW,
    )
    offer_amount_usd = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    earnest_money_usd = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    earnest_money_status = models.CharField(
        max_length=16,
        choices=EarnestMoneyStatus.choices,
        default=EarnestMoneyStatus.UNKNOWN,
    )
    earnest_money_due_date = models.DateField(null=True, blank=True)
    earnest_money_received_at = models.DateTimeField(null=True, blank=True)
    closing_date = models.DateField(null=True, blank=True)
    lost_reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [
            models.Index(fields=['central', 'company', 'stage']),
            models.Index(fields=['assigned_to', 'stage']),
        ]

    def __str__(self):
        return f'{self.get_deal_type_display()} — lead {self.lead_id}'

    def clean(self):
        errors = {}
        if self.company_id and self.central_id:
            if self.company.central_id != self.central_id:
                errors['company'] = 'Company must belong to the selected Central.'
        if self.lead_id and self.central_id and self.company_id:
            if (
                self.lead.central_id != self.central_id
                or self.lead.company_id != self.company_id
            ):
                errors['lead'] = 'Lead must belong to this Central and Company.'
        if self.property_id and self.central_id and self.company_id:
            if (
                self.property.central_id != self.central_id
                or self.property.company_id != self.company_id
            ):
                errors['property'] = 'Property must belong to this Central and Company.'
        if self.assigned_to_id and self.central_id and self.company_id:
            if (
                self.assigned_to.central_id != self.central_id
                or self.assigned_to.company_id != self.company_id
            ):
                errors['assigned_to'] = 'Agent must belong to this Central and Company.'
        if errors:
            raise ValidationError(errors)


class DealStageEvent(models.Model):
    deal = models.ForeignKey(
        RealEstateDeal, on_delete=models.CASCADE, related_name='stage_events',
    )
    from_stage = models.CharField(max_length=24, blank=True)
    to_stage = models.CharField(max_length=24, choices=RealEstateDeal.Stage.choices)
    actor = models.ForeignKey(
        'clients.User', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='us_deal_stage_events',
    )
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']


class FollowUpTask(models.Model):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        COMPLETED = 'completed', 'Completed'
        CANCELED = 'canceled', 'Canceled'

    class Channel(models.TextChoices):
        INTERNAL = 'internal', 'Internal task'
        CALL = 'call', 'Phone call'
        EMAIL = 'email', 'Email'
        SMS = 'sms', 'Text message'

    central = models.ForeignKey(
        'clients.Central', on_delete=models.PROTECT, related_name='us_followups',
    )
    company = models.ForeignKey(
        'clients.Company', on_delete=models.PROTECT, related_name='us_followups',
    )
    lead = models.ForeignKey(
        'chats.Context', on_delete=models.CASCADE, related_name='us_followups',
    )
    deal = models.ForeignKey(
        RealEstateDeal, null=True, blank=True,
        on_delete=models.CASCADE, related_name='followups',
    )
    assigned_to = models.ForeignKey(
        'clients.User', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='us_followups',
    )
    title = models.CharField(max_length=160)
    notes = models.TextField(blank=True)
    channel = models.CharField(
        max_length=12, choices=Channel.choices, default=Channel.INTERNAL,
    )
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.OPEN,
    )
    due_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(
        'clients.User', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='completed_us_followups',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['status', 'due_at', 'pk']
        indexes = [
            models.Index(fields=['central', 'company', 'status', 'due_at']),
            models.Index(fields=['assigned_to', 'status', 'due_at']),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        errors = {}
        if self.company_id and self.central_id:
            if self.company.central_id != self.central_id:
                errors['company'] = 'Company must belong to the selected Central.'
        if self.lead_id and self.central_id and self.company_id:
            if (
                self.lead.central_id != self.central_id
                or self.lead.company_id != self.company_id
            ):
                errors['lead'] = 'Lead must belong to this Central and Company.'
        if self.deal_id and self.central_id and self.company_id:
            if (
                self.deal.central_id != self.central_id
                or self.deal.company_id != self.company_id
                or self.deal.lead_id != self.lead_id
            ):
                errors['deal'] = 'Deal must match this lead, Central, and Company.'
        if self.assigned_to_id and self.central_id and self.company_id:
            if (
                self.assigned_to.central_id != self.central_id
                or self.assigned_to.company_id != self.company_id
            ):
                errors['assigned_to'] = 'Agent must belong to this Central and Company.'
        if errors:
            raise ValidationError(errors)


class CommunicationConsent(models.Model):
    class Channel(models.TextChoices):
        PHONE = 'phone', 'Phone call'
        SMS = 'sms', 'Text message'
        EMAIL = 'email', 'Email'

    class Decision(models.TextChoices):
        GRANTED = 'granted', 'Granted'
        REVOKED = 'revoked', 'Revoked'

    lead = models.ForeignKey(
        'chats.Context', on_delete=models.CASCADE, related_name='communication_consents',
    )
    channel = models.CharField(max_length=12, choices=Channel.choices)
    decision = models.CharField(max_length=12, choices=Decision.choices)
    source = models.CharField(max_length=80)
    evidence_reference = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(
        'clients.User', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='recorded_us_consents',
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-recorded_at', '-pk']
        indexes = [models.Index(fields=['lead', 'channel', 'recorded_at'])]

    def __str__(self):
        return f'{self.channel}: {self.decision} (lead {self.lead_id})'
```

**Por que o bloco não muda os modelos atuais:** `LeadSchedule` continua sendo agenda de visita; `FollowUpTask` é uma tarefa comercial. `Empreendimento` continua sendo opcionalmente ligado a uma propriedade; o lead e a distribuição continuam no app `chats`/`distributions`.

**Validação de escopo:** Django chama `clean()` ao validar um `ModelForm`, mas `Model.save()` não chama `clean()` automaticamente. Em cada serviço que criar uma entidade sem formulário, valide antes de gravar:

```python
property_record.full_clean()
property_record.save()
```

Use o mesmo padrão para `RealEstateDeal` e `FollowUpTask`. Não disponibilize a tela antes de a criação, edição e busca aplicarem esse escopo.

### Testes que acompanham esta aula

Crie `leads/realestate/tests/` com casos para ZIP/state válido e inválido, `min_price_usd <= max_price_usd`, Company de outra Central, lead/property de outra equipe e vínculo opcional com `Empreendimento`. A criação de um Deal deve falhar quando lead, Company e Central não combinarem.

### 1.4 Criar e conferir as migrations

```bash
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py makemigrations realestate
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py migrate
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py check
```

Revise a migration antes de aplicar. `PROTECT` evita apagar Central, Company, lead ou propriedade com transações dependentes. A migration não converte nem exclui dados brasileiros.

**Concluída quando:** app e migrations existem, `migrate` termina e `check` não relata erros.

---

# Aula 2 — Tornar o pipeline americano seguro e auditável

**Objetivo:** registrar mudanças de estágio num serviço transacional, sem permitir que uma edição direta apague o histórico.

### Arquivo para criar

Crie `leads/realestate/services.py` com:

```python
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from realestate.models import (
    CommunicationConsent,
    DealStageEvent,
    RealEstateDeal,
)


ALLOWED_STAGE_TRANSITIONS = {
    RealEstateDeal.Stage.NEW: {
        RealEstateDeal.Stage.QUALIFIED,
        RealEstateDeal.Stage.CLOSED_LOST,
    },
    RealEstateDeal.Stage.QUALIFIED: {
        RealEstateDeal.Stage.SHOWING,
        RealEstateDeal.Stage.OFFER,
        RealEstateDeal.Stage.CLOSED_LOST,
    },
    RealEstateDeal.Stage.SHOWING: {
        RealEstateDeal.Stage.OFFER,
        RealEstateDeal.Stage.CLOSED_LOST,
    },
    RealEstateDeal.Stage.OFFER: {
        RealEstateDeal.Stage.QUALIFIED,
        RealEstateDeal.Stage.UNDER_CONTRACT,
        RealEstateDeal.Stage.CLOSED_LOST,
    },
    RealEstateDeal.Stage.UNDER_CONTRACT: {
        RealEstateDeal.Stage.ESCROW,
        RealEstateDeal.Stage.CLOSED_LOST,
    },
    RealEstateDeal.Stage.ESCROW: {
        RealEstateDeal.Stage.CLOSED_WON,
        RealEstateDeal.Stage.CLOSED_LOST,
    },
    RealEstateDeal.Stage.CLOSED_WON: set(),
    RealEstateDeal.Stage.CLOSED_LOST: set(),
}


@transaction.atomic
def transition_deal(*, deal_id, actor, to_stage, note=''):
    if not actor or not actor.is_authenticated:
        raise PermissionDenied('Authentication is required.')

    deal = RealEstateDeal.objects.select_for_update().get(pk=deal_id)

    if actor.central_id != deal.central_id:
        raise PermissionDenied('Deal is outside your organization.')

    if (
        deal.lead.central_id != deal.central_id
        or deal.lead.company_id != deal.company_id
    ):
        raise ValidationError('Deal and lead scopes do not match.')
    if deal.property_id and (
        deal.property.central_id != deal.central_id
        or deal.property.company_id != deal.company_id
    ):
        raise ValidationError('Deal and property scopes do not match.')

    if not actor.is_superuser and not actor.has_perm('realestate.change_realestatedeal'):
        raise PermissionDenied('You cannot update this deal.')

    is_central_manager = actor.groups.filter(name='centrais').exists()
    if not actor.is_superuser and not is_central_manager:
        if actor.company_id != deal.company_id:
            raise PermissionDenied('Deal is outside your team.')

    valid_stages = {choice for choice, _label in RealEstateDeal.Stage.choices}
    if to_stage not in valid_stages:
        raise ValidationError({'stage': 'Unknown deal stage.'})

    if to_stage not in ALLOWED_STAGE_TRANSITIONS.get(deal.stage, set()):
        raise ValidationError({
            'stage': f'Cannot move a deal from {deal.stage} to {to_stage}.'
        })

    previous_stage = deal.stage
    deal.stage = to_stage
    deal.save(update_fields=['stage', 'updated_at'])
    DealStageEvent.objects.create(
        deal=deal,
        from_stage=previous_stage,
        to_stage=to_stage,
        actor=actor,
        note=note.strip()[:500],
    )
    return deal


def has_current_contact_consent(*, lead_id, channel):
    consent = (
        CommunicationConsent.objects
        .filter(lead_id=lead_id, channel=channel)
        .order_by('-recorded_at', '-pk')
        .first()
    )
    return bool(
        consent
        and consent.decision == CommunicationConsent.Decision.GRANTED
    )


```

> **Limite de segurança:** esta função só informa se há um consentimento registrado mais recente. Ela não envia mensagem e não substitui DNC, regras de horário, análise de provedor ou revisão jurídica. O primeiro lançamento deve usar tarefas `call`, `email` ou `sms` como lembretes internos; o envio automatizado fica desligado.

### Não crie uma segunda agenda

As visitas continuam sendo criadas por `chats.visit_booking.save_schedule`. A aula seguinte adiciona tarefas de follow-up sem mexer no ticket, no versionamento ou na auditoria da agenda.

**Concluída quando:** mudanças passam por `transition_deal`, cada mudança cria `DealStageEvent` e a aplicação nega acesso entre Centrais/Companies.

Teste também: transição permitida grava um evento; transição proibida não altera estágio; usuário sem permissão e usuário de outra equipe recebem `PermissionDenied`; estado terminal não pode avançar.

---

# Aula 3 — Preservar os cinco pilares no produto

**Objetivo:** ligar os novos modelos à interface sem reescrever os módulos robustos.

| Pilar | Arquivo atual a manter | Próxima mudança planejada |
|---|---|---|
| Aquisição de leads | `leads/chats/acquisition.py`, `leads/providers/`, `leads/distributions/` | Adicionar fontes como referral, open house, phone e portais à taxonomia existente; não criar outro lead model. Preservar códigos históricos e migrar valores antigos, não renomeá-los direto. |
| Agenda | `leads/chats/visit_booking.py`, `leads/pages/views.py`, `leads/pages/schedule_metrics.py` | Criar uma tela de tarefas separada; a agenda continua mostrando visitas/compromissos. |
| Follow-up | `leads/chats/models.py` (`Message`, `ContextHistory`) | Mostrar timeline do lead + `FollowUpTask`; registrar quem concluiu e quando. |
| Empreendimentos | `leads/salesmanagement/models.py` (`Empreendimento`) | Manter; propriedade pode referenciar empreendimento ou existir sem ele. |
| Equipes | `leads/clients/models.py`, `leads/distributions/` | Manter Central/Company/Groups; mapear os papéis de brokerage por permissões, sem mudar IDs de usuários. |

### Interface em duas entregas pequenas

1. **Entrega A — Admin restrito:** listar/criar Properties, Deals e FollowUpTasks apenas para administradores autorizados. Implementar escopo por Central/Company em `ModelAdmin.get_queryset` antes de liberar para equipe.
2. **Entrega B — CRM web:** criar lista/detalhe dentro de `leads/pages/`; a view filtra registros no queryset pelo usuário antes de buscar o ID. O template não é a barreira de autorização.

Para a transição de Deal, views chamam somente:

```python
from realestate.services import transition_deal

deal = transition_deal(
    deal_id=deal_id,
    actor=request.user,
    to_stage=request.POST['stage'],
    note=request.POST.get('note', ''),
)
```

Não adicione `deal.stage = ...; deal.save()` diretamente em views ou templates. Isso ignoraria o fluxo permitido e o histórico.

**Critério de conclusão:** uma pessoa da equipe consegue ver apenas sua própria equipe; um gerente autorizado vê o escopo da Central; cada visita continua no calendário existente; follow-up aparece como tarefa, não como visita.

---

## Lista de retirada do legado brasileiro

Faça esta limpeza **depois** de confirmar que o fluxo substituto está disponível. A lista segue o [ADR-010](decisions/010-remocao-legado-brasileiro.md); ela não autoriza apagar diretórios inteiros sem verificar imports e rotas.

| Retirar ou reescrever | Procurar em | Preservar |
|---|---|---|
| CV CRM, Webropay, Ranking, Facilita, GrupoZap, OLX, ImovelWeb e JetSales | `leads/providers/`, `leads/pages/`, tarefas Celery, `CELERY_BEAT_SCHEDULE`, templates e Admin | Integração genérica de captura por API/webhook e Lead Ads Meta. |
| NETIV específico (SSO, IDs, sincronização de empreendimento/agenda) | `leads/pages/netiv_*`, `leads/api/views_netiv.py`, `leads/salesmanagement/tasks.py`, `leads/clients/models.py` | Entrada genérica de leads e registro da origem. Remover NETIV quando houver substituto validado, não antes. |
| CPF/CNPJ, PIX, CEP/UF, +55, BRL, SAC/Price, FGTS, subsídio, ITBI e pró-soluto | `clients`, `chats`, `salesmanagement`, templates, exports e payloads | Nome/e-mail/telefone como dados de contato; preço USD e endereço US nos modelos novos. |
| `bankmanagement` e `precadastro` brasileiros | `INSTALLED_APPS`, rotas, imports, tasks, templates e dependências | Intake americano, se o produto decidir que é necessário, deve ser um fluxo novo. |
| Reserva/análise de crédito/proposta/contrato do funil de incorporadora | `leads/salesmanagement/models.py`, `views.py`, `tasks.py`, BFF e templates | Cadastro de `Empreendimento`; blocos/unidades só se o modo construtora estiver ativo. |

Antes de apagar cada peça: buscar seu nome no código; retirar referência de settings/rotas/signals/tasks/templates; revisar a migration; rodar testes do app afetado; atualizar a documentação. A base de dev pode ser descartável segundo o ADR-010, mas qualquer banco fora desse ambiente precisa de backup e decisão explícita de migração.

---

# Aula 4 — Localização dos EUA sem quebrar datas existentes

**Objetivo:** mover interface e dados para inglês/US, USD, ZIP/state, square feet e fusos locais.

### Ordem segura

1. Criar uma lista de telas e campos brasileiros em `pages/templates/`, `salesmanagement/models.py`, `clients/models.py` e `chats/models.py`.
2. Em nova tela americana, usar `street_address`, `city`, `state`, `zip_code`, `county`, `square_feet` e campos monetários com sufixo `_usd`.
3. Marcar idioma padrão como `en-US` depois de traduzir login, navegação, formulários, e-mails e validações principais.
4. Adicionar configuração IANA de fuso por Company e, quando necessário, por evento/usuário.
5. Planejar `USE_TZ=True` com migração de dados em cópia do banco; só depois trocar a configuração global.

### Não cole isto ainda

Não substitua imediatamente `LANGUAGE_CODE`, `TIME_ZONE` e `USE_TZ` em `leads/leads/settings.py`. Hoje o banco guarda horários sem timezone e o projeto documenta `Etc/GMT+3`. Trocar para timezone-aware sem converter e revisar agendamentos antigos pode deslocar horário de visitas e relatórios.

Antes da migração, produza um relatório de contagem e amostras de `DateTimeField` por app, valide a interpretação histórica com quem usa a agenda e teste a migração sobre cópia do banco. A migração deve preservar o mesmo instante, criar fuso configurável da Company e ser revisada em ADR novo. O fuso default não deve ser inventado para toda equipe americana.

**Critério de conclusão:** usuários veem a hora local da própria equipe; consultas e tarefas persistem instantes consistentes; relatórios e lembretes não mudam de horário após deploy.

---

# Aula 5 — Follow-up, consentimento e mensagens

**Objetivo:** fazer o PROXIA lembrar o agente do próximo passo, sem enviar comunicação antes da hora.

### Fase 5A — tarefas internas (primeiro)

- Criar tarefa manual a partir do lead e Deal.
- Exibir tarefas vencidas, de hoje e futuras.
- Guardar responsável, prazo, canal planejado, estado e horário de conclusão.
- Criar lembretes in-app/e-mail somente para usuários do próprio escopo.
- Ao concluir, atualizar tarefa e gravar auditoria.

Adicione esta função ao final de `leads/realestate/services.py`:

```python
@transaction.atomic
def complete_followup(*, task_id, actor):
    from django.utils import timezone

    from realestate.models import FollowUpTask

    if not actor or not actor.is_authenticated:
        raise PermissionDenied('Authentication is required.')

    task = FollowUpTask.objects.select_for_update().get(pk=task_id)
    if actor.central_id != task.central_id:
        raise PermissionDenied('Task is outside your organization.')
    if not actor.is_superuser and not actor.has_perm('realestate.change_followuptask'):
        raise PermissionDenied('You cannot update this task.')
    is_central_manager = actor.groups.filter(name='centrais').exists()
    if not actor.is_superuser and not is_central_manager:
        if actor.company_id != task.company_id:
            raise PermissionDenied('Task is outside your team.')
    if task.status != FollowUpTask.Status.OPEN:
        raise ValidationError({'status': 'Only open tasks can be completed.'})

    task.status = FollowUpTask.Status.COMPLETED
    task.completed_at = timezone.now()
    task.completed_by = actor
    task.full_clean()
    task.save(update_fields=['status', 'completed_at', 'completed_by'])
    return task
```

A função supõe que `FollowUpTask` inclua `completed_by` (o campo já está no modelo da Aula 1). A auditoria da conclusão fica em `completed_at` e `completed_by`; tarefas não enviam mensagens.

Arquivos: `leads/realestate/models.py`, novo `leads/realestate/services.py`, novas views em `leads/pages/views.py`, rotas em `leads/pages/urls.py`, templates em `leads/pages/templates/pages/realestate/` e testes em `leads/realestate/tests/`.

### Fase 5B — automação (depois de aprovação de canal)

Só depois de identificar um provedor SMS/telefonia, revisar regras do público-alvo e ter opt-in/opt-out auditável:

1. criar uma sequência com etapas, atraso e template;
2. validar DNC, consentimento, timezone e janela de contato antes de cada envio;
3. colocar o envio em Celery, com idempotência e log de entrega;
4. pausar sequência após resposta, opt-out, mudança de responsável ou encerramento do lead;
5. exigir confirmação humana para o primeiro contato e mensagens sensíveis.

O serviço `has_current_contact_consent()` desta aula é uma proteção inicial para leitura; não habilita envio. Regras exatas de chamadas/textos dependem do canal, do tipo de consentimento e da situação. [A FCC descreve revogação de consentimento em mensagens](https://docs.fcc.gov/public/attachments/FCC-24-24A1.pdf); valide o desenho de comunicação com especialista antes de ativar automações.

**Critério de conclusão da fase 5A:** tarefas podem ser criadas, atribuídas, concluídas e auditadas sem chamar serviços externos.  
**Critério da 5B:** cada envio tem evidência de autorização, resultado do provedor e trilha de auditoria; opt-out bloqueia os envios subsequentes.

---

# Aula 6 — Propriedade, comprador e matching

**Objetivo:** relacionar imóveis às necessidades do comprador sem depender de MLS na primeira versão.

1. Começar com busca por state/city, tipo de imóvel, preço, quartos e square feet. Busca por raio/ZIP exige geocodificação e fica para depois.
2. No primeiro recorte, cada critério preenchido é obrigatório. Só adicionar preferências desejáveis e ranking depois de validar os filtros com agentes.
3. Mostrar por que um imóvel foi sugerido; agente pode rejeitar/ajustar critérios.
4. Registrar origem, data de atualização e permissão da fonte dos dados.
5. Só integrar MLS/RESO quando houver contrato, autorização, requisitos técnicos e região inicial definidos.

O InsulaCRM tem buyer matching de cash buyers e calculadoras ARV/MAO para wholesaling. Isso **não** deve ser copiado como requisito universal: são ferramentas para aquele segmento. Primeiro validar se o PROXIA atenderá agentes/brokerages de revenda, construtoras ou investidores. O campo `development` da `Property` preserva o caminho de construtora; a própria `Property` cobre revenda.

Arquivos da evolução: novo `BuyerPreference` em `leads/realestate/models.py`; serviço em `leads/realestate/matching.py`; tela de busca em `leads/pages/`. Não guardar critérios de classe protegida nem recomendar pessoas por atributos protegidos. Recomendação imobiliária deve evitar steering e discriminação; consulte [HUD Fair Housing](https://www.hud.gov/program_offices/fair_housing_equal_opp/fair_housing_rights_and_obligations).

Crie `leads/realestate/matching.py` com este filtro inicial. Ele só aplica os critérios informados; não atribui um “score de qualidade” nem garante adequação:

```python
from django.core.exceptions import PermissionDenied

from realestate.models import Property


def find_matching_properties(*, preference, actor, limit=25):
    if not actor or not actor.is_authenticated:
        raise PermissionDenied('Authentication is required.')
    if actor.central_id != preference.central_id:
        raise PermissionDenied('Buyer preference is outside your organization.')
    if not actor.is_superuser and not actor.has_perm('realestate.view_property'):
        raise PermissionDenied('You cannot view properties.')

    is_central_manager = actor.groups.filter(name='centrais').exists()
    if not actor.is_superuser and not is_central_manager:
        if actor.company_id != preference.company_id:
            raise PermissionDenied('Buyer preference is outside your team.')

    properties = Property.objects.filter(
        central_id=preference.central_id,
        company_id=preference.company_id,
        status=Property.Status.ACTIVE,
    )
    if preference.state:
        properties = properties.filter(state=preference.state)
    if preference.city:
        properties = properties.filter(city__iexact=preference.city)
    if preference.property_type:
        properties = properties.filter(property_type=preference.property_type)
    if preference.min_price_usd is not None:
        properties = properties.filter(
            asking_price_usd__gte=preference.min_price_usd,
        )
    if preference.max_price_usd is not None:
        properties = properties.filter(
            asking_price_usd__lte=preference.max_price_usd,
        )
    if preference.min_bedrooms is not None:
        properties = properties.filter(bedrooms__gte=preference.min_bedrooms)
    if preference.min_square_feet is not None:
        properties = properties.filter(square_feet__gte=preference.min_square_feet)

    safe_limit = max(1, min(int(limit), 100))
    return properties.select_related('development').order_by('asking_price_usd')[:safe_limit]
```

Na view, busque `BuyerPreference` pelo `central_id`/`company_id` do usuário antes de chamar o serviço. Use o retorno apenas como conjunto de candidatos. Para a interface, mostre os critérios que combinaram (state/city, tipo, faixa de preço e características) e permita remover qualquer um deles. Para o primeiro recorte, todos os campos preenchidos são filtros obrigatórios; não chame o resultado de “melhor imóvel”.

**Critério de conclusão:** um agente informa preferências, recebe imóveis correspondentes com razões explícitas e consegue corrigir ou descartar uma sugestão.

---

# Aula 7 — Compliance dentro dos fluxos existentes

**Objetivo:** colocar bloqueios no servidor, para que anúncios ou mensagens não dependam apenas de atenção manual.

### Meta Ads

Manter Lead Ads e a captura Meta. No fluxo de criação/edição da campanha, identificar anúncios de moradia e configurar a categoria especial requerida pela Meta. Revisar segmentações e payloads no backend antes de permitir publicação. [A Meta descreve a categoria Housing e os anúncios abrangidos](https://eventsmanager.facebook.com/business/learn/lessons/advertising-standards-best-practices).

Arquivos a revisar: `leads/clients/facebookads_helper.py`, `leads/clients/facebook_capi_helper.py`, `leads/marketing/` e `docs/integrations/meta-ads-api.md`. Não adicionar filtros de público baseados em raça, religião, sexo, origem nacional, deficiência ou situação familiar.

### Fair Housing, privacidade e trilha

- Rever campos usados por filtros, matching, segmentação, relatórios e IA.
- Evitar inferências de atributos protegidos e recomendações automáticas de bairro para uma pessoa.
- Guardar consentimento mínimo necessário e sua origem; permitir revogação e auditoria.
- Definir retenção/exportação/exclusão junto de política de privacidade e requisitos do estado de lançamento.
- Não transformar o CRM em aconselhamento legal ou decisão de crédito.

O Fair Housing Act cobre discriminação em transações relacionadas a moradia; veja a [página de direitos e obrigações do HUD](https://www.hud.gov/program_offices/fair_housing_equal_opp/fair_housing_rights_and_obligations). O responsável pelo produto deve validar a matriz com assessoria especializada antes do lançamento.

**Critério de conclusão:** os bloqueios estão no backend/API; alterações de permissões e campanhas ficam auditadas; o fluxo de consentimento funciona em todos os canais habilitados.

---

# Aula 8 — Métricas que ajudam uma equipe pequena

**Objetivo:** medir execução comercial, não apenas volume de registros.

Começar com estes indicadores:

- tempo entre captura e primeira resposta;
- leads sem próxima tarefa;
- tarefas de follow-up vencidas;
- leads por canal/origem;
- conversão por etapa do pipeline;
- visitas, ofertas e closings por período;
- tempo médio entre oferta e closing;
- volume e conversão por agente/equipe.

Arquivos: consultas agregadas no app de domínio; apresentação em `leads/pages/`; documentar as definições no módulo correspondente. Use `annotate()`/`Count()` com escopo já aplicado, seguindo `docs/architecture/patterns.md`; não faça uma consulta por usuário dentro de loop.

**Critério de conclusão:** cada indicador tem definição, período e escopo explícitos; dois usuários com escopos diferentes não veem a mesma carteira por engano.

---

# Aula 9 — Copiloto de IA, por último

**Objetivo:** usar IA para orientar o trabalho depois de os dados e regras estarem estáveis.

Primeiras funções recomendadas:

1. resumo do histórico do lead;
2. lista de follow-ups atrasados e explicação do motivo;
3. rascunho de e-mail/SMS para revisão humana;
4. orientação passo a passo para cadastrar lead, agendar visita ou atualizar Deal.

Antes de integrar um modelo, definir quais campos podem sair do banco, como os dados de cada brokerage ficam isolados, como o usuário corrige uma sugestão e quais ações exigem confirmação. Não permitir que a IA altere estágio, envie mensagem, escolha imóvel ou mude permissões sem checagem de autorização e confirmação apropriada.

Arquivos futuros: criar `leads/realestate/ai/` somente após um ADR de privacidade/arquitetura; guardar prompts e clientes de modelo fora de `pages/views.py`; registrar ação, autor e resultado sem gravar segredos nem dados desnecessários.

**Critério de conclusão:** a IA pode ser desligada sem quebrar o CRM; recomendações apontam os dados que as sustentam; o usuário pode editar/descartar; ações externas continuam sob controle humano.

---

## Ordem de implementação e dependências

| Ordem | Entrega | Depende de | Não iniciar até |
|---|---|---|---|
| 0 | Backup, status e isolamento PROXIA | Nenhuma | — |
| 1 | App `realestate` e modelos | Aula 0 | Escopo de Central/Company conferido |
| 2 | Transições e auditoria | Aula 1 | Permissões por escopo definidas |
| 3 | Tarefas internas e UI | Aulas 1–2 | Agenda atual preservada e testes da agenda revisados |
| 4 | Fuso, datas e inglês | Inventário de campos e cópia de banco | Migração de horários revisada |
| 5 | Comunicação automatizada | Consentimento, provedor, janela/fuso e DNC | Revisão de conformidade concluída |
| 6 | Property matching / MLS | Perfil de cliente e autorização de dados | Segmento e região inicial validados |
| 7 | Relatórios e IA | Dados/fluxos estáveis | Definições, privacidade e escopos aprovados |

## Verificação de cada entrega

Não pule a verificação. Ao implementar uma aula, use o Compose isolado:

```bash
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py check
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py makemigrations --check --dry-run
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py test realestate
```

O comando `test realestate` só prova algo depois que os casos listados nas aulas forem criados. Inclua-os na mesma entrega da funcionalidade; não use “0 tests” como critério de conclusão.

Para uma aula que modifica modelos, gere a migration, leia o diff, aplique no banco PROXIA de desenvolvimento e rode os testes afetados, incluindo `chats`, `distributions`, `pages` e `salesmanagement` conforme o fluxo tocado. Aplique a regra de migrations do `CLAUDE.md`; nunca dependa de gerar migrations no deploy.

## Itens que continuam fora do primeiro MVP

- dependência de MLS ou sincronização automática de portais;
- construtor de documentos jurídicos;
- cálculo automático de mortgage/pre-approval;
- envio automático de SMS/robocalls antes da validação de consentimento, DNC, janelas e provedor;
- calculadora ARV/MAO, até validar que investidores/wholesalers fazem parte do nicho;
- pagamento de comissão e contabilidade da brokerage;
- treinamento de equipe e IA antes de os fluxos e permissões estarem estáveis.

## Referências do PROXIA e do benchmark

- [ADR-009 — Mercado imobiliário americano](decisions/009-mercado-imobiliario-americano.md)
- [ADR-010 — Remoção do legado brasileiro](decisions/010-remocao-legado-brasileiro.md)
- [Canal de aquisição](decisions/008-canal-de-aquisicao.md)
- [Padrões arquiteturais](architecture/patterns.md)
- [Módulo clients](modules/clients.md), [chats](modules/chats.md), [distributions](modules/distributions.md), [pages](modules/pages.md), [salesmanagement](modules/salesmanagement.md)
- [Visão de produto e estratégia no Notion](https://app.notion.com/p/42551249de5681f49c15f8ebb686a670)
- [Inventário funcional no Notion](https://app.notion.com/p/42151249de56812db2fecab9aa876f9c)
- [InsulaCRM — clone local](../../real-estate-crm-benchmark/InsulaCRM/README.md) — referência de comportamentos, não código a copiar
- [Open House CRM — clone local](../../real-estate-crm-benchmark/open-house-crm/README.md) — referência histórica, não base de produção
- [Estatio — clone local](../../real-estate-crm-benchmark/Estatio/README.md) — README promete mais funcionalidades do que o código presente implementa
