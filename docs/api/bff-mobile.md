# API — `bff-mobile/v1/` (`bff_mobile`)

Última revisão: **novembro/2026**

API REST consumida exclusivamente pelo app mobile **PROXIA** (React Native / Expo). Código-fonte do app em `../../proxia-app-expo`.

---

## Autenticação

Token DRF via header `Authorization: Token <token>`.

O token é obtido no endpoint de login e deve ser enviado em **todas** as rotas protegidas (exceto `/auth/` e `/user/create/`). A classe de autenticação customizada é `bff_mobile.authentication.TokenAuthenticationClass`; ela popula `request.client` com o `User` autenticado (não `request.user`).

### Roles de usuário

O comportamento de vários endpoints muda conforme o `role` do usuário logado:

| Role | Grupo Django | Acesso |
|---|---|---|
| `centrais` | `centrais` | Todos os leads da Central; filtra por empresa |
| `clientes` | `clientes` | Todos os leads da Company; filtra por responsável |
| _(operador)_ | outros grupos | Apenas leads onde `responsible = usuário logado` |
| `recepcionistas` | `recepcionistas` | Sem acesso à API mobile; usa somente as telas web autorizadas |

O login não emite token para Recepcionista. A autenticação também rejeita tokens
existentes se uma conta receber o grupo após a emissão.

---

## Endpoints

### `POST /bff-mobile/v1/auth/`

**Descrição:** Login. Retorna token + dados do usuário.

**Body (JSON):**
```json
{ "username": "email@exemplo.com", "password": "senha" }
```

**Resposta 200:**
```json
{
  "user": { "name": "João", "role": "clientes" },
  "token": "abc123..."
}
```

**Erros comuns:**

| Status | Quando |
|---|---|
| `400` | Campos obrigatórios ausentes |
| `404` | Credenciais inválidas, usuário inativo, empresa/central inativa, ou plano vencido |

**Notas:**
- Se o usuário já tem token ativo, o token antigo é **deletado** e um novo é gerado.
- Usuários `proxia_user` exigem `company.max_date_plan > now()` para autenticar.
- Usuários com role `centrais` não podem se autenticar no mobile.

---

### `POST /bff-mobile/v1/auth/register-device-token/`

**Descrição:** Registra o token de push notification (Expo/APNs/FCM) do dispositivo no AWS SNS.

**Auth:** Token obrigatório.

**Body (JSON):**
```json
{ "device": "android", "token": "ExponentPushToken[...]" }
```

**Resposta 200:** vazio.

**Notas:** Cria ou atualiza `PushNotificationToken` do usuário para o `device_type` informado. Registra no tópico SNS `GeneralPushNotification`. Ao criar novo token, envia push de boas-vindas.

---

### `GET /bff-mobile/v1/leads/`

**Descrição:** Lista paginada de leads com filtros e metadados para popular os filtros do app.

**Auth:** Token obrigatório.

**Query params:**

| Parâmetro | Tipo | Descrição |
|---|---|---|
| `page` | int | Página (default: 1) |
| `limit` | int | Itens por página (default: 20) |
| `name` | string | Filtro por nome (icontains) |
| `phone` | string | Filtro por telefone (remove máscaras antes de filtrar) |
| `email` | string | Filtro por e-mail (icontains) |
| `campaign` | string | Filtro por campanha (exact) |
| `status` | int | PK da `Condition` |
| `provider` | string | Filtro por canal (`fb_mkt`, `site`, `off`) |
| `interesting` | int | PK da `InterestArea` |
| `last_update` | int | Tempo de atendimento em segundos (veja tabela abaixo) |
| `date` | string | Data de criação no formato `DD/MM/YYYY` |
| `responsible` | int/string | Para role `centrais`: PK da empresa; para `clientes`: PK do operador |

**Valores válidos de `last_update`:**

| Valor | Faixa |
|---|---|
| `0` | N/A (sem filtro de tempo) |
| `900` | Até 15 min |
| `3600` | 15 min – 1h |
| `14400` | 1h – 4h |
| `28800` | 4h – 8h |
| `43200` | 8h – 12h |
| `57600` | 12h – 16h |
| `57601` | Mais de 16h |

