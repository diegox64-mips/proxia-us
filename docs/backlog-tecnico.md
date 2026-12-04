# Backlog Técnico — Melhorias e Otimizações

Itens identificados por auditoria de código em 2026-06-17. Nenhum item aqui é bloqueante,
mas todos têm impacto em performance, manutenibilidade ou qualidade de logs.

---

## Prioridade alta

### 1. Cache quebrado em `Central.getCompaniesFromCentral`
**Arquivo:** `leads/clients/models.py:80`

A linha de leitura do cache está comentada, então o método sempre vai ao banco mesmo que o cache esteja populado. É chamado em 9 lugares no projeto.

```python
# Linha comentada que precisa ser restaurada:
# companies = cache.get(f"central.{self.pk}.companies")
```

**Fix:** Descomentar o `cache.get` e garantir que o `cache.set` usa a mesma chave.

---

### 2. Queries N+1 em `pages/views.py` — `home()` e `report()`

**`home()` — linhas 280–295:** loop de companies e operators com 2 queries por item.
```python
for company in companies:
    Context.objects.filter(company=company).count()        # N queries
    Context.objects.filter(company=company).filter(...).count()  # + N queries
```
**Fix:** `Context.objects.filter(company__in=companies).values('company').annotate(total=Count('pk'), ...)`

**`report()` — linhas 1436–1501:** loop de Conditions e campanhas com `count()` por item.
**Fix:** `query.values('condition__name').annotate(total=Count('pk'))` e `query.values('campaign').annotate(...)`.

---

### 3. Queries N+1 em `pages/views.py` — distribuição (linhas 1676–1942)

`User.objects.get(pk=u)` e `Company.objects.get(pk=c)` chamados dentro de loops vindos do POST.

**Fix:** `User.objects.filter(pk__in=users).update(on_duty=True)` — elimina o loop inteiro.

---

### 4. `print()` de debug em produção

Substituir por `logger.debug()` / `logger.info()` — o módulo `logging` já está importado.

| Arquivo | Quantidade | Onde |
|---|---|---|
| `pages/views.py` | 12 | `report()`, `marketing_ads_campaign()`, `save_sale_data()` |
| `pages/netiv_api_client.py` | 5 | Sincronização NETIV |
| `providers/tasks.py` | 2 | Task `send_lead_to_garbinfacilita` |

---

## Prioridade média

### 5. Queries N+1 em `pages/tasks.py:85–89` — `export_reports()`

```python
for obj in queryset:
    ContextHistory.objects.filter(lead=obj, field='Obs.')  # 1 query por lead
```
**Fix:** `prefetch_related(Prefetch('contexthistory_set', queryset=ContextHistory.objects.filter(field='Obs.')))`

---

### 6. Queries N+1 em `bff_mobile/views.py:588–613` — `reports()`

Mesmo padrão do `pages/views.py:1436–1485` — N+1 e código duplicado ao mesmo tempo (ver item 8).

---

### 7. Queries N+1 em `salesmanagement/views.py:56–60,284–296`

`DocumentationAnalysis.objects.filter(reservations=res).first()` dentro de loop de reservas.

**Fix:** `prefetch_related('documentationanalysis_set')` no queryset de reservas.

---

### 8. Código duplicado — `history_context`

A lógica de histórico de contexto existe em 3 lugares com variações mínimas:
- `pages/views.py:3112`
- `bff_mobile/views.py:524`
- `api/views.py:345`

**Fix:** Extrair para função compartilhada em `chats/utils.py` ou `pages/helper.py`.

---

### 9. Código duplicado — lógica de relatório por condições

`pages/views.py:1436–1501` e `bff_mobile/views.py:588–613` implementam a mesma contagem por `provider`, `status`, `condition` e empresa.

**Fix:** Extrair para helper compartilhado (ex: `pages/report_helpers.py`).

---

### 10. Task Celery morta — `sync_netiv_leads_daily`

**Arquivo:** `pages/tasks.py:373`

Função definida mas comentada no `CELERY_BEAT_SCHEDULE` e sem nenhuma chamada. Parece rascunho substituído por `sync_netiv_leads_on_demand`.

**Ação:** Confirmar se pode ser removida e deletar.

---

## Infraestrutura e configuração de produção

