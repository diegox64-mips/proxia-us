# Módulo `distributions`

Última revisão: **nov/2026**

---

## Responsabilidade

O app `distributions` contém as regras de encaminhamento de leads entre companies, gestores e corretores; a interface de configuração permanece no app `pages`.

## Auditoria de exclusão de leads

`LeadDeletionLog` registra quem excluiu um lead, quando excluiu e em qual escopo
o lead estava. São cobertas a exclusão individual pela tela do lead
(`/chat/<id>/?delete=true`), a exclusão em massa pelo POST existente
`/leads/transfer/` e a exclusão de `Context` pelo Django Admin.

O serviço `distributions/lead_deletion.py` abre uma transação, trava os leads
selecionados, grava o log e só então remove o `Context`; se a exclusão falhar,
o log é desfeito junto. Como o lead deixa de existir, a FK `lead` usa
`SET_NULL` e o registro guarda snapshots de ID, nome, telefone, e-mail,
Central, Company e responsável. Também ficam snapshots do nome e login de quem
excluiu, preservando a auditoria mesmo se o usuário for alterado ou removido.
`source` diferencia tela do lead (`chat`), exclusão em massa (`bulk`) e Django
Admin (`admin`); `created_date` é a data/hora da exclusão.

No Django Admin, o item **Logs de Exclusão de Leads** aparece junto aos itens
de roleta/logs de leads. A listagem é somente leitura, tem busca e filtros por
origem, data, Central e Company. Superusuários veem tudo; usuários de Central
veem apenas a própria Central; usuários de Company veem apenas a própria
Company dentro dessa Central. O botão **Exportar para Excel** gera
`exclusoes-leads.xls` respeitando os filtros aplicados na listagem.

Não há endpoint novo nem chamada externa adicional. O log legado em CloudWatch
da exclusão individual permanece inalterado. A migration
`distributions.0029_leaddeletionlog` cria a tabela e os índices por Central,
Company, autor e data.

## Roleta e tempo de atendimento (em implementação)

### Agenda compartilhada por Central

`CentralRouletteSchedule` define dias, início inclusivo e parada exclusiva em
horário local de Brasília, para todas as equipes de uma Central. O Admin edita
a agenda em **ROLETA DE LEADS**; o CRM apenas exibe o horário. Agenda ausente
ou totalmente vazia não acrescenta restrições, enquanto agenda inválida bloqueia
ajustes e distribuição. Os antigos campos de horário na roleta da Company são
preservados, mas não são a fonte de decisão; antes do cutover, inventariar seus
valores e definir a agenda da Central sem escolher uma equipe arbitrariamente.

O gestor inicia a sessão manualmente dentro da janela; salvar prioridades e
alterar TA também exigem janela aberta. Parar manualmente é permitido fora da
janela. `distributions/schedule.py` centraliza as regras e o serviço de edição;
`strategic.py` verifica a agenda na atribuição e na manutenção. O Beat dispara
`dispatch_ta_companies` a cada 15 segundos: a expiração para a roleta e invalida
a geração, e a manutenção encerra ciclos antigos sem trocar o responsável.
Sem Beat/worker, o bloqueio de atribuição permanece, mas a atualização persistida
do estado e a limpeza de ciclos dependem da próxima manutenção.

Eventos novos válidos são gravados transacionalmente em `RouletteControlEvent`,
com a marca de exibição no CRM. O quadro mostra os últimos dez da equipe
autorizada; eventos antigos permanecem no Admin e não são migrados para o
quadro. Paradas e mudanças feitas fora da janela não criam eventos de ajuste;
logs técnicos de TA e o histórico normal do Admin são independentes.
No quadro do CRM, as descrições são resumidas em linguagem simples (por
exemplo, inclusão de corretor por posição e agenda configurada em dias da
semana), e só aparecem eventos da data atual, até a meia-noite local. A lista
tem rolagem vertical para consultar outros ajustes do dia; o histórico completo
continua disponível no Admin e na exportação.
Não há chamada externa nova nesta operação.

O serviço `distributions/strategic.py` mantém um ciclo por lead em
`LeadTAState`. A primeira entrega começa com o lead de hoje na carteira do
gestor; a roleta ativa escolhe a posição. Nas equipes sem a modalidade roleta,
a distribuição configurada pode escolher um corretor quando há TA. Nas equipes
com roleta habilitada, a roleta parada não admite novas entregas automáticas TA.
O prazo é contado em minutos a partir de
cada entrega. Após três entregas, o vencimento seguinte retorna o lead ao
gestor. Não é criado outro `Context`.

