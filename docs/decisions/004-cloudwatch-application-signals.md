# ADR-004: Observabilidade com CloudWatch Application Signals

Data: **01/out/2026**  
Status: **Aceita**

---

## Contexto

Não havia nenhum monitoramento de aplicação em produção: sem métricas por endpoint, sem rastreamento de erros (o `sentry-sdk` está no código, mas `SENTRY_DSN` nunca foi configurado) e sem access log (Traefik e ALB com logs desligados). Na investigação de timeouts relatados por usuários em 01/out/2026, só havia métricas agregadas do ALB para olhar — impossível saber quais endpoints estavam lentos ou falhando.

---

## Decisão

Instrumentar o `proxia-web` com **AWS Distro for OpenTelemetry** (`aws-opentelemetry-distro`) enviando para o **CloudWatch Application Signals** via um container do CloudWatch Agent na rede `proxia-net`. A instrumentação é ligada/desligada só por env (`OTEL_AWS_APPLICATION_SIGNALS_ENABLED=true`) — a imagem sem essa env se comporta exatamente como antes.

O SDK é inicializado no hook `post_fork` do gunicorn (`leads/gunicorn.conf.py`), dentro de cada worker, em vez de usar o wrapper `opentelemetry-instrument` no master.

---

## Alternativas consideradas

| Alternativa | Por que foi descartada |
|---|---|
| `opentelemetry-instrument gunicorn ...` (wrapper no master) | O SDK sobe no processo master e as threads de export não sobrevivem ao fork dos workers; o padrão recomendado pelo OpenTelemetry para gunicorn é inicializar no `post_fork` |
| Sentry (já no `requirements.txt`) | Melhor para stack trace/erro individual, mas não dá métricas por endpoint/latência/dependências sem plano pago de performance; pode ser ligado depois em paralelo, não conflita |
| `aws-opentelemetry-distro` 0.17+ (inclusive a mais recente, 0.21.0) | Exigem `urllib3>=2.7`, incompatível com `requests==2.28.2` e `boto3==1.26.98` (botocore preso a `urllib3<1.27`). 0.16.0 é a mais recente sem essa exigência. Subir boto3/requests junto ampliaria demais o risco da mudança |

---

## Consequências

**Positivas:**
- Por operação (`GET bff-mobile/v1/leads/`, `GET login/`…): volume, latência p50/p90/p99, `Error` (4xx) e `Fault` (5xx), no console do CloudWatch → Application Signals
- Traces no X-Ray com as chamadas ao Postgres, Redis, `requests` (NETIV, Meta…) e boto3 (S3/SES) de cada requisição
- `db.statement` sai com placeholders (`%s`), sem os valores dos parâmetros — não vaza dado de lead
- Liga/desliga sem rebuild: basta remover as envs `OTEL_*` do stack no Portainer

**Negativas / trade-offs:**
- Overhead de CPU/memória por worker (pequeno, mas existe)
- Custo variável de CloudWatch/X-Ray proporcional ao volume de requisições
- Distro fixado numa versão antiga (0.16.0) até o upgrade de `boto3`/`requests`
- Rotas sem match (404 de scanners) viram operações pelo primeiro segmento do path (`GET /wp-admin`); o CloudWatch Agent agrega o excesso em `AllOtherOperations`
- `/health/` (healthcheck do Docker, a cada 20s) excluído via `OTEL_PYTHON_DJANGO_EXCLUDED_URLS=health`
- `proxia-celery` instrumentado depois (ver seção "Celery" abaixo)

---

## Configuração em produção (stack `proxia-web` no Portainer)

```
OTEL_AWS_APPLICATION_SIGNALS_ENABLED=true
OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=botocore,boto3
OTEL_PYTHON_DISTRO=aws_distro
OTEL_PYTHON_CONFIGURATOR=aws_configurator
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://cloudwatch-agent:4316/v1/traces
OTEL_AWS_APPLICATION_SIGNALS_EXPORTER_ENDPOINT=http://cloudwatch-agent:4316/v1/metrics
OTEL_METRICS_EXPORTER=none
OTEL_LOGS_EXPORTER=none
OTEL_TRACES_SAMPLER=parentbased_always_on
OTEL_PYTHON_DJANGO_EXCLUDED_URLS=health
OTEL_RESOURCE_ATTRIBUTES=service.name=proxia-web,deployment.environment=production,aws.log.group.names=/proxia/proxia-web
OTEL_PYTHON_LOG_CORRELATION=true
DJANGO_SETTINGS_MODULE=leads.settings
```

`DJANGO_SETTINGS_MODULE` precisa estar no env (e não só no `setdefault` do `wsgi.py`) porque o instrumentor do Django lê `settings.MIDDLEWARE` no `post_fork`, antes do `wsgi.py` ser importado.

Infra fora deste repo: stack `cloudwatch-agent` no Portainer (mesma rede `proxia-net`, credenciais via instance role `proxia-workload-node-role` + `CloudWatchAgentServerPolicy`) e Application Signals habilitado na conta (`aws application-signals start-discovery`).

---

## Logs no CloudWatch com trace ID (02/out/2026)

