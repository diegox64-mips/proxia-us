# ADR-010: Plano de remoção do legado brasileiro e preparação para o mercado americano

Data: **28/nov/2026**
Status: **Aceita — em execução**

---

## Contexto

O ADR-009 fixou que o produto é direcionado ao mercado imobiliário americano e
que a herança brasileira é legado em desinvestimento. Este ADR operacionaliza
esse desinvestimento: define o que é removido, em que ordem, e como o projeto
fica pronto para receber o fluxo comercial americano (oferta / earnest money /
escrow / mortgage).

Inventário do acoplamento brasileiro na base (levantado em 28/nov/2026):

- **Integrações BR** em `providers` e `pages`: CV CRM (`CvCrmConfig`,
  `CvCrmCompanyBinding`, `CvCrmBroker`, `CvCrmSyncLog`, `CvCrmLeadDelivery`,
  `CvCrmEndpointBudget`, `CvCrmExportState`, `cvcrm.py`, `cvcrm_runtime.py`),
  Webropay (`WebropayConfig`, `WebropaySendLog`, `WebropayLogRecipient`,
  `webropay_api_client.py`, `webropay_payload_builder.py`), Ranking de Vendas
  (`RankingConfig`, `RankingUser`, `RankingSendLog`, `ranking_api_client.py`,
  `ranking_utils.py`), portais (`GrupoZap`, `OlxIntegration`,
  `ImovelWebIntegration`), JetSales, Facilita.
- **Apps integralmente brasileiros**: `bankmanagement` (financiamento
  SAC/Price/FGTS) e `precadastro` (ficha de pré-cadastro BR).
- **Campos BR no núcleo**: `clients.User.cpf` / `pix_key`;
  `chats.Context.sale_broker_cpf`, `buyer_cpf_cnpj`, `buyer_cep` e toda a
  seção Webropay (~linhas 373-432); `salesmanagement` com
  `valor_financiamento_sac`, `valor_financiamento_price`, `valor_subsidio`,
  `valor_fgts`, `itbi`, `sinal_01`, `pro_soluto`, `valor_ato`, `DISTRATO`,
  `cep`, `recipient_cpf_cnpj` em comissões.
- **Celery Beat**: 3 tasks CV CRM (`sync-cvcrm-brokers-daily`,
  `export-cvcrm-leads-hourly`, `reconcile-cvcrm-operations`).
- **Acoplamentos pontuais**: `pages/views.py` usa `CadastroPessoa` na ficha
  do lead; `distributions/helper.py` trata provider `canalpro-GrupoZap`;
  `bff_mobile/views.py` lista canais BR; ~15 templates/estáticos com
  referências BR.

---

## Decisão

Executar a limpeza em **6 fases ordenadas por risco**, com as seguintes
decisões de escopo já tomadas com o produto:

1. **Migrations serão resetadas**: todas as migrations históricas serão
   apagadas e substituídas por iniciais novas e limpas ao final da limpeza.
   O banco PROXIA é descartável (volume Docker privado de dev), então não há
   dados a preservar. Isso elimina o custo de escrever migrations de remoção
   para cada campo/modelo brasileiro.
2. **`bankmanagement` e `precadastro` são excluídos por inteiro** — não
   adaptados. O fluxo americano de mortgage/pre-approval e o intake de leads
   serão reescritos do zero na fase 4.
3. Integrações BR não são "desligadas" — são **removidas do código**.

### Fase 1 — Integrações BR (menor risco, maior desacoplamento)

Remover:

- `providers/cvcrm.py`, `cvcrm_runtime.py`, `ranking_api_client.py`,
  `ranking_utils.py`, `webropay_api_client.py`, `webropay_payload_builder.py`
- Models em `pages/models.py`: `RankingConfig`, `RankingUser`,
  `RankingSendLog`, `WebropayConfig`, `WebropaySendLog`,
  `WebropayLogRecipient`, `CvCrmConfig`, `CvCrmCompanyBinding`,
  `CvCrmBroker`, `CvCrmSyncLog`, `CvCrmLeadDelivery`, `CvCrmEndpointBudget`,
  `CvCrmExportState`
- Models em `providers/models.py`: `GrupoZap`, `JetSales`, `OlxIntegration`,
  `ImovelWebIntegration`
- Tasks Celery e entradas do `CELERY_BEAT_SCHEDULE` referentes a CV CRM,
  Webropay e Ranking; management commands de sync BR
- Acoplamentos: seção Webropay de `chats.Context` (campos
  `sale_send_to_webropay` e dados de comprador/parcela Webropay), signals,
  views/urls/admin de `pages`, referências em `bff_mobile` e `distributions`
- Rotas admin/webhook dessas integrações em `pages/urls.py` e `leads/urls.py`

Manter (neutro / ecossistema americano): `FacebookProvider` (Meta Ads/CAPI —
válido nos EUA com Special Ad Category), `Webhook`, `ImportLeads`,
`PushNotificationToken`, `WhatsappProvider` (avaliar na fase 5), NETIV.

