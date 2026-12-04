# API do `salesmanagement`

Última revisão: **nov/2026**

---

## `GET /report/schedules/` — indicadores da Agenda por Company

Leitura do CRM disponível para usuários autenticados do grupo `centrais`. A Central é obtida da sessão; IDs de Company são validados contra Companies ativas dessa Central. Sem autorização, retorna HTTP 403; Company fora do escopo retorna HTTP 404. O método é somente GET.

### Parâmetros

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `from` | `AAAA-MM-DD` | Não | Data inicial inclusiva; usada junto de `to` |
| `to` | `AAAA-MM-DD` | Não | Data final inclusiva; usada junto de `from` |
| `company` | ID inteiro repetível | Não | Até cinco Companies ativas da Central autenticada |
| `channel` | `meta`, `landing_page`, `manual`, `netiv`, `outros` ou `campanha_<id>` | Não | Filtra pelo canal do lead ou, com `campanha_<id>`, por uma opção de campanha ativa da Central (texto em `Context.campaign`); vazio = todos; inválido retorna HTTP 400 |
| `format` | `html`, `json` ou `results` | Não | `html` por padrão; `results` retorna só o fragmento HTML dos cartões para atualizar o painel |
| `tv` | `1` ou `0` | Não | Ativa/desativa apresentação compacta na resposta HTML |

Quando ambas as datas são omitidas/vazias, o período é o mês atual até hoje. Fornecer apenas uma data ou uma data inválida retorna HTTP 400. Sem Company selecionada, a resposta é vazia; mais de cinco Companies retorna HTTP 400.

`GET /report/schedules/?format=json&from=2026-11-01&to=2026-11-30&company=10&channel=meta` retorna o período, escopo de vendas no período, canal selecionado (`acquisition_channel`, `null` quando não há filtro), a opção de campanha (`campaign_option` com `id` e `label`, ou `null`), o intervalo de vendas em meses inteiros (`sales_period`), IDs selecionados, horário de geração e cartões agregados:

```json
{
  "period": {
    "from": "2026-11-01",
    "to": "2026-11-30",
    "date_field": "publish_at"
  },
  "sales_period": {"from": "2026-11-01", "to": "2026-11-30"},
  "sales_scope": "selected_months_except_distrato",
  "acquisition_channel": "meta",
  "campaign_option": null,
  "selected_company_ids": [10],
  "max_companies": 5,
  "generated_at": "2026-11-12T15:00:00",
  "cards": [
    {
      "company_id": 10,
      "company_name": "Montaresa",
      "total": 3,
      "effective": 2,
      "returns": 1,
      "effective_returned": 1,
      "sales": 1,
      "effective_rate": 67,
      "return_rate": 50,
      "sales_rate": 100
    }
  ]
}
```

`total`, `effective` e `returns` consultam `LeadSchedule` por Central (também a do lead), Company, tipo `common`/`netiv_ia` e `publish_at` dentro do período. Incluem registros ativos e históricos: efetivos são `outcome='completed'`; retornos são históricos (`archived_at IS NOT NULL`). Os indicadores se sobrepõem e não são aditivos. `sales` usa os meses completos de DE/PARA: contratos assinados usam a data comercial do lead, com `Contract.created_date` como alternativa quando ela não existe; vendas simples usam `Context.date_of_sale`. Leads já representados por contrato assinado não contam novamente como venda simples. Distratos são excluídos, e a agregação usa a Company atual do lead. O JSON e o fragmento não retornam dados pessoais de leads nem alteram estado.

Percentuais são inteiros arredondados (meio para cima) e valem `0` quando a base é zero: `effective_rate = effective ÷ total`; `return_rate = returns ÷ effective`; `sales_rate = sales ÷ returns`. Os dois últimos podem passar de 100%. `effective_returned` é preservado para compatibilidade: conta visitas efetivas do período com outro agendamento `common`/`netiv_ia` posterior do mesmo lead na mesma Central, mesmo após PARA ou em outra Company. Não é a base do percentual exibido.

O fragmento HTML `format=results` usa a mesma sessão e autorização do painel. `data-refresh-seconds` informa `0` quando desligado e o intervalo da Central quando ativo. As respostas são servidas sem cache.

## `GET /report/schedules/<company_id>/` — detalhes da Agenda

Tela HTML acessível com a mesma sessão, grupo e restrições do relatório. Aceita `from`, `to` e `channel` do painel, `metric` (`total`, `effective` ou `returns`) para destacar a seção e `page` para paginar a seção ativa. `company` repetível e `tv` preservam o caminho de volta, não ampliam o escopo de dados. A Company da rota deve estar ativa na Central autenticada (404 se indisponível). A tela lista visitas e dados básicos dos leads, sem cache.

## `GET /sales/?schedule_company=<id>` — atalho para Vendas Faturadas

