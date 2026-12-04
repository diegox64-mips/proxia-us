# Módulo `[nome_do_app]`

Última revisão: **[mês/ano]**

---

## Responsabilidade

> O que este app faz em uma frase. O que NÃO é responsabilidade dele.

---

## Modelos principais

### `NomeDoModel`

Campo | Tipo | Descrição
---|---|---
`campo` | `CharField` | descrição

**Regras de negócio importantes:**
- Regra 1 que não é óbvia pelo código

---

## Fluxos principais

### [Nome do fluxo]

Descrever em prosa o que acontece, em que ordem, e quem dispara.

---

## Sinais e side-effects

| Sinal | Disparado por | Efeito |
|---|---|---|
| `post_save` em `Model` | qualquer save | invalida cache `chave.x` |

---

## Tasks Celery

| Task | Agendamento | O que faz |
|---|---|---|
| `nome_da_task` | manual / beat | descrição |

---

## Decisões de design não óbvias

- **Por que X em vez de Y:** explicação
