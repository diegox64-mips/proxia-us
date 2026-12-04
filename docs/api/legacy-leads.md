# API - Leads legados (`api/v1.0`)

## Autenticação

As rotas usam o cabeçalho `API-Token`, validado pela configuração `API_TOKEN`.

## Detalhes do lead

`GET /api/v1.0/leads/<id>` retorna `lead.assignment_revision` junto aos
demais dados. `PUT /api/v1.0/leads/<id>` recebe os campos usuais de edição e
`assignment_revision`, lida no GET. Para um lead com estado TA, a revisão é
obrigatória; se estiver ausente ou antiga, a resposta é `409` antes de gravar
histórico, dados ou agenda. O cliente deve recarregar o lead.

Se o lead ou a equipe estiver ocupado por outra operação além do limite
configurado no Admin, o `PUT` retorna `503` com
`{"detail": "A operação não foi concluída. Aguarde e tente novamente."}`,
sem gravar nada.

O endpoint usa o mesmo bloqueio de carteira do CRM e do mobile. A revisão de
carteira é diferente de `expected_revision`, que pertence à auditoria de
agendamentos. Os endpoints de mensagens e distribuição mantêm seus contratos
anteriores e precisam de revisão separada para proteção contra requisições
antigas.

Uma mudança de data de uma visita existente pode criar um novo `LeadSchedule`.
O registro anterior fica arquivado e não é devolvido como agenda ativa. O
cliente deve usar o agendamento contido na resposta atualizada; uma escrita
contra um ID arquivado retorna conflito em vez de alterar o histórico.