Modo HTML para `centrais` em Centrais B2B, com a mesma autorização do relatório. O ID corresponde à Company ativa do lead, não a um `Empreendimento` comercial. Aceita `from`, `to` e `channel`, aplica os meses inteiros e exclui distratos com as mesmas consultas do indicador. `company` e `tv` servem apenas para voltar ao relatório. `mes`, `empreendimento`, `status` e `export` não podem ser combinados com `schedule_company` (400). Company externa ou inativa retorna 404. A resposta não é cacheável.

## `GET /sales/` — exportação XLS

A tela de vendas faturadas aceita uma variante de download para usuários autenticados com `clients.can_approve_sales`. A rota conserva a restrição B2B da página. O arquivo `.xls` é retornado diretamente como attachment, sem envio por e-mail ou armazenamento externo.

### Parâmetros de query para exportação

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `export` | string | Sim | Deve ser `xls` |
| `mes` | `AAAA-MM` | Não | Mês comercial das vendas; contratos sem data comercial usam a data de criação. Ausente/vazio inclui todos os meses |
| `empreendimento` | ID inteiro positivo | Não | Empreendimento disponível no escopo atual do usuário. Ausente/vazio inclui todos os empreendimentos do escopo |
| `status` | string | Não | Mesmo filtro de status da página; vazio inclui todos os status exibidos, exceto distratos |

As consultas preservam o escopo por perfil e reutilizam os filtros da lista. Mês e empreendimento podem ser combinados, informados individualmente ou omitidos. As colunas são cliente, empreendimento, unidade, corretor, data, valor, comissão, status, equipe e gestor. Não são incluídos telefone, e-mail, CPF/CNPJ, PIX ou endereço.

O máximo é de 5.000 vendas por download. Se o resultado ultrapassar esse número, a resposta é HTTP 413 antes da criação do workbook; aplique filtros para reduzir o volume.

### Respostas

- Sucesso: HTTP 200, `Content-Type: application/vnd.ms-excel`, `Content-Disposition: attachment` com nome `vendas_<mes-ou-todos>_empreendimento_<id-ou-todos>.xls`.
- Sem `clients.can_approve_sales`: HTTP 403.
- Formato, mês ou empreendimento inválidos: HTTP 400.
- Empreendimento inexistente ou indisponível no escopo: HTTP 404.
- Mais de 5.000 vendas no resultado: HTTP 413.
- Método diferente de GET: HTTP 405.

## `POST /salesmanagement/vendas/aprovar/`

Aprova uma venda individual pelo modal **Dados da Venda** ou várias vendas pela seleção em lote. Requer sessão autenticada e autorização da função `user_can_approve_sales`.

### Aprovação individual

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `lead_id` | `uuid` | Sim | ID do lead/venda (`chats.Context`) |
| `venda_id` | `uuid` | Não | ID do contrato, quando a venda é do tipo `contract` |
| `tipo_venda` | `string` | Não | `contract` ou `simple` |
| `sale_send_to_webropay` | checkbox | Não | Quando marcado, ativa validação, montagem e envio do payload Webropay |
| `sale_send_to_webropay_locked` | `string` | Não | Mantém o envio ativo após envio bem-sucedido |

Com o checkbox Webropay desmarcado, a aprovação interna atualiza status, aprovação, histórico e segue o fluxo do Ranking sem validar dados do lead/comissão/pagador nem chamar a API Webropay. Com o checkbox marcado, nome do lead, pagador, responsáveis, parcelas e payload são validados antes da aprovação e do envio.

O nome atual é lido de `Context` pelo ID: não há comparação com o campo `cliente` do modal. A checagem do nome exige apenas preenchimento e até 255 caracteres, desconsiderando espaços nas extremidades. Números, prefixos/sufixos e pontuação (por exemplo, `L 24 - Alex Sandro`) são aceitos e preservados no payload externo. A mesma regra de nome vale na pré-validação em lote. As permissões e demais validações permanecem obrigatórias.

### Aprovação em lote

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `lead_ids` | JSON array | Sim | IDs dos leads/vendas selecionados |

A aprovação em lote não utiliza a escolha individual do checkbox Webropay e permanece com o comportamento próprio do fluxo em lote.

### Resposta de sucesso (200)

```json
{
  "success": true,
  "message": "Venda aprovada com sucesso por Nome"
}
```

### Resposta de validação (400)

```json
{
  "success": false,
  "error": "Dados insuficientes para aprovação: ..."
}
```

## `POST /salesmanagement/vendas/salvar/`

Requer sessão autenticada e as permissões efetivas **`clients.can_view_sale_data` e `clients.can_approve_sales`**, verificadas em `request.user`. A permissão de visualização isolada não autoriza salvar nem alterar o status. Recebe os dados do modal como formulário, incluindo `venda_id`, `lead_id` e `tipo_venda` (`simple` ou `contract`). O controle de envio Webropay permanece restrito a quem pode aprovar vendas.

Quando `sale_send_to_webropay=on` ou `sale_send_to_webropay_locked=true`, o campo `cliente` deve estar preenchido e ter até 255 caracteres, desconsiderando espaços nas extremidades. O formato é livre: nomes operacionais com números e marcações não impedem o salvamento. Esse campo não renomeia o lead.