Os logs do container `proxia-web` vão para o log group **`/proxia/proxia-web`** (log driver `awslogs` no compose do stack, retenção de 30 dias). Com `OTEL_PYTHON_LOG_CORRELATION=true`, o instrumentor de logging injeta `otelTraceID` em cada `LogRecord`, e o `TraceContextFilter` (`leads/leads/log_filters.py`) acrescenta ` trace_id=<id>` nos formatters `verbose` e `security`. O `aws.log.group.names` no `OTEL_RESOURCE_ATTRIBUTES` diz ao Application Signals qual log group pertence ao serviço (aba **Logs** e logs correlacionados no trace).

- O id no log é o trace id do OpenTelemetry (32 hex); no X-Ray ele aparece como `1-<8 primeiros>-<24 restantes>`.
- Só logs emitidos **durante** a requisição levam o id. O `Not Found: ...` / `Internal Server Error: ...` do logger `django.request` é emitido depois que o middleware do OTel fecha o span, então sai sem id. `print()` também sai sem id (não passa pelo logging).
- Sem OTel (Celery, dev), `trace_ctx` fica vazio e a linha é idêntica à anterior.
- O driver `awslogs` está em `mode=non-blocking`: se o CloudWatch ficar indisponível, linhas de log são descartadas (buffer de 4 MB) em vez de travar o stdout do gunicorn. `docker logs`/Portainer continuam funcionando (dual logging do Docker).

---

## Celery (02/out/2026)

O worker `proxia-celery` usa a mesma imagem e é instrumentado em `leads/leads/celery.py`, também só com `OTEL_AWS_APPLICATION_SIGNALS_ENABLED=true`:

- **`worker_process_init`** inicializa o SDK em cada processo filho do pool prefork (equivalente ao `post_fork` do gunicorn).
- O contexto do trace vai nos headers da mensagem: um webhook que enfileira uma task gera **um único trace** `proxia-web` → `proxia-celery`, com as queries/chamadas externas feitas pela task.
- **Nome dos nós no mapa**: sem ajuda, o Application Signals mostra o envio da task e o consumo da fila como `UnknownRemoteService` (o instrumentor do Celery não define `messaging.system`). Receivers em `before/after_task_publish` marcam o span PRODUCER com `aws.remote.service=proxia-celery` / `aws.remote.operation=<nome da task>`, e em `task_prerun/postrun` o span CONSUMER com `celery-broker` / `consume <fila>`. Ficam nos dois signals de cada par porque a ordem de registro em relação ao instrumentor varia (no gunicorn o `celery.py` é importado de dentro do `initialize()`); o filtro por `SpanKind` impede marcar o span errado.
- **Limitação do ADOT**: span que é raiz local e não é SERVER vira `InternalOperation` (`get_ingress_operation`, sem override). Então nas métricas do serviço `proxia-celery` todas as tasks ficam agregadas numa única operação `InternalOperation`. O detalhe por task está nos traces (`run/<task>`) e, do lado do `proxia-web`, na aba Dependências (`proxia-celery` por nome de task).
- Envs do stack `proxia-celery`: as mesmas do `proxia-web`, com `service.name=proxia-celery` e sem `OTEL_PYTHON_DJANGO_EXCLUDED_URLS`.
- **Celery Beat não roda em produção** (não há `-B` no worker nem container de beat no Portainer), então não há tasks periódicas a instrumentar; o `CELERY_BEAT_SCHEDULE` (`sync_netiv_enterprises_task`) hoje não é executado em produção.

---

## Incidente: instrumentação do botocore quebrou S3/SES (01–02/out/2026)

Com o ADOT 0.16.0 ligado, **toda chamada boto3** (S3, SES…) falhava com `AttributeError: '<Client>' object has no attribute '_get_credentials'`. O patch do ADOT em `_make_api_call` (`amazon/opentelemetry/distro/patches/_botocore_patches.py`) chama `client._get_credentials()`, método que não existe no `botocore==1.29.165` instalado por causa do `boto3==1.26.98`.

- **Período**: web de 01/10 21:13 a 02/10 ~11:40; Celery de 01/10 22:12 a 02/10 ~11:40 (BRT).
- **Afetados**: exportação de relatório (task falhava no upload ao S3, e-mail nunca saía — sem erro visível, o `SESHelper` engole exceções), upload de documento na análise de crédito (500), importação de leads (500), e-mails do `SESHelper`.
- **Correção**: `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=botocore,boto3` nos stacks `proxia-web` e `proxia-celery` (verificado em produção: S3 e SES respondem 200 com o OTel ativo). Chamadas à AWS deixam de aparecer nos traces; o resto da instrumentação segue igual.
- **Não remover essa env** enquanto `boto3`/`botocore` não forem atualizados (botocore ≥ 1.31, que tem `_get_credentials`). Ao atualizar, testar um upload S3 e um envio SES com o OTel ligado antes de retirar a env.

---

## Arquivos afetados

- `leads/gunicorn.conf.py`
- `Dockerfile.production`
- `requirements.txt`
- `leads/leads/log_filters.py`, `leads/leads/settings.py` (`LOGGING`)
- `leads/leads/celery.py`