O Celery Beat solicita rodadas por company a cada 15 segundos; o comando
`redistribution_leads` delega ao mesmo serviço. Reserva, anexo, condição
`Comprou` ou devolução manual ao gestor bloqueiam a automação. Uma transferência
manual para corretor pode iniciar TA, somente nas condições de segurança abaixo.
Transferências e
decisões são registradas em `LeadTransferLog`; decisões sem troca de corretor
não contam como recebimento nos indicadores de transferência. Push é enfileirado após o
commit e revalida responsável e ciclo antes de enviar.
Ao desativar um corretor, a limpeza legada não move leads com ciclo TA ou
proteção manual; registros sensíveis também permanecem com o responsável.

O TA é configurado separadamente das demais permissões. Em permissões, o
controle fica dentro de Configurações com o rótulo "Redistribuição por Tempo",
sem mensagem fixa de TA ativo ou desativado; avisos de erro continuam visíveis.
Na distribuição, aparece apenas na aba Roleta Manual de Leads, não na aba
sequencial. Na roleta, "Entenda como funciona" abre uma explicação dos três
atendimentos e do retorno do lead ao gestor. Um ícone ao lado do título mostra
o estado confirmado do TA: verde para ativo e amarelo para desativado. Ambas as telas consultam o
estado confirmado a cada três segundos e usam o mesmo serviço transacional;
alterações usam POST com CSRF e revisão, e uma edição antiga retorna conflito.
As
migrations `chats.0124`, `clients.0117` e `distributions.0022` criam os campos
e registros necessários. `distributions.0023` para as roletas legadas ativas e
registra `migration_stop` em `RouletteControlEvent`; elas exigem nova ativação
explícita. O rollback não reinicia roletas automaticamente.

### Transferência manual, corte diário e preservação de carteira

O gestor dispara a transferência pelo POST existente `/leads/transfer/`;
`helper.provisional_distribution` mantém os locks de Central, Company, roleta,
lead e estado TA e delega a atribuição a `strategic.manual_assign_operator_locked`.
O acompanhamento só começa quando TA está ativo (mínimo de cinco minutos), tem
horário de ativação persistido, existe a configuração de prioridades da equipe,
está dentro de uma agenda válida e explicitamente programada da Central e o lead ainda não
foi visualizado/atendido, não tem condição comercial, reserva, anexo ou bloqueio
`do_not_redistribute`. Para o TA, o lead também precisa ter sido criado hoje.
Essa restrição afeta apenas a inclusão/redistribuição pelo TA; a transferência
manual continua funcionando para leads de qualquer data.

**O corte é a ativação do TA, aplicada à primeira transferência, não à última
e não à criação do lead.**
`first_transfer_is_today` consulta o `LeadTransferLog` de movimento mais antigo,
independentemente da origem (manual, roleta ou legado). Sua data deve ser hoje,
desde 00:00 no timezone IANA da equipe. Movimentar
hoje um lead cuja primeira transferência foi ontem não libera TA. Um lead criado
ontem permanece fora do TA mesmo se sua primeira transferência manual ocorrer
hoje. Lead criado hoje, mas já entregue antes da ativação, também permanece fora.
Se já há responsável, marcas de atribuição ou ciclo anterior sem histórico
confiável, a entrada falha fechada. Ciclos admitidos em outro dia também não
podem ser reabertos por uma nova transferência manual.

`Company.redistribution_activated_at` é persistido por
`configuration.update_ta_configuration`: ligar TA grava o instante atual;
desligar limpa o campo; religar cria um novo corte. Alterar apenas os minutos
ou reenviar a mesma configuração mantém o corte. A primeira transferência deve
ser de hoje e igual ou posterior a esse instante, efetivamente o maior corte
entre a meia-noite e a ativação atual. Se o TA permanecer ligado no dia seguinte,
apenas novas primeiras entregas daquele dia podem entrar, dentro da agenda.
Por exemplo: ligar às 10h não admite um lead entregue às 09h, nem se ele for
transferido manualmente às 11h. Religar às 12h também exclui entregas anteriores
a esse novo corte.