Itens identificados em auditoria de `settings.py`, `docker-compose*.yml`, `Dockerfile*`,
`celery.py` e `docker-entrypoint.sh` em 2026-08-14, com foco em consumo de CPU/RAM/DB.
Contexto relevante: o cluster de produção roda hoje num único node `t4g.small`/`t4g.medium`
(2vCPU / 2-4GB) compartilhando etcd+control-plane+workloads (ver `docs/proxia-infraestrutura.md`
na pasta `Unic/docs`), e o RDS é `db.t4g.small`. RAM e CPU são recursos escassos — priorizar
ajustes que reduzem uso de processo/conexão antes de considerar escalar hardware.

### 17. `Dockerfile.production` não reflete o comando real de produção (CMD desatualizado)
**Arquivo:** `Dockerfile.production:23`

**Correção (14/ago/2026):** produção **não** roda `manage.py runserver` — o workload no Rancher
sobrescreve o `CMD` do Dockerfile com:
```
bash -c 'cd leads && gunicorn --bind :8000 --workers 3 --max-requests 500 leads.wsgi:application'
```
O `CMD` do `Dockerfile.production` (`manage.py runserver`) é só o que roda se alguém subir a
imagem sem esse override — hoje é um "modo dev" implícito e não documentado no repo, sustentado
inteiramente pela config do Rancher (fora do controle de versão). Isso é frágil: numa recriação
do workload, numa migração de painel (o cluster novo em `docs/proxia-infraestrutura.md` está em
andamento), ou se alguém reconstruir a imagem noutro contexto, é fácil perder esse override sem
perceber e cair de volta no dev server.

**Fix:** embutir o comando real de gunicorn como `CMD` do `Dockerfile.production`, pra imagem
já nascer correta por padrão, sem depender de override externo. Aproveitar pra fechar duas
lacunas do comando atual:
- Sem `--worker-class`/`--threads`: workers `sync` (default) atendem **1 requisição por vez
  cada** — com 3 workers, o teto de concorrência real é 3, e qualquer I/O bloqueante (NETIV, S3,
  Postgres) prende o worker inteiro até responder. `gthread` com poucas threads por worker
  aumenta a concorrência em chamadas de I/O sem multiplicar processos (RAM), relevante no node
  de 2vCPU/2-4GB.
- Sem `--max-requests-jitter`: os 3 workers reciclam (`--max-requests 500`) praticamente juntos,
  gerando um pico de restart simultâneo — jitter espalha isso.

```
CMD ["bash", "-c", "cd leads && gunicorn --bind :8000 --workers 3 --worker-class gthread --threads 2 --max-requests 500 --max-requests-jitter 50 --timeout 30 leads.wsgi:application"]
```

### 18. Celery worker sem limite de concorrência nem reciclagem de processo
**Arquivo:** `docker-compose.yml` / `docker-compose.dev.yml` (comando `celery -A leads worker -l INFO -E`)

Sem `--concurrency`, o pool prefork default usa `os.cpu_count()` processos, competindo por RAM
com o web e com o próprio control-plane do k8s no mesmo node. Falta também `--max-tasks-per-child`,
então processos que vazam memória (ORM, chamadas HTTP) nunca reciclam.

**Fix:** `--concurrency=2 --max-tasks-per-child=200`. Confirmar se `-E` (eventos) é consumido por
algo (Flower?) — se não, remover.

### 19. `django-redis` sem pool de conexões nem timeouts configurados
**Arquivo:** `leads/leads/settings.py:181-199` (`CACHES`)

Um único Redis atende cache, broker/result backend do Celery e sessões (`SESSION_ENGINE = cache`),
sem `CONNECTION_POOL_KWARGS` nem `SOCKET_CONNECT_TIMEOUT`/`SOCKET_TIMEOUT`. Com múltiplos workers
gunicorn (item 17), risco de conexões sem limite ou 500s se o Redis engasgar.

**Fix:** adicionar em `OPTIONS`: `"CONNECTION_POOL_KWARGS": {"max_connections": 50}`,
`"SOCKET_CONNECT_TIMEOUT": 5`, `"SOCKET_TIMEOUT": 5`.

### 20. `CELERY_RESULT_BACKEND` grava resultado de toda task sem uso aparente
**Arquivo:** `leads/leads/settings.py:202`, `leads/leads/celery.py`

Se nada consome `.get()`/`AsyncResult` das tasks, cada execução deixa uma chave de resultado
ocupando RAM do Redis à toa — recurso escasso no cluster atual.

**Fix:** setar `task_ignore_result=True` como default (ou por task), a menos que algum fluxo
realmente leia o resultado.

### 21. DRF sem `DEFAULT_PAGINATION_CLASS` global
**Arquivo:** `leads/leads/settings.py:224-229` (`REST_FRAMEWORK`)

