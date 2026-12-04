# Integração NETIV — entrada de leads

Última revisão: **novembro/2026**

## Visão geral

O Django recebe e sincroniza conversas NETIV como leads (`Context`). O controle por Central permite descartar entradas cujo nome recebido está vazio ou contém somente um número de telefone, sem afetar outros canais.

## Endereços de produção

Existem duas superfícies distintas:

- `https://admin.proxia.local`: Django Admin montado na raiz, sem `/admin/`. Exige sessão administrativa.
- `https://app.proxia.local`: CRM, webhooks e API de serviço consumidos pelo NETIV. Os contratos `/api/webhook/...` e `/api/v2/...` permanecem nesse host, não no host administrativo.

### Telas e ações administrativas

Os paths seguintes usam a base `https://admin.proxia.local`:

| Path | Uso |
|---|---|
| `/pages/netivconfig/` | Entrada pelo menu; abre a configuração singleton |
| `/pages/netivconfig/1/change/` | Configuração da Central, backend, frontend e SSO |
| `/pages/netivconfig/sync-enterprises/` | Enfileira sincronização de empreendimentos via Celery e cria `NetivSyncLog` |
| `/pages/netivconfig/sync-leads/` | GET mostra filtros; POST enfileira sincronização de leads e cria `NetivSyncLog` |
| `/clients/netiventerprise/` | Lista e mapeamento de empreendimentos para equipes |
| `/clients/netiventerprise/<id>/change/` | Edição de um mapeamento |
| `/clients/netiventerprise/sync/` | Executa a sincronização de empreendimentos pela tela de mapeamento |
| `/pages/netivsynclog/` | Histórico das sincronizações |
| `/pages/netivsynclog/<id>/change/` | Detalhes de uma sincronização |

Em desenvolvimento, acrescente `/admin` antes desses paths no host local. O redirecionamento de `NetivConfigAdmin.changelist_view` usa `reverse()` com o URLconf da requisição, preservando ambos os ambientes. Não é necessário alterar URLs do Django conforme o deploy.

Os endpoints de sincronização de empreendimentos existentes disparam trabalho ao serem acessados; não os abra apenas para testar disponibilidade. A validação automatizada de rotas não executa sincronizações nem chama o NETIV real.

O inventário de webhooks e API de serviço está em [`docs/api/netiv.md`](../api/netiv.md).

### Chamadas do Django para o NETIV

`NetivApiClient` lê o backend de `NetivConfig.netiv_api_url`, com fallback para `NETIV_API_URL`. Cada chamada a `get_netiv_api_client()` cria um cliente com a configuração atual; trocar a URL pelo Admin afeta os próximos clientes sem reiniciar o worker. Um cliente já criado mantém sua configuração até terminar a operação.

A URL configurada deve ser a base do backend NETIV, não os hosts PROXIA. Pode terminar ou não em `/api/`. O helper `pages.netiv_urls.build_netiv_api_url` normaliza o sufixo para montar primeiro `/api/service/...` nas chamadas de serviço e `/api/auth/sso` no SSO. Os métodos, payloads e autenticação JWT existentes são preservados; nenhum segredo é colocado na URL.

### Compatibilidade com o caminho legado de serviço

Algumas versões do backend NETIV montam o roteador em `/api` e, dentro dele, em `/api/service`, expondo efetivamente `/api/api/service/...`. Nelas, o caminho normalizado pode cair na autenticação de sessão de usuário e responder `401 SESSION_INVALID`, mesmo recebendo um JWT válido de serviço.

O fallback em `leads/pages/netiv_api_client.py` permite que sincronizações manuais pelo Admin, tasks agendadas e demais consumidores de `NetivApiClient` funcionem com ambos os caminhos:

1. Cada operação começa em `/api/service/<recurso>`, por exemplo `/api/service/conversations`.
2. Em `401` com código JSON `SESSION_INVALID` ou `UNAUTHENTICATED`, tenta `/api/api/service/<recurso>`. Consultas `GET` também fazem essa tentativa após `404`.
3. A troca ocorre no máximo uma vez por operação, inclusive quando `max_retries=1`. Mantém host, método, filtros e body, gerando um JWT para cada envio. Não há troca de caminho por timeout, erro de conexão, `5xx`, bloqueio `403`, erro de validação ou `401` de JWT inválido/expirado.
4. O resultado da rota legada é devolvido ao chamador; erros não iniciam alternância entre os caminhos. Os retries transitórios já existentes continuam no caminho selecionado. A próxima operação volta a preferir o caminho normalizado, sem cache persistente do fallback.

Em `POST`/`PATCH`, somente os códigos reconhecidos de recusa no middleware de sessão permitem o fallback; `404` não repete uma escrita em outro caminho. O fallback não torna escritas idempotentes nem altera a política preexistente de retries de rede/`5xx`.

A troca produz uma requisição HTTP adicional ao mesmo backend e um warning técnico, sem registrar JWT ou segredo. Não enfileira uma nova task nem refaz o processamento local de leads. A autenticação permanece obrigatória nos dois caminhos. Esse mecanismo é exclusivo das APIs de serviço; o SSO mantém `/api/auth/sso`.

