# Módulo `salesmanagement`

Última revisão: **ago/2026**

---

## Responsabilidade

Gerencia empreendimentos, unidades, reservas, propostas, contratos e a tabela de comissões de vendas. Também persiste a distribuição de comissão de cada venda e as parcelas reais de pagamento enviadas à Webropay.

---

## Modelos principais

### `SaleCommissionRole`

Armazena o percentual, nome e CPF/CNPJ de cada responsável por uma venda específica.

Campo | Tipo | Descrição
---|---|---
`sale` | `FK → chats.Context` | Venda à qual a função pertence
`role_key` | `CharField` | Identificador interno (ex.: `corretor`)
`role_display_name` | `CharField` | Nome exibido (ex.: `Corretor`)
`percentage` | `DecimalField` | Percentual sobre o valor da venda
`recipient_name` | `CharField` | Nome completo do responsável
`recipient_cpf_cnpj` | `CharField` | CPF/CNPJ (somente dígitos ao salvar)

### `SaleCommissionInstallment` (novo)

Representa uma parcela de pagamento da comissão.

Campo | Tipo | Descrição
---|---|---
`sale` | `FK → chats.Context` | Venda
`number` | `PositiveSmallIntegerField` | Número da parcela (1 a 5)
`due_date` | `DateField` | Vencimento da parcela

**Regras de negócio importantes:**
- Cada venda pode ter no máximo 5 parcelas.
- A combinação `(sale, number)` é única.

### `SaleCommissionInstallmentReceivable` (novo)

Valor por responsável dentro de uma parcela.

Campo | Tipo | Descrição
---|---|---
`installment` | `FK → SaleCommissionInstallment` | Parcela
`role_key` | `CharField` | Identificador da função
`role_display_name` | `CharField` | Nome exibido
`recipient_name` | `CharField` | Nome do responsável
`recipient_cpf_cnpj` | `CharField` | CPF/CNPJ
`value` | `DecimalField` | Valor em reais

---

## Fluxos principais

### Salvamento dos dados da venda

1. O usuário abre o modal **Dados da Venda** e aciona **SALVAR**.
2. O formulário envia `POST /salesmanagement/vendas/salvar/` para `pages.views.save_sale_data`.
3. Quando **Enviar comissão para a Webropay** está marcado, o frontend e o backend verificam somente se o campo **Cliente** está preenchido e tem até 255 caracteres, desconsiderando espaços nas extremidades para essa checagem. Não há restrição de formato: `D - 25 Marcelo`, ` D 25 - Marcelo`, números, siglas e caracteres especiais são aceitos.
4. Com o envio à Webropay desmarcado, **SALVAR** persiste os demais dados sem validar o formato do nome do cliente. Na aprovação individual, a validação de nome também depende do envio à Webropay; a aprovação em lote mantém suas regras existentes. O nome cadastrado é preservado, e a aceitação local não garante aceitação por regras adicionais da API externa.
5. O salvamento atualiza o `Context`; campos, responsáveis e parcelas exclusivos da Webropay continuam condicionados a `sale_send_to_webropay`.

**Autorização:** visualizar a venda não permite salvá-la. O modal fica somente leitura sem `clients.can_approve_sales`, e `save_sale_data` exige visualização e aprovação inclusive para `status_only`. As rotas dedicadas de status (incluindo a legada `salesmanagement.views.update_sale_status`, que grava `SaleStatus`) exigem aprovação; EDITAR/DEVOLVIDA e seus equivalentes legados exigem também `clients.can_use_restricted_status`. E-mail/username não concedem privilégios: as verificações usam as permissões atuais de `request.user`, diretas ou por grupo, preservando o acesso de superusuários ativos.

### Pagamento fracionado da comissão

1. O fluxo de parcelas só é exibido quando a venda está marcada para enviar a comissão à Webropay; desmarcar essa opção oculta os cards, mas não apaga parcelas ou responsáveis já persistidos.
2. O usuário abre o modal **Dados da Venda** (`sales_list.html`).
3. No card **PAGAMENTO DA COMISSÃO** ele escolhe `integral` ou `fracionado`; visualmente, a opção integral é exibida como **Pagamento integral** para manter o título compacto, com o valor alinhado à direita dentro da própria opção.
4. No modo `integral`, o card de data é exibido como **Pagamento da parcela única**. Ao escolher `fracionado`, esse card é ocultado e as datas são preenchidas individualmente nos cards das parcelas.
5. Se escolher `fracionado`, seleciona de 1 a 5 parcelas e informa o vencimento e o valor total de cada parcela.
6. Ao informar o total da parcela, o JavaScript faz o rateio entre os responsáveis conforme os percentuais da tabela. Os valores individuais permanecem editáveis; ao editar um deles, o total da parcela passa a refletir a soma manual.
7. Ao **SALVAR** ou **APROVAR**, `pages.views._persist_sale_commission_installments` recebe o JSON dos valores individuais, valida e grava os modelos.
8. O `Context` recebe `commission_payment_mode`, `commission_installments` e `installment_date` sincronizado com a primeira parcela.
9. Ao aprovar, `build_webropay_payload` detecta o modo fracionado e monta `parcelas[]` reais a partir de `SaleCommissionInstallment`.
10. O fallback legado continua existindo: se não houver parcelas salvas, o builder usa `installment_date` e `_build_recebiveis_por_parcela` com rateio pro-rata.

