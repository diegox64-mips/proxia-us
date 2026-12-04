# Módulo `clients`

Última revisão: **novembro/2026**

## Responsabilidade

O app `clients` contém a hierarquia de Centrais e equipes (`Company`) e as configurações administrativas por Central.

## Controles de entrada de leads

`Central.duplicate_lead_filter_enabled` controla a deduplicação de contatos nas fontes não Meta. O default é ligado. Quando ativo, a regra compartilhada em `chats.duplicate_lead.find_active_duplicate_lead` bloqueia correspondência de telefone **ou** e-mail na mesma equipe, entre leads ativos criados na janela de `DUPLICATE_LEAD_PHONE_WINDOW_DAYS` (default 90 dias). Meta Ads e CSV Facebook são liberados; equipe desconhecida não é pesquisada.

`Central.netiv_reject_invalid_name_enabled` controla o descarte de entradas NETIV sem nome válido. O default é desligado. Quando ligado, nome vazio, apenas espaços ou somente números/formatação telefônica é descartado antes de criar ou atualizar leads. O flag é independente da deduplicação e se aplica mesmo sem equipe resolvida.

## Administração

A agenda da roleta é única por Central e pertence ao módulo `distributions`;
as prioridades e o estado de ativação continuam por Company. No Admin, o campo
de TA de Company usa o serviço transacional da distribuição e respeita a
agenda, sem bloquear a edição dos demais campos fora da janela. As edições de
Company usam `FOR SHARE` nas Centrais envolvidas e `FOR UPDATE` na Company; se
a linha estiver ocupada além do limite operacional, o Admin mostra uma
mensagem para tentar novamente em vez de erro 500.

`Company.redistribution_activated_at` registra o corte atual do TA e aparece
somente para leitura no Admin. A migration
`0118_company_redistribution_activated_at` cria o campo nulo, sem ativação
retroativa de equipes legadas. Ligar/desligar TA pelo serviço transacional de
`distributions.configuration` grava/limpa esse horário; mudar apenas minutos
preserva o corte. O Admin copia o estado confirmado de volta ao formulário
antes de salvar os demais campos. Saves genéricos completos de Company não
gravam minutos, revisão ou corte do TA, evitando sobrescrita por instâncias
antigas; gravação explícita do corte exige `_ta_configuration=True`, usado
somente pelo serviço e pelo reset de roleta vazia. Os signals de Company
mantêm a invalidação de cache existente; nenhum lead é movido ao configurar TA.

Os dois campos aparecem juntos na seção “Bloqueios de entrada de leads” na edição de Central do Django Admin (`clients.admin.CentralAdmin`). Podem ser definidos independentemente em cada Central. A lista do Admin exibe os valores e permite filtrar Centrais por cada configuração.

As consultas leem os valores do banco diretamente, sem cache; uma mudança passa a valer na próxima entrada verificada e não exige reiniciar o worker. O Django Admin registra alterações no histórico administrativo. A migration adiciona os campos sem alterar registros de lead nem ativar o filtro NETIV em Centrais existentes.

### Mapeamento de empreendimentos NETIV

O Admin de `clients.NetivEnterprise` permite vincular cada empreendimento sincronizado do NETIV a uma `Company`. A coluna “Company (PROXIA)” sinaliza visualmente empreendimentos sem vínculo; a coluna “Auto” identifica vínculos feitos pelo mapeamento automático. O vínculo pode ser alterado diretamente na lista.

No desenvolvimento, a lista fica em `/admin/clients/netiventerprise/`. Em produção, o host `admin.proxia.local` monta o Django Admin na raiz: use `/clients/netiventerprise/` para essa lista e `/pages/netivconfig/1/change/` para a configuração NETIV. O prefixo `/admin/` não faz parte das URLs nesse host.

## Testes

- `clients.tests` e `chats.tests_duplicate_lead` cobrem configuração e comportamento do filtro de duplicidade.
- `chats.tests_lead_entry_filters` e `pages.test_netiv_entry_filters` cobrem o controle de nomes NETIV.

## Perfil Recepcionista

O grupo Django `recepcionistas` representa um acesso de atendimento vinculado obrigatoriamente a uma `Company` da mesma Central. O papel `User.role` é `recepcionistas`; grupos existentes continuam representando Gestor (`clientes`) e Operador/Corretor (`operadores`).

**Quem cadastra:** Gestor ou Central, pelo formulário de usuários do CRM. O POST valida o papel solicitado, company e Central; Central não pode cadastrar esse perfil sem selecionar uma company. A alteração de grupo invalida os caches `user.<pk>` e `user.role.<pk>` pelo signal `clients.signals.invalidate_user_group_cache`.

**Quem pode alterar o papel:** usuários do CRM não conseguem trocar uma Recepcionista para Gestor, Corretor ou outro papel, nem removendo `recepcionistas` ou enviando vários papéis. Isso é verificado no endpoint de edição (`pages.views.companies_api`) depois do lock do usuário e antes de alterar campos ou enfileirar efeitos. Dados de contato e ativação continuam editáveis. O Django Admin pode retirar o papel de uma Recepcionista já existente; não pode atribuir esse grupo durante inclusão ou conversão de outra conta. A validação existe no `AdminUserForm` e novamente em `AdminUser.save_related` para evitar corrida de edição.

**Acesso ao CRM:** `clients.middleware.ReceptionistAccessMiddleware` libera apenas agenda, detalhe do agendamento, cadastro manual de Lead Off e logout. O caminho móvel também não emite tokens a esse papel e recusa tokens que já existissem.

**Lead Off:** o vínculo com um Operador/Corretor ativo da própria company é obrigatório para Recepcionista. A escolha é validada no servidor antes de verificar duplicidade ou gravar o lead, mensagem ou chamar integrações. Sem corretores ativos, o CRM informa que o Gestor deve ativar um corretor. Esse requisito não altera os demais papéis.

**Arquivos e testes:** `clients/models.py`, `clients/signals.py`, `clients/admin.py`, `clients/middleware.py`, `pages/views.py`, templates de equipe e `clients/test_receptionist.py`. A migration `0119_receptionist_group` cria o grupo sem associá-lo a usuários existentes.