**Resposta 200:**
```json
{
  "pages": { "next": 2, "start": 1, "end": 5, "total": 5 },
  "leads": [
    {
      "id": 1,
      "status": "2",
      "provider": "fb_mkt",
      "company": 3,
      "campaign": "Campanha XYZ",
      "name": "João Silva",
      "responsible": { "id": 7, "first_name": "Maria" },
      "total_income": null,
      "condition": { "id": 2, "name": "Em contato", "flow": "top" },
      "created_date": "2025-06-10 14:32:00.000000",
      "get_TA": 900,
      "created_date_v2": "10/06/2025 14:32"
    }
  ],
  "filters": {
    "status": [{ "id": 1, "name": "Novo", "flow": "top" }],
    "campaign": [{ "label": "Camp. X", "value": 1, "key": 1 }],
    "responsibles": [{ "label": "Maria", "value": 7, "key": 7 }],
    "providers": [
      { "key": 1, "label": "Facebook ADS", "value": "fb_mkt" },
      { "key": 2, "label": "Site", "value": "site" },
      { "key": 4, "label": "Off", "value": "off" }
    ],
    "service_time": [
      { "key": 1, "label": "N/A", "value": "0" },
      { "key": 2, "label": "15 min", "value": "900" }
    ],
    "interest_area": [{ "label": "Apartamento - 2 quartos", "value": 1, "key": 1 }]
  }
}
```

**Notas:**
- O campo `status` do lead (`"1"`, `"2"`, `"3"`) é diferente de `condition`. `status` indica o nível de atendimento; `condition` é o estágio do funil.
- Os metadados de `filters` são retornados em **toda** resposta e dependem do role do usuário logado.

---

### `POST /bff-mobile/v1/leads/create/`

**Descrição:** cria um lead para o usuário autenticado. Quando a Central mantém o filtro de duplicidade ativo e já existe telefone ou e-mail igual na mesma equipe entre leads ativos na janela configurada, não cria outro Context; registra a tentativa e retorna o lead correspondente com HTTP 200. Com filtro desligado, cria o Context e retorna HTTP 201. A regra continua limitada a uma equipe conhecida.

**Auth:** Token obrigatório via `Authorization: Token <token>`.

**Body (JSON):**

```json
{
  "name": "Maria Silva",
  "phone": "11999999999",
  "email": "maria@example.com",
  "campaign": "Site",
  "provider": "site",
  "company": 123
}
```

`name` e `phone` são obrigatórios; os demais campos são opcionais conforme a role e o fluxo atual.

**Resposta 200:** lead existente retornado após contato duplicado.

**Resposta 201:** lead recém-criado.

---

### `GET /bff-mobile/v1/leads/<id>/`

**Descrição:** Detalhes completos de um lead. Se o lead ainda estiver em `status = "1"`, marca-o como `"2"` (visualizado) e registra no histórico a primeira visualização, com o usuário autenticado e a data/hora. Visualizações posteriores não criam outro registro desse evento.

**Auth:** Token obrigatório.

**Resposta 200:**
```json
{
  "lead": {
    "id": 1,
    "assignment_revision": 4,
    "status": "2",
    "company": 3,
    "provider": "fb_mkt",
    "campaign": "Camp. X",
    "responsible": { "id": 7, "first_name": "Maria" },
    "interest_area": { "id": 2, "name": "2 quartos", "area": "Apartamento" },
    "name": "João Silva",
    "phone": "11999999999",
    "email": "joao@email.com",
    "condition": { "id": 2, "name": "Em contato", "flow": "top" },
    "total_income": null,
    "schedule": null,
    "created_date": "2025-06-10 14:32:00.000000",
    "created_date_v2": "10/06/2025 14:32"
  },
  "messages": [
    {
      "id": 1, "content": "Olá, tenho interesse.", "internal": false,
      "message_type": "text", "media": null,
      "created_date": "...", "created_date_v2": "10/06/2025 14:33"
    }
  ],
  "conditions": [{ "id": 1, "name": "Novo", "flow": "top" }],
  "history": [
    {
      "field": "Visualização",
      "change": "Realizou a Primeira Visualização do Lead",
      "responsible": "Maria",
      "created_date": "...",
      "created_date_v2": "..."
    }
  ],
  "responsible": [{ "id": 7, "first_name": "Maria" }],
  "schedule": { "id": 1, "publish_at": "...", "schedule_type": "return_call", "created_date": "...", "created_date_v2": "..." },
  "interesting": [{ "id": 1, "name": "2 quartos", "area": "Apartamento" }]
}
```

