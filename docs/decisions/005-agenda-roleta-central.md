# ADR-005: Agenda da roleta por Central

Data: **04/nov/2026**
Status: **Em validação**

## Contexto

Equipes da mesma Central precisam compartilhar horários sem duplicar a
configuração ou permitir que gestores alterem a agenda pelo CRM.

## Decisão

Uma `CentralRouletteSchedule` guarda a janela, editada no Admin. A roleta,
prioridades e ciclos TA permanecem por Company. A ausência ou limpeza integral
da agenda não adiciona restrições; uma agenda inválida bloqueia as operações.
A janela usa os horários locais existentes no projeto e não cruza meia-noite.

O início é manual, o encerramento é automático e invalida a geração de controle.
O worker encerra ciclos invalidados sem transferir o lead. O histórico de
ajustes só recebe eventos criados dentro da janela anterior, ou sem agenda;
eventos antigos continuam no Admin. Logs técnicos são separados.

## Alternativas consideradas

| Alternativa | Motivo para não adotar |
|---|---|
| Horário em cada Company | Permite divergências dentro da mesma Central. |
| Duplicar agenda em cada roleta | Introduz sincronização e fontes de verdade concorrentes. |
| Devolver leads ao fim da janela | Contraria a manutenção da carteira do corretor. |

## Consequências e validação

O serviço consulta o banco e usa a Central como trava antes das Companies e
roletas, seguindo depois para lead e estado TA. A manutenção depende de Beat e
worker para materializar a parada e limpar ciclos; as verificações de janela
bloqueiam novas movimentações mesmo sem eles. Antes da liberação, revisar
caminhos de alteração de vínculo entre Centrais e testar concorrência em
PostgreSQL; inventariar horários legados antes do cutover.

Arquivos principais: `leads/distributions/schedule.py`, `strategic.py`,
`configuration.py`, `tasks.py`, `leads/pages/views.py` e Admin correspondente.
