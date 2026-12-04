# ADR-003: Lock de advisory para `migrate` no entrypoint de produção

Data: **02/set/2026**
Status: **Aceita**

---

## Contexto

O `docker-entrypoint.sh` rodava `makemigrations --noinput` e `migrate --noinput` a cada boot do container `web`, sem nenhum lock entre réplicas. Quando o `migrate` falhava, o script tentava uma sequência de fallbacks: `migrate --fake-initial pages`, `migrate --fake-initial` (sem escopo de app, afetando o projeto inteiro), criação manual da tabela `pages_netivconfig` via SQL cru com `INSERT` direto em `django_migrations`, e uma nova tentativa de `migrate`. Se tudo isso falhasse, o script seguia em frente e subia o Gunicorn mesmo assim.

Esse desenho causou uma falha em produção: a migration `chats.0122_context_phone_index` (um `AlterField` que adiciona `db_index=True` em `Context.phone`) tentou criar o índice `chats_context_phone_db4015fb`, mas esse índice já existia no banco (schema e `django_migrations` fora de sincronia) — `IntegrityError: duplicate key value violates unique constraint "pg_class_relname_nsp_index"`. A causa raiz mais provável é a ausência de qualquer coordenação entre réplicas/tentativas de boot rodando `migrate` ao mesmo tempo, combinada com o fallback `--fake-initial` (bare) mascarando o estado real das migrations em vez de expor o problema.

Além disso, `makemigrations --noinput` em produção é arriscado: gera migrations dentro do container em runtime, fora de controle de versão, caso os models divirjam do que foi commitado — o resultado nunca deveria ser gerado em produção, só em dev/CI.

A configuração do Compose também inicia `web`, `worker` e `beat` a partir da mesma imagem e do mesmo entrypoint. Como todos executavam migrations no boot e `statement_timeout` era de 5 segundos para toda conexão Django, os serviços de background podiam disputar o advisory lock e ter a espera cancelada antes da conclusão da migration.

---

## Decisão

1. Remover `makemigrations --noinput` do entrypoint de produção. Migrations são geradas e commitadas em dev, nunca em runtime.
2. Remover os fallbacks (`--fake-initial` cego, criação manual de `pages_netivconfig` via SQL cru). `pages_netivconfig` já é criada normalmente pela migration `pages.0001_initial`; o hack era redundante.
3. Envolver o `migrate` em um `pg_advisory_lock` do Postgres, adquirido e liberado dentro do mesmo processo Python (via `django.core.management.call_command`). Se múltiplas réplicas/tentativas de boot rodarem em paralelo, apenas uma executa o `migrate` de fato; as demais aguardam e, ao entrarem, não têm mais migrations pendentes.
4. Definir `statement_timeout = 0` apenas na sessão usada pelo setup/migrate, antes de adquirir o advisory lock. Isso permite que esperas pelo lock e migrations longas terminem sem cancelamento; conexões normais da aplicação continuam com o limite de 5 segundos.
5. Adicionar `set -e` ao script: uma falha real de `migrate` agora interrompe o boot do container em vez de subir o Gunicorn contra um schema incompleto.

```bash
./leads/manage.py shell -c "
from django.db import connection
from django.core.management import call_command

LOCK_ID = 727271

with connection.cursor() as cursor:
    cursor.execute('SET statement_timeout = 0')
    cursor.execute('SELECT pg_advisory_lock(%s)', [LOCK_ID])
    try:
        call_command('migrate', interactive=False)
    finally:
        cursor.execute('SELECT pg_advisory_unlock(%s)', [LOCK_ID])
"
```

Correção pontual aplicada no incidente: o índice já existente em produção foi confirmado como equivalente ao que a migration `chats.0122_context_phone_index` cria (`CREATE INDEX ... ON chats_context USING btree (phone)`), e a migration foi marcada como aplicada (`migrate chats 0122_context_phone_index --fake`) para sincronizar `django_migrations` com o schema real.

---

## Alternativas consideradas

| Alternativa | Por que foi descartada |
|---|---|
| Rodar `migrate` como um Job/initContainer separado do Deployment | Resolve o mesmo problema de forma mais "kubernetes-idiomática", mas exige mudança na infra de deploy (Rancher/K8s) fora do escopo deste repo; o lock a nível de aplicação resolve a corrida sem depender disso. |
| Manter os fallbacks, só corrigindo o `--fake-initial` para ter escopo por app | Os fallbacks continuariam mascarando dessincronias reais entre schema e `django_migrations` em vez de falhar de forma visível. |
| Ignorar e deixar o script como estava | O mesmo tipo de corrida pode se repetir em qualquer migration futura que crie índice/tabela, com múltiplas réplicas subindo ao mesmo tempo. |

---

## Consequências

**Positivas:**
- Migrations não são mais geradas em runtime.
- Falha real de `migrate` interrompe o boot (visível nos logs/alertas) em vez de subir a aplicação com schema incompleto.
- Múltiplas réplicas subindo simultaneamente não competem para criar o mesmo índice/tabela.

**Negativas / trade-offs:**
- `statement_timeout = 0` pode deixar o setup aguardando uma migration ou lock sem limite de tempo; a configuração vale somente para essa sessão de setup, não para consultas normais da aplicação.
- Se o Postgres estiver indisponível na aquisição do lock, o boot trava até timeout de conexão (comportamento aceitável — antes, um erro de conexão também impedia o `migrate`).
- O lock é por processo Python (via `manage.py shell -c`), não por Job de infraestrutura; não substitui uma estratégia de deploy com migration step dedicado, caso o projeto migre para isso no futuro.

---

## Arquivos afetados

- `docker-entrypoint.sh`