Sem horário persistido não se presume ativação: o TA falha fechado. A migration
`clients.0118_company_redistribution_activated_at` adiciona o campo nulo sem
backfill, preservando as carteiras existentes. Após o deploy, o gestor deve
desligar e ligar o TA legado, ou confirmar explicitamente a configuração ativa
por POST; essa confirmação registra o corte atual e incrementa a revisão.
A roleta pode continuar entregando novos leads com TA desligado/sem corte, mas
essas entregas ficam sem prazo TA e não são adotadas ao habilitá-lo depois.
Sem agenda válida e explícita, o TA também não redistribui.

Quando elegível, a transferência manual inicia um ciclo com entrega 1 mesmo que
`ManualRouletteDistribution.is_active=False`. A chave da roleta controla a
distribuição automática de entradas, não o TA iniciado pela transferência
manual. Esse ciclo usa a lista de prioridades salva sem avançar seu ponteiro;
parar a roleta interrompe novas entradas automáticas, mas não cancela o ciclo
manual. A agenda e o corte diário continuam obrigatórios. Uma entrada
distribuída automaticamente pela roleta continua sujeita à chave ativa e sua
geração.

Quando elegível, a transferência manual inicia um ciclo com entrega 1,
responsável/revisão atuais e prazo contado a partir de `Context.assigned_at`.
Um ciclo anterior é encerrado sem apagar sua auditoria; o novo ciclo recebe
outro UUID. Transferir para o mesmo corretor é uma decisão sem movimento e
preserva o prazo. O corretor é localizado na primeira posição atual que o
contém; se não está nas posições, o primeiro vencimento usa a próxima posição
salva. A atribuição manual e seus vencimentos não avançam o ponteiro de novas
entregas nem o marcador visual da última entrega inicial da roleta.

A cada rodada, antes de redistribuir, o TA valida novamente a primeira
transferência, o corte de ativação e `admitted_on`. Entregas anteriores ao corte
ou sem ativação válida encerram com `ta_activation_cutoff`. Na virada do dia, encerra o ciclo com
`outside_business_day`, **sem trocar o responsável nem devolver ao gestor**.
Nas equipes com roleta habilitada, parar a roleta ou mudar sua geração encerra
ciclos originados pela distribuição automática, sem movimentar a carteira.
Ciclos iniciados por transferência manual continuam nas prioridades salvas,
mas parar a agenda, chegar à meia-noite, desativar TA ou remover a configuração
de prioridades os encerra sem mover o responsável. Reiniciar a roleta não
ressuscita ciclos automáticos encerrados. A primeira entrega mais duas
redistribuições continuam limitadas a três entregas; somente um vencimento
elegível dentro do dia/janela pode devolver o lead ao gestor.

Side-effects: a mesma transação grava `LeadTransferLog` com autor, origem manual,
ciclo e número da entrega quando admitida, e `TACycleAudit` com o histórico das
três entregas. Exclusões do TA também constam no log da transferência. Saves
invalidam o cache pelos signals existentes. A entrega manual não acrescenta
push; redistribuições mantêm o push pós-commit e revalidam dia, agenda e
elegibilidade do ciclo antes do envio. O horário de ativação também integra os snapshots de configuração da
roleta e a resposta da API de TA. Não há novo endpoint ou model; há o campo e a
migration de Company descritos acima.

`Context.manual_distribution_protected` continua impedindo movimentos
automáticos fora desses ciclos. Sua remoção só é autorizada pelo serviço
transacional na nova atribuição manual elegível; `save()` comum e
`QuerySet.update()` continuam sem poder remover a proteção. Não há backfill,
varredura de carteiras antigas ou ativação retroativa baseada apenas em logs.

### Locks e limites operacionais

Decisão completa em [ADR-006](../decisions/006-escopo-locks-distribuicao.md).

- **O que faz:** evita que operações de uma equipe bloqueiem outras equipes da
  mesma Central e transforma disputa de lock em resposta controlada.
- **Quem dispara:** gestores (TA, roleta, transferência), corretores (abrir e
  editar lead no CRM, mobile e API legada), Admin de Company e o worker do TA.
- **Fluxo:** `distribution_transaction(operação, ...)` abre a transação e
  aplica os limites do Admin só nela. Em seguida trava a Central em modo
  compartilhado e depois, de forma exclusiva, a Company, a roleta, o lead e o
  `LeadTAState`. Se o lock não chegar a tempo, tudo é desfeito e sobe
  `DistributionBusy`.