- Sucesso: HTTP 200 com `{"success": true, "message": "Dados salvos com sucesso!", "warning": ""}`; pendências podem preencher `warning` e alterar a mensagem.
- Nome ausente ou acima do limite, com envio habilitado: HTTP 400 com `{"success": false, "error": "O campo CLIENTE deve estar preenchido e ter até 255 caracteres."}`.
- Sem autorização: HTTP 403 com `{"success": false, "error": "Você não tem permissão para modificar dados de vendas."}`, sem alterações na venda, comissões, histórico ou envio externo.
- `sale_status=editar` ou `sale_status=devolvida` exige adicionalmente `clients.can_use_restricted_status`; sem ela retorna HTTP 403 com `{"success": false, "error": "Você não tem permissão para usar este status."}` antes das gravações.

As mesmas autorizações valem para os modos `save_only` e `status_only`. Permissões diretas, por grupo e de superusuário ativo são respeitadas; e-mail/username não substituem essas permissões. As demais validações permanecem inalteradas.

### Data da venda

- `data_venda`: campo de formulário em `dd/mm/aaaa`. Uma data válida atualiza `Context.date_of_sale` para `tipo_venda=simple` ou `tipo_venda=contract`, sem alterar `Contract.created_date`.
- Data vazia preserva a data existente no salvamento normal. O modo `save_only` continua exigindo o preenchimento dos dados essenciais, incluindo a data.
- Data inválida retorna HTTP 400 com `{"success": false, "error": "Data da venda inválida. Use dd/mm/aaaa."}` antes das gravações do salvamento normal, sem histórico falso de alteração.
- O modo `status_only` ignora `data_venda`, mesmo inválida, e continua atualizando somente o status e seu histórico.
- Uma alteração de data é registrada no histórico do lead nos dois tipos. O retorno de sucesso e as regras de reenvio Webropay permanecem iguais.
- As listagens de vendas e distratos usam a data comercial para filtro mensal, exibição e ordenação; contratos sem data comercial usam a criação como alternativa.

## Alteração de status por rotas dedicadas

As duas rotas exigem sessão autenticada e `clients.can_approve_sales` em `request.user`, sem exceções por e-mail/username. Sem autorização retornam HTTP 403 com `success: false` e `error`, antes de gravar status ou histórico.

| Método e path | Request de formulário | Persistência |
|---|---|---|
| `POST /sales/update-status/` | `lead_id`, `sale_status` (`em_analise`, `aprovada`, `editar`, `devolvida`, `distrato`, `sicaq_futuro`) | `Context.sale_status` e auditoria |
| `POST /bff-internal/salesmanagement/vendas/update_status/` | `venda_id` (ID do lead), `new_status` (`EM_ANALISE`, `APROVADO`, `EM_EDICAO`, `DEVOLVIDO`, `DISTRATO`, `SICAQ_FUTURO`) | Registro legado `SaleStatus` e histórico |

`editar`/`devolvida` e os equivalentes legados `EM_EDICAO`/`DEVOLVIDO` exigem também `clients.can_use_restricted_status` (HTTP 403 sem ela). Dados incompletos/status inválido retornam HTTP 400; venda inexistente retorna HTTP 404.

Sucesso: HTTP 200 com `{"success": true, "message": "..."}`. Os nomes e os formatos dos campos permanecem distintos por compatibilidade; esta correção unifica a autorização, não os modelos de status.

## `GET /salesmanagement/api/commission-table/`

Retorna as tabelas de comissão de um empreendimento, as funções customizadas da venda e as parcelas salvas da comissão.

### Parâmetros de query

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `empreendimento` | `string` | Sim | Nome do empreendimento |
| `venda_id` | `int` | Sim | ID do lead/venda (`chats.Context`) |

### Resposta de sucesso (200)

```json
{
  "roles": [
    {
      "role_key": "corretor",
      "role_display_name": "Corretor",
      "percentage": 3.0
    }
  ],
  "sale_roles": [
    {
      "role_key": "corretor",
      "role_display_name": "Corretor",
      "percentage": 3.0,
      "recipient_name": "Nome do Corretor",
      "recipient_cpf_cnpj": "123.456.789-00"
    }
  ],
  "tables": [],
  "selected_table_id": 1,
  "empreendimento": "Nome do Empreendimento",
  "has_default_table": true,
  "commission_payment_mode": "fracionado",
  "commission_installments": 3,
  "installments": [
    {
      "number": 1,
      "due_date": "2026-08-10",
      "receivables": [
        {
          "role_key": "corretor",
          "role_display_name": "Corretor",
          "recipient_name": "Nome",
          "recipient_cpf_cnpj": "123.456.789-00",
          "value": "1500.00"
        }
      ]
    }
  ]
}
```

### Campos relevantes

| Campo | Tipo | Descrição |
|---|---|---|
| `commission_payment_mode` | `string` | `integral` ou `fracionado` |
| `commission_installments` | `int` | Quantidade de parcelas escolhida |
| `installments` | `array` | Parcelas salvas com vencimento e recebíveis |
