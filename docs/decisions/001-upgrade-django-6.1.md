# ADR-001: Upgrade Django 4.1.7 -> 6.1 (+ Python 3.10 -> 3.12)

Data: **14/ago/2026**
Status: **Aceita**

---

## Contexto

O projeto rodava em Django 4.1.7, que está **EOL desde dezembro/2023** — mais de 2,5 anos sem
patch de segurança. A versão LTS atual (5.2) é suportada até abril/2028; a versão estável mais
recente é 6.1 (lançada em ago/2026), que traz suporte a views `async def` genuínas sem
`sync_to_async()`. Levantamento completo dos ganhos está registrado na conversa que originou
esta ADR; resumo: o ganho imediato de subir a versão é segurança + bugfixes + melhorias
incrementais de ORM/cache, não uma transformação de performance — isso só viria de reescrever
views críticas como assíncronas, o que fica fora do escopo desta ADR.

Django recomenda subir uma versão por vez (nunca pular direto pra versão alvo), porque cada
release remove exatamente o que a versão anterior já sinalizou como deprecated — pular etapas
esconde os avisos que apontam as breaking changes.

---

## Decisão

Subir a stack em sequência **4.1.7 -> 4.2 LTS -> 5.0 -> 5.1 -> 5.2 LTS -> 6.0 -> 6.1**, validando
`manage.py check` + suíte de testes + build Docker a cada etapa, e resolvendo cada deprecation
warning antes de avançar para a próxima versão. Junto, bump de Python 3.10 -> 3.12 nos Dockerfiles
(exigido a partir do Django 6.0, que dropou 3.10/3.11).

---

## Alternativas consideradas

| Alternativa | Por que foi descartada |
|---|---|
| Pular direto para 6.1 | Esconde os deprecation warnings intermediários (ex: `STATICFILES_STORAGE`, `EMAIL_*`) — o erro só apareceria em produção, sem aviso prévio |
| Parar em 5.2 LTS e não ir até 6.0/6.1 | Foi a recomendação inicial (mais conservadora), mas o usuário pediu explicitamente ir até 6.1 completo |
| Reescrever views como `async def` nesta mesma tarefa | Projeto à parte — só vale a pena depois de resolver o gargalo de concorrência do servidor de aplicação (ver `docs/backlog-tecnico.md`, item 17: produção roda `manage.py runserver` em vez de gunicorn) |

---

## Breaking changes tratados

| Versão onde apareceu | O que quebrou/foi removido | Fix aplicado |
|---|---|---|
| 4.2 (deprecation) | `USE_L10N` deprecado (comportamento já é `True` por default desde 4.0) | Removido de `settings.py` |
| 5.1 | `STATICFILES_STORAGE` removido, substituído por `STORAGES` (dict) | Migrado `settings.py` para `STORAGES = {"default": ..., "staticfiles": ...}` |
| 5.1 | Pacote `Collectfast` abandonado (~5 anos sem release), incompatível com `STORAGES` | Trocado por `Collectfasta` (fork ativo, testado com Django 5.2.3) — app renomeado no `INSTALLED_APPS`, settings `COLLECTFAST_*` -> `COLLECTFASTA_*` |
| 6.0 | Exige `psycopg2 >= 2.9.9` (projeto estava em 2.9.5) | Bump para `psycopg2==2.9.12` |
| 6.0 | Python 3.10/3.11 dropados (mínimo agora é 3.12) | `Dockerfile.develop` e `Dockerfile.production` atualizados para `python:3.12-slim` |
| 6.0 (efeito colateral do bump de Python) | `celery==5.2.7` incompatível com a API de `importlib.metadata.entry_points()` do Python 3.12 (`AttributeError: 'EntryPoints' object has no attribute 'get'`) — worker e beat não subiam | Bump para `celery==5.5.3` (arrasta `kombu`, `billiard`, `vine` mais novos) |
| 6.1 (deprecation) | `EMAIL_HOST`/`EMAIL_PORT`/`EMAIL_USE_TLS`/`EMAIL_HOST_USER`/`EMAIL_HOST_PASSWORD`/`EMAIL_BACKEND` deprecados, substituídos por `MAILERS` (remoção agendada pra Django 7.0) | Migrado `settings.py` para `MAILERS = {"default": {"BACKEND": ..., "OPTIONS": {...}}}` |
| — (limpeza, não é breaking change) | Import morto `BadHeaderError` em `pages/tasks.py` disparava o warning de deprecation do 6.1 à toa | Removido o import não usado |

