# Padrões de arquitetura

Última revisão: **jun/2026**

Este documento descreve os padrões que o código do PROXIA segue hoje e que devem ser mantidos em mudanças novas. Quando um padrão mudar de forma irreversível, registre também um ADR em `docs/decisions/`.

---

## Visão geral

Monolito Django 6.1 com apps especializados. A plataforma serve três superfícies principais:

| Superfície | Prefixo URL | Público | Autenticação |
|---|---|---|---|
| CRM web | `/` | Operadores, gestores | Sessão Django (`/auth/`) |
| BFF mobile | `/bff-mobile/v1/` | App mobile | Bearer token (DRF `Token`) |
| BFF CRM | `/bff-crm/v1/` | Fluxos públicos de proposta/contrato | Sem auth de usuário (validação por ID na query) |
| BFF interno | `/bff-internal/` | Frontend interno / admin | Sessão Django |
| API legada | `/api/v1.x/` | Integrações antigas | Header `api-token` |
| API NETIV | `/api/v2/` | Serviço NETIV | JWT HMAC (`jwt_required`) |
| Pré-cadastro | `/precadastro/` | Leads externos | Público |
| Website | `/public/website/` | Site público | Público |
| Django Admin | `/admin/` no desenvolvimento; raiz em `admin.proxia.local` na produção | Restrito | Superusuário Django |

O Django Admin fica acessível em `/admin/` somente quando `DEBUG=True`, permitindo o uso local via `http://localhost:8001/admin/`. Em produção, requisições para `/admin` fora do host `admin.proxia.local` continuam bloqueadas; nesse host, o middleware seleciona o URLconf dedicado e o Admin permanece montado na raiz (`https://admin.proxia.local/`).

**Regra:** não misturar responsabilidades entre camadas. Modelos e regras de negócio ficam nos apps de domínio (`chats`, `clients`, `salesmanagement`…); BFFs apenas orquestram, validam entrada e serializam saída.

### Acesso ao Django Admin

Em produção, o Django Admin é exposto somente pelo host `admin.proxia.local`, com o roteamento dedicado de `leads.admin_urls`; requisições para `/admin` em outros hosts são rejeitadas pelo `AdminHostRestrictionMiddleware`. Em desenvolvimento, quando `DEBUG=True`, os hosts locais (`localhost`, `127.0.0.1` e `[::1]`) podem acessar o admin pelo prefixo padrão `/admin/`. Assim, a tela de companies fica disponível em `http://localhost:8000/admin/clients/company/`, sem alterar a restrição de produção.

---

## Organização de apps Django

```
leads/                  ← manage.py, settings, urls raiz, Celery
leads/leads/            ← config do projeto
leads/<app>/            ← um app por domínio ou superfície
```

### Tipos de app

| Tipo | Exemplos | Responsabilidade |
|---|---|---|
| **Domínio** | `clients`, `chats`, `salesmanagement`, `distributions` | Modelos, regras de negócio, signals |
| **Superfície web** | `pages`, `website`, `precadastro` | Views HTML, templates, forms |
| **BFF / API** | `bff_mobile`, `bff_crm`, `api` | Endpoints REST; sem modelos próprios (salvo exceções) |
| **Integração** | `providers` | Sync com provedores externos, webhooks, management commands |
| **Suporte** | `marketing`, `trainings`, `blog` | Módulos auxiliares |

### O que vai em cada app

- **Modelos** → app de domínio que representa a entidade
- **Integração com API externa** → app que dispara/consome o serviço (`pages` para NETIV, `providers` para Meta/BNA)
- **Task Celery** → app dono do fluxo (`pages/tasks.py` para sync NETIV, `providers/tasks.py` para Facebook)
- **Endpoint REST novo para mobile** → `bff_mobile`; para CRM/proposta → `bff_crm`
- **Endpoint para serviço externo (NETIV)** → `api/urls_v2.py`

**Anti-padrão:** criar modelos em `bff_*` ou duplicar lógica de negócio em views de BFF. Se a regra serve a mais de uma superfície, extraia para o app de domínio ou um helper compartilhado.

**Segurança do TA/roleta:** a primeira transferência registrada, não a última,
define o dia elegível e deve ser igual ou posterior ao horário persistido de
ativação do TA. Revalidar ambos os cortes e a agenda válida em cada rodada;
TA sem horário/agenda ou histórico ausente
em carteira já atribuída falha fechado. Nas equipes com roleta habilitada,
parada ou troca de geração encerram ciclos da distribuição automática. TA
iniciado por transferência manual usa as prioridades salvas mesmo com a roleta
automática parada; fim da agenda e virada do dia encerram ambos sem mover o
responsável. A liberação de proteção manual só passa pelo serviço
transacional de nova atribuição elegível, nunca por uma edição genérica.

