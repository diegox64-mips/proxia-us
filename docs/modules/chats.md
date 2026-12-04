# Módulo `chats`

Última revisão: **novembro/2026**

---

## Responsabilidade

O app `chats` contém os leads/conversas (`Context`), os status e as etapas comerciais (`Condition`), o histórico de ações (`ContextHistory`), as mensagens (`Message`) e os agendamentos (`LeadSchedule`). As superfícies web, mobile e de integração orquestram o acesso, enquanto regras compartilhadas, como a deduplicação por contato e o registro da primeira visualização, ficam no domínio de `chats`.

---

## Modelos principais

### `Context`

Campo | Tipo | Descrição
---|---|---
`central` | `ForeignKey(Central)` | Organização/tenant do lead.
`company` | `ForeignKey(Company, null=True)` | Equipe responsável; pode ficar vazia até a distribuição automática atribuir uma.
`phone` | `CharField`, `db_index=True` | Telefone normalizado no `save()` (remove `+`, `()`, `-`, `.`, espaços e prefixo `55`).
`status` | `CharField(1)` | Estado de atendimento: `"1"` não visualizado, `"2"` visualizado sem condition e `"3"` trabalhado com condition.
`condition` | `ForeignKey(Condition, null=True)` | Estágio comercial atual do lead.
`end_condition` | `ForeignKey(Condition, null=True)` | Marcador de fim do funil (vendido, perdido etc.); usado para identificar lead inativo.
`responsible` | `ForeignKey(clients.User, null=True)` | Usuário responsável pelo atendimento.
`do_not_redistribute` | `BooleanField` | Protege leads do NETIV de redistribuição automática.
`assignment_revision` | `PositiveBigIntegerField` | Versão da carteira usada para rejeitar edições obsoletas em ciclos TA.
`acquisition_channel` | `CharField(20)`, `editable=False` | Canal padronizado de entrada (`meta`, `landing_page`, `manual`, `netiv`, `outros`), calculado só na criação por `chats.acquisition.classify_acquisition_channel` e imutável em `save()`/`QuerySet.update()`; os leads antigos são classificados pela migration `0128`. Ver [ADR-008](../decisions/008-canal-de-aquisicao.md).

O formulário do CRM e o PUT mobile revalidam carteira e revisão sob lock antes
de gravar histórico ou editar um lead com estado TA. O formulário inclui a
revisão obtida na leitura; clientes mobile precisam enviar a revisão retornada
no GET. A transferência desses leads usa o fluxo manual de distribuição.

A proteção `manual_distribution_protected` não pode ser removida por saves
comuns ou `QuerySet.update()`. A exceção interna `_manual_ta_admission` em
`Context.save()` só permite removê-la quando há troca efetiva para um corretor,
pelo serviço transacional de distribuição: TA e roleta em funcionamento,
primeira transferência hoje e posterior à ativação do TA, dentro da agenda
programada, e lead não atendido/sensível. Uma atribuição
manual nova não torna elegível uma carteira movimentada em dias anteriores.
O fluxo e os side-effects estão em [distributions](distributions.md).

O signal de criação de Context que agenda o envio legado para Garbin/Facilita nas equipes configuradas agora publica a task somente após commit, usando callback robusto. Um rollback por erro de importação não enfileira o lead; falha do broker após commit é registrada sem invalidar o recebimento já confirmado. Não há outbox durável ou garantia adicional de reenvio para esse efeito externo.

### `ContextHistory`

Campo | Tipo | Descrição
---|---|---
`lead` | `ForeignKey(Context)` | Lead ao qual o evento pertence.
`field` | `CharField` | Categoria do evento, por exemplo `Visualização`, `Status`, `Responsavel` ou `Duplicidade`.
`change` | `TextField` | Descrição da alteração ou evento.
`responsible` | `CharField` | Nome de quem realizou a ação, ou `"Sistema"` para eventos automáticos.
`created_date` | `DateTimeField` | Data e hora do evento.

