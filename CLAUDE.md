# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## REGRA FIXA — Mercado imobiliário americano

**Nenhuma funcionalidade nova pode ser implementada com base nas regras comerciais do mercado imobiliário brasileiro — somente o mercado imobiliário americano (US real estate).**

Isso vale para fluxo comercial (oferta/earnest money/escrow/mortgage, nunca SAC/Price/FGTS/ITBI), dados (USD, ZIP/state, telefone +1, inglês; nunca CPF/CNPJ/CEP/R$/+55 como default), integrações (ecossistema americano; não ampliar CV CRM, Webropay, Ranking de Vendas, Facilita, GrupoZap/OLX/Imovelweb) e compliance (Fair Housing Act, Special Ad Category em anúncios, TCPA, RESPA). O legado brasileiro existente está em desinvestimento e não serve de base para código novo. Decisão completa: `docs/decisions/009-mercado-imobiliario-americano.md`.

## Documentação incremental (obrigatório)

A pasta `/docs` contém documentação viva que cresce junto com o código.

**Regra:** toda sessão que altera comportamento, contrato ou arquitetura **deve incluir atualização de documentação na mesma sessão** — não deixe para depois. Isso vale para features novas, mudanças em features existentes e integrações.

Consulte `docs/architecture/patterns.md` para padrões arquiteturais antes de implementar.

### O que documentar

| Tipo de mudança | Onde documentar |
|---|---|
| **Feature nova** (fluxo, tela, endpoint, task, model) | `docs/modules/<app>.md` — criar se não existir |
| Integração com API externa (Meta, NETIV, BNA…) | `docs/integrations/<nome>.md` |
| Regras de negócio ou fluxo de um app Django | `docs/modules/<app>.md` |
| Decisão arquitetural importante (por que X e não Y) | `docs/decisions/<NNN>-<slug>.md` |
| Padrão ou convenção transversal nova | `docs/architecture/patterns.md` |
| Endpoint REST novo ou com contrato alterado | `docs/api/<app>.md` |

### Features novas — checklist mínimo

Ao implementar uma feature nova, documente **no mínimo**:

1. **O que faz** — uma frase de responsabilidade
2. **Quem dispara** — usuário, webhook, Celery Beat, outro serviço
3. **Fluxo principal** — passos em ordem (pode ser prosa curta)
4. **Modelos, tasks ou endpoints envolvidos** — com paths relevantes
5. **Side-effects** — cache invalidado, signals, tasks enfileiradas, eventos externos (CAPI, NETIV…)
6. **Decisões não óbvias** — por que foi feito de um jeito e não de outro

Se a feature expõe API REST, inclua também método, path, auth e formato de request/response em `docs/api/<app>.md`.

### Critério de "mudança significativa"

Documente se **qualquer** destes for verdadeiro:

- Um dev novo precisaria ler o código para entender o que mudou e por quê
- Comportamento visível ao usuário ou a integrações externas mudou
- Contrato de API (path, payload, auth) mudou
- Novo model, signal, task ou webhook foi adicionado
- Regra de negócio nova ou alterada

**Não precisa documentar:** refatorações internas sem mudança de comportamento, renomeações cosméticas, ajustes de estilo.

### Como criar ou atualizar

1. Encontre a pasta correta em `docs/` (veja tabela acima)
2. Se for doc novo: copie o `_template.md` da pasta, renomeie e preencha só as seções relevantes
3. Se o doc já existe: adicione ou atualize a seção correspondente (não reescreva o arquivo inteiro)
4. Adicione ou atualize a linha na tabela do `docs/README.md`
5. Se introduziu padrão reutilizável, atualize também `docs/architecture/patterns.md`

### Ao finalizar uma tarefa de código

Antes de considerar a tarefa concluída, confirme:

- [ ] Doc criada ou atualizada na pasta correta
- [ ] `docs/README.md` atualizado se houve doc novo
- [ ] Feature nova tem fluxo e side-effects descritos
- [ ] Endpoint novo ou alterado documentado em `docs/api/` (se aplicável)
- [ ] Se algum `models.py` foi alterado: `makemigrations` e `migrate` rodados e testados localmente (ver seção abaixo)

---

## Migrations (obrigatório antes de qualquer commit)

O entrypoint de produção (`docker-entrypoint.sh`) **não roda `makemigrations`** — só aplica migrations já commitadas (ver `docs/decisions/003-migrate-lock-entrypoint.md`). Isso significa que gerar e validar a migration é responsabilidade do dev, antes do commit, nunca do deploy.

**Regra:** sempre que um `models.py` (ou `models/*.py`) for alterado, antes de commitar:

```bash
docker compose exec web python leads/manage.py makemigrations
docker compose exec web python leads/manage.py migrate
```

1. Rode `makemigrations` e revise o arquivo gerado (nome, campos, `db_index`, defaults).
2. Rode `migrate` no banco de dev e confirme que aplica sem erro.
3. Adicione o(s) arquivo(s) de migration ao commit junto com a mudança de model — nunca separado.

Isso é reforçado por um hook de pre-commit versionado em `.githooks/pre-commit`, que bloqueia o commit se houver mudança de model sem migration correspondente, ou se a migration não aplicar limpo no banco de dev. Instalação (uma vez, por dev):

```bash
cp .githooks/pre-commit .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
```

---

## Project Overview

**PROXIA** is an independent Django CRM project bootstrapped from a frozen legacy Django codebase at the frozen master SHA recorded in `docs/architecture/proxia-local-development.md`. Existing apps and integrations are inherited legacy code; the PROXIA plan determines what is adapted, replaced, or removed.

