# Módulo Real Estate (EUA)

Primeira fatia funcional do domínio americano, isolada no app Django `realestate`.

## Funcionalidades

- Cadastro de propriedades com status, endereço postal dos EUA, preço em USD e vínculo opcional a `Empreendimento`.
- Criação de oportunidade de comprador/vendedor a partir de lead existente.
- Pipeline `New → Qualified → Touring → Offer → Offer accepted → Earnest money → Due diligence/inspection → Appraisal → Mortgage/financing → Closing → Closed`, com saída `Lost`; alterações passam por serviço e geram evento auditável.
- Dados da transação incluem offer amount, earnest money devido/depositado, modalidade e valor do mortgage, lender, escrow company e prazos de inspeção/avaliação/financiamento/closing.
- Tarefas internas de follow-up, com responsável e conclusão registrada. Não enviam SMS, email nem chamadas.
- Preferências de comprador e matching determinístico de propriedades ativas.
- Estrutura de registro de consentimento por canal; consulta do consentimento mais recente falha fechada. O registro ainda não está ligado a um fluxo de comunicação.
- Escopo das telas por equipe/central no servidor.

## Endpoints de interface

- `/real-estate/` — imóveis, oportunidades e tarefas da equipe.
- `POST /real-estate/deals/<id>/stage/` — transição validada e auditada.
- `POST /real-estate/deals/<id>/follow-up/` — criar tarefa interna.
- `POST /real-estate/tasks/<id>/complete/` — concluir tarefa.

## Limites deliberados

O app não substitui aquisição de leads, distribuição, agenda `LeadSchedule`, equipes ou empreendimentos. A primeira tela não cria MLS feed, mensagens externas ou envio de documentos. O horário local usa o timezone configurado na equipe. Os métodos `clean()` são invocados por `full_clean()` nos fluxos de gravação; integrações futuras devem fazer o mesmo ou usar serviços equivalentes. Os campos de closing e lender são operacionais internos: o app não recebe fundos, abre escrow, envia contratos nem conecta lender/MLS; registrar dados não representa aprovação financeira ou confirmação legal.

## Próximos passos

Completar testes de isolamento multitenant e follow-up; ligar a criação de oportunidade à própria tela de lead; oferecer CRUD de preferências e consulta de matching na interface; registrar opt-out e definir políticas de consentimento antes de conectar canais; desenhar migração de dados legados fora do MVP americano.

## Transação residencial (29/nov/2026)

O fluxo de oportunidade agora explicita offer accepted, earnest money, due diligence/inspection, appraisal, mortgage/financing, closing e closed. Cada deal pode guardar valor da oferta, valor e datas do earnest money, modalidade/valor do empréstimo, lender, escrow company e prazos de inspeção, avaliação, aprovação do financing e closing. Apenas transições autorizadas pelo serviço são gravadas e cada mudança continua criando `DealStageEvent`. Os valores monetários rejeitam números negativos.

A tela permite registrar esses dados internos. O PROXIA não movimenta depósitos, abre conta escrow, aprova empréstimos ou envia documentos legais; essas operações continuam externas.