O model alimenta a aba de histórico/timeline do lead no CRM e no app mobile (`ContextHistorySerializer`). Para autoria estruturada de agendamentos, o app também usa `VisitBookingEvent` e `VisitBookingCredit`; o texto de `ContextHistory` permanece legado/auditivo e não é a fonte do KPI.

### `CampaignFilterOption`

Campo | Tipo | Descrição
|---|---|---
`central` | `ForeignKey(Central)` | Dona da opção; cada Central tem a sua lista.
`label` | `CharField(60)` | Nome exibido no dropdown do relatório; único por Central.
`any_terms` | `CharField(255)` | Termos separados por vírgula ligados por OU (ex.: `panflet, folheto`).
`required_terms` | `CharField(255)`, blank | Termos separados por vírgula ligados por E (ex.: `rua`).
`order` | `PositiveSmallIntegerField` | Ordem de exibição no dropdown.
`active` | `BooleanField` | Opções inativas somem do dropdown e são rejeitadas na URL.

Alimenta o grupo **Campanha informada no lead** do filtro do Relatório de Agendamentos (`/report/schedules/`). `filter_q(prefix)` monta o filtro `icontains` sobre `Context.campaign`; `filter_value` gera o valor `campanha_<id>` usado no parâmetro `channel`. Editável no Django Admin; a migration `0129` cria as opções padrão nas Centrais existentes.

---

## Auditoria de agendamentos

`VisitBookingEvent` registra cada tentativa processada de criação, reagendamento, alteração, cancelamento ou exclusão de uma agenda, com `recorded_at`, origem, autor, responsável na ocasião, datas anterior/nova, revisão e indicação de efeito no crédito. `VisitBookingCredit` mantém uma única posição atual por lead, apontando para o evento elegível mais recente; o histórico não é sobrescrito.

Uma ação de visita somente altera o crédito de agendamento quando possui nova data/hora futura, diferente da anterior, e passa pela revisão/idempotência da operação. O crédito de visita efetiva é separado: cada lead possui no máximo uma posição em `VisitEffectiveCredit`, atualizada pela confirmação de realização mais recente. Essa posição guarda o criador da agenda confirmada, não quem apenas clicou em Sim ou o responsável atual do lead.

`LeadSchedule.outcome` distingue `pending`, `completed`, `cancelled`, `no_show` e `unknown`. O booleano `finished` é mantido por compatibilidade, mas não deve ser usado sozinho como prova de visita: integrações antigas também representavam cancelamento com `finished=True`. Uma confirmação `completed` cria um evento com snapshots e atualiza a posição efetiva; reagendar, transferir ou excluir não remove o evento histórico automaticamente. Uma agenda criada sem autor humano fica pendente de atribuição, sem crédito pessoal presumido.

A escrita deve passar por `chats.visit_booking.save_schedule()` em transação. A captura de autoria e resultado ocorre mesmo sem `VISIT_BOOKING_AUDIT_START_AT`; essa configuração controla a elegibilidade do crédito de agendamento unificado. Os registros anteriores à captura permanecem legados/desconhecidos.

**Modelos/serviço envolvidos:** `chats/models.py`, `chats/visit_booking.py`, `VisitBookingEvent`, `VisitBookingCredit` e os adapters web/mobile/API/NETIV.

## Fluxos principais

### Deduplicação de lead por telefone ou e-mail (mesma `Company`)

**O que faz:** quando habilitada na Central, impede que telefone **ou** e-mail gere outro lead ativo na mesma `Company` dentro da janela configurada. Registra a tentativa em `ContextHistory`. As integrações Meta Ads e os CSVs com provider `fb_mkt` são exceções; cadastros manuais não são.

**Quem dispara:** canais de entrada que já conhecem a `Company`: cadastro manual (`/settings/import/`), app mobile (`bff_mobile.views.create_lead`), NETIV, Jetsales, Site/landing page, OLX, GrupoZap/CanalPro e CSV padrão. A regra não atua quando a equipe ainda não foi definida.

