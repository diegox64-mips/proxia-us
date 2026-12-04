# API — NETIV (`pages` e `api`)

Última revisão: **novembro/2026**

## Base de produção

Webhooks e API de serviço são publicados em `https://app.proxia.local`. Use os paths completos com barra final; não acrescente `/admin` nem envie essas chamadas para `admin.proxia.local`, cujo URLconf é exclusivo do Django Admin.

| Método | Path | Autenticação |
|---|---|---|
| POST | `/api/webhook/netiv-lead/` | `X-Webhook-Secret` ou JWT de serviço |
| POST | `/api/webhook/netiv-appointment/` | `X-Webhook-Secret` ou JWT de serviço |
| GET | `/api/v2/empreendimentos/` | Bearer JWT, `iss=netiv` |
| GET | `/api/v2/empreendimentos/<empreendimento_id>/` | Bearer JWT, `iss=netiv` |
| GET | `/api/v2/empreendimentos/<empreendimento_id>/units/` | Bearer JWT, `iss=netiv` |
| GET | `/api/v2/leads/` | Bearer JWT, `iss=netiv` |
| GET, PUT | `/api/v2/leads/<lead_id>/` | Bearer JWT, `iss=netiv` |
| GET, POST | `/api/v2/schedules/` | Bearer JWT, `iss=netiv` |
| PATCH | `/api/v2/schedules/<schedule_id>/` | Bearer JWT, `iss=netiv` |

As rotas estão em `pages/urls.py` e `api/urls_v2.py`, incluídas pelo URLconf principal. O JWT é validado com o segredo de `NetivConfig.get_sso_secret()` (Admin com fallback para `SSO_SHARED_SECRET`). Abrir uma API protegida no navegador sem autenticação pode retornar `401`, não uma tela administrativa.

As URLs administrativas e as chamadas de saída para o backend NETIV estão documentadas em [Integração NETIV](../integrations/netiv.md#endereços-de-produção).

## Autenticação

O webhook exige o header `X-Webhook-Secret` correspondente ao segredo NETIV configurado, ou `Authorization: Bearer <JWT>` emitido para o serviço NETIV.

## Endpoints

### `POST /api/webhook/netiv-lead/`

**Descrição:** cria ou atualiza um lead NETIV conforme a conversa/empreendimento recebido. O telefone é obrigatório. A autenticação e as respostas existentes permanecem inalteradas.

**Body (JSON):**

```json
{
  "phone": "11999999999",
  "name": "Maria Silva",
  "email": "maria@example.com",
  "enterprise_id": 123,
  "netiv_conversation_id": 789,
  "contact_id": 456
}
```

`email` é opcional. `name`, `enterprise_id`, `netiv_conversation_id` e `contact_id` seguem opcionais conforme o fluxo atual.

`contact_id` identifica o cadastro numérico de contato, não `external_contact_id`. Inteiros positivos ou strings decimais dentro de int64 são aceitos. Se o contato opcional estiver ausente/inválido, cria o lead com `netiv_contact_id=NULL` e advertência técnica sem incluir o valor bruto nos logs. Não há conversão de telefone/chave externa em ID. `netiv_conversation_id` e `enterprise_id`, quando informados, devem ser IDs numéricos válidos; caso contrário, responde `400`. JSON deve ser um objeto e telefone deve ser string não vazia.

A operação de banco do webhook é transacional. Conversas ou empreendimentos de outra Central retornam `200` com `action="skipped_other_central"` sem alterar leads. Equipe inconsistente com a Central retorna `422`. As tarefas disparadas pelo signal legado de criação são publicadas após commit e não fazem o webhook falhar por indisponibilidade do broker.

**Resposta 200 quando uma entrada é ignorada por nome inválido:**

```json
{
  "ok": true,
  "action": "skipped_invalid_name",
  "reason": "netiv_name_required",
  "detail": "Entrada NETIV ignorada: nome vazio ou apenas numérico."
}
```

Esse é um descarte de negócio, não uma falha transitória: o endpoint retorna sucesso HTTP para evitar retry automático. O resultado ocorre somente quando `Central.netiv_reject_invalid_name_enabled` está ativo e o nome está vazio, só tem espaços ou contém somente números/formatação telefônica. A entrada não cria nem atualiza lead.

Com nome válido, o endpoint preserva suas respostas existentes: `created` para criação; `duplicate_skipped` para a mesma conversa/empreendimento; `updated` quando o empreendimento mudou. A configuração de duplicidade de contato pode produzir `duplicate_skipped` quando encontrar telefone ou e-mail na mesma equipe.

**Erros comuns:**

| Status | Quando |
|---|---|
| `400` | JSON inválido/não objeto, telefone obrigatório ausente/não textual ou identificador obrigatório informado inválido |
| `401` | Segredo/JWT ausente ou inválido |
| `422` | Sem equipe mapeada para o empreendimento |
| `500` | Central NETIV não configurada |

A mensagem de erro de Central não configurada orienta a selecionar a Central receptora na Configuração Netiv do Django Admin, sem fornecer um path exclusivo do desenvolvimento.

## Notas de implementação

- A validação de nome ocorre antes da busca/alteração de Context.
- A decisão é por Central e o flag de nome começa desligado.
- O descarte não grava histórico nem expõe dados pessoais em logs.

## Contrato consumido do backend NETIV

`GET /api/service/conversations` (com fallback legado descrito na integração), autenticado por Bearer JWT `iss=django`, deve retornar cada conversa com `id`, `external_contact_id`, `contact_phone`, `customer_name` e, a partir desta revisão, `contact_id` numérico ou `null`. O campo é aditivo e não remove/altera `external_contact_id`.

O Django usa `id` para identidade/deduplicação da conversa e somente `contact_id` para o vínculo opcional do contato. A ausência desse novo campo em backend antigo não impede importar o lead. Os filtros de data/paginação enviados e demais campos do contrato permanecem os existentes.
