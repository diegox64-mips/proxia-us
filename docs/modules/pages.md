# Módulo `pages`

Última revisão: **novembro/2026**

## Identidade visual do login

A tela `/login/`, renderizada por `pages.views.login`, usa formas geométricas decorativas em tons de `#7548D8` no fundo, atrás do formulário, sem bloquear interação. O card central reúne o título, os campos e as ações. Os contornos dos campos, os ícones, o link de recuperação e a logo usam o roxo de marca; superfícies brancas e texto neutro preservam a legibilidade. Os campos de e-mail e senha têm rótulos associados, fundo lilás suave, ícones SVG integrados sem dependência de CDN, contorno arredondado e destaque de foco. O login e o alternador de senha usam JavaScript nativo, sem depender do jQuery ou Bootstrap JavaScript externo. O botão acessível de mostrar/ocultar senha atualiza seu rótulo e estado. O botão **ENTRAR** é um CTA compacto com preenchimento em gradiente roxo, texto branco, cantos arredondados e ícone SVG à esquerda; hover, active e foco têm estados visuais próprios. O link “Esqueci minha senha” aparece centralizado logo abaixo do botão. A mensagem de credenciais inválidas é vermelha e usa peso de fonte normal. O favicon compartilhado entre login, recuperação de senha, redefinição, sucesso e CRM exibe um cérebro roxo em SVG. Animações/transições são reduzidas quando o usuário assim prefere.

**Arquivos e efeitos:** `pages/templates/pages/authentication/login.html`, `recover.html`, `reset.html`, `success.html`, `pages/templates/pages/layout.html`, `pages/static/pages/images/logo_login.png` e `pages/static/pages/images/favicon_brain.svg`. A logo permanece com dimensões e transparência existentes e também é usada no rodapé. O ajuste é visual; não altera a paleta global, o POST para `/auth/login/`, a recuperação de senha ou os links/selos de terceiros no rodapé, e não dispara efeitos externos.

## Menu principal

O CRM autenticado usa um menu lateral esquerdo com visual Material. No desktop, a barra começa aberta e pode ser recolhida para dar espaço ao conteúdo. Em celular e tablet, o botão Menu abre um drawer com fechamento por botão, Escape ou clique fora. As subopções são expandidas dentro do próprio grupo, e a rota atual abre sua seção. O rodapé reúne a conta e a saída; a Recepcionista vê Agenda e Sair. O relatório de agendamentos em modo TV não renderiza navegação.

**Fluxo e arquivos:** `pages/templates/pages/layout.html` inclui `_sidebar.html` e `_sidebar_link.html`. A visibilidade continua condicionada ao papel e aos módulos da Central. `pages/static/pages/css/sidebar.css` define o layout e `pages/static/pages/js/sidebar.js` gerencia o drawer, o recolhimento e a seleção. O drawer reutiliza o mesmo HTML e fecha antes de abrir o modal Bootstrap de Distribuições.

**Efeitos:** a navegação usa as rotas e permissões existentes, sem gravar estado. O sino mantém seus IDs e a consulta já existente no `main.js`, exceto no modo TV, que não renderiza o sino. Sem novos endpoints, migrations, mudanças de cache, integrações ou tarefas.

## Meta Ads e criação de criativos

