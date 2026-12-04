# ADR-001: Rede Docker explícita no ambiente de desenvolvimento

Data: **12/ago/2026**  
Status: **Aceita**

---

## Contexto

O ambiente de desenvolvimento é executado no VPS com Docker Compose e acessado externamente por túnel SSH. O navegador local usa `http://localhost:8001/login/?next=/`; esse endereço é o endpoint local do túnel, que deve encaminhar para a porta `8000` do host remoto. A aplicação Django, o PostgreSQL, o Redis, o worker Celery e o frontend NETIV também precisam resolver os nomes dos serviços dentro do Docker.

O `docker-compose.dev.yml` dependia da rede padrão gerada implicitamente pelo Compose e usava `links` para comunicação entre serviços. Isso tornava a topologia menos explícita e mais suscetível a inconsistências quando o projeto era iniciado com outro nome ou estado de rede.

---

## Decisão

Usar uma rede bridge interna explícita chamada `proxia` para todos os serviços do ambiente de desenvolvimento e remover a dependência de `links`. A comunicação interna continua usando os nomes DNS dos serviços (`db`, `redis` e `netiv-frontend`), enquanto o serviço `web` continua publicado somente em `127.0.0.1:8000` no VPS.

O túnel SSH deve continuar sendo criado no cliente com a porta local `8001` apontando para `127.0.0.1:8000` no VPS:

```bash
ssh -N -L 8001:127.0.0.1:8000 usuario@vps
```

---

## Alternativas consideradas

| Alternativa | Por que foi descartada |
|---|---|
| Publicar o Django diretamente em `0.0.0.0` | Expõe a aplicação sem necessidade; o acesso externo requerido já é atendido pelo túnel SSH. |
| Manter apenas a rede padrão e `links` | Funciona em condições normais, mas deixa a topologia implícita e usa um mecanismo legado de descoberta. |
| Alterar a porta interna do Django para `8001` | Quebraria a separação atual entre a porta do container (`8000`) e a porta local escolhida pelo túnel (`8001`). |

---

## Consequências

**Positivas:**
- Os serviços do Compose compartilham uma topologia de rede declarada e previsível.
- A descoberta interna continua disponível por DNS nativo do Docker.
- A aplicação permanece acessível externamente apenas através do túnel SSH.
- O endereço local usado para testes permanece `http://localhost:8001/login/?next=/`.

**Negativas / trade-offs:**
- É necessário recriar os containers para que a nova rede seja aplicada.
- A porta `8000` no VPS continua sendo o destino remoto do túnel; `8001` é apenas a porta local do cliente.

---

## Arquivos afetados

- `docker-compose.dev.yml`
- `docs/decisions/001-docker-dev-network.md`