## Development Environment

Use only the isolated PROXIA Compose file for local development. It has a private PostgreSQL volume and Redis service, blocks outbound traffic from Django, sends e-mail to the console, and does not start Celery workers/Beat or mount NETIV. A separate Nginx container exposes local HTTP access.

```bash
# Start the isolated local stack
docker compose -f docker-compose.proxia.yml up --build

# Apply migrations explicitly to the local database
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py migrate

# Run tests
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py test

# Stop services without deleting the database volume
docker compose -f docker-compose.proxia.yml down
```

The web server runs on `http://127.0.0.1:8010`. Do not use the inherited legacy Compose files for PROXIA development.

## Database Management

```bash
make backup                         # Create timestamped SQL backup in Scripts/
make restore                        # Restore most recent backup
make restore FILE=Scripts/file.sql  # Restore specific file
make list-backups                   # List available backups
```

## Architecture

Documentação detalhada de padrões: `docs/architecture/patterns.md`.

### Django project root
`leads/` — the Django project root. `manage.py` lives here.  
`leads/leads/` — project settings, URL root, Celery config, WSGI.

### URL routing (`leads/leads/urls.py`)
| Prefix | App |
|---|---|
| `/` | `pages` (main CRM views) |
| `/auth/` | `clients` (login/auth) |
| `/precadastro/` | `precadastro` (pre-registration flow) |
| `/bff-mobile/v1/` | `bff_mobile` (mobile app REST API) |
| `/bff-crm/v1/` | `bff_crm` (CRM REST API for proposals/contracts) |
| `/api/v1.x/` | `api` (legacy API), `api/v2/` (NETIV JWT-protected API) |
| `/bff-internal/salesmanagement/` | `salesmanagement` |
| `/bankmanagement/` | `bankmanagement` |
| `/public/website/` | `website` |
| `/admin/` | Django admin |

### Django apps

- **`clients`** — Core auth/permissions. Custom `User` (extends `DjangoUser`) with `Central` and `Company` FKs. `Central` is a top-level org unit; `Company` is a team within a Central. User roles are determined by Django Groups: `centrais`, `clientes`, `credito`, `contrato`, `vendas`, `operadores`. Also contains `NetivEnterprise` (mirror of NETIV developments mapped to a Company).

- **`chats`** — The lead/conversation model. `Context` is the central entity (a lead/chat thread). `Condition` defines pipeline statuses with `flow` (top/mid/end). `Message` stores individual chat messages.

- **`pages`** — Main CRM views (the web interface). Also owns NETIV integration: `netiv_api_client.py`, `netiv_sso.py`, `netiv_webhook.py`, `netiv_utils.py`. `NetivConfig` (singleton model) holds NETIV API URLs/secrets configurable via Django Admin. `NetivSyncLog` tracks sync history.

- **`salesmanagement`** — Real estate sales pipeline: `Empreendimento` (development/project), `Block`, `Unit`, `Reservation`, `Proposal`, `Contract`. Commission management via `commission_templates.py`.

- **`precadastro`** — Pre-registration form. `CadastroPessoa` links to `Context`. Sends events to Facebook Conversions API via a Celery task on save.

- **`bff_mobile`** — REST API for the mobile app. Uses DRF with custom token authentication (`authentication.py`).

- **`bff_crm`** — REST API for CRM-specific flows (proposals, contracts, document uploads).

- **`api`** — Legacy REST API (`v1.0`, `v1.1` for leads). `api/v2/` is protected by JWT and serves NETIV integration endpoints (units, reservations, lead data).

- **`bankmanagement`** — Bank/financing related views.

- **`distributions`** — Lead distribution logic and Facebook ad campaign distributions.

- **`providers`** — External provider integrations. Management commands for Facebook Ads sync, lead redistribution, BNA webhook.

- **`website`** — Public-facing website views.

- **`marketing`** — Marketing campaign management.

- **`blog`** / **`trainings`** — Content/training modules.

### Caching pattern
Redis is used extensively for caching. Key pattern: `cache.get(f"user.{pk}")`, `cache.set(...)`, `cache.delete(...)`. Cache is invalidated via `signals.post_save`. User, company, and lead data is cached; invalidation happens in model `post_save` signals in `clients/models.py` and `chats/models.py`.

### Celery
Tasks are defined with `@shared_task` in each app's `tasks.py`. The Celery app is defined in `leads/leads/celery.py`. Scheduled tasks (Celery Beat) are configured in `settings.py` under `CELERY_BEAT_SCHEDULE`. The worker command: `celery -A leads worker -l INFO -E`.

### NETIV integration
NETIV is an external AI chatbot. The Django platform:
1. Syncs developments (`NetivEnterprise`) daily at 23:50 via `sync_netiv_enterprises_task`
2. Receives leads via push webhook (NETIV pushes to `/api/v2/`)
3. Authenticates operators into NETIV via SSO JWT (`netiv_sso.py`)
4. Configuration is managed via the `NetivConfig` singleton in Django Admin (no redeploy needed to change URLs/secrets)

### Static files
- **Dev**: Served locally from `pages/static/`
- **Prod**: Uploaded to AWS S3 via `collectstatic` with `collectfasta` for incremental uploads

### Environment
All secrets and connection strings are passed via environment variables (`.env` file for Docker Compose). Key vars: `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `REDIS_URL`, `DEBUG_CHECK`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_ASSETS_BUCKET`.

`USE_TZ = True` — timestamps are timezone-aware and stored as instants. The app default is `America/New_York`; authenticated requests activate `Company.time_zone`, configurable per team in Company admin.