O menu lateral **Anúncios** (`/marketing/ads/`) abre o fluxo de Facebook/Meta Marketing para os papéis permitidos. Não existe uma rota separada chamada “Creative Studio”: a criação do criativo acontece no modal **Criar anúncio/Editar** dentro da tela de detalhes da campanha (`/marketing/ads/<bm_id>/campaign/<campaign_id>/`). O caminho completo de configuração da página, seleção do Business Manager, conta de anúncios e campanha está documentado em [Meta Ads API](../integrations/meta-ads-api.md#caminho-de-acesso-à-criação-de-criativos-no-crm).

## Agenda e cadastro da Recepcionista

A agenda `/schedules/` usa `pages.views.schedule` para a página e o feed JSON, e `schedule_details` para o ticket e suas ações. O painel de filtros mantém os parâmetros `from`, `to` e `q`; o exportador existente continua restrito aos papéis que já têm essa funcionalidade.

Somente `recepcionistas` vê **CADASTRAR NOVO LEAD** na agenda, ao lado do botão FILTRAR. O link abre o cadastro manual existente em `/settings/import/`; não há link duplicado no menu lateral. Para esse perfil, o formulário aparece centralizado em um cartão lilás claro com título e rótulos em maiúsculas, contornos índigo e o seletor obrigatório de corretor destacado em laranja. O perfil recebe apenas agenda, detalhe do ticket, detalhes do lead e Lead Off manual; o middleware também bloqueia URLs diretas para telas não autorizadas.

No Lead Off da Recepcionista, o campo de corretor é opcional: se ficar em branco, o lead vai para a carteira do Gestor da `company` (`responsible=None`); se um corretor for selecionado, o backend valida que é um Operador ativo da própria `company` antes de deduplicação, criação de `Context`/`Message`, webhook ou ligação. Outros papéis mantêm o fluxo anterior.

O cadastro manual da Recepcionista é unificado: além dos dados do lead e do corretor, ela pode informar **Empreendimento** (gravado em `Context.enterprise` com o nome do `Empreendimento` da Central) e uma **data/hora de visita** opcional. Quando a data é futura, o agendamento é criado via `save_schedule` com `outcome='pending'`; quando a data já chegou (`<= agora`), o formulário libera os rádios **A Visita Ocorreu?** (Pendente/Sim/Não), mapeados para `pending`/`completed`/`no_show`. Tentar confirmar Sim/Não em data futura retorna erro de formulário sem criar o lead. Se o lead for duplicado, o agendamento é registrado no lead existente e o redirect vai para `/schedules/`; lead novo com agendamento também redireciona para a agenda.

A agenda exibe para `recepcionistas` o painel **AGENDAMENTOS DE HOJE**: cards com horário, nome, corretor, empreendimento, telefone, e-mail e status da visita dos agendamentos ativos do dia (filtrados pelo corretor selecionado na toolbar). Cada card oferece **VER DETALHES DO LEAD** (`/chat/<id>/`), **TICKET / REAGENDAR** e, após o horário da visita, os botões **SIM/NÃO** que submetem `action=outcome` com `next=/schedules/` para voltar ao painel.

A Recepcionista pode abrir `/chat/<id>/` somente de leads da própria `company` (`ReceptionistAccessMiddleware` libera `chat` GET/POST e `pages.views.chat` filtra por central+company). A visualização **não** marca o lead como visto (`mark_lead_as_viewed` é ignorado para esse perfil) e `?delete=` é bloqueado com 403; POSTs de edição caem no bloqueio de atribuição existente (409). O ticket de agendamento exibe "Ir para o lead" para todos os papéis com acesso ao detalhe.

O ticket ativo e o snapshot histórico são montados por `pages.schedule_presenter.schedule_ticket`. O empreendimento é resolvido na mesma Central por `netiv_id` quando `Context.enterprise` é numérico ou por nome exato único quando é texto. Correspondência ambígua ou ausente não escolhe uma logo arbitrária. O nome resolvido também aparece no campo **Empreendimento** dos dados do ticket, inclusive para registros históricos que já possuem snapshot.

O ticket ativo tem fundo lilás claro e apresenta presença somente após o horário da visita; Sim/Não são radios com visual de quadrados para preservar seleção única. “Reagendar / Retorno de Visita” cria outro ID pelo serviço transacional. O ticket anterior exibe os dados do snapshot em cinza, sem formulários; o novo item segue editável conforme o papel. Os botões do rodapé **VOLTAR PARA A AGENDA** e **EXCLUIR AGENDAMENTO** ficam sobre fundo transparente e usam texto laranja em retângulos brancos com contorno laranja escuro. O painel de filtro tem rótulos em maiúsculas, datas alinhadas, contornos índigo e botões FILTRAR/EXPORTAR lado a lado. Para Recepcionistas, FILTRAR e o CTA laranja CADASTRAR NOVO LEAD ficam lado a lado; o CTA não aparece para outros papéis.

**Visual da agenda, contagem diária e indicadores mensais:** a agenda `/schedules/` adota o tema visual índigo do PROXIA (`.schedule-calendar` em `schedule-ticket.css`): cabeçalho em gradiente índigo (`#19155b` → `#281dd8`) com título à esquerda e controles `Dia`/`Mês`/setas em cápsula à direita, cabeçalho dos dias da semana em lilás claro (`#f0efff`), overlay translúcido com spinner durante o carregamento (`.schedule-calendar__loader`), e eventos em cápsula sólida (`.schedule-pill`) exibindo apenas o primeiro nome do lead com o nome completo no `title`. O feed `getPosts` filtra pelo período visível (`start`/`end`), anota `first_completed_id` para colorir 1ª visita realizada (`#2CBD67`), retorno realizado (`#EC4899`), IA (`#9333EA`) e ausências/históricos (`#9ca3af`), e expõe `dateKey`, `isSchedule` e `isEffective`. Na visão mensal, cada dia com agendamentos recebe uma contagem compacta (`.schedule-day-count`) ao lado do número do dia (excluindo `ImportantDate`). Logo acima do calendário (`.schedule-overview`), dois indicadores modernos centralizados (`.schedule-kpis`) dividem a faixa com a legenda de status alinhada à direita e exibem **Agendamentos do mês** e **Agendamentos efetivos** (ambos com o chip do mês filtrado e visitas confirmadas com "SIM" em "A visita ocorreu?", acompanhadas do anel de taxa de efetivação), pré-calculados no servidor para o mês filtrado e sincronizados dinamicamente ao navegar entre meses ou alternar para a visão `Dia` (via `getMonthSummary=true&month=AAAA-MM`).

**Arquivos e efeitos:** `pages/views.py`, `pages/schedule_presenter.py`, `schedule.html`, `schedule_details.html`, `import.html`, `layout.html`, `schedule-ticket.css` e `main.js`. Cadastro manual mantém a deduplicação e os efeitos existentes de criação de mensagem, webhook e chamada ao corretor atribuído; o ticket histórico não aciona novos efeitos.

**Testes:** `pages/test_receptionist_schedule.py` e `pages/test_schedule_calendar.py` cobrem acesso, CTA exclusivo, vínculo ao corretor, feed visível, cores, contagem diária e indicadores mensais filtrados por papel, mês e operador/empresa.

---

## Relatório de Agendamentos da Central

Usuários do grupo `centrais` acessam **Relatórios → Agendamentos** (`GET /report/schedules/`). A página agrega, por Company ativa da própria Central, visitas da Agenda e vendas faturadas. A sessão Django autentica a leitura; usuários de outros grupos e Recepcionistas recebem 403, e Company fora da Central/inativa não pode ser consultada.

O usuário escolhe até cinco Companies e datas **DE/PARA** inclusivas. As datas permanecem visíveis e editáveis ao reaplicar filtros ou alternar o Modo TV. Sem datas, o padrão é o primeiro dia do mês até hoje. A data de agenda é `LeadSchedule.publish_at`; entram `common` e `netiv_ia`, ativos e históricos cujo lead pertence à Central autenticada. Total conta cada linha uma vez, Efetivos contam `outcome='completed'`, e Retornos contam `archived_at` preenchido. Uma linha pode pertencer aos três indicadores. Histórico é filtrado pela data original marcada, não pela data de arquivamento nem pela data em que Sim foi registrado. Não se infere efetividade de `finished=True` em registros legados.

O rótulo **Período Filtrado:** aparece acima dos cartões, 30% maior que o estilo-base, junto das datas em negrito dentro de um retângulo índigo discreto, sem detalhe lateral contrastante.

O filtro **CANAL DE AQUISIÇÃO** usa `Context.acquisition_channel` e oferece Meta Ads, Landing Page, Cadastro Manual, NETIV (ANA) e Outros canais; sem seleção, considera todos. Ele filtra agendamentos, efetivos, retornos e vendas simples/por contrato. O canal selecionado acompanha o período ao abrir detalhes ou alternar o Modo TV. Valores desconhecidos retornam HTTP 400. Veja também o mapeamento e o preenchimento dos leads antigos em [Chats](chats.md) e [ADR-008](../decisions/008-canal-de-aquisicao.md).

Abaixo de "Outros canais", o mesmo seletor traz o grupo **Campanha informada no lead**. As opções vêm de `chats.CampaignFilterOption`, cadastradas por Central no Django Admin (**Chats → Opções de campanha do relatório**). Cada opção tem nome, termos "qualquer um" (OU), termos "e também" (E), ordem e ativo. A busca é por texto, sem diferenciar maiúsculas de minúsculas, em `Context.campaign` (coluna `campanha` da importação ou campo do cadastro manual). A migration `chats/0129` cria Panfleto, Abordagem, Abordagem de Rua e Panfletagem em todas as Centrais existentes. Na URL, o valor é `channel=campanha_<id>`; opção inativa, de outra Central ou inexistente retorna HTTP 400. Quando uma opção de campanha é escolhida, ela substitui o filtro por `acquisition_channel` em todos os indicadores das Companies selecionadas. Qualquer opção escolhida (fixa ou de campanha) destaca o seletor com contorno laranja (`.is-selected`, aplicado no servidor e no `change` via JS).

**Venda realizada** usa os **meses inteiros** do período: do dia 1º do mês de DE até o último dia do mês de PARA (ex.: 05/11–20/11 conta 01/11–30/11). Agendamentos, efetivos e retornos continuam com as datas exatas de DE/PARA.

O balão **?** explica os percentuais do cartão (0% quando a base é zero): efetivação = Efetivos ÷ Totais; retorno = Retornos ÷ Efetivos; vendas = Vendas ÷ Retornos. Retorno e vendas podem passar de 100%. O JSON mantém `effective_returned` para compatibilidade, calculado por `Exists`, mas o campo não alimenta a taxa de retorno. A agregação mantém três consultas.

Vendas consideram os meses completos de DE/PARA: contratos assinados pela data comercial `Context.date_of_sale`, ou pela criação do contrato quando a data comercial está vazia; vendas simples usam `Context.date_of_sale`. Leads já representados por contrato assinado não contam novamente como venda simples. Distratos são excluídos; os demais status (inclusive nulo/vazio) permanecem. A Company é a do lead (`Context.company_id`), por ID, não a do corretor nem um Empreendimento de nome correspondente. Os cartões não expõem dados pessoais. O endpoint também oferece JSON com `format=json`.

**Atualização automática:** no Django Admin, edite a Central na seção **Relatório de Agendamentos**. A migration `clients/0120` deixa o recurso desligado e sugere 60 segundos; o Admin e o banco aceitam de 5 a 86.400 segundos. Quando ativo, a aba visível solicita `format=results` e troca apenas o fragmento dos cartões, com o último recorte aplicado. Não sobrescreve edições no formulário e não executa em segundo plano com a aba fechada. Mudanças de configuração chegam no próximo refresh ou ao reabrir a página; uma aba que estava sem refresh precisa ser recarregada para iniciar. **Modo TV** continua disponível; **Expandir tela** foi removido.

**Atalhos:** Totais, Efetivos e Retornos abrem `/report/schedules/<company_id>/` com a seção clicada destacada. Cada tabela rolável é paginada e tem uma linha por visita. As pizzas agrupam agendamentos totais e efetivos pelo responsável atual do lead. A tela mostra nome, chegada, campanha ou canal, responsável atual, última atualização e data da visita. **Venda realizada**, em Centrais B2B, abre `/sales/?schedule_company=<id>` com os mesmos meses completos, Company e canal/campanha do cartão. O atalho não substitui os filtros e o XLS normais de Vendas Faturadas.

**Arquivos e efeitos:** `clients/models.py`, `clients/admin.py`, `pages/schedule_metrics.py`, `salesmanagement/sales_metrics.py`, `pages/views.py`, `pages/urls.py`, `schedule_report.html`, `_schedule_report_results.html` e `schedule_report_detail.html`. As telas só leem dados, sem Celery, integrações ou cache de resultados. Salvar o Admin só persiste a configuração da Central.

**Testes:** `pages/test_schedule_report.py` cobre datas, refresh, taxa, escopo de dados, paridade entre cartões e telas de detalhe e quantidade fixa de queries da agregação. `pages/test_sales_export.py` verifica o XLS existente.

---

## Responsabilidade

Hospedar as principais views web do CRM, incluindo a tela de vendas faturadas, integrações NETIV e rotinas administrativas de sincronização. No Django Admin, o app `pages` aparece como **DEMAIS INTEGRAÇÕES** (antes "Integrações Externas" e "Configurações Netiv"), agrupando configurações e logs de NETIV, Ranking, Webropay e outras integrações. O CV CRM aparece em um grupo próprio, **INTEGRAÇÃO CV CRM**, com os itens numerados de PASSO 1 a PASSO 6.

---

## Modelos principais

### `NetivConfig`

O item de menu administrativo redireciona para o singleton usando o URLconf da requisição: `/admin/pages/netivconfig/1/change/` no desenvolvimento e `/pages/netivconfig/1/change/` no host administrativo de produção. O fallback de criação também usa uma rota nomeada, sem prefixo `/admin` fixo. O inventário de telas, ações de sincronização, hosts e side-effects está em [Integração NETIV](../integrations/netiv.md#endereços-de-produção).

| Campo | Tipo | Descrição |
|---|---|---|
| `netiv_api_url` | `URLField` | URL do backend do NETIV |
| `netiv_frontend_url` | `URLField` | URL principal do frontend NETIV |
| `netiv_fallback_url` | `URLField` | URL alternativa quando o SSO falha |
| `sso_timeout_seconds` | `PositiveIntegerField` | timeout do login automático |
| `sso_shared_secret` | `CharField` | secret do JWT/SSO |
| `netiv_central` | `ForeignKey(Central)` | central receptora dos dados do NETIV |

### `NetivSyncLog` e `NetivSyncIssue`

As sincronizações manual e diária de leads usam `pages/netiv_lead_import.py`: uma transação por conversa, continuidade após falhas individuais e checkpoint por página. O log registra métricas, heartbeat e resultado `success`/`partial`/`error`; ocorrências individuais sanitizadas ficam em tabela própria, acessível por link e listagem paginada no Admin. Não há log por sucesso nem armazenamento de payload pessoal nas ocorrências.

O contrato de contato, critérios de interrupção, side-effects, replay e limites de recuperação estão em [Importação resiliente NETIV](../integrations/netiv.md#importação-resiliente-de-leads). A migration correspondente é `0025_netiv_resilient_lead_sync`.

### `RankingConfig`

| Campo | Tipo | Descrição |
|---|---|---|
| `ranking_api_url` | `URLField` | URL base da API do Ranking |
| `ranking_api_token` | `CharField` | token de autenticação |
| `updated_at` | `DateTimeField` | último update da configuração |

### `RankingUser`

| Campo | Tipo | Descrição |
|---|---|---|
| `ranking_user_id` | `CharField` | ID do usuário no Ranking |
| `name` | `CharField` | nome original retornado pela API |
| `normalized_name` | `CharField` | nome normalizado para match |
| `email` | `EmailField` | e-mail usado no envio da pontuação |
| `cpf` | `CharField` | CPF limpo, só dígitos |
| `company_id` | `CharField` | company_id da API do Ranking |
| `team_ids` | `JSONField` | lista de times associados |
| `access` | `IntegerField` | nível de acesso retornado pela API |
| `active` | `BooleanField` | marca se está ativo no mirror local |
| `raw_data` | `JSONField` | payload bruto da API para inspeção |

**Regras de negócio importantes:**
- `RankingConfig` é singleton, assim como `NetivConfig`.
- `RankingUser.normalized_name` é gerado automaticamente antes de salvar.
- O envio ao Ranking só acontece quando o nome do corretor encontra um vendedor local sem ambiguidade.

---

## Fluxos principais

### Exclusão de leads

A exclusão individual iniciada em `/chat/<id>/?delete=true` e a exclusão em
massa iniciada em `/leads/transfer/` delegam a remoção a
`distributions.lead_deletion.delete_leads_with_log`. O escopo permissivo atual
permanece o mesmo: Central vê leads da própria Central; Company/operadores
ficam limitados à própria Company ou carteira, conforme a consulta já existente.
O serviço registra autor, data e snapshots em `LeadDeletionLog`, visível e
exportável no Django Admin. Detalhes de campos, transação, escopo do Admin e
planilha estão em [Distributions](distributions.md#auditoria-de-exclusão-de-leads).

### Agenda e histórico na roleta

Em `/settings/distributions/operators/?mode=roleta`, o gestor vê a agenda da
Central e os últimos dez ajustes novos da própria equipe. Usuários de Central
selecionam uma equipe autorizada. Os cartões são somente leitura; a agenda é
editada no Admin. O servidor valida a janela novamente em cada POST, inclusive
para TA; a interface mostra o estado confirmado após o redirect.

Na tela de distribuição de operadores, o marcador de telefone e seta identifica
o corretor da última entrega inicial confirmada pela roleta. O marcador é
visual, não altera a ordem da distribuição e não acompanha redistribuições por
TA; atualiza ao abrir a tela. Ao salvar a roleta sem corretores, a tela informa
que TA foi desativado, a roleta parada e os leads mantidos com seus responsáveis.

O helper "Entenda como funciona" informa que entregas automáticas e
transferências manuais elegíveis só entram no TA quando a primeira
transferência ocorreu hoje e depois de ligar o TA, dentro da agenda válida
programada, e o lead foi criado hoje. Uma transferência manual pode iniciar o
TA com a distribuição automática da roleta parada; as prioridades salvas
continuam sendo usadas. Leads antigos continuam podendo ser transferidos
manualmente, mas não entram no TA.
Desligar e religar cria um novo corte;
alterar minutos não o muda. TA legado sem horário exige nova confirmação.
Parada, fim da agenda e virada do dia encerram o acompanhamento sem alterar o
responsável. Uma transferência nova não libera carteiras de dias anteriores.

### Exportar vendas faturadas em XLS

1. Um usuário autenticado com `clients.can_approve_sales` pode selecionar mês, empreendimento, ambos ou nenhum filtro na página **Vendas Faturadas** e clicar em **Baixar XLS**, ao lado do filtro de mês.
2. O navegador envia `GET /sales/?export=xls`, preservando os filtros selecionados; sem mês ou empreendimento, usa todos os resultados correspondentes ao status e escopo atuais.
3. `pages.views.sales_list` valida a permissão efetiva em `request.user`, a data, o empreendimento dentro do escopo disponível ao perfil e o acesso B2B. A exportação reutiliza as consultas e a lista consolidada da própria página, incluindo contratos e vendas simples conforme seus filtros; distratos seguem excluídos.
4. `pages.sales_export.build_sales_xls_response` transforma essa lista em arquivo `.xls` para download direto. As colunas incluem cliente, empreendimento, unidade, corretor, data e valor da venda, comissão, status, equipe e gestor. Dados pessoais de contato, documentos, PIX e endereço não são exportados.

O limite é de 5.000 vendas por arquivo. Acima dele, retorna HTTP 413 antes de montar o workbook e orienta a aplicar filtros. Sem a permissão, o endpoint retorna HTTP 403; filtros inválidos retornam HTTP 400 e empreendimento inexistente ou fora do escopo retorna HTTP 404. A exportação é somente leitura: não cria histórico, não envia dados a serviços externos e não usa e-mail, S3 ou Celery. O botão é omitido para quem não pode aprovar.

### Data comercial e filtro mensal de vendas

1. O usuário edita **DATA DA VENDA** no modal e salva em `POST /salesmanagement/vendas/salvar/`. `pages.views.save_sale_data` valida a data antes das gravações do salvamento normal e atualiza `Context.date_of_sale` tanto para `simple` quanto para `contract`.
2. `sales_list` e `sales_distrato_list`, em `leads/pages/views.py`, usam essa data comercial no filtro `mes=AAAA-MM`, na tabela, no preenchimento do modal e na ordenação. Se o lead do contrato não tiver data comercial, usam `Contract.created_date` como alternativa histórica. O campo de criação do contrato no banco nunca é alterado.
3. Antes do filtro mensal, as consultas excluem das vendas simples os leads já representados pelos contratos no escopo de perfil e empreendimento. Assim, um contrato não reaparece como venda simples em outro mês.
4. Uma data inválida retorna HTTP 400 sem salvar os demais campos nem criar histórico de data. Data vazia preserva o valor atual no salvamento normal; `save_only` mantém suas exigências de preenchimento. `status_only`, usado no modal de distrato, continua alterando exclusivamente o status e não valida nem edita a data.
5. Alterações válidas de data geram `ContextHistory` nos dois tipos de venda; a primeira edição de contrato sem data comercial registra `N/A` como valor anterior. O salvamento mantém seus signals e as regras existentes de reenvio de vendas aprovadas à Webropay.

**Limites:** contratos com data comercial já preenchida passam a aparecer pelo mês dessa data. A seleção continua oferecendo os últimos 12 meses. O builder Webropay mantém sua regra própria de data de contrato; esta correção não modifica payloads externos.

Testes de regressão: `pages.tests.SaleDateTests` cobre persistência, filtro, ordenação, alternativa histórica, deduplicação, validação, auditoria, permissões e escopos das duas listagens.

### Aprovação de venda com envio ao Ranking

1. O usuário abre a venda em `sales_list.html`.
2. O modal já preenche o corretor e o valor da unidade.
3. Ao clicar em **Aprovar**, o formulário do modal é enviado para `approve_sale`.
4. A view aprova a venda no Django.
5. Se o fluxo for individual, o sistema tenta resolver o vendedor do Ranking por nome normalizado e CPF.
6. O valor da venda é limpo para dígitos e enviado ao Ranking.
7. O resultado aparece no histórico do lead e no alerta retornado para a tela.

### Acesso ao modal Dados da Venda

- `clients.can_view_sale_data` permite abrir **DADOS DA VENDA** na lista de vendas faturadas, mas não autoriza alterações. Sem aprovação, os campos ficam em um `fieldset` desabilitado, o botão **Salvar** não é renderizado e o JavaScript não envia o formulário. Elementos exclusivos de aprovação podem não existir no DOM e são tratados como opcionais.
- `clients.can_approve_sales` habilita as ações de alteração/aprovação. Para salvar pelo modal, `save_sale_data` exige **visualização e aprovação**, inclusive nos modos `save_only` e `status_only`. Sem essas permissões, retorna HTTP 403 antes de alterar a venda, comissões, histórico ou disparar integrações.
- Os status **EDITAR** e **DEVOLVIDA** exigem também `clients.can_use_restricted_status`, tanto no salvamento normal quanto em `status_only`. A permissão `clients.can_edit_sale_managers` continua exclusiva da atribuição de gestores em `assign_sale_manager`, sem liberar edição geral da venda.
- As autorizações usam as permissões efetivas do Django em `request.user` (diretas ou por grupo; superusuário ativo mantém acesso), não o objeto de perfil compartilhado em cache. E-mails da diretoria e o username `gestor` **não concedem mais acesso automático**: usuários não superusuários precisam receber as permissões no Admin.

Testes: `pages.test_sale_permissions.SaleDataPermissionTests` cobre consulta sem ações de escrita, requisições manuais negadas sem efeitos colaterais, status restritos, permissões por grupo, revogação com perfil em cache e ausência de privilégios por identidade.

### Aprovação individual com envio opcional ao Webropay

1. O modal `sales_list.html` apresenta o checkbox **Enviar comissão para a Webropay** abaixo de **Venda Closer**.
2. O checkbox nasce desmarcado para vendas existentes e novas. Quando desmarcado, os cards **PAGAMENTO DA COMISSÃO** e **RESPONSÁVEIS PELA COMISSÃO** ficam ocultos, a aprovação individual não valida dados do Webropay nem o nome do lead e a venda segue para aprovação/Ranking sem chamada à API Webropay.
3. Quando marcado, os cards são exibidos e as validações de pagador, responsáveis e parcelas continuam obrigatórias antes da aprovação. O nome do lead deve estar preenchido e ter até 255 caracteres, sem restrições de formato: prefixos operacionais como `L 24 - Alex Sandro`, números e pontuação são aceitos.
4. A flag `Context.sale_send_to_webropay` é salva no backend. Parcelas e responsáveis já persistidos nunca são apagados quando a flag é desligada.
5. Depois de um envio Webropay bem-sucedido, o checkbox fica marcado e desabilitado no modal.
6. A aprovação em lote continua fora deste fluxo e não é alterada por esta regra.

### Nome operacional do lead na venda

1. Ao SALVAR ou APROVAR E ENVIAR com Webropay habilitada, o frontend verifica somente se `cliente` está preenchido e tem até 255 caracteres, desconsiderando espaços nas extremidades para essa verificação. Não exige nome civil nem restringe números, prefixos, sufixos, pontuação ou caracteres Unicode.
2. `save_sale_data` aplica essa regra ao campo recebido; `approve_sale` consulta o nome atual de `Context` pelo `lead_id` (ou pelos `lead_ids` na aprovação em lote). Renomear o lead não muda sua identificação nem exige que o nome enviado pelo modal coincida com o cadastro.
3. `_is_valid_sale_client_name`, em `leads/pages/views.py`, e `isValidClientName`, em `sales_list.html`, implementam a checagem. Nomes como `L 24 - Alex Sandro` e `Alex Sandro (Cliente)` são aceitos sem remover as marcações.
4. Campos vazios, compostos apenas por espaços ou acima do limite retornam uma mensagem específica sobre CLIENTE; a mensagem não atribui esse erro a telefone ou e-mail. Com Webropay desmarcada, a aprovação individual continua sem essa validação.
5. A mudança não altera permissões (`user_can_approve_sales`), validações de documentos, contatos e parcelas, auditoria ou regras de envio. O nome cadastrado é preservado e enviado integralmente à Webropay como nome do comprador e, quando aplicável, do pagador. As restrições do serviço externo ainda precisam ser respeitadas.

Testes de regressão: `pages.tests.SaveSaleDataClientNameTests` cobre salvar, aprovação individual/lote, renomeação, permissões e validações restantes; `node --test leads/pages/sales_list.test.cjs` verifica a validação JavaScript do template.

### Sincronização manual dos vendedores do Ranking

1. O admin abre `RankingConfig`.
2. Clica em **Sincronizar Usuários do Ranking**.
3. A view chama `GET /users`.
4. Cada usuário é salvo ou atualizado na tabela `RankingUser`.
5. A lista do admin passa a mostrar os IDs e demais campos para conferência.

### Cadastro de usuários das equipes

1. O gestor dispara o cadastro pelos modais de `settings__equipe.html` ou `central/settings_central__equipes.html`.
2. O campo **Permissão** é obrigatório no navegador e deve corresponder a um grupo Django válido.
3. O formulário envia `POST /api/internal/companies/` com `create_user` ou `create_central_user`.
4. A view `companies_api`, em `leads/pages/views.py`, valida a presença da role antes de consultar `Group`; roles ausentes ou inválidas retornam à tela de origem com `err=true` e um parâmetro de erro para exibir uma mensagem amigável.
5. Com uma role válida, o usuário é criado, associado ao grupo e o e-mail de ativação é enfileirado pela task existente.

A validação permanece no backend porque o atributo HTML pode ser ignorado ou contornado em requisições fora do navegador. Essa proteção evita que `Group.objects.get` seja chamado com nome vazio e gere erro interno.

### Seleção do pagador da comissão no modal de venda

1. O usuário abre `sales_list.html` ou `sales_distrato_list.html` e visualiza o card **PAGADOR DA COMISSÃO**, incluindo o identificador da venda no título.
2. No modal de vendas, ao marcar **Usar dados da REAL PRIME**, o template preenche os campos de comprador com o payload fixo da empresa (`39.155.588/0001-98` e endereço da REAL PRIME) e bloqueia a edição desses campos.
3. No modal de distrato, o card inteiro e os demais campos da venda são somente leitura; apenas o dropdown de status fica editável para conferência e correção do fluxo.
4. O botão **Salvar** do modal de distrato usa o modo `status_only`, que atualiza exclusivamente `sale_status` e seu histórico, sem exigir ou sobrescrever os demais dados da venda.
5. No modal de distrato, o topo apresenta o aviso de conferência e a edição dos campos depende da mudança de status; o rodapé não repete o alerta antigo. A tabela de comissões, a data de pagamento e o card do pagador usam apresentação neutra, mantendo o destaque laranja apenas no status.
6. O card **RESPONSÁVEIS PELA COMISSÃO** é carregado em modo somente leitura a partir das roles salvas da venda e serve como histórico para auditoria interna.
7. Os dois modais compartilham o mesmo layout visual do card; o modal de vendas permite a seleção e o preenchimento apenas no frontend, sem chamada de backend nem alteração de contrato.
6. Os dois modais compartilham o mesmo layout visual do card; o modal de vendas permite a seleção e o preenchimento apenas no frontend, sem chamada de backend nem alteração de contrato.

### Data do pagamento e parcela da comissão

Os modais de vendas e de distrato exibem o campo **Data do Pagamento de Comissão** dentro do card **PAGADOR DA COMISSÃO** e apresentam ao lado do título o ID da venda. No rodapé do card, um aviso em retângulo amarelo, sem o título `AVISO!`, informa que o pagamento é realizado em uma única parcela. A quantidade de parcelas não é editável nem exibida: o formulário envia `commission_installments=1`, a view persiste esse valor para usuários autorizados e o builder do Webropay força uma única parcela também para registros antigos.

---

### Notificação de envio à Webropay

A task `send_webropay_send_log_email`, em `leads/pages/tasks.py`, é disparada após o registro do log de envio e notifica os destinatários ativos configurados no Admin. Os destinatários podem ser cadastrados em múltiplas linhas inline na tela da Configuração Webropay, com nome, e-mail e status ativo. O e-mail usa `leads/pages/templates/emails/webropay_send_log.html` para organizar status, venda, pagador, compradores, endereços, parcelas, recebíveis e retorno da API em cards e tabelas, sem expor JSON bruto. Valores monetários enviados em centavos são exibidos em reais pelo filtro `brl_cents`; cada recebível também exibe o percentual correspondente da distribuição da venda. A mensagem exibe o `Valor da Parcela` por parcela e o valor total da comissão, ambos calculados pela soma dos recebíveis. Em alterações, a seção de diferenças permanece disponível para auditoria.

### Tela inicial de leads (`home`) e kanban

`GET /leads/` (`pages/views.home`) monta a lista paginada, os contadores da lateral e o kanban.

- **Estilo do formulário de filtros e seleção de leads**: os campos mantêm o layout existente, com cantos arredondados e contorno índigo; Nome, Telefone e E-mail recebem acento índigo na borda esquerda e rótulos em negrito. O placeholder do e-mail também usa índigo. O dropdown de operação exibe texto e seta índigo, e a lista de corretores exibe os nomes em índigo. O título do painel de seleção fica em maiúsculas e a orientação de múltipla seleção aparece centralizada, em fonte menor, laranja claro e com ícone informativo. O título é "FILTRO DE LEADS", o link **+ Filtro avançado** é índigo e negrito, e os botões Buscar e Concluir têm fundo branco, contorno/texto verdes, ícones e bordas arredondadas; Concluir fica mais estreito e centralizado. As operações em massa são **Excluir Selecionados** e **Transferir lead para...**. Os campos de data usam os rótulos "Última Atualização", "Data Venda - Início" e "Data Venda - Final". Os estilos ficam escopados aos blocos da página em `leads/pages/static/pages/css/main.css`.
- **Filtro por e-mail**: o formulário em `leads/pages/templates/pages/home.html` envia `email` por GET; `build_filtered_leads`, em `leads/pages/views.py`, aplica `email__icontains` sobre `Context.email`, permitindo localizar por endereço completo ou trecho. O filtro mantém o escopo de acesso já aplicado ao usuário e também é usado pelo carregamento sob demanda do kanban.
- **Contadores da lateral**: gestor de empresa (`clientes`) vê total e não respondidos (`status` 1 ou 2) por operador; central (`centrais`) vê por empresa ativa (total excluindo `whatsapp-bot`). Calculados numa única query agregada.
- **Kanban (carregado sob demanda)**: uma coluna por `Condition` nos grupos Entrada/Relacionamento/Oportunidades. A página traz só a estrutura e os **totais** de cada coluna (uma query agregada por `condition_id`); os cards **não** são renderizados no servidor. Quando o kanban fica visível (botão Kanban, preferência `leads_view` salva no `localStorage` ou troca de aba de grupo), o JS de `home.html` busca os 30 primeiros cards de cada coluna **do grupo visível** em `GET /leads/kanban/column/?kanban_condition=<pk>&offset=0` (+ os filtros da URL), uma vez por grupo. "Carregar mais" usa o mesmo endpoint com `offset`; ele busca 31 itens para saber se há próxima página.
- Motivo: a visão padrão é a tabela — antes, todo carregamento da página montava 26 colunas × até 30 cards (~780) mesmo sem o kanban aparecer.
- Out/2026: 164 → 40 queries (agregação dos contadores) → **14** (kanban sob demanda) na visão de gestor; na visão de central, 167 → 23 ms e 716 → 98 KB de HTML (medido com 3 mil leads), sem mudança nos números nem no HTML dos cards.

### Alerta de retorno (`POST /api/internal/alerts/`)

Cria/atualiza o `LeadSchedule` do lead e, para `alertType=return_call`, uma `Notifications` para o responsável. Data obrigatória no formato `dd/mm/aaaa hh:mm`; vazia ou inválida → `400 {"error": ...}` sem gravar nada (antes: 500). O `CreateAlert` em `static/pages/js/main.js` valida antes de enviar e mostra o erro da API.

### Chat do lead (`GET/POST /chat/<id>/`)

O lead é buscado **dentro do escopo do usuário** (central → mesma central; gestor de empresa → mesma empresa; operador → só leads em que é responsável). Fora do escopo:

- lead existe (tipicamente **transferido** para outro corretor enquanto o link ainda estava aberto) → redireciona para `/leads/` com o aviso "Este lead não está mais atribuído a você" (mensagem `lead_not_assigned`, exibida em `home.html`);
- lead não existe → 404.

Até out/2026 os dois casos davam 500 (`Context.DoesNotExist`).

As mensagens vêm de `Message.get_message_by_lead` **sem cache**. O cache antigo usava `str(lead)` como chave — e `Context.__str__` retorna `source`, então lead com `source` vazio derrubava o chat com 500; além disso a leitura era descartada e cada abertura gravava as mensagens no Redis sem expiração (~6 mil chaves, ~28 MB de 50 MB em out/2026).

### Integração CV CRM — corretores e vínculos locais

`CvCrmConfig`, `CvCrmBroker`, `CvCrmSyncLog`, `CvCrmLeadDelivery` e `CvCrmExportState` guardam configuração, espelho de corretores, histórico de importação, resultado por lead e proteção operacional. Um superusuário configura a Central e as credenciais em **INTEGRAÇÃO CV CRM → PASSO 1: Conexão com o CV CRM**. O importador usa `GET /api/v1/cadastros/corretores`; CPF/CNPJ original não é persistido. O envio é separado, nasce desligado e usa `Context.responsible` somente após validar o usuário/corretor vinculado e o escopo confirmado.

O item virtual **Rotas Alternativas**, visível apenas a superusuários no mesmo grupo, encaminha às views dos cadastros existentes sem criar outras conexões. A confirmação simples de arquivamento tem seu próprio URL, mantém CSRF e consentimento explícito e chama `archive_connection`; não carrega o layout ou as contagens da confirmação tradicional. URLs, limites e diagnóstico estão em [CV CRM — rotas administrativas alternativas](../integrations/cvcrm.md#rotas-alternativas-do-django-admin).

O PASSO 1 mostra o progresso e a próxima ação; os passos seguintes ficam agrupados e nomeados na ordem do fluxo. Uma conexão pode ser arquivada para desligar consultas/envios e liberar companies, sem apagar logs, vínculos ou o ledger de leads enviados. Reativar exige nova confirmação das companies e não liga a conexão automaticamente. Exclusão definitiva só é permitida para conexões desligadas e sem histórico.

Cada corretor importado começa sem company e usuário. O administrador seleciona, confirma e salva primeiro uma company pertencente à Central da integração. Somente o escopo salvo libera usuários e sugestões; ambas as listas ficam limitadas à mesma company. As sugestões comparam `full_name`/nome completo normalizado, exibem até três candidatos com similaridade mínima de 85% e nunca escolhem company nem salvam o vínculo. **Usar sugestão preenche o usuário; Salvar confirma.** Uma troca confirmada de company remove o usuário anterior e invalida sugestões pela revisão do escopo; cancelar a edição não altera o vínculo persistido.

`pages.tasks.sync_cvcrm_task` é iniciada pelo botão do Admin ou diariamente pelo Celery Beat (23:40), na fila `cvcrm_sync`. A publicação tem timeout curto; o log registra tentativas, identificação interna, prazo e próximo horário. Um novo clique reutiliza um log ativo; o identificador impede mensagem atrasada de sobrescrever estado novo. A consulta valida todas as páginas antes de iniciar upserts em lotes dentro de uma transação atômica. Company/vínculo são preservados, ausentes são marcados sem exclusão e o ID estruturado `idimobiliaria` é salvo para futuros envios.

O HTTP 429 respeita `Retry-After` e guarda o próximo horário no banco. Um verificador no worker geral roda a cada minuto, republica quando o horário vence e encerra tarefas abandonadas apenas após verificar que o lock do domínio está livre. O Admin mostra tentativas e orientação operacional. Sugestões são tarefas separadas, calculadas fora da transação e gravadas somente após revalidar escopo/revisão; continuam sendo sugestões, não vínculos automáticos.

`pages.tasks.export_cvcrm_leads_task` busca a carteira por `Context.responsible` somente para corretor presente no último sync, login `S`, vínculo confirmado e usuário/company ativos na Central configurada. O envio externo nasce desligado, usa IDs CV CRM configurados e registra cada lead em `CvCrmLeadDelivery`. Não altera o responsável nem os campos do lead local. O limite é 10 tentativas por hora, com 10 segundos após cada resposta; quota, pausa, circuit breaker e revisão ficam em `CvCrmExportState`. A task publica em `cvcrm_export`, consumida pelo worker CV compartilhado com `cvcrm_sync`, concorrência/prefetch 1. Uma importação pode atrasar envios. DB/Redis/API indisponíveis encerram ou pausam o envio sem fallback no ciclo web; resultados incertos não são repetidos automaticamente.

No PASSO 1, PARTE C, o superusuário pode definir `CvCrmConfig.lead_real_estate_id` (inteiro positivo opcional) junto à ativação do envio. Esse ID restringe a importação e os envios aos corretores da imobiliária escolhida; vazio mantém o modo anterior, sem filtro. Após alterar, salve e busque os corretores novamente. Mesmo antes da busca, o envio bloqueia corretor de outra imobiliária ou sem ID importado. Salvar não enfileira exportação nem reenvia leads já registrados; o sync preserva o histórico dos que ficaram fora do filtro. Detalhes em [CV CRM](../integrations/cvcrm.md#ajustar-a-imobiliária-de-envio).

A proteção visual do campo de senha não criptografa o token no banco/backups. O acesso às telas da integração é restrito a superusuários. Não existe endpoint REST público para essa funcionalidade.

---

## Sinais e side-effects

| Sinal | Disparado por | Efeito |
|---|---|---|
| `save()` em `RankingConfig` | admin | mantém o singleton em `pk=1` |
| `save()` em `RankingUser` | sync/admin | recalcula `normalized_name` e limpa CPF |
| `User` / `Company` | save/delete | enfileira recálculo após commit, limitado às companies com escopo CV CRM confirmado |
| exclusão de `User` | `pre_delete` / `post_delete` | remove vínculo/auditoria antiga, então recalcula sugestões no escopo confirmado |
| exclusão de `Company` | `pre_delete` | remove escopo, vínculo e sugestões CV CRM antes da exclusão |
| aprovação de venda | `approve_sale` | atualiza status da venda, histórico e envia valor ao Ranking quando aplicável |

---

## Tasks Celery

| Task | Agendamento | O que faz |
|---|---|---|
| `sync_cvcrm_task` | Diária às 23:40 e botão no Admin | Sincroniza corretores e preserva escopo/vínculos confirmados |
| `refresh_cvcrm_suggestions_task` | Após alterações em usuários/companies ou confirmação de company | Recalcula sugestões somente para corretores sem vínculo e com company confirmada |
| `export_cvcrm_leads_task` | A cada hora às HH:10 e botão do Admin | Exporta até 10 candidatos por execução na fila exclusiva, sob quota, espaçamento e circuit breaker |
| `export_reports` | Botão de exportar na tela de relatórios | Gera `.xls` com os leads do período e envia o link por e-mail (SES) |
| `export_schedule` | Botão de exportar na tela de agendamentos | Gera `.xls` com os agendamentos do período e envia o link por e-mail (SES) |

---

## Decisões de design não óbvias

- **Exportações em `.xls` (`export_reports`, `export_schedule`):** os registros são lidos em lotes de 2.000 com `.iterator()` e `select_related`, e as observações ("Obs.") do relatório vêm de **uma consulta por lote** em vez de uma por lead. O workbook é gravado em diretório temporário que é removido após o upload ao S3 (antes o arquivo ficava para sempre no diretório de trabalho do worker). O formato `.xls` limita 65.536 linhas por aba, então o excedente vai para abas "Todo 2", "Todo 3"... Perfis sem regra de exportação (ex.: `vendas`, `contrato`, `credito` no relatório; operadores nos agendamentos) recebem planilha só com cabeçalho e um aviso no log, em vez de `UnboundLocalError`.
- **Por que mirror local em vez de consultar a API toda vez:** reduz falhas na aprovação e permite auditoria no Admin.
- **Por que match por nome normalizado:** o Ranking pode trazer maiúsculas/minúsculas e acentos diferentes; o valor precisa bater de forma estável.
- **Por que o envio não bloqueia a aprovação:** a venda interna é mais importante que a integração externa; o erro do fornecedor vira aviso, não rollback.
- **Por que a quantidade de parcelas é fixa em uma:** o processo operacional passou a considerar o pagamento de comissão como uma única parcela; a regra também é aplicada no builder para não reutilizar valores legados do banco.
