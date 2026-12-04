# Arquitetura — PROXIA

Documentação viva dos padrões arquiteturais do projeto. Use como referência ao criar apps, endpoints, integrações ou fluxos assíncronos.

---

## Documentos

| Documento | Conteúdo |
|---|---|
| [Padrões a seguir](patterns.md) | Convenções transversais: camadas de API, cache, Celery, signals, multi-tenancy, autenticação |
| [Desenvolvimento local PROXIA](proxia-local-development.md) | Base congelada, Docker isolado, inicialização e limites de integrações locais |

---

## Relação com outras pastas

| Tipo de mudança | Onde documentar |
|---|---|
| Padrão novo ou alteração de convenção transversal | `architecture/patterns.md` (ou ADR em `decisions/` se for decisão irreversível) |
| Regras de negócio de um app Django | `modules/<app>.md` |
| Integração com serviço externo | `integrations/<nome>.md` |
| Decisão arquitetural pontual (por que X e não Y) | `decisions/<NNN>-<slug>.md` |
| Contrato de endpoint REST | `api/<app>.md` |

**Critério:** se um dev novo precisaria ler o código para entender o padrão, ele deve estar documentado aqui ou em um ADR.