- **Agenda da Central:** continua exclusiva sobre a Central, todas as equipes
  e as roletas.
- **Limites (Admin → ROLETA DE LEADS → Limites operacionais de
  distribuição):** registro único, editável só por superusuário.

  | Campo | Padrão | Faixa | Uso |
  |---|---|---|---|
  | Espera por lock na web | 1000 ms | 100–3000 | Telas, APIs e Admin |
  | Espera por lock no worker | 200 ms | 50–1000 | Rodadas do TA |
  | Limite por consulta | 5000 ms | 1000–10000 | `statement_timeout` dentro dessas transações |
  | Itens por lista da rodada | 25 | 1–100 | Vencidos e iniciais por rodada da equipe |
  | Orçamento entre itens | 10 s | 1–20 | Tempo máximo da rodada da equipe |

  A espera por lock precisa ser menor que o limite por consulta. Sem registro
  salvo, valem os padrões. A mudança vale na próxima transação, sem deploy.
- **Respostas:** TA JSON → `503` com `Retry-After: 1`. Tela de operadores →
  redirect com aviso. Chat, transferência, `/api/v1.0/leads/<id>` e BFF
  mobile → `503`. Admin → mensagem de erro. Worker → encerra a rodada da
  equipe; a próxima tentativa vem no próximo ciclo do Beat (15 s).
- **Side-effects:** log `distribution_operation_aborted` com operação, IDs de
  Central e equipe, SQLSTATE e duração. `application_name` fica
  `proxia:<operação>` durante a transação. Push continua após o commit.
- **Fora do escopo:** a distribuição na entrada de leads (webhooks,
  importações, `POST /api/v1.0/leads/<id>/distribute`) mantém o comportamento
  anterior. Próximo passo planejado: limite curto com nova tentativa agendada.

**Atenção:** esta mudança ainda requer revisão dos caminhos de concorrência,
integrações, migração de ciclos legados e testes completos antes de uso. As
seções históricas seguintes descrevem o comportamento anterior quando houver
divergência com este bloco.

---

## Modelos principais

### `ManualRouletteDistribution`

Campo | Tipo | Descrição
---|---|---
`company` | `OneToOneField(Company)` | Carteira/company à qual a configuração pertence
`is_active` | `BooleanField` | Indica se a distribuição automática foi iniciada pelo usuário
`activated_at` | `DateTimeField` | Marca o início da ativação atual; usada para ignorar leads criados antes do clique
`next_position` | `PositiveIntegerField` | Próxima posição do ciclo dinâmico

### `ManualRoulettePriority`

Campo | Tipo | Descrição
---|---|---
`roulette` | `ForeignKey(ManualRouletteDistribution)` | Roleta à qual a posição pertence
`position` | `PositiveIntegerField` | Ordem da posição no ciclo, começando em 1
`operator` | `ForeignKey(User)` | Corretor selecionado; pode ficar vazio

A flag `Company.manual_roulette_enabled`, editável no Django Admin, controla a disponibilidade da modalidade na tela. A distribuição automática só ocorre quando `ManualRouletteDistribution.is_active=True`, estado controlado pelos botões da tela. O campo `activated_at` guarda o horário em que a ativação atual começou e evita que leads criados antes do clique sejam processados. O gestor pode adicionar quantas posições precisar, incluindo 15 ou mais. Uma posição vazia, ou cujo corretor esteja inativo/removido, não é pulada: o lead daquele turno permanece com `responsible=None`, na carteira do gestor.

Outros modelos relevantes incluem `CampaignFacebookDistribution`, `LandingPageDistribution`, `WhatsappDistributionUser`, `ProvisionalDistribution` e `LeadTransferLog`.

---

## Fluxos principais

### Configuração da roleta manual

O administrador habilita **Ativar Roleta Manual** na company e configura a agenda da Central pelo Django Admin. A configuração dos operadores não é feita no Admin. Com a flag ativa, o gestor (`clientes`) acessa `/settings/distributions/operators/?mode=roleta`, enquanto usuários `centrais` escolhem primeiro uma company habilitada nessa tela. O sistema carrega os operadores ativos da company escolhida. O gestor começa com a lista salva e usa **Adicionar corretor** para criar quantas posições precisar, incluindo 15 ou mais. Cada posição é um slot independente: o mesmo corretor pode aparecer em várias posições para receber uma participação proporcionalmente maior no ciclo. A view valida que os IDs pertencem a corretores ativos da mesma company e mantém as posições únicas. Ao remover uma posição, as posições restantes são renumeradas em ordem, sem criar buracos.