**Fluxo principal:**
1. O ponto de entrada resolve a `Company` do lead (reaproveitando a lógica que cada canal já usa para isso — ex.: `user.company`, `NetivEnterprise.company`, `integration.company`).
2. A configuração `Central.duplicate_lead_filter_enabled` é consultada diretamente no banco, sem cache. O default é ligado.
3. `chats.duplicate_lead.find_active_duplicate_lead(company, phone, email)` normaliza o telefone e compara e-mail sem diferenciar maiúsculas ou espaços nas extremidades. Procura mesma equipe, lead ativo (`end_condition__isnull=True`) e dentro da janela `DUPLICATE_LEAD_PHONE_WINDOW_DAYS` (default 90 dias). Telefone **ou** e-mail correspondente bloqueia.
4. Se encontrar um lead, `register_duplicate_entry_log` cria `ContextHistory` com `field="Sinal de Interesse"` e identifica o canal. O Context novo e sua Message não são criados.
5. Meta Ads e importação CSV `fb_mkt` não consultam o bloqueio e criam um Context por entrega, mesmo quando o ID Meta já existe. Reenvios podem repetir distribuição, notificações e integrações externas.
6. Se não encontrar correspondência ou a configuração estiver desligada, o fluxo cria o lead.

**Controles no Django Admin:** os dois interruptores ficam em Clients → Centrais → editar Central → “Bloqueios de entrada de leads”. O primeiro é ligado por padrão; o filtro de nome NETIV descrito abaixo começa desligado. Cada Central é independente e o Django Admin mantém o histórico de alterações.

**Modelos/tasks/endpoints envolvidos:**
- `chats/duplicate_lead.py` — `normalize_phone`, `normalize_email`, `find_active_duplicate_lead`, `register_duplicate_entry_log`.
- `clients.models.Central.duplicate_lead_filter_enabled` — controle por Central.
- `chats/models.py::Context.save()` — reaproveita `normalize_phone`.
- `providers/tasks.py` — Site, OLX, CanalPro, CSV padrão e entradas Meta Ads.
- `pages/views.py` — cadastro manual (`/settings/import/`), `jetsales_webhook`.
- `bff_mobile/views.py::create_lead`.
- `pages/netiv_webhook.py`, `pages/tasks.py` e `pages/netiv_api_client.py` — entrada e sincronização NETIV.

**Side-effects:**
- Cria um `ContextHistory` no lead existente (aparece na timeline do lead no CRM/app).
- Não dispara `Message`, notificação, push ou redistribuição — a checagem é silenciosa do ponto de vista do responsável atual do lead.
- Índice em `Context.phone` (`db_index=True`), necessário porque a checagem roda em vários pontos de entrada.

**Canais fora do escopo:**
- **ImovelWeb** (`imovelweb_leads`) nunca aplica a checagem: `ImovelWebIntegration` não tem campo `company` — o lead sempre nasce sem company, atribuída depois pela distribuição automática.
- **Site, OLX e GrupoZap** só aplicam a checagem quando a integração tem `company` configurada. Quando a equipe ainda será definida pelo `distribution_orchestrator`, a checagem é pulada.
- **WhatsApp bot** (`process_whatsapp_atom_message`) não foi alterado: já filtra por `company` na própria busca (`Context.objects.filter(central=..., company=..., phone=...)`), só não aplica a janela de dias nem o filtro de `end_condition`.
- **Meta Ads** é a exceção explícita para a entrada nova. A deduplicação da CAPI/Pixel não muda.
- **WhatsApp** continua anexando mensagens à conversa existente; desativar o filtro de leads não cria um Context por mensagem.

**Decisões não óbvias:**
- **Por que `Company` e não `Central`:** duas companies (equipes) da mesma central podem legitimamente atender o mesmo telefone em contextos distintos; o bloqueio só faz sentido dentro da mesma equipe.
- **Por que não `unique=True` em telefone/e-mail:** a regra tem exceções por canal, janela, status e equipe; uma constraint simples não expressa essas regras.
- **Por que pular a checagem quando a `company` ainda não é conhecida:** vários canais criam o lead antes da distribuição decidir a company; aplicar a checagem nesse momento exigiria mover o ponto de disparo para depois do `distribution_orchestrator`, alterando o comportamento do fluxo.
- **Por que `ContextHistory` e não `Message`:** a tentativa de reentrada é um evento de sistema sobre o lead, não uma mensagem trocada com o cliente.