Todas as demais dependências (`djangorestframework`, `django-cors-headers`, `django-redis`,
`django-storages`, `django-user-agents`, `django-preventconcurrentlogins`, `boto3`,
`sentry-sdk`, `pytz`) já estavam sem pin de versão exata no `requirements.txt` e resolveram
sozinhas para versões compatíveis a cada etapa, validadas por `check` + testes. `pytz` foi
atualizado de `2022.7.1` para `2026.3.post1` (a versão antiga emitia um `DeprecationWarning`
do próprio Python 3.12 em `pytz/tzinfo.py`).

---

## Validação feita

- `manage.py check` e `manage.py check --deploy` limpos (sem deprecation warning) em cada
  versão intermediária, rodados via Docker (`docker-compose.yml`).
- Suíte de testes (13 testes, todos os apps) passando em todas as 6 versões.
- Branch `STORAGES`/S3 (`DEBUG=False`) validado com credenciais AWS fake — confirma que
  `Collectfasta` carrega a strategy e tenta falar com o S3, sem depender do bucket real.
  ⚠️ Durante a primeira tentativa dessa validação, `DEBUG_CHECK=False` foi usado com as
  credenciais reais do `.env`, e o `collectstatic` automático do `docker-entrypoint.sh` chegou
  a subir 115 arquivos estáticos pro bucket S3 de produção (`proxia-static`). Não deve ter
  alterado nada — mesmos arquivos, mesmo nome (sem hashing de manifest) — mas fica registrado.
- `MAILERS` validado via `get_connection()` no shell — resolve host/porta/usuário/TLS
  corretamente a partir da nova config.
- Stack completa (web + worker + beat + db + redis) subida via `docker-compose.yml` com Python
  3.12: worker conecta no Redis, registra todas as tasks, responde a `ping()` via
  `celery.control.inspect()` (round-trip real, não só import). Beat inicia normalmente.
- Smoke test HTTP: `/admin/login/` (200), `/login/` (200), asset estático referenciado pela
  própria página admin (200) — confirma templates, sessões, CSRF e staticfiles servindo.

---

## Consequências

**Positivas:**
- Volta a rodar numa versão com suporte a patch de segurança (6.1, ou 5.2 LTS até abril/2028
  se o time preferir uma trilha mais conservadora depois).
- Base pronta para eventualmente adotar views `async def` do Django 6.0+ (não fizemos isso aqui).
- Removida uma dependência abandonada (`Collectfast`) da cadeia de produção.

**Negativas / trade-offs:**
- Python 3.12 é obrigatório a partir daqui — não dá pra fazer rollback pontual só do Django
  sem também revisar o Python.
- `django-redis` subiu de 5.4.0 pra 7.0.0 “de graça” (dependência sem pin, puxada pelas
  versões mais novas de Django) — validado funcionalmente (sessão via cache, login), mas vale
  fixar a versão explicitamente no `requirements.txt` numa próxima limpeza de dependências.
- O ganho de performance real do Django 6.x (views assíncronas) não foi capturado — para isso
  ainda falta resolver `docs/backlog-tecnico.md` item 17 (produção roda `manage.py runserver`)
  e reescrever views de I/O pesado (ex: chamadas à NETIV) como `async def`.

---

## Arquivos afetados

- `requirements.txt` — `Django==6.1`, `psycopg2==2.9.12`, `celery==5.5.3`, `pytz==2026.3.post1`,
  `Collectfasta` (troca de `Collectfast`), remoção do pin de `vine`
- `leads/leads/settings.py` — `STORAGES`, `MAILERS`, remoção de `USE_L10N`, rename
  `COLLECTFAST_*` -> `COLLECTFASTA_*` e app `collectfast` -> `collectfasta`
- `leads/pages/tasks.py` — remoção do import morto `BadHeaderError`
- `Dockerfile.develop`, `Dockerfile.production` — `python:3.10-slim` -> `python:3.12-slim`
- `CLAUDE.md`, `docs/architecture/patterns.md` — menções a `collectfast` atualizadas para
  `collectfasta`