### Distribuição de lead

A função `distribution_orchestrator` encaminha providers genéricos para `sequential_to_operators`. Somente leads de Meta Ads (`provider='fb_mkt'`) podem chegar à `manual_roulette_to_operators`; ela só atribui um lead quando `ManualRouletteDistribution.is_active=True`, o campo `created_date` do lead é igual ou posterior a `activated_at`, o lead não tem responsável e a company permite a roleta. Leads de Meta Ads importados por planilha padrão (`type=basecsv` + `provider='fb_mkt'`) também entram no ciclo quando a roleta da company está ativa; nesse caso, a importação avança `next_position` e pode definir `Context.responsible` com o corretor da posição. Enquanto a roleta estiver parada, os leads permanecem sem responsável e o round-robin sequencial não é usado para essa company.

O ciclo percorre as posições configuradas em ordem, por exemplo P1 → P2 → ... → P15 → P1. Cada ocorrência de um corretor representa uma oportunidade separada; por exemplo, `P1=A, P2=A, P3=B` distribui os três próximos leads como `A, A, B`. O ponteiro avança mesmo quando o slot está vazio ou inativo. Nesses casos, o lead não recebe `responsible` e continua no bolsão/carteira do gestor. Quando há um corretor ativo, ele recebe o lead e, quando o fluxo automático chega por um novo lead, recebe notificação push. A roleta manual não dispara chamada telefônica.

Na tela de prioridades, **Salvar prioridades** e o controle da roleta são ações independentes. Cada formulário declara sua ação em um `<input type="hidden" name="action">`, e não no atributo `value` do botão; assim a ação é enviada mesmo que algum JavaScript desabilite o botão durante o `submit`. **Salvar prioridades** envia `action=save_priorities`, valida e grava a lista dinâmica de posições. O formulário envia `priority_positions` e `priority_users` em listas paralelas; o servidor renumera as posições na ordem recebida, permite IDs de corretor repetidos e reinicia `next_position` em 1, inclusive quando a roleta já está ativa. Enviar a lista vazia limpa todas as prioridades e registra as remoções no histórico. Essa limpeza é permitida mesmo sem corretores; a validação de pelo menos um corretor ativo, da equipe e do grupo `operadores` é exclusiva do **INICIAR ROLETA**. O início envia `action=start_roulette`, grava `activated_at` e ativa somente quando encontra ao menos um corretor válido salvo. O mesmo controle passa a ser **PARAR ROLETA** enquanto estiver ativo e envia `action=stop_roulette`, definindo `is_active=False` e preservando prioridades, `activated_at` e `next_position` quando não há um novo salvamento.

As ações de salvar, iniciar e parar usam `POST` com CSRF. Depois de cada ação, a view redireciona para o modo roleta e o template faz uma nova leitura do banco. O JavaScript pode mostrar o estado de carregamento durante o redirect, mas não substitui o estado persistido. O badge `ATIVADA`/`DESATIVADA` e o botão `INICIAR ROLETA`/`PARAR ROLETA` são renderizados a partir de `ManualRouletteDistribution.is_active`. A view rejeita ações ausentes ou desconhecidas para impedir que um POST incompleto apague as prioridades salvas.

### Histórico administrativo da roleta

Gestores e usuários da Central geram um `RouletteControlEvent` ao salvar
prioridades ou iniciar/parar a roleta pela tela. O registro é gravado na mesma
transação e sob os mesmos locks da alteração: se a auditoria falhar, a mudança
é revertida. Solicitações inválidas, versões antigas e tentativas de parar uma
roleta já parada não geram eventos. Cada registro guarda data/hora, autor e
login, Central, equipe, origem, versão e snapshots de antes/depois. Os nomes
dos corretores são guardados nos snapshots, inclusive em posições repetidas ou
vazias; a comparação identifica inclusões, remoções e alterações de posição.

O Django Admin oferece **ROLETA DE LEADS → Histórico da roleta**, somente
para usuários com permissão de visualização do modelo. A lista permite busca
por autor, equipe, Central e nomes das prioridades, filtros por ação, data e
equipe e acesso aos snapshots. O botão **Exportar para Excel** baixa os
registros filtrados em `.xls`; cada detalhe ocupa uma linha, com colunas de
data, autor, ação, equipe, origem, versão e ID do evento. Quando necessário,
a exportação cria abas adicionais para respeitar o limite de linhas do `.xls`.
Nenhum serviço externo é acionado.