**Erros comuns:**

| Status | Quando |
|---|---|
| `404` | Lead não existe ou não pertence ao escopo do usuário |

**Notas:**
- `messages` retorna **apenas mensagens com `internal=False`** (mensagens originadas pelo lead). Notas internas de corretores não são expostas neste endpoint.
- O campo `responsible` na resposta é a **lista de responsáveis disponíveis** para o escopo do usuário (para popular o picker de atualização), não apenas o responsável atual.
- `lead.assignment_revision` identifica a versão atual da carteira. Uma troca concorrente durante a primeira visualização retorna `409`; recarregue o lead.
- Se o lead estiver ocupado por outra operação além do limite configurado no Admin, a primeira visualização retorna `503` com `{"detail": "A operação não foi concluída. Aguarde e tente novamente."}`. Tente de novo em alguns segundos.

---

### `PUT /bff-mobile/v1/leads/<id>/`

**Descrição:** Atualiza dados de um lead e registra as alterações no histórico.

**Auth:** Token obrigatório.

**Body (JSON):**
```json
{
  "name": "João Silva",
  "assignment_revision": 4,
  "phone": "11999999999",
  "email": "joao@email.com",
  "condition": 2,
  "responsible": 7,
  "interesting": 1,
  "comments": "Ligou pedindo mais informações.",
  "schedule": "15/06/2025 14:00",
  "remove_schedule": true,
  "schedule_id": 114968,
  "operation_id": "0f7f7f4c-9e63-4b92-8ae6-6d3a0f39ecb8",
  "expected_revision": 3
}
```

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `assignment_revision` | int | Sim para leads com ciclo TA | Versão da carteira obtida no GET; ausente ou obsoleta retorna `409` antes de gravar histórico ou alterar o lead |
| `name` | string | **Sim** | Nome do lead |
| `phone` | string | **Sim** | Telefone |
| `email` | string | **Sim** | E-mail |
| `condition` | int | **Sim** | PK da `Condition` (estágio do funil) |
| `responsible` | int | Não | PK do `User` responsável |
| `interesting` | int | Não | PK da `InterestArea` — **atenção: campo chama `interesting`, não `interest_area`** |
| `comments` | string | Não | Observação — salva no histórico como `Obs.` |
| `schedule` | string | Não | Data de agendamento no formato `DD/MM/YYYY HH:MM` |
| `remove_schedule` | bool | Não | Quando `true`, remove o agendamento indicado por `schedule_id` |
| `schedule_id` | int | Não | PK do `LeadSchedule` a remover (deve pertencer ao lead) |
| `operation_id` | UUID | Não durante compatibilidade; obrigatório para crédito auditado | Chave idempotente da ação de agendar/reagendar |
| `expected_revision` | int | Não durante compatibilidade; obrigatório para crédito auditado | Revisão lida pelo app; conflito retorna 409 |
| `schedule_finished` | bool/string | Não | Ramo específico para marcar a agenda como `completed` ou `no_show`; valores textuais `true`, `1` e `sim` são aceitos como verdadeiros |

**Resposta 200:**
```json
{ "lead": { ...ContextDetailsSerializer... } }
```

