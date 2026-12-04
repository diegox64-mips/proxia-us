# ADR-009: Mercado-alvo é o imobiliário americano (US real estate)

Data: **27/nov/2026**  
Status: **Aceita — regra fixa do produto**

---

## Contexto

O PROXIA nasceu de uma base congelada de CRM imobiliário brasileiro. O código
herdado carrega regras comerciais do mercado brasileiro: financiamento SAC/Price,
FGTS, subsídio, ITBI, cartório, CPF/CNPJ, CEP/UF, integrações com portais e CRMs
brasileiros e fluxo comercial de incorporação (reserva, análise de documentação,
proposta com sinal/ato/pró-soluto).

O produto passa a ser direcionado ao **mercado imobiliário americano**
(US real estate market).

## Decisão (regra fixa)

**Nenhuma funcionalidade nova pode ser implementada com base nas regras
comerciais do mercado imobiliário brasileiro. Toda funcionalidade nova deve ser
concebida para o mercado imobiliário americano.**

Na prática:

1. Features novas de fluxo comercial seguem o modelo americano:
   oferta, earnest money, escrow/closing, mortgage/lender, comissão entre
   brokerages — nunca financiamento SAC/Price, FGTS, ITBI ou análise de
   incorporadora.
2. Identificação, endereço, moeda, telefone e idioma seguem o padrão
   americano: USD, ZIP code/state, telefone +1 (NANP), inglês como idioma da
   interface — nunca CPF/CNPJ, CEP/UF, R$ ou +55 como default.
3. Integrações novas são do ecossistema americano (portais, CRMs, mortgage,
   transaction management) — não se ampliam integrações com CV CRM, Webropay,
   Ranking de Vendas, Facilita, GrupoZap/OLX/Imovelweb ou similares.
4. Compliance americano é requisito de design desde o início: Fair Housing
   Act, Special Ad Category (housing) em anúncios Meta, TCPA para SMS/ligações,
   RESPA e licenciamento estadual quando aplicável.
5. Herança brasileira existente é legado em desinvestimento: pode ser
   removida ou substituída, mas não serve de base para código novo.

## Consequências

**Positivas:**
- Direção de produto explícita e única, evitando features híbridas BR/US.
- Critério objetivo de revisão: código novo com regra brasileira deve ser
  rejeitado em review.

**Negativas / trade-offs:**
- Parte relevante da base herdada (salesmanagement, precadastro,
  bankmanagement, integrações BR) fica marcada como legado a remover ou
  reescrever, o que representa esforço de migração.
- O timezone único (`USE_TZ = False`, `Etc/GMT+3`) é incompatível com um país
  com múltiplos fusos e exigirá decisão arquitetural própria.

## Escopo de aplicação

Esta regra vale para todo o repositório: código, migrations, templates,
documentação e configuração. Documentos de módulo e integração devem indicar,
quando couber, se o comportamento descrito é legado brasileiro em
desinvestimento.