---

## Multi-tenancy e permissões

Hierarquia organizacional:

```
Central  →  Company  →  User
```

- `Central` é a unidade de topo (ex.: imobiliária parceira).
- `Company` é a equipe dentro de uma Central.
- `User` estende `DjangoUser` com FKs para `Central` e `Company`.

Papéis são definidos por **Django Groups**, não por campos no model:

| Group | Uso típico |
|---|---|
| `centrais` | Gestão da central |
| `clientes` | Cliente B2B |
| `operadores` | Corretores / atendimento |
| `credito` | Análise de crédito |
| `contrato` | Contratos |
| `vendas` | Vendas |

O método `User.role` (em `clients/models.py`) resolve o papel a partir dos groups. Views e APIs filtram dados por `user.company` ou `user.central` conforme o papel.

**Autorização granular:** consulte `request.user.has_perm(...)` (inclui permissões diretas, por grupo e de superusuário ativo), sem usar o perfil compartilhado de `User.getUser_by_id` como fonte de autorização: esse objeto pode carregar permissões antigas em cache. Os helpers de vendas seguem essa regra e não liberam privilégios por e-mail ou username.

**Ao adicionar funcionalidade:**
1. Defina qual escopo de dados se aplica (central, company, usuário).
2. Filtre querysets no início da view — não confie só no frontend.
3. Se o papel importa, use `user.role` ou verifique groups explicitamente.

**`@group_required` / `@bot_leads_redirect`** (`pages/decorators.py`): sem permissão → 404. Exceções **da view** não são mais convertidas em 404 (até out/2026 eram, o que escondia bugs reais como "página não encontrada" e os tirava das métricas de 5xx): só `ObjectDoesNotExist` vira 404; qualquer outra exceção sobe como 500 e aparece no Application Signals com stack trace.

**Contagens em listas** (por operador, por empresa, por coluna do kanban): uma query agregada com `values(<fk>).annotate(Count(..., filter=Q(...)))`, nunca `.count()` dentro de loop nem `len()` em queryset só para contar (traz todas as linhas do banco).

**Listas renderizadas em template**: se o template lê relação de cada item (ex.: `u.groups.all.0.name` nas telas de equipe), use `prefetch_related`/`select_related` na view — cada acesso no template vira 1 query por linha.

**`self.user` dentro de `clients.User`**: `User` herda de `django.contrib.auth.models.User` (multi-tabela), e `self.user` é o acessor reverso pai → filho: busca no banco o próprio usuário. Use os campos direto (`self.username`, `self.email`).

---

## Camadas de API (BFF)

### Estrutura de arquivos

Cada app BFF segue a mesma organização:

```
bff_<nome>/
├── authentication.py   # (se necessário) auth customizada DRF
├── validators.py       # validação de entrada (request)
├── serializers.py      # serialização de saída (response)
├── views.py
└── urls.py
```

### Validação vs serialização

Separe sempre **entrada** e **saída**:

- `validators.py` — classes `serializers.Serializer` que validam `request.data` ou `request.query_params`. Nomenclatura: `*Validator` ou `*Validation`.
- `serializers.py` — classes `ModelSerializer` ou `Serializer` que montam a resposta.

Exemplo em `bff_crm/views.py`:

```python
journey = GetProposalValidator(data=request.query_params)
if not journey.is_valid():
    return Response(status=400)

proposal = Proposal.objects.filter(id=journey.data["id"]).first()
serializer = ProposalSerializer(proposal)
return Response({"proposal": serializer.data})
```

### Versionamento

- BFFs usam prefixo versionado na URL: `/bff-mobile/v1/`, `/bff-crm/v1/`.
- API legada usa versão no path: `/api/v1.0/`, `/api/v1.1/`.
- API NETIV usa `/api/v2/` com JWT.

**Nova versão breaking:** crie novo prefixo (`v2`) em vez de alterar contrato existente.

---

## Autenticação por camada

| Camada | Mecanismo | Onde configurar |
|---|---|---|
| CRM web | Sessão + middleware `ActiveUserMiddleware` | `clients/views.py`, `clients/middleware.py` |
| BFF mobile | `Authorization: Bearer <token>` | `bff_mobile/authentication.py` |
| API legada | Header `api-token` | `api/authentication.py` |
| API NETIV (v2) | JWT HMAC com secret compartilhado | `api/jwt_auth.py`, `pages/netiv_sso.py` |
| SSO operador → NETIV | JWT de curta duração | `pages/netiv_sso.py` |