**Notas de negócio:**
- Ao definir `condition`, o `status` do lead é forçado para `"3"` e o funil é preenchido automaticamente: se `flow="mid"` e `top_condition` estiver vazio, ele é preenchido com o estágio top padrão; mesma lógica para `flow="end"`.
- Ao mudar de `responsible`, o `status` do lead volta para `"1"` (não atendido).
- Leads com ciclo TA não permitem trocar o responsável por este endpoint; use a transferência manual do CRM. Clientes antigos sem revisão recebem `409` para esses leads.
- Disputa temporária de lock retorna `503` com `detail`, sem gravar histórico nem alterar o lead. O app pode repetir a mesma requisição depois de alguns segundos.
- Se `first_response` ainda estiver nulo, é preenchido com `datetime.now()` na primeira atualização via mobile.
- Para remover agendamento, envie `remove_schedule: true` com `schedule_id` do `LeadSchedule` do lead. `schedule` e `remove_schedule` são mutuamente exclusivos (usa `elif`).
- Para uma ação de agendar/reagendar receber crédito no KPI, envie `operation_id` estável e `expected_revision` atual. Um replay idêntico é idempotente; revisão antiga deve ser tratada como conflito e não pode reenviar o payload sem recarregar o lead.
- O crédito do KPI de agendamento não é transferido por mudança isolada de responsável, exclusão ou conclusão do agendamento.
- A efetivação é independente: o app deve enviar `schedule_finished`, `schedule_id`, `operation_id` estável e `expected_revision` atual. A confirmação fica com o criador original da agenda; o usuário que confirma não recebe automaticamente o crédito.
- `finished` permanece na resposta por compatibilidade, mas `outcome` é a fonte explícita: `completed`, `no_show`, `cancelled`, `pending` ou `unknown`.

---

### `GET /bff-mobile/v1/dashboard/`

**Descrição:** Contadores do funil para o dashboard do app.

**Auth:** Token obrigatório.

**Query params:**

| Parâmetro | Tipo | Descrição |
|---|---|---|
| `flow` | string | `top` (default), `mid` ou `end` — define qual percentual é calculado |

**Resposta 200:**
```json
{
  "boxes": { "top": 120, "mid": 80, "end": 30, "sales": 10 },
  "total": { "with_status": 150, "empty_status": 20, "total": 170 },
  "percentage": 66.67
}
```

**Notas:** `percentage` é calculado como `mid/top`, `end/top` ou `sales/top` conforme o `flow` solicitado.

---

### `GET /bff-mobile/v1/reports/`

**Descrição:** Relatório agregado por canal, status, operador e empresa.

**Auth:** Token obrigatório.

**Query params:**

| Parâmetro | Tipo | Descrição |
|---|---|---|
| `from` | string | Data inicial `DD/MM/YYYY` |
| `to` | string | Data final `DD/MM/YYYY` |
| `companies` | int | PK da empresa (apenas para role `centrais`) |

**Resposta 200:**
```json
{
  "range": { "from": "...", "to": "..." },
  "total": 150,
  "providers": [{ "name": "fb_mkt", "count": 100 }, { "name": "site", "count": 40 }],
  "status": [{ "flow": "top", "name": "Novo", "count": 50 }],
  "total_operador": [{ "name": "Maria", "count": 30 }],
  "total_answered": [{ "status": 1, "count": 10 }, { "status": 2, "count": 60 }, { "status": 3, "count": 80 }]
}
```

---

### `GET /bff-mobile/v1/schedules/`

**Descrição:** Agendamentos do dia.

**Auth:** Token obrigatório.

**Query params:**

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `date` | string | **Sim** | Data no formato `DD/MM/YYYY` |

**Resposta 200:**
```json
{
  "schedules": [
    {
      "lead_id": 1,
      "title": "João Silva",
      "start": "15/06/2025 14:00",
      "color": "#FF6D01",
      "type": "Retornar Ligação"
    }
  ]
}
```

**Notas:** `color` e `type` dependem de `schedule_type`: `return_call` → laranja / "Retornar Ligação"; outros → azul / "Visita Agendada".

---

## Notas de implementação

- Os datetimes persistidos são conscientes de timezone (`USE_TZ = True`). A API móvel formata `created_date_v2` no fuso IANA da equipe; equipes sem configuração usam o padrão da aplicação (`America/New_York`).
- `created_date_v2` é formatado como `MM/DD/YYYY hh:mm AM/PM`; use este campo para exibição.
- O filtro `last_update` do endpoint de leads é implementado em Python (não em SQL) — pode ser lento para bases grandes.
- `get_TA` no serializer da lista de leads corresponde ao tempo de atendimento em segundos (propriedade do model `Context`).

### Agendamentos e histórico

Leituras operacionais retornam somente agendamentos ativos. Quando uma escrita
de data existente provoca reagendamento, `save_schedule` arquiva o ID anterior
e cria outro `LeadSchedule`; respostas que incluem `schedule` usam o novo
registro. Tentativas de atualizar ou excluir um ID arquivado retornam `409`.
Clientes devem persistir o ID retornado pela mutação.