### Fase 2 — Exclusão dos apps `bankmanagement` e `precadastro`

- Remover os diretórios dos apps, entradas em `INSTALLED_APPS`, rotas em
  `leads/leads/urls.py`
- Desacoplar `pages/views.py` da `CadastroPessoa` (aba de pré-cadastro na
  ficha do lead sai junto)
- O envio de evento CAPI no save do `CadastroPessoa` morre com o app; o
  disparo CAPI americano será reprojetado sobre o intake novo (fase 4)

### Fase 3 — Campos brasileiros nos modelos núcleo

- `clients.User`: remover `cpf`, `pix_key` e a normalização de CPF no
  `save()`. Comissão americana não usa PIX; recipient será reprojetado.
- `chats.Context`: remover `sale_broker_cpf`, `buyer_cpf_cnpj`, `buyer_cep`
  e demais campos de comprador BR que não sejam reutilizáveis.
- `salesmanagement`: remover campos de financiamento BR
  (`valor_financiamento_sac`, `valor_financiamento_price`, `liberado_sac`,
  `liberado_price`, `valor_price_sub`, `valor_subsidio`, `valor_fgts`,
  `itbi`, `sinal_01`, `pro_soluto`, `valor_ato`, `data_pagamento_ato`,
  `DISTRATO`), `cep` e `recipient_cpf_cnpj` das comissões.
- Nesta fase os models ficam **enxutos mas ainda com semântica BR** de
  reserva/proposta/contrato — a reescrita semântica é a fase 4.

### Fase 4 — Fluxo comercial americano (reescrita, não limpeza)

Reprojetar `salesmanagement` para o fluxo US: offer → earnest money deposit
→ escrow/closing, mortgage/lender em vez de financiamento SAC/Price,
comissão entre brokerages, intakes de lead em inglês. Fora do escopo das
exclusões; merece ADR próprio antes de começar.

### Fase 5 — Localização, moeda, telefone, timezone

- Interface em inglês (templates hoje em pt-BR)
- USD como moeda default, ZIP code/state, telefone +1 (NANP)
- Fuso IANA por equipe, `USE_TZ=True` e default `America/New_York` foram
  implementados no ADR-011; ainda é necessário revisar todas as telas e
  integrações para garantir formatação consistente no fuso local.
- Compliance: Fair Housing Act, Special Ad Category nos anúncios Meta, TCPA

### Fase 6 — Reset de migrations e verificação final

1. Apagar todas as migrations de todos os apps (manter `__init__.py`)
2. `makemigrations` para gerar iniciais limpas; revisar
3. Recriar o volume do banco de dev; `migrate` limpo
4. Rodar a suite de testes no compose PROXIA e corrigir resíduos
5. Atualizar `docs/modules/*.md` e `docs/integrations/` — marcar como
   removidas as integrações BR e reescrever os módulos afetados

### Critério de verificação por fase

Após cada fase: `docker compose -f docker-compose.proxia.yml up --build`
sobe sem erro, `migrate` aplica limpo (ou é regenerado na fase 6), testes
relacionados passam, e nenhum `grep` residual encontra o termo removido
fora de `docs/` (onde fica o registro histórico) e migrations antigas
(que morrem na fase 6).

---

## Alternativas consideradas

| Alternativa | Por que foi descartada |
|---|---|
| Manter cadeia histórica de migrations e criar migrations de remoção | O banco PROXIA é descartável; o custo de escrever dezenas de migrations de remoção não se paga. Reset é mais rápido e deixa o histórico limpo para o produto americano |
| Adaptar `precadastro` como intake americano | O form é profundamente BR (campos, CAPI no save, vínculo com Context); reescrever do zero na fase 4 sai mais limpo que adaptar |
| Apenas desativar integrações BR (feature flag / rotas fora) | Código morto continuará acoplado aos models núcleo (`chats.Context`), impedindo a limpeza de verdade |
| Limpeza em uma única fase big-bang | Risco alto de quebrar o CRM inteiro sem conseguir isolar a causa; fases ordenadas por risco permitem verificação incremental |

---

## Consequências

**Positivas:**
- Base enxuta e semanticamente americana para receber o fluxo US novo
- Núcleo (`chats`, `clients`) desacoplado das integrações BR
- Histórico de migrations limpo, sem 100+ arquivos de legado

**Negativas / trade-offs:**
- Banco de dev precisa ser recriado (aceitável — é descartável)
- Funcionalidades em produção no legado (comissões Webropay, exportação
  CV CRM) deixam de existir sem substituto até a fase 4
- Entre as fases 3 e 4, `salesmanagement` fica em estado transitório
  (enxuto, mas ainda com fluxo de reserva/proposta BR)

---

## Arquivos afetados

