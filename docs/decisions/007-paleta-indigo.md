# ADR-007: Paleta azul migrada para índigo

Data: **17/nov/2026**  
Status: **Aceita**

---

## Contexto

Rebranding visual do PROXIA: a paleta herdada da base legada é dominada por azuis (`#0d47a1`, `#2173b8`, `#2a627e`, `#007bff` etc.) espalhados por templates HTML e CSS estáticos. O objetivo era migrar a identidade para o tom de roxo `#4F46E5` sem quebrar legibilidade.

---

## Decisão

Todos os tokens de cor azul (hex 3/4/6/8 dígitos e `rgb()/rgba()`) em `*.html` e `*.css` tiveram o **matiz rotacionado para 243,4°** (o matiz exato de `#4F46E5`), preservando luminosidade e saturação de cada cor original. Azuis fortes viraram índigo, fundos azul-claros viraram lilás claro e tons navy viraram índigo escuro, mantendo o contraste original.

Critério de "azul" aplicado: matiz entre 195° e 275°, com corte de croma para excluir cinzas azulados (Tailwind/Bootstrap neutros como `#f8f9fa`, `#1f2937`, `#4b5563`) e tons ciano/teal (`#17a2b8`).

---

## Alternativas consideradas

| Alternativa | Por que foi descartada |
|---|---|
| Substituição literal de todo azul por `#4F46E5` | Fundos claros ficariam roxo-sólido e texto perderia contraste |
| Trocar só azuis fortes (botões/menus) | Deixaria o tema inconsistente, com restos azuis em fundos e bordas |
| Incluir cinzas azulados e ciano/teal | Alteraria neutros do tema inteiro, fora do pedido |

---

## Consequências

**Positivas:**
- Paleta coerente em um único passo, sem reescrever CSS à mão
- Contraste preservado (luminosidade intacta)
- `bootstrap.min.css` re-tingido in-place: `btn-primary`, alerts e utilitários já nascem índigo

**Negativas / trade-offs:**
- O vendor `bootstrap.min.css` foi modificado localmente; um upgrade futuro do arquivo reintroduz azuis
- Ícones/imagens PNG azuis não foram alterados (etapa posterior planejada)
- Cores `cyan` nomeadas e classes `alert-info`/`link-info` fora do range de matiz seguem ciano/azul-piscina

---

## Arquivos afetados

- 30 templates em `leads/pages/templates/` (236 tokens)
- `leads/pages/static/pages/css/`: `main.css`, `ui-components.css`, `kanban.css`, `schedule-ticket.css`, `schedule-report.css`, `receptionist-lead.css`, `bootstrap.min.css`, `selectize.css`, `fullcalendar.css`, `bootstrap-datetimepicker.min.css` (~388 tokens)

---

## Nota posterior — recursos portados do qmape

Os templates e CSS trazidos do patch de Agenda/relatórios do qmape foram normalizados pela mesma regra desta ADR antes de serem aceitos no PROXIA: os azuis estruturais novos viraram índigo/lilás equivalentes, preservando luminosidade e contraste. Cores semânticas de status do calendário (verde, rosa, amarelo, laranja, roxo da IA e cinzas) foram mantidas. Assim, o comportamento portado permanece igual ao qmape, mas a apresentação visual continua seguindo a identidade índigo do PROXIA.