Os eventos não podem ser editados nem excluídos pelo Admin e sua FK protegida
impede a exclusão da roleta/equipe enquanto houver histórico. A exclusão do
usuário não apaga o nome e login registrados. Eventos anteriores a esta
auditoria não podem ser reconstruídos; o evento `migration_stop` existente é
identificado como ação do sistema, sem inventar autor ou snapshots. A
habilitação da modalidade na Company continua no histórico padrão do Django
Admin; esta tela registra as operações de iniciar, parar e salvar prioridades,
não transferências individuais de leads nem alterações independentes do TA.

### Providers cobertos

A roleta é autorizada nos pontos de entrada de novos leads do Meta Ads: webhook em tempo real (`process_fb_ads_leads`), importação CSV do Facebook (`import_leads_from_csv`), coletor legado (`fbads_provider`) e importação de planilha padrão (`base_import_from_csv`). Webhook, CSV do Facebook e coletor passam `allow_manual_roulette=True` incondicionalmente para leads `fb_mkt`. A importação de planilha padrão (`type=basecsv`) autoriza a roleta apenas quando o canal selecionado é **Facebook ADS** (`provider='fb_mkt'`) e a company tem uma roleta salva, ativa e com `activated_at` preenchido. Se a roleta estiver parada, desabilitada ou ausente, a importação padrão mantém o fluxo anterior: distribuição sequencial se estiver habilitada ou o lead permanece com o gestor (`responsible=None`).

Outras rotinas, como a redistribuição por SLA, não autorizam a roleta. Se uma campanha específica estiver ativa, ela continua tendo prioridade. Outros providers, como `email`, `site`, `off`/`canalpro` e `whatsapp-bot`, nunca usam as posições da roleta — inclusive em importações de planilha padrão. Leads já existentes na carteira do gestor não são redistribuídos retroativamente ao iniciar a roleta; somente leads importados/criados dentro da janela de ativação entram no ciclo.

---

## Endpoints e arquivos envolvidos

- `GET/POST /settings/distributions/operators/` — tela existente; `mode=sequencial` preserva o fluxo atual e `mode=roleta` exibe/configura a nova modalidade.
- `leads/pages/views.py` — view HTML e validação de escopo/formulário.
- `leads/distributions/helper.py` — distribuição e avanço transacional do ponteiro.
- `leads/clients/models.py` — flag da company.
- `leads/distributions/models.py` — estado da roleta.

A autenticação do endpoint é a sessão Django (`login_required`); não há API REST nova.

---

## Sinais e side-effects

| Evento | Efeito |
|---|---|
| Lead com slot válido | Define `Context.responsible`, envia push e, se habilitado, enfileira chamada telefônica no Redis |
| Lead com slot vazio/inativo | Mantém `Context.responsible=None` e notifica gestores ativos da company quando notificações estão habilitadas |
| Atualização do ponteiro | O registro é bloqueado com `select_for_update` dentro de transação para evitar que leads simultâneos usem a mesma posição |
| Lead fora da janela de ativação | Ignora a roleta e mantém o lead com o gestor |
| Salvar prioridades | Grava os slots, aceita corretores repetidos e reinicia `next_position` em 1; preserva `is_active` e `activated_at` |
| Ativar/parar pela tela | Atualiza `ManualRouletteDistribution.is_active`; iniciar também atualiza `activated_at`, sem alterar prioridades ou `next_position` |
| Lead não Meta Ads | Ignora a roleta e segue o fluxo da distribuição comum daquele provider |
| Lead pré-atribuído | Mantém o `responsible` original e não avança o ponteiro |

### Logs da roleta manual

Quando a roleta manual atribui um lead Meta Ads a um corretor ativo, o sistema cria exatamente um `LeadTransferLog`. O registro usa `transfer_type='operator'`, mantém o lead e a company, grava o corretor escolhido em `to_user` e deixa `from_user` e `performed_by` vazios, porque a atribuição é automática e o lead não tinha responsável anterior. Posições vazias ou corretores inativos não criam logs, pois nenhum responsável recebeu o lead. Os registros reutilizam o recurso existente **Logs de Transferência de Leads** no Django Admin. A configuração das posições usa o novo model `ManualRoulettePriority`; não há novo endpoint REST ou integração externa.