**Regra:** cada superfície tem sua classe de auth. Não reutilize token de mobile na API NETIV nem vice-versa.

Para comunicação serviço-a-serviço com NETIV, use `create_service_jwt()` e `@jwt_required(allowed_issuers=["netiv"])`. O secret vem de `NetivConfig.get_sso_secret()` (Admin → env var → vazio).

---

## Cache (Redis)

Padrão **read-through + invalidação por signal**:

```python
# Leitura
data = cache.get(f"user.{pk}")
if not data:
    data = User.objects.get(pk=pk)
    cache.set(f"user.{pk}", data, timeout=None)

# Invalidação (em post_save do model)
cache.delete(f"user.{user.pk}")
```

### Convenção de chaves

| Padrão | Exemplo |
|---|---|
| Entidade por PK | `user.{pk}`, `user.role.{pk}` |
| Lista por escopo | `central.companies.list.{central_pk}`, `users.companie.{company_pk}` |
| Por company + provedor | `providers.facebook.company.{company_pk}.first` |
| Domínio prefixado | `salesmanagement.documents_types.list`, `training.{id}` |

**Ao adicionar cache:**
1. Defina a chave seguindo o padrão `{domínio}.{escopo}.{identificador}`.
2. Invalide no `post_save`/`post_delete` do model correspondente (ou no signal do app).
3. Documente a chave na doc do módulo se não for óbvia.

**Anti-padrão:** cachear sem invalidação, ou invalidar manualmente espalhado em views quando um signal resolveria.

---

## Celery

### Onde definir tasks

Tasks ficam em `tasks.py` do app **dono do fluxo**:

| App | Exemplos |
|---|---|
| `pages/tasks.py` | Sync NETIV, rotinas do CRM |
| `providers/tasks.py` | Facebook sync, redistribuição de leads |
| `salesmanagement/tasks.py` | Sync empreendimentos NETIV |
| `precadastro/tasks.py` | Facebook CAPI |

### Padrão de definição

```python
from celery import shared_task

@shared_task
def minha_task(param):
    ...

# Com retry para integrações externas
@shared_task(bind=True, autoretry_for=(Exception,), retry_kwargs={'max_retries': 5, 'countdown': 900})
def task_com_retry(self, param):
    ...
```

Agendamentos periódicos → `CELERY_BEAT_SCHEDULE` em `leads/leads/settings.py`. `leads/celery.py` carrega as opções com `namespace='CELERY'`, que mapeia `CELERY_BEAT_SCHEDULE` para `beat_schedule` do Beat.

### Side-effects assíncronos

Operações que **não precisam bloquear o save** (sync externo, notificações, CAPI) devem ir para Celery, disparadas por signal ou pela view:

```python
from functools import partial
from django.db import transaction

# Publicar somente depois do commit; nao enfileirar registros revertidos.
transaction.on_commit(
    partial(sync_empreendimento_to_netiv_task.delay, instance.id),
    robust=True,
)
```

Use callback robusto quando a falha do broker não deve invalidar a operação de negócio já confirmada. Isso registra a falha, mas não constitui outbox durável nem garante reenvio; efeitos externos de entrega obrigatória precisam de estado persistido e recuperação própria. O signal legado de criação de leads em `chats/signals.py` segue esse padrão.

**Regra:** `.update()` no queryset **não dispara signals**. Use isso de propósito para evitar loops (ex.: gravar `netiv_id` após POST no NETIV).

---

## Signals

### Registro

Signals ficam em `<app>/signals.py` e são importados no `ready()` do `AppConfig`:

```python
# salesmanagement/apps.py
def ready(self):
    import salesmanagement.signals
```

### Quando usar

| Caso | Exemplo |
|---|---|
| Invalidar cache | `clients/models.py` — `post_save` em `User` |
| Disparar task assíncrona | `salesmanagement/signals.py` — sync NETIV |
| Integração pós-criação | `chats/signals.py` — envio para Garbin Facilita |

### Regras

1. Signals devem ser **rápidos** — delegue trabalho pesado ao Celery.
2. Envolva `.delay()` em try/except para não quebrar o save.
3. Evite loops: se a task grava de volta no model, prefira `.update()` em vez de `.save()`.
4. Side-effects condicionais (por company, provider) ficam no signal, não espalhados em views.

---

## Configuração administrável (singleton)

Para configs que precisam mudar sem redeploy (URLs, secrets de integração), use model singleton:

