# API — `[prefixo/]` (`[app_name]`)

Última revisão: **[mês/ano]**

---

## Autenticação

Descrever o mecanismo: Token, JWT, Session, BasicAuth.

---

## Endpoints

### `GET /prefixo/recurso/`

**Descrição:** o que retorna.

**Query params:**

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `param` | `string` | Não | descrição |

**Resposta 200:**
```json
{
  "campo": "valor"
}
```

**Erros comuns:**

| Status | Quando |
|---|---|
| `400` | quando |
| `404` | quando |

---

### `POST /prefixo/recurso/`

**Descrição:** o que faz.

**Body (JSON):**
```json
{
  "campo": "valor"
}
```

**Resposta 200:**
```json
{}
```

---

## Notas de implementação

- Algo não óbvio sobre como esse endpoint funciona internamente