Não há paginação default configurada. Não foram encontrados `pagination_class`/`ListAPIView`/
`ModelViewSet` no código — as views de API parecem manuais. Vale conferir se algum endpoint de
listagem retorna queryset inteiro sem filtro/limite (pico de RAM/CPU por request num CRM com
muitos leads).

### 22. `docker-entrypoint.sh` roda `makemigrations` + `migrate` + `collectstatic` a cada boot
**Arquivo:** `docker-entrypoint.sh`

Rodar `makemigrations --noinput` em produção é antipadrão (pode gerar migration não revisada
silenciosamente) e soma CPU/tempo de start a cada subida de pod. Se um dia houver mais de uma
réplica do `proxia-web`, múltiplos pods rodariam `migrate`/`collectstatic` em paralelo.

**Fix:** mover `makemigrations`/`migrate` para um passo de deploy separado (job único), deixando
o entrypoint do container só validar e subir o servidor.

### 23. `CONN_MAX_AGE` sem `CONN_HEALTH_CHECKS`
**Arquivo:** `leads/leads/settings.py:164-177` (`DATABASES`)

Conexões persistentes (`CONN_MAX_AGE=600`) que morrem por idle timeout do RDS ou restart só são
detectadas com erro na primeira query da requisição seguinte. Django 4.1+ suporta
`CONN_HEALTH_CHECKS=True` — barato de ligar.

---

## Integração Webropay — melhorias futuras

### 14. Gerar vencimento individual por parcela

**Arquivo:** `leads/providers/webropay_payload_builder.py`

Todas as parcelas recebem atualmente a mesma data de `installment_date`, embora a tela a apresente como vencimento da primeira parcela. Avaliar a regra financeira esperada e gerar as datas seguintes por parcela.

### 15. Tornar explícita a validação de responsáveis sem CPF

O fluxo de aprovação já alerta sobre CPF/CNPJ ausente ou inválido. O builder, por compatibilidade com o legado, filtra roles sem CPF; revisar se esse comportamento deve virar erro também no envio ou se a distribuição deve ser redistribuída.

### 16. Revisar identificação das parcelas

`idParcela` usa o `lead.id`, enquanto `idVenda` pode usar o `contract.id`. Confirmar se os identificadores externos devem compartilhar a mesma origem ou se é preferível omitir `idParcela` para o Webropay gerar o identificador.

---

## Prioridade baixa (limpeza)

### 11. Imports não utilizados

Limpeza de imports mortos nos seguintes arquivos. Use `autoflake` ou remova manualmente.

| Arquivo | Imports a remover |
|---|---|
| `pages/views.py` | `time`, `locale`, `urlopen`, `Sum`, `HttpResponseForbidden`, `mask_money` |
| `pages/tasks.py` | `app`, `os`, `time`, `django_config`, `Condition`, `AutomaticDistributionUser`, `AutomaticDistributionCompany`, `generate_uuid`, `Q`, `BadHeaderError`, `EmailMessage` |
| `providers/tasks.py` | `get` (requests), `app`, `datetime/timedelta`, `urlopen`, `User`, `Central`, `Company`, `CloudWatchLogs` |
| `api/views_netiv.py` | `Q`, `timezone`, `timedelta`, `Reservation`, `Proposal`, `Contract` |
| `bff_crm/views.py` | `os`, `serializers`, `Unit`, `Empreendimento`, `Reservation`, `LeadDocuments`, `views` |
| `bff_mobile/views.py` | `os`, `pytz`, serializers não usados, `logout`, `BasicAuthentication` |
| `salesmanagement/views.py` | `render`, `cache`, `csrf_exempt`, `BasicAuthentication`, `date` |
| `clients/models.py` | `unicode_literals`, `uuid`, `cached_property` |
| `salesmanagement/models.py` | `unicode_literals`, `Company` |
| `chats/models.py` | `unicode_literals`, `hashlib`, `date` |
| `website/views.py` | `pytz`, `timedelta`, `cache` |
| `clients/views.py` | `timedelta`, `SESHelper`, `Central`, `Company` |
| `precadastro/tasks.py` | `requests`, `time` |
| `precadastro/models.py` | `settings` |
| `api/views.py` | `base64` |

---

### 12. Arquivo morto — `distributions/views.py`

Contém apenas `from django.shortcuts import render`, sem nenhuma função. Pode ser deletado ou mantido vazio caso a app `distributions` venha a ter views no futuro.

---

### 13. `from __future__ import unicode_literals` em vários models

Desnecessário no Python 3. Presente em `clients/models.py`, `salesmanagement/models.py`, `chats/models.py` e outros.