```python
class MinhaConfig(models.Model):
    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
```

Referência: `pages/models.py` — `NetivConfig`.

Prioridade de valores sensíveis: **Admin → variável de ambiente → default vazio**.

Limite o Admin a um único registro (`has_add_permission` retorna `False` se já existir).

### Segurança de campos relacionados no Admin

Em telas de integração, um campo de relação não deve oferecer atalhos de adicionar, editar, excluir ou abrir o objeto relacionado quando isso puder levar o operador para fora do fluxo aprovado. Use um mixin de `ModelAdmin` que desabilite `can_add_related`, `can_change_related`, `can_delete_related` e `can_view_related` no `RelatedFieldWidgetWrapper`, inclusive nos inlines. O mixin remove os atalhos visuais; as permissões dos models continuam sendo a barreira de segurança.

Referência: `pages/cvcrm_admin.py` — `NoRelatedShortcutsMixin`.

---

## Integrações externas

| Integração | App responsável | Doc |
|---|---|---|
| NETIV | `pages` (`netiv_*.py`) | _(criar `integrations/netiv.md`)_ |
| Meta Ads / CAPI | `providers`, `precadastro` | [meta-ads-api.md](../integrations/meta-ads-api.md) |
| AWS S3 / SES | `clients/awshelper.py` | — |
| CV CRM | `pages`, `providers/cvcrm.py` | [cvcrm.md](../integrations/cvcrm.md) |

**Padrão para nova integração:**

1. Client HTTP dedicado (`<servico>_api_client.py`) ou helper no app responsável.
2. Config sensível via singleton Admin ou env var — nunca hardcoded em produção.
3. Tasks Celery para operações longas ou com retry.
4. Doc em `docs/integrations/<nome>.md`.
5. Webhooks recebidos em view dedicada com validação de assinatura/token.

---

## Datetime e timezone

```python
USE_TZ = True
TIME_ZONE = 'America/New_York'  # padrão da aplicação; Company.time_zone pode substituir
```

Persista instantes conscientes de fuso (`timezone.now()`) e use `timezone.localdate()`/`timezone.localtime()` para regras de calendário e apresentação. `CompanyTimezoneMiddleware` ativa o IANA timezone da equipe autenticada; formulários e agenda trabalham no horário local dessa equipe. Não use `datetime.now()` nem interprete uma data de formulário sem o timezone ativo. A decisão e a preservação de timestamps existentes estão em `docs/decisions/011-timezone-por-equipe.md`.

---

## Static files e mídia

| Ambiente | Static | Mídia |
|---|---|---|
| Dev | `pages/static/` servido localmente | `MEDIA_ROOT` local |
| Prod | S3 via `collectstatic` + `collectfasta` | S3 |

Uploads de documentos usam helpers como `pages/helper.upload_archive` e `clients/awshelper.S3Helper`.
`upload_archive` valida a extensão pelo `os.path.splitext` do nome original contra `ALLOWED_UPLOAD_EXTENSIONS` (`csv, doc, docx, jpeg, jpg, pdf, png`). Até out/2026 usava os 3 últimos caracteres do nome após `slugify`, o que recusava `.jpeg`.

---

### Auditoria histórica com posição atual

Quando uma regra precisa preservar autoria e também oferecer um estado atual consolidado, separar as responsabilidades: um model de eventos append-only com snapshots dos dados relevantes e um model de posição atual com referência ao evento vigente. A escrita deve ser transacional, idempotente por chave da operação e protegida por revisão/lock. Não depender de `modified_date` de uma tabela operacional nem de texto livre de histórico para reconstruir autoria. Dados legados devem ser marcados como desconhecidos, sem atribuição presumida.

Para histórico visual de agendamentos, manter a linha histórica e a linha atual
em `LeadSchedule`: a primeira recebe snapshot imutável e timestamp de
arquivamento; a segunda recebe novo ID e aponta para a anterior. Consultas
operacionais devem filtrar `.active()` explicitamente; auditoria, reconciliação
e calendário histórico podem consultar `.historical()` ou ambos. Nunca usar o
registro arquivado como alvo de atualização nem copiar a atribuição antiga para
o novo. Preservar idempotência/revisão do serviço de domínio e não inferir
detalhes que não existam no snapshot legado.

## Exportação externa gradual e isolada