## Importação resiliente de leads

`pages/netiv_lead_import.py` processa as conversas para a sincronização manual do Admin e o batch diário do Celery Beat. As duas tasks usam a mesma regra de criação, equipe, Central, filtro de nome e deduplicação.

### Identidade do contato

`Context.netiv_contact_id` continua numérico e opcional. Recebe apenas `contact_id`, o ID real do cadastro de contato no NETIV. O campo `external_contact_id` é uma chave textual da conversa e pode conter um sufixo gerado pelo NETIV; nunca é convertido em ID de contato nem tratado como telefone.

A API NETIV deve incluir `contact_id` em `server/routes/apiDjango.ts`. O Django aceita inteiro positivo ou string decimal de até int64, sem converter floats/bools. Para compatibilidade com versões antigas, `contact_id` ausente/inválido não bloqueia o lead: salva `NULL` e registra `MISSING_CONTACT_ID`/`INVALID_CONTACT_ID`. Não há saneamento automático dos valores históricos já gravados.

### Fluxo e isolamento

1. A execução cria/reutiliza `NetivSyncLog` e faz uma aquisição condicional do log ainda não iniciado. Reentregar a mesma task não reinicia um log já adquirido/concluído.
2. Consulta páginas de até 100 conversas, mantendo os filtros existentes enviados à API.
3. Cada registro é validado e processado em `transaction.atomic()` própria. Mantém o bolsão (`responsible=None`), origem NETIV e `do_not_redistribute=True`.
4. Dados inválidos, `DataError`, conflitos não relacionados a uma conversa já importada e exceções locais geram `NetivSyncIssue` sanitizada após rollback do registro. O próximo registro continua. A unicidade de `netiv_conversation_id` permanece a defesa contra reenvio/concorrência.
5. Uma conversa/mapeamento pertencente a outra Central não é movido nem importado para a equipe fallback local. Ausência de equipe e nomes rejeitados continuam descartes de negócio, contabilizados separadamente.
6. Ao concluir cada página, salva contadores, última página concluída e heartbeat. Ao terminar ou capturar uma interrupção geral, tenta persistir também os contadores da página parcial e o resultado.

Os imports não executam mais o reset automático da sequence de Context; alterar a sequence em paralelo com outras entradas não é uma estratégia de deduplicação. Uma violação de `chats_context_pkey` interrompe a execução com `CONTEXT_SEQUENCE_CONFLICT`, preservando o progresso, em vez de classificar todos os leads seguintes como dados inválidos. Esse caso exige diagnóstico/manutenção controlada da sequence e novo processamento, não alteração automática de IDs durante o recebimento.

### Histórico e diagnóstico

`NetivSyncLog` exibe analisados, criados, duplicados, sem equipe, nomes rejeitados, outra Central, falhas individuais, advertências, última página concluída e horário de progresso. “Analisados” inclui registros descartados pelo filtro de empreendimento.

- `success`: varredura concluída sem falha técnica individual; pode ter advertências de contato opcional.
- `partial`: varredura concluída com registros que falharam; os demais foram processados.
- `error`: interrupção geral, inclusive API/configuração inválida, banco indisponível ou problema de infraestrutura/esquema.

O link “Ocorrências detalhadas” abre `NetivSyncIssue` com paginação de 100 itens, filtro pelo log, severidade e código. Guarda somente ID numérico da conversa quando válido, página, posição, código, classe da exceção na mensagem e timestamp. Não guarda telefone, nome, payload, JWT, URL com credenciais nem mensagem bruta de exceção/resposta remota.

Falhas globais de API não são tratadas como erros individuais nem ignoradas para marcar sucesso. A task diária preserva os retries limitados do Celery para interrupções gerais, criando um histórico por tentativa; a manual pode ser reenviada em uma nova execução. Reprocessar o intervalo usa a deduplicação existente; não há botão novo para retry seletivo de ocorrências.

### Limites operacionais e side-effects

Erros de um lead não interrompem o lote, mas banco indisponível ou API sem dados utilizáveis impedem avançar. Se o próprio banco de logs estiver indisponível, não é possível garantir a gravação do erro final: ficam o último checkpoint e o diagnóstico técnico do worker. SIGKILL/queda de máquina pode deixar status `running` e perder estatísticas da página ainda não persistida; o heartbeat permite identificar ausência de progresso. Reexecute com um novo log; não há retomada automática pelo número da página.

Os leads confirmados antes de uma interrupção permanecem gravados. Os números apresentados são o progresso persistido, não uma garantia de entrega exatamente uma vez de todos os efeitos externos. O signal `chats/signals.py` agenda o envio legado ao Garbin/Facilita após commit, com `on_commit(..., robust=True)`, para não enviar lead revertido nem desfazer o recebimento por falha do broker. Essa alteração não cria outbox durável/retry adicional para o envio externo.

