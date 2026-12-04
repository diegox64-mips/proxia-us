# Documentação — PROXIA

Esta pasta cresce incrementalmente: toda vez que uma integração, módulo ou decisão é criada ou alterada de forma significativa, o doc correspondente é atualizado na mesma sessão.

---

## Estrutura

```
docs/
├── architecture/   Padrões transversais e convenções do projeto
├── integrations/   APIs e serviços externos
├── modules/        Apps Django internos (regras de negócio)
├── decisions/      ADRs — decisões arquiteturais
└── api/            Referência dos endpoints REST internos
```

Cada pasta tem um `_template.md` para criar novos arquivos.

## Guias de implantação

| Documento | Descrição |
|---|---|
| [Plano de implantação — Real Estate EUA](plan-implantacao-real-estate-eua.md) | Aula por aula para manter os cinco pilares do PROXIA, acrescentar o fluxo imobiliário americano e migrar dados/localização com segurança. Inclui caminhos e blocos de código para a primeira fatia do domínio. |

---

## Arquitetura

| Documento | Descrição |
|---|---|
| [Padrões a seguir](architecture/patterns.md) | Camadas de API, cache, Celery, signals, multi-tenancy, autenticação |
| [Banco de desenvolvimento](architecture/development-database.md) | Restauracao, volume Docker, locks da roleta e permissoes de migrations |
| [Desenvolvimento local PROXIA](architecture/proxia-local-development.md) | Base congelada, Docker isolado, inicialização e limites de integrações locais |

---

## Integrações externas

| Documento | Descrição |
|---|---|
| [Meta Ads API](integrations/meta-ads-api.md) | Graph API, Lead Ads, Conversions API (CAPI) e guardrails para Housing Ads |
| [NETIV — entrada de leads](integrations/netiv.md) | Webhook e sincronizações resilientes por lead, progresso e falhas parciais, contrato de contato, URLs de produção e fallback legado |
| [Formulários de landing page](integrations/landing-page-forms.md) | Script público (`static.proxia.local/js/integration.js`), webhook `form_integrations` e task `process_website_lead` |

---

## Módulos internos

| Documento | App Django |
|---|---|
| [Pages](modules/pages.md) | `pages` — navegação lateral do CRM, agenda versionada, Lead Off da Recepcionista, relatório de agendamentos com atualização por Central e detalhes por Company, vendas faturadas e integração Ranking |
| [Salesmanagement](modules/salesmanagement.md) | `salesmanagement` — empreendimentos, comissões, reservas, contratos, escopo de acesso e localização USD/NANP |
| [Distributions](modules/distributions.md) | `distributions` — roleta, transferências manuais, corte de ativação/diário do TA, auditoria de exclusões, histórico e exportação |
| [Chats](modules/chats.md) | `chats` — leads, conversas, deduplicação, histórico de visualização e agendamentos versionados |
| [Clients](modules/clients.md) | `clients` — Centrais, equipes, perfil Recepcionista e controles administrativos |
| [Real Estate EUA](modules/realestate.md) | `realestate` — propriedades, oportunidades, pipeline auditado e tarefas de follow-up |

---

## Decisões arquiteturais (ADRs)

| Documento | Assunto |
|---|---|
| [ADR-001: Upgrade Django 4.1.7 -> 6.1](decisions/001-upgrade-django-6.1.md) | Migração incremental de versão, breaking changes tratados (STORAGES, Collectfast->Collectfasta, MAILERS, Python 3.12) |
| [ADR-002: Rede Docker no desenvolvimento](decisions/002-docker-dev-network.md) | Rede explícita, descoberta interna e túnel SSH para o ambiente de desenvolvimento |
| [ADR-003: Lock de advisory para migrate no entrypoint](decisions/003-migrate-lock-entrypoint.md) | Corrige corrida entre réplicas rodando `migrate` no boot; remove fallbacks perigosos (`--fake-initial` cego, `makemigrations` em prod) |
| [ADR-004: Observabilidade com CloudWatch Application Signals](decisions/004-cloudwatch-application-signals.md) | OpenTelemetry (ADOT) no `proxia-web` via `post_fork` do gunicorn, métricas por endpoint + traces no X-Ray + logs no CloudWatch com `trace_id`; envs do stack e infra necessária |
| [ADR-005: Agenda da roleta por Central](decisions/005-agenda-roleta-central.md) | Agenda compartilhada, janela de TA e encerramento de ciclos |
| [ADR-006: Escopo de locks da distribuição](decisions/006-escopo-locks-distribuicao.md) | Central em `FOR SHARE`, limites de lock ajustáveis no Admin e `503` controlado |
| [ADR-007: Paleta azul migrada para índigo](decisions/007-paleta-indigo.md) | Shift de matiz de todos os azuis para `#4F46E5` em HTMLs e CSS, preservando luminosidade/contraste |
| [ADR-008: Canal de aquisição persistido no lead](decisions/008-canal-de-aquisicao.md) | `Context.acquisition_channel`, classificação e backfill para o filtro do relatório de Agendamentos |
| [ADR-009: Mercado-alvo é o imobiliário americano](decisions/009-mercado-imobiliario-americano.md) | **Regra fixa:** nenhuma funcionalidade nova pode ser baseada no mercado imobiliário brasileiro; somente US real estate |
| [ADR-010: Remoção do legado brasileiro](decisions/010-remocao-legado-brasileiro.md) | Plano em 6 fases: integrações BR, exclusão de bankmanagement/precadastro, campos BR nos modelos, fluxo comercial US, localização e reset de migrations. Fases 1-3 e 6 implementadas; fases 4-5 parcialmente implementadas |
| [ADR-011: Timezone por equipe](decisions/011-timezone-por-equipe.md) | Timezone IANA por equipe, padrão Eastern, timestamps conscientes e avaliação da agenda da roleta no horário local de cada equipe |

---

## API interna

| Documento | Prefixo |
|---|---|
| [BFF Mobile](api/bff-mobile.md) | `/bff-mobile/v1/` — app PROXIA (React Native) |
| [Leads legados](api/legacy-leads.md) | `/api/v1.0/leads/` — leitura e edição |
| [Configuração de TA](api/ta-settings.md) | Configuração, horário de ativação e elegibilidade TA da transferência manual |
| [Webhooks NETIV](api/netiv.md) | `/api/webhook/netiv-lead/` e `/api/webhook/netiv-appointment/` |
| [Salesmanagement](api/salesmanagement.md) | `/salesmanagement/api/` — endpoints internos do CRM; `/report/schedules/` — painel e detalhes da Agenda; `/sales/` — recorte do relatório e exportação |
| [API NETIV](api/netiv.md) | Webhooks `/api/webhook/...` e API de serviço `/api/v2/...` no host de produção do app |

---

## Backlog técnico

| Documento | Descrição |
|---|---|
| [Melhorias e otimizações pendentes](backlog-tecnico.md) | N+1, cache quebrado, prints de debug, imports mortos, código duplicado |

---

## Como contribuir

1. Encontre a pasta correta para o tipo de mudança
2. Copie o `_template.md` da pasta e renomeie o arquivo
3. Preencha apenas as seções relevantes — não precisa completar tudo de uma vez
4. Adicione uma linha na tabela acima neste README