### Descarte de entradas NETIV sem nome válido

Quando `Central.netiv_reject_invalid_name_enabled` está ligado, as entradas NETIV cujo nome esteja vazio, tenha somente espaços ou seja composto apenas de números/formatação telefônica são descartadas antes de procurar ou alterar um lead. O default é desligado em todas as Centrais. O flag não depende da configuração de duplicidade nem da equipe (`Company`).

`chats.lead_entry_filters.should_reject_netiv_entry` é chamado no webhook de leads e nas sincronizações batch/manual. A regra usa o nome recebido antes de qualquer fallback para telefone. No webhook, o descarte retorna HTTP 200 com `action="skipped_invalid_name"` para confirmar o recebimento sem solicitar retry. Não cria Context, Message ou histórico e não atualiza uma conversa existente. Entradas Meta, Site, CSV e cadastro manual não usam essa validação.

Correção do nome na origem seguida de novo envio pode processar a entrada; não há exclusão retroativa nem registro permanente de IDs descartados. O endpoint de agendamento separado não altera o nome do lead.

### Primeira visualização do lead

**O que faz:** registra uma única vez quando um lead ainda não visualizado é aberto por um usuário autorizado e muda seu status de `"1"` para `"2"`.

**Quem dispara:** o usuário autenticado ao abrir o lead no CRM web (`/chat/<id>/`) ou no app (`GET /bff-mobile/v1/leads/<id>/`). No CRM o usuário vem da sessão Django; no BFF mobile, do token DRF em `request.client`.

**Fluxo principal:**
1. A view valida o escopo de acesso do usuário.
2. O serviço `chats.services.mark_lead_as_viewed` bloqueia o lead com `select_for_update()` dentro de `transaction.atomic()`.
3. Se o status ainda for `"1"`, altera para `"2"`.
4. Cria um único `ContextHistory` com `field="Visualização"`, `change="Realizou a Primeira Visualização do Lead"` e o nome do usuário em `responsible`.
5. O histórico aparece na tela web e no campo `history` da resposta mobile.
6. Leads já em `"2"` ou `"3"` não geram outro histórico de primeira visualização.

**Modelos, serviços e endpoints envolvidos:**
- `chats/services.py::mark_lead_as_viewed` — regra compartilhada e proteção contra concorrência.
- `pages/views.py` — abertura do chat no CRM.
- `bff_mobile/views.py` — detalhe do lead no app.
- `Context` e `ContextHistory` — status e registro do evento.

**Side-effects:**
- Atualiza o status do `Context` e grava o `ContextHistory` na mesma transação.
- O `post_save` de `ContextHistory` invalida o cache `chat.history.{lead_id}`.
- O fluxo não usa Celery, pois precisa terminar antes da resposta da abertura do lead.

**Decisões não óbvias:**
- **Reutilizar `ContextHistory`:** o histórico já é exibido no CRM e retornado pelo mobile, evitando novo modelo, tela ou contrato de endpoint.
- **Executar em `chats.services`:** web e mobile compartilham a mesma regra.
- **Usar `select_for_update()` e `transaction.atomic()`:** duas aberturas simultâneas devem gerar somente um primeiro evento.
- **Manter `responsible` como texto:** preserva o contrato histórico existente e registra o nome no momento da visualização.

---

### Importação de leads por CSV (`providers/tasks.py`)

Disparada no upload de CSV em `/settings/import/` (`pages/views.py`). `import_leads_from_csv` trata exportações do Facebook (`file_type="fbcsv"`) e `base_import_from_csv` o modelo padrão (`file_type="basecsv"`, separador `;`). Ambas processam todos os `ImportLeads` com `imported=False`.

- O download usa `requests.get(url, timeout=(5, 60))` e `raise_for_status()` (helper `_download_csv_text`). Antes não havia timeout e uma URL travada prendia um dos poucos processos do worker.
- Cada arquivo é isolado: falha no download ou no processamento é logada com `logger.exception` (inclui o `ImportLeads.id`), o arquivo continua `imported=False` e os demais seguem. A importação seguinte tenta de novo; as demais fontes ficam sujeitas ao filtro de contato ativo, mas Meta/CSV Facebook podem criar novos registros em cada reprocessamento.

