# API - Configuração de tempo de atendimento

Os endpoints exigem sessão autenticada de gestor da equipe ou Central
correspondente. Escritas exigem CSRF.

`GET /settings/distributions/ta/status/?company=<id>` retorna JSON com
`company_id`, `enabled`, `minutes`, `version`, `can_adjust` e `activated_at`, sem cache.
`can_adjust` indica se a agenda da Central permite modificar o TA agora.
`activated_at` é a data/hora local de ativação em ISO 8601 ou `null`; valor nulo
não autoriza redistribuição, mesmo que `enabled=true` em uma configuração legada.

`POST /settings/distributions/ta/` recebe `company`, `enabled` (`true` ou
`false`), `minutes` (inteiro a partir de 5 quando habilitado) e
`expected_version`. A resposta bem-sucedida tem os mesmos campos do GET.
Valores inválidos retornam `400`, perfil não permitido `403`, equipe fora do
escopo `404`, agenda fechada `403` e revisão antiga `409`. Alterações sem mudança não incrementam a
versão. Ligar grava `activated_at`, desligar limpa o horário e religar inicia
um corte novo. Alterar somente minutos mantém o corte. Exceção ao no-op:
confirmar TA legado ativo sem `activated_at` inicia o corte agora e incrementa
a revisão. A configuração de TA permanece independente da ordem das prioridades.
Excepcionalmente, salvar a roleta sem nenhum corretor desativa o TA da empresa
e incrementa sua revisão; uma tentativa posterior com revisão antiga recebe
`409`. Esse fluxo encerra os ciclos pendentes sem trocar os responsáveis. Os
paths e payload de request não mudam; a resposta inclui o novo `activated_at`.

Se a equipe estiver ocupada por outra operação além do limite configurado no
Admin, o POST retorna `503`, sem gravar nada:

```json
{
  "error": "A operação não foi concluída. Aguarde e tente novamente.",
  "code": "distribution_busy",
  "retryable": true,
  "retry_after": 1
}
```

Também envia `Retry-After: 1` e `Cache-Control: no-store`. A tela não repete o
POST automaticamente: consulta o estado confirmado e pede ao usuário que tente
de novo.

## Transferência manual acompanhada por TA

`POST /leads/transfer/` mantém a autenticação por sessão e CSRF do CRM. Para
transferência do gestor da equipe a corretores, recebe formulário com
`type=transferAll`, `contexts[]` (IDs dos leads) e `users[]` (IDs dos corretores).
O sucesso continua retornando o JSON `true`; o payload e o formato da resposta
não mudam. A atribuição manual pode ocorrer mesmo quando não é elegível ao TA.

O side-effect de acompanhamento exige TA ativo, configuração de prioridades
salva, agenda válida programada, primeira transferência no dia atual e posterior
ou igual a `activated_at`, lead criado hoje e ausência de atendimento/bloqueios.
Essa regra não impede a transferência manual em si: o lead de data anterior
continua sendo atribuído ao corretor, mas não recebe ciclo TA nem redistribuição.
Na transferência manual, `ManualRouletteDistribution.is_active` pode ser falso:
o ciclo usa as prioridades salvas sem iniciar entregas automáticas da roleta.
Parar a roleta não encerra esse ciclo; a agenda, a virada do dia e a ativação TA
continuam sendo revalidadas. Para uma entrega que veio da distribuição
automática, a roleta precisa estar ativa, e parar/reiniciar invalida a geração.
Primeira movimentação de ontem, histórico inseguro ou ciclo de dia anterior não
ganham um ciclo novo com a transferência de hoje. Entregas anteriores à
ativação atual também não entram, mesmo com uma nova transferência posterior.
A transferência elegível
grava entrega 1 em `LeadTAState` e `TACycleAudit` e vincula seu `LeadTransferLog`
ao ciclo. `users[]=gestor` continua encerrando o TA e protegendo o lead contra
reentrada automática.

Os motivos de exclusão e encerramento ficam nos logs; parada, fim da agenda ou
virada do dia não transferem o responsável. Detalhes em
[distributions](../modules/distributions.md#transferência-manual-corte-diário-e-preservação-de-carteira).