Para exportações em lote com efeitos externos não idempotentes, manter ledger local único por entidade + destino remoto; limitar tentativas numa janela persistente compartilhada entre schedule/manual e credenciais do mesmo destino; espaçar chamadas; enviar por fila/worker exclusivo com concorrência 1; e executar POST fora de transações de banco e do request web. Falha de comunicação deve encerrar o lote; resposta incerta não deve ser repetida automaticamente. Aplicar circuit breaker persistente por conexão, orçamento/pausa `Retry-After` por destino e revisão explícita para reabrir após bloqueio. Se estado/lock/worker estiver indisponível, falhar fechado — sem fallback síncrono no web.

Referência: exportação CV CRM em `providers/cvcrm.py`, `pages.tasks.export_cvcrm_leads_task`, `CvCrmExportState` e `CvCrmEndpointBudget`.

## Publicação e recuperação de tarefas CV CRM

Publicações da integração usam timeouts explícitos e não fazem retry automático do transporte. O estado é gravado antes de publicar; um token de execução impede mensagens atrasadas de sobrescrever tentativas novas. Esperas longas (`Retry-After`) são persistidas no banco e republicadas quando vencem.

Importações preservam atomicidade, mas gravação é feita em lotes e comparação textual de sugestões ocorre fora de transações. O escopo é revalidado antes de salvar. O verificador marca estados abandonados somente depois de confirmar que o lock está livre; nunca repete um POST incerto.

Exceção operacional acordada para o CV CRM: um único `cvcrm-worker`, concorrência/prefetch 1, consome `cvcrm_export` e `cvcrm_sync`. Importação pode atrasar envio. Não aumentar concorrência nem usar fallback web para esconder backlog. Se prioridade separada for necessária, planejar workers separados e atualizar a configuração da produção.

Referência: `providers/cvcrm_runtime.py`, `providers/cvcrm.py`, tasks CV CRM em `pages/tasks.py` e serviço `cvcrm-worker`.

## Transações com lock de linha (distribuição)

Fluxos que travam Central, Company, roleta ou lead devem usar
`distributions.concurrency.distribution_transaction("<operação>", ...)` em vez
de `transaction.atomic()`. O helper aplica `lock_timeout`, `statement_timeout`
e `application_name` só na transação, com valores do singleton
`DistributionRuntimeConfig`. Disputa de lock vira `DistributionBusy` depois do
rollback.

- Operação de uma equipe: `lock_central_shared(central_id)` e depois
  `select_for_update(of=('self',))` em Company → roleta → lead.
- Operação que afeta a Central inteira (agenda): `FOR UPDATE` na Central.
- Capture `DistributionBusy` **fora** do bloco e responda `503` ou com aviso.
  Não repita a escrita automaticamente.
- Chamadas externas e push só via `transaction.on_commit` ou Celery.

Decisão: [ADR-006](../decisions/006-escopo-locks-distribuicao.md).

---

## Tratamento de erros

- Não engolir exceção com `print(ex)` ou `pass` em chamadas a integrações (AWS, Meta, Webropay, webhooks): use `logger.exception("[Integração] contexto %s", id)` (logger do módulo, `logger = logging.getLogger(__name__)`). `print` não vira log de erro no CloudWatch nem aparece no trace; foi assim que a falha de envio de e-mail do SES ficou invisível no incidente de 01–02/10/2026 (ADR-004).
- `except` com exceção **específica e esperada** (`DoesNotExist`, `ValueError` de parse, `EmptyPage`) pode seguir sem log.
- Objeto que pode não existir ou estar fora do escopo do usuário: `filter(...).first()` + 404/redirect, não `.get()` solto (vira 500).

## Checklist para mudanças novas

Antes de abrir PR, verifique:

- [ ] Modelo no app de domínio correto (não no BFF)
- [ ] Querysets filtrados por escopo (`company` / `central`)
- [ ] Validação de entrada separada da serialização de saída (BFF)
- [ ] Cache invalidado se adicionou/leu cache
- [ ] Side-effects pesados em Celery, não no request cycle
- [ ] Signal registrado em `apps.py` se criou signal
- [ ] Doc atualizada (`modules/`, `integrations/`, `api/` ou este arquivo)
- [ ] Model alterado? `makemigrations` + `migrate` rodados e testados localmente antes do commit (produção só aplica migrations já commitadas — ver ADR-003)

---

## Próximos documentos sugeridos

| Documento | Motivo |
|---|---|
| ADR-001: camadas BFF vs API legada | Formalizar quando criar endpoint em cada camada |
| `modules/clients.md` | Multi-tenancy e permissões em detalhe |
| `modules/chats.md` | Pipeline de leads (`Context`, `Condition`) |
| `integrations/netiv.md` | Fluxo SSO, webhook, sync |
