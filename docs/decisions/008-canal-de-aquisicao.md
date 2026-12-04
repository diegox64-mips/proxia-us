# ADR-008: Canal de aquisição persistido no lead

Data: **27/nov/2026** (decisão original do qmape em 13/nov/2026)  
Status: **Aceita**

---

## Contexto

O relatório de Agendamentos precisa filtrar leads por origem. `Context.campaign`
é texto livre: inclui nomes de campanhas Meta, `Meta-ads-<id>` do NETIV, nome de
Landing Page e texto informado em cadastros manuais. `strategic_origin` já
separa algumas origens recentes, mas os leads anteriores à sua introdução
permaneceram como `unknown`.

## Decisão

Persistir `Context.acquisition_channel` com uma categoria padronizada, calculada
na criação por `chats.acquisition.classify_acquisition_channel`. A migration
`chats.0128` preenche o campo nos leads existentes usando os campos históricos
`strategic_origin`, `provider` e, quando necessário, o formato de `source`.

O relatório aceita um único canal e aplica a mesma seleção aos agendamentos e
às vendas. Cadastro manual permanece classificado como manual mesmo quando o
formulário oferece outro `provider`.

## Alternativas consideradas

| Alternativa | Por que foi descartada |
|---|---|
| Filtrar por `campaign` | Texto livre, com muitos valores e sem uma taxonomia estável |
| Inferir o canal dentro de cada consulta do relatório | Duplica regras e encarece consultas sem reutilização para outras telas |
| Classificar separadamente em cada webhook, task e formulário | Há muitos pontos de criação; a classificação centralizada em `Context.save()` cobre os caminhos que usam o model |

## Consequências

**Positivas:**
- O relatório filtra por um campo curto e padronizado.
- O canal é definido uma vez na criação e não muda quando outros dados do lead são editados.
- O preenchimento histórico é feito em uma migration, sem disparar signals do model.

**Negativas / trade-offs:**
- A classificação dos leads antigos é heurística. Por exemplo, um cadastro manual antigo com `provider='site'` pode ser indistinguível de um lead real de Landing Page.
- Novos providers são classificados como `outros` até que a regra seja atualizada.

## Arquivos afetados

`chats/acquisition.py`, `chats/models.py`,
`chats/migrations/0128_context_acquisition_channel.py`,
`pages/schedule_metrics.py`, `salesmanagement/sales_metrics.py`,
`pages/views.py`, `schedule_report.html` e `schedule-report.css`.