---

### Espelho de vendas (`GET /settings/central/empreendimentos/<id>/mirror/`)

`pages/views.settings_central__empreendimentos_mirror_sales` mostra as unidades do empreendimento agrupadas por bloco (ordenadas por `number`) e os totais: disponíveis, pré-cadastro, reservadas, vendidas. "Pré-cadastro" = unidades com status `ativa` que têm `Reservation`; o total soma as reservas dessas unidades, e cada uma delas é descontada de "disponíveis". Calculado com 3 queries agregadas (status, unidades, reservas por unidade) — antes era 1 `COUNT` de reservas por unidade (170 → 13 queries num empreendimento de 150 unidades, out/2026).

## Sinais e side-effects

Não há signals nesse app. A invalidação de cache do `Context` continua em `chats/models.py`.

---

## Decisões de design não óbvias

- **Duas tabelas para parcelas e recebíveis:** separar `SaleCommissionInstallment` de `SaleCommissionInstallmentReceivable` permite consultar o banco relacionalmente, em vez de armazenar JSON plano.
- **Total da parcela como ponto de partida:** o campo não sugere divisão da comissão calculada. Em parcelas novas ele começa vazio, junto com os valores por responsável; em vendas já salvas ele é preenchido com a soma dos recebíveis persistidos. Ao informar o total, o frontend distribui o valor pelos percentuais da tabela, com ajuste de centavos no último responsável. Editar um valor individual redefine o total pela soma informada.
- **Bloqueio da REAL PRIME é por campo, não por container:** o `div#buyerDataFields` engloba também o card de pagamento da comissão, o select de parcelas e o grid de parcelas. Bloquear o container inteiro (via classe no pai) travava os valores das parcelas. O bloqueio usa a lista `payerFieldIds` (CPF/CNPJ, logradouro, número, complemento, bairro, cidade, UF e CEP) e a classe `.payer-field-locked` aplicada em cada campo. A mesma lista é usada para salvar, preencher e limpar os dados do pagador — antes o `clear` apagava todos os inputs do container, inclusive os das parcelas.
- **Estado das parcelas em memória (`commissionParcelState`):** o grid de parcelas é reconstruído a cada mudança de percentual, corretor ou valor da unidade (`updateCommissionTotal` → `renderCommissionParcels`). Por isso o total e os valores por responsável vivem em um objeto JS indexado pelo número da parcela, não no DOM — reconstruir a partir dos inputs anteriores fazia o valor digitado se perder. O estado é inicializado a partir de `installments` do endpoint, limpo ao fechar o modal e podado quando a quantidade de parcelas diminui.
- **Conversão de valores persistidos:** `normalizeMoneyString` centraliza a leitura de valores monetários. Strings do backend usam ponto decimal (`"30.00"`) e as digitadas usam vírgula (`"1.234,56"`). Remover o ponto indiscriminadamente — como faziam `formatarMoeda` e `parseMoneyToNumber` — transformava `30.00` em `3000` na reabertura do modal.
- **Soma livre das parcelas:** o usuário pode informar valores diferentes da comissão calculada. O sistema gera aviso, mas nunca bloqueia. A validação final do payload Webropay é a autoridade para impedir envio inválido.
- **Primeira parcela espelha `installment_date`:** a data da parcela 1 é usada como `installment_date` do lead, mantendo compatibilidade com os fluxos anteriores.
- **Valores em atributos HTML usam `escape`, não `escapejs`:** os dados usados para preencher o modal são transportados em atributos `data-*`; o escape de JavaScript nesses atributos exibia sequências como `\u002D` ao usuário, então os templates usam escape HTML.

## Atualização de segurança e localização (29/nov/2026)

- As ações de aprovar/rejeitar/excluir reserva, aprovar proposta e concluir contrato aceitam `POST` com CSRF; a conclusão de contrato não é mais acionada por `GET`.
- Os detalhes e mutações de reservas, propostas e contratos são resolvidos por querysets limitados à Central, empresa ou usuário responsável, conforme o papel.
- As telas de valores de vendas usam `$1,234.56`; a integração Meta cria contas com moeda `USD`.
- Os filtros de apresentação disponíveis são `usd_currency`, `usd_cents`, `us_percentage`, `us_date` e `us_phone`. Telefones NANP são comparados como 10 dígitos, removendo `1` apenas quando ele é o código de país de um número de 11 dígitos; códigos internacionais diferentes são preservados.
- Esta mudança ainda não converte todo o fluxo antigo de vendas para offer/earnest money/escrow nem traduz todas as telas; esses pontos seguem pendentes na fase 4/5 do ADR-010.