Não há task Celery ou integração externa nova.

---

## Decisões de design não óbvias

- **Posições ordenadas em tabela filha em vez de colunas fixas:** uma tabela `ManualRoulettePriority` permite 15 ou mais posições sem criar uma nova migration para cada corretor. A ordem fica explícita no campo `position`.
- **Não pular slots vazios:** um slot vazio representa explicitamente um turno que retorna ao gestor. Isso mantém a previsibilidade da ordem configurada e não promove silenciosamente outro corretor.
- **`responsible=None` para o gestor:** reutiliza o bolsão já usado pelo sistema para leads que aguardam distribuição manual, sem criar um usuário gestor artificial.
- **Flag na `Company`:** a ativação é específica por carteira e pode ser controlada pelo administrador sem alterar o comportamento de outras companies.
- **Ponteiro persistido e bloqueado:** o estado precisa sobreviver entre requests e ser protegido contra concorrência.
- **Slots repetidos como ponderação explícita:** a duplicidade de um corretor é intencional; cada ocorrência aumenta sua participação proporcional no ciclo, sem representar duplicação de usuário ou lead.
- **Reinício ao salvar:** salvar uma nova sequência começa o próximo ciclo em P1 para tornar a alteração de pesos previsível para o gestor; iniciar/parar sem salvar não reinicia o ponteiro.
- **`activated_at` em vez de um booleano puro:** um booleano não distinguiria um lead antigo reprocessado de um lead novo. O horário torna a regra "somente novos leads" verificável no banco.
- **Autorização explícita por ponto de entrada:** a roleta não é invocada por rotinas de redistribuição ou por providers que não sejam Meta Ads.
- **Ações separadas na interface:** salvar prioridades não deve ligar ou desligar a roleta acidentalmente; iniciar/parar opera somente sobre o estado já configurado.
- **POST em vez de GET para o controle:** a mudança de estado é uma operação persistente e protegida por CSRF, embora o resultado visual seja semelhante ao botão `on_duty` da distribuição sequencial.
- **CSS legado isolado:** a tela de operadores mantém o id `distribution` por compatibilidade com as telas antigas, mas as regras genéricas dessas telas são aplicadas apenas quando a classe `distribution-settings` não está presente. Isso evita que margens, fontes e cores antigas sobrescrevam o novo layout. O cabeçalho da tela usa uma `div` estilizada, não o elemento semântico `header`, para não herdar as restrições do cabeçalho global do CRM.

### Histórico do TA e última entrega inicial

O acompanhamento TA grava um resumo por ciclo em `TACycleAudit`, separado
dos logs técnicos de transferência e dos ajustes da roleta. Os serviços
transacionais de distribuição atualizam o resumo na mesma transação da
entrega ou do encerramento.

O Admin mostra empresa, lead, telefone, até três corretores, horários e
resultado. Nomes e telefone são snapshots do início do ciclo; os nomes dos
corretores são snapshots de cada entrega. O histórico novo começa na
implantação; os registros técnicos anteriores permanecem disponíveis.
Takeover identifica o primeiro responsável como herdado, sem novo
recebimento.

A consulta exige a permissão `distributions.view_tacycleaudit`. A exportação
GET `tacycleaudit/exportar/`, sob a raiz do Admin, gera XLS com todos os
resultados dos filtros e o mesmo escopo de acesso da consulta. Não há API
REST nova. Superusuários veem todos os registros; gestores e Centrais
autorizados ficam limitados à sua equipe ou Central.

Na configuração de prioridades, telefone e seta identificam somente a última
entrega inicial confirmada pela roleta. Redistribuições TA, decisões sem
movimentação e takeover não movem esse marcador. O marcador é consultivo:
não controla ordem, prazo ou próxima posição. Atualiza ao carregar a página.

Salvar prioridades sem nenhum corretor para a roleta desativa TA, invalida a
revisão da configuração e encerra os ciclos pendentes da empresa. Os
responsáveis e históricos são mantidos; não há push nem chamada externa nova.
A operação usa os locks existentes, registra o encerramento de cada ciclo e
limpa a referência visual sem excluir tentativas anteriores. Reincluir
corretores não reativa os controles nem reabre ciclos encerrados.

### Correção visual da tela de operadores

