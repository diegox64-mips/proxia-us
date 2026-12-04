# ADR-006: Escopo de locks e limites operacionais da distribuição

Data: **06/nov/2026**  
Status: **Aceita**

---

## Contexto

Em 06/11/2026, `/settings/distributions/operators/` retornou 500 com
`canceling statement due to statement timeout` ao aguardar o lock de
`clients_central` (ver `architecture/development-database.md`). Os fluxos de
TA, roleta, edição de lead, transferência e worker travavam a linha da
Central com `SELECT ... FOR UPDATE`. Duas equipes da mesma Central
disputavam esse lock mesmo sem alterar nada em comum. O único limite era o
`statement_timeout=5000` global, que inclui a espera por lock, e o erro
aparecia cru para o usuário. Ajustar esse limite exigia deploy, e o deploy
para produção é lento.

---

## Decisão

1. **Central em modo compartilhado nas operações de uma equipe.** Esses
   fluxos chamam `lock_central_shared` (`FOR SHARE`), que impede mudanças
   simultâneas na agenda, mas não bloqueia outras equipes. O lock exclusivo
   fica na `Company`, na roleta e no lead (`select_for_update(of=('self',))`).
2. **Agenda da Central continua exclusiva.** `update_central_schedule` mantém
   `FOR UPDATE` na Central, nas Companies e nas roletas, porque afeta todas as
   equipes. A ordem de aquisição continua Central → Company → roleta → lead.
3. **Limites por transação ajustáveis no Admin.** `distribution_transaction`
   aplica `lock_timeout`, `statement_timeout` e `application_name` com
   `set_config(..., true)`, que vale só até o fim da transação. Os valores vêm
   do singleton `DistributionRuntimeConfig`.
4. **Disputa vira resposta controlada.** Os SQLSTATE `55P03`, `57014`, `40P01`
   e `40001` viram `DistributionBusy` fora do `atomic()`, com rollback
   completo e log sem dados pessoais. A web devolve 503 ou aviso; o worker
   encerra a rodada da equipe e tenta de novo na próxima.
5. **Entrada de leads fica como estava (por enquanto).** A distribuição
   chamada por webhooks, importações e `POST /api/v1.0/leads/<id>/distribute`
   continua com `transaction.atomic()` e o limite global. Ela já se beneficia
   do lock compartilhado da Central.

---

## Alternativas consideradas

| Alternativa | Por que foi descartada |
|---|---|
| Aumentar `statement_timeout` | Esconde a disputa, prende workers do Gunicorn por mais tempo e não muda o escopo do lock |
| Remover o lock da Central | Permitiria alterar a agenda no meio de uma distribuição ou configuração |
| `skip_locked` nas configurações | Ignoraria silenciosamente o pedido do gestor |
| Limite curto na entrada de leads deixando o lead para o worker | Equipes só com distribuição sequencial ficariam com o lead parado no gestor, porque o worker só processa equipes com TA ou roleta |
| Limite curto na entrada com nova tentativa agendada (Celery) | Correta, mas exige task nova e garantia de idempotência; registrada como próximo passo |

---

## Consequências

**Positivas:**
- Equipes diferentes da mesma Central não esperam umas pelas outras.
- Disputa temporária não gera mais 500 nos fluxos de configuração, edição e transferência.
- Limites ajustáveis em produção sem deploy.
- `pg_stat_activity.application_name = 'proxia:<operação>'` identifica quem segura o lock.

**Negativas / trade-offs:**
- Uma mudança de agenda espera as transações das equipes em andamento (e vice-versa).
- Com o limite curto, pode ser preciso repetir a ação mais vezes durante picos de uso.
- A entrada de leads ainda pode falhar com erro cru se esperar mais de 5 s. A correção planejada é limitar a espera e agendar uma nova tentativa idempotente da distribuição.

---

## Arquivos afetados

- `leads/distributions/concurrency.py` — `distribution_transaction`, `lock_central_shared`, `DistributionBusy`, `runtime_policy`
- `leads/distributions/models.py`, `migrations/0028_distributionruntimeconfig.py`, `admin.py`
- `leads/distributions/configuration.py`, `strategic.py`, `helper.py`, `schedule.py`, `tasks.py`
- `leads/chats/services.py`, `leads/clients/admin.py`
- `leads/pages/views.py`, `leads/pages/distribution_errors.py`, `leads/api/views.py`, `leads/bff_mobile/views.py`
- `leads/pages/static/pages/js/lead-ta-settings.js`