## Configuração

| Variável de ambiente | Default | Descrição |
|---|---|---|
| `DUPLICATE_LEAD_PHONE_WINDOW_DAYS` | `90` | Janela, em dias, usada por `find_active_duplicate_lead` para comparar telefone ou e-mail de leads ativos. |

---

## Testes

- `chats/tests_duplicate_lead.py` cobre normalização, busca por duplicidade e registro do evento de reentrada.
- `chats/tests_lead_entry_filters.py` e `pages/test_netiv_entry_filters.py` cobrem o filtro de nome NETIV por Central e sua integração no webhook.
- `chats/tests.py` cobre a mudança de status e a unicidade do histórico da primeira visualização, além da atribuição de crédito de agendamento, reagendamento, rejeição de revisão antiga e idempotência de tentativas repetidas.
- `pages/tests.py` e os testes do BFF mobile cobrem a integração da primeira visualização nas duas superfícies.
- `providers/tests.py` cobre `process_fb_ads_leads` (retry em falha da Meta, lead preservado após a gravação) e o isolamento de falhas nas importações CSV.
- `pages/test_exports.py` cobre as exportações `.xls` (lotes, abas extras, remoção do arquivo temporário, perfis sem regra) e `precadastro/tests.py` a leitura das credenciais da CAPI.

## Agendamento: histórico por novo registro

**O que faz:** quando a data de uma visita existente muda por uma ação de agendamento, o `LeadSchedule` antigo é preservado como histórico e um novo `LeadSchedule` recebe a nova data e um novo ID.

**Quem dispara:** views do CRM e adapters que escrevem pelo serviço compartilhado `chats.visit_booking.save_schedule`, incluindo mobile, APIs e webhook NETIV.

**Fluxo:**
1. O serviço mantém os locks, revisão e idempotência existentes; retry da mesma operação retorna o mesmo registro novo.
2. Na mudança efetiva da data de uma visita (`common` ou `netiv_ia`), captura `ticket_snapshot` antes de alterar o estado, preenche `archived_at` e liga o sucessor por `previous_schedule`.
3. Cria um novo registro com data nova, autor atual e resultado `pending`. A resposta do serviço contém o novo ID.
4. Eventos de auditoria continuam em `VisitBookingEvent`; o evento relaciona o novo ID e preserva os snapshots anterior/posterior. O snapshot visual histórico não é reconstruído para registros antigos sem esses dados.
5. A agenda operacional usa `LeadSchedule.objects.active()`. A agenda visual também apresenta históricos, em cinza e somente leitura, usando o JSON congelado.

O snapshot registra dados de apresentação do lead, corretor, status, resultado, data, tipo, autoria e a logo resolvida sem ambiguidade. O arquivo da logo não é duplicado no storage. Se a URL não estiver mais disponível, a tela usa um placeholder.

**Resultado e atribuição:** Sim/Não atualizam `outcome` no registro ativo sem criar outro agendamento. Um novo retorno começa pendente e não remove a visita efetiva previamente registrada. A autoria da Recepcionista não é classificada como autoria de Operador; a regra existente de crédito por responsável/autor continua valendo.

**Side-effects:** arquivamento, criação do sucessor, revisão, evento de auditoria e crédito são atômicos. Os signals existentes invalidam o cache da agenda ao salvar ambos os registros. A mudança de data pode alterar o ID devolvido pela API; clientes devem usar o ID retornado. Escritas que tentam editar um histórico retornam conflito.

**Arquivos:** `chats/models.py`, `chats/visit_booking.py`, `pages/views.py`, `pages/schedule_presenter.py`, consultas do dashboard/relatórios, `bff_mobile`, `api`, webhook NETIV, Admin e comandos de reconciliação.

**Testes:** `VisitBookingTests` cobre novo ID, snapshot congelado, retry idempotente, resultado preservado e novo resultado pendente.