A página `/settings/distributions/operators/` usa `ui-components.css` para o layout atual. As regras antigas de `main.css` para `#distribution h2`, `#distribution p` e elementos relacionados tinham especificidade maior que os seletores do novo layout; por isso alteravam margens, tipografia e cores, causando sobreposição visual. Essas regras foram restringidas às telas legadas (`#distribution:not(.distribution-settings)`), preservando o comportamento antigo sem interferir na tela de operadores.

O seletor inicial de modalidades, incluído em `leads/pages/templates/pages/settings/__distribution_modals.html`, é um modal Bootstrap com cabeçalho em gradiente índigo, opções em cards com ícones, descrições e navegação visual. O CSS específico fica em `leads/pages/static/pages/css/main.css`; em telas estreitas os cards passam para uma única coluna.

### Redesign visual das telas de distribuição

Todas as telas de configuração de distribuição (`operators`, `facebook`, `whatsapp`, `landingpage` e respectivos `edit`) foram unificadas sob o mesmo design system:

- Cabeçalho com kicker, título em caixa alta, subtítulo e badge de status colorido;
- Na tela `operators`, o cabeçalho recebe maior destaque visual, com kicker, título e subtítulo centralizados, tipografia ampliada e o status `ATIVADA`/`DESATIVADA` em um retângulo arredondado no canto superior direito;
- Painel branco com bordas arredondadas e sombra sutil;
- Cards para ativação e para criação/edição de registros;
- Formulários com labels claros, selects múltiplos estilizados e campos com bordas arredondadas;
- Tabelas modernas com cabeçalho em gradiente, linhas zebradas, hover e botões de ação (editar/excluir);
- Página de integração de landing page exibe documentação e blocos de código escuros com destaque de sintaxe;
- Layout responsivo, com empilhamento em telas menores.

O CSS compartilhado das distribuições fica em `leads/pages/static/pages/css/ui-components.css`, na seção `DISTRIBUTION SETTINGS`; as classes adicionais para formulários, tabelas e documentação ficam na seção `DISTRIBUTION MODERN EXTRAS`.

### Cabeçalho do modal de distribuições

O modal `#duty_modal`, incluído globalmente pelo template `leads/pages/templates/pages/settings/__distribution_modals.html`, apresenta no topo as informações de configuração de leads centralizadas. O título usa caixa alta (`DISTRIBUIÇÃO AUTOMÁTICA`) e o subtítulo orienta que os novos leads serão encaminhados para a equipe. O botão de fechamento permanece no canto superior direito; os cards de canais e seus links não são alterados.

### Aviso de modos na tela de operadores

Quando a roleta manual está habilitada, a tela `/settings/distributions/operators/` exibe um aviso amarelo no topo com duas colunas explicando:

- **Distribuição Sequencial:** a distribuição só ocorre se os corretores selecionados estiverem ativos (logados);
- **Roleta Meta Ads:** os leads do Meta Ads recebidos enquanto o interruptor estiver ligado são distribuídos mesmo sem os corretores estarem ativos (logados), indo para a carteira dos corretores escolhidos nas posições configuradas.

O componente utiliza as classes `.distribution-mode-info` e `.distribution-mode-grid` em `ui-components.css`.

### Gatilho e estado da roleta

A tela `/settings/distributions/operators/?mode=roleta` mantém ações independentes para salvar prioridades e iniciar ou parar. É necessário salvar posições antes de iniciar; o início não salva os selects da tela. A parada preserva prioridades e ponteiro. O acionamento não processa retroativamente leads anteriores a `activated_at`.

### Controle visual da roleta manual

Na tela `pages/distributions/operators.html`, o gestor salva as prioridades antes de poder iniciar a roleta. O botão alterna entre `INICIAR ROLETA` e `PARAR ROLETA`; ao clicar, a interface mostra apenas carregamento. Após o redirect, o estado exibido é recalculado a partir de `ManualRouletteDistribution.is_active`.

O controle existe tanto para o perfil `clientes` quanto para `centrais` (neste último, após a seleção da company). Sem uma configuração salva, o botão permanece desabilitado e orienta o gestor a salvar as prioridades.

A tela `/settings/distributions/operators/` recarrega os dados do servidor a cada
30 segundos enquanto estiver visível. O recarregamento mantém os parâmetros da
URL e é suspenso quando há alterações não salvas em formulários ou enquanto um
formulário está sendo enviado, para não descartar edições do usuário.