- `leads/providers/` — remoção de integrações BR (fase 1)
- `leads/pages/models.py`, `admin.py`, `views.py`, `urls.py`, `tasks.py` (fases 1-2)
- `leads/bankmanagement/`, `leads/precadastro/` — removidos (fase 2)
- `leads/clients/models.py`, `leads/chats/models.py`, `leads/chats/signals.py` (fase 3)
- `leads/salesmanagement/` (fases 3-4)
- `leads/bff_mobile/views.py`, `leads/distributions/helper.py` (fase 1)
- `leads/leads/settings.py`, `leads/leads/urls.py`, `leads/leads/admin.py` (fases 1-3)
- `leads/*/migrations/` — reset total (fase 6)


---

## Status de implementação (2026-11-27)

**Implementado:**

- **Fase 1** — Integrações BR removidas: CV CRM, Webropay, Ranking de Vendas,
  Facilita, GrupoZap/OLX/Imovelweb, JetSales (clients, models, tasks, webhooks,
  rotas, admin, beat schedule, templates de importação/relatório/menu).
- **Fase 2** — Apps `bankmanagement` e `precadastro` excluídos; modal de reserva
  no chat simplificado para passo único (sem pré-cadastro); formulário de
  análise de crédito sem campos SAC/Price/FGTS/subsídio/Casa Paulista.
- **Fase 3 (parcial)** — Campos BR removidos de `chats.Context`
  (`sale_send_to_webropay`, campos de comprador/CPF/PIX), de `salesmanagement`
  (`itbi`, `pro_soluto`, `valor_ato`, `tabela`, financiamento SAC/Price/FGTS) e
  de `Empreendimento` (`cep`); templates de proposta/contrato/viabilidade sem
  campos BR; fluxo de aprovação de venda sem envio Webropay/Ranking.
- **Fase 6** — Reset completo de migrations: histórico apagado, `0001_initial`
  regeneradas, banco de dev recriado do zero e migrado com sucesso.

**Bug pré-existente corrigido no processo:** `clients.User` tinha duas classes
`Meta` — a segunda sobrescrevia a primeira e as permissões customizadas de
vendas (`can_view_sale_data`, `can_approve_sales` etc.) nunca eram criadas num
banco novo. As duas `Meta` foram unificadas.

**Pendente (próximas sessões):**

- Templates grandes `sales_list.html` / `sales_distrato_list.html`: ainda têm
  data-attributes, CSS e JS mortos de Webropay/CPF/PIX/comprador. **Efeito
  prático nulo** (os campos não existem mais no modelo — Django renderiza
  vazio), mas é código morto a remover.
- `distributions/test_manual_ta.py::test_delayed_push_is_blocked_after_midnight_or_roulette_stop`
  e `providers/tests.py::test_stopped_roulette_keeps_sequential_fallback`:
  falhas na lógica TA/roleta manual que é **trabalho não-commitado
  pré-existente** (fora do escopo da limpeza) — investigar com o time.
- Fase 4 — fluxo `realestate` inicial implementado com offer, earnest money,
  contingências e closing; conversão completa do fluxo antigo de
  `salesmanagement` segue pendente.
- Fase 5 — USD, filtros US, telefone NANP e timezone por equipe implementados
  em escopo parcial; tradução integral da interface e revisão de formatação
  ainda pendentes.
- Diretórios `__pycache__` root-owned de `bankmanagement`/`precadastro`
  aguardando remoção com permissão adequada.

### Progresso adicional (2026-11-29)

- Ações de reserva, aprovação de proposta e conclusão de contrato migraram de
  `GET` para `POST` com CSRF; os objetos são filtrados pelo escopo do usuário.
- A apresentação de moeda das telas de venda passou para USD, a moeda default
  usada na criação de contas Meta passou para USD, e os filtros legados BRL/
  telefone/data/percentual foram substituídos pelos filtros US.
- A normalização de telefone não remove mais o código `+55`; números NANP com
  ou sem `+1` são comparados de forma consistente. Outros códigos internacionais
  são preservados.
- Verificação da etapa em 29/nov/2026: imagem PROXIA reconstruída, `manage.py
  check` sem problemas e `/login/` respondeu HTTP 200 após o servidor web
  terminar de iniciar.
- Ainda faltam tradução integral da interface, conversão do fluxo comercial
  antigo para offer/earnest money/escrow, revisão das demais integrações
  Meta/NETIV para configuração US e validação de compliance aplicável.
- O timezone por equipe foi implementado no ADR-011 com Eastern como padrão;
  verificações amplas de telas ainda estão em andamento.

### Remoção dos relatórios SDR (2026-11-30)

- Removidos dashboards, cálculos, rotas, telas e agrupamentos de agentes que
  existiam exclusivamente para os relatórios SDR. A migration removeu suas
  tabelas de configuração e créditos de visita efetivada.
- Mantidos aquisição/distribuição de leads, agenda, histórico/auditoria de
  agendamentos e organização de usuários por Company. A antiga tela de relatório
  não possui rota e responde `404`.
- Testes dos apps `pages`, `clients`, `chats` e `distributions`: 75 passaram.
- Stack PROXIA reconstruída; `manage.py check` limpo e `/login/` respondeu
  `HTTP 200`.