O webhook mantém autenticação e respostas de negócio, usa transação por requisição e a mesma normalização de contato opcional. Um webhook contém um lead: erros obrigatórios continuam retornando falha ao remetente, em vez de confirmar recebimento de um registro não gravado.

### Implantação

Aplicar `pages.0025_netiv_resilient_lead_sync` antes de carregar o código novo nos workers/web. A migration adiciona métricas e a tabela de ocorrências; não altera o tipo do ID de contato nem registros de leads antigos. Publicar também o campo aditivo `contact_id` no backend NETIV. O Django continua recebendo leads de versões anteriores, com advertências e vínculo opcional vazio. Reiniciar/recriar os workers para carregar a nova rotina; alterar arquivos montados não recarrega Celery.

## Arquivos da integração

| Arquivo | Responsabilidade |
|---|---|
| `leads/pages/netiv_webhook.py` | Webhook de leads e validação antes de localizar ou alterar Context |
| `leads/pages/tasks.py` | Sincronização diária e manual de conversas |
| `leads/pages/netiv_lead_import.py` | Isolamento por lead, checkpoint e ocorrências de falha |
| `leads/pages/netiv_identity.py` | Validação de IDs int64 e compatibilidade do contato opcional |
| `leads/pages/netiv_api_client.py` | Helpers legados de sincronização de conversas/agendamentos |
| `leads/pages/netiv_urls.py` | Montagem compartilhada das URLs de serviço e SSO |
| `leads/chats/lead_entry_filters.py` | Validação do nome e leitura da configuração por Central |
| `leads/clients/models.py` | Flag `Central.netiv_reject_invalid_name_enabled` |

## Configuração

O campo `netiv_reject_invalid_name_enabled` fica na Central no Django Admin, seção “Bloqueios de entrada de leads”. Default: `False` para novas e existentes Centrais. Não compartilha o estado do filtro de duplicidade de telefone/e-mail.

Quando ligado, rejeita nome ausente/não textual, vazio, só espaços ou composto apenas de números e formatação de telefone (`+`, espaços, parênteses, pontos, barras e hífens). Um nome com letras, incluindo acentos, apóstrofos, hífens ou dígitos adicionais, é aceito. A regra não tenta detectar nomes inválidos além desses casos.

## Fluxo principal

1. A integração obtém a Central receptora.
2. A validação usa o campo de nome original (`name` no webhook, `customer_name` nas conversas e agendamentos) antes de fallback para telefone, lookup de conversa, mapeamento fuzzy, deduplicação ou criação.
3. Com o flag ligado e nome inválido, a entrada é ignorada; nenhum Context/Message/histórico é criado nem alterado.
4. Sem rejeição, o fluxo de conversa continua preservando a identidade por `netiv_conversation_id`. A deduplicação por contato, quando conhecida a equipe, segue o filtro configurado na Central.
5. Se o flag estiver desligado, o fluxo preexistente continua, inclusive seus fallbacks de nome.

O webhook de lead confirma descarte de negócio com HTTP 200 e `action="skipped_invalid_name"` / `reason="netiv_name_required"`, evitando retry de uma entrada deliberadamente ignorada. Corrigir o nome na origem e reenviar permite nova avaliação; não há lista de IDs rejeitados.

## Escopo e side-effects

- Aplicado ao webhook de lead, sincronização diária, sincronização manual e helpers legados de conversas/agendamentos.
- O webhook separado de agendamento, que só localiza um lead e salva uma agenda, não altera nome e não usa este filtro.
- Entrada inválida não altera lead existente, mesmo se a conversa trouxer mudança de empreendimento; também não registra mapeamento fuzzy, deduplicação, distribuição ou chamada externa.
- Logs registram motivo e IDs técnicos, nunca o nome, telefone, payload ou segredo.
- A consulta do flag é direta no banco, sem cache.
- Leads já salvos com telefone no campo de nome não são removidos ou corrigidos automaticamente.
- O helper legado de sincronização de agendamentos tem incompatibilidades preexistentes com os campos atuais do modelo e não deve ser considerado fluxo funcional sem correção independente.

## Testes

`pages.test_netiv_entry_filters` valida o webhook, incluindo descarte antes de atualizar uma conversa existente. `chats.tests_lead_entry_filters` valida nome e isolamento por Central.

`pages.test_netiv_urls` cobre redirecionamentos e nomes de rotas administrativas nos dois ambientes, autenticação das rotas públicas em modo de produção, montagem das URLs de serviço/SSO e prioridade/atualização da configuração do backend, sem chamadas externas.

`pages.test_netiv_api_client` cobre preferência pela rota normalizada, fallback para a rota legada nos erros reconhecidos, preservação de filtros/body/método, JWT por envio, erros que não permitem fallback, limite de troca e retries no caminho selecionado, sem chamadas externas.

`pages.test_netiv_lead_import` usa banco de testes para validar válido/inválido/válido, muitos erros, rollback de erro real PostgreSQL após insert, reenvio sem duplicar, contadores após falha de API, isolamento de Central, indisponibilidade geral, contato legado, webhook e falha de broker após commit.
