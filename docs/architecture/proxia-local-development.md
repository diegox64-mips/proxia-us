# Desenvolvimento local isolado do PROXIA

Última revisão: **nov/2026**

## Escopo

Define como executar a cópia independente da base Django congelada de origem para desenvolvimento local, sem usar banco, Redis, e-mail, storage ou integrações dos projetos de origem.

## Origem congelada

- Origem: checkout congelado da base legada informada no planejamento PROXIA; nenhum remote público novo foi presumido.
- Ref confirmada: `refs/heads/master`
- SHA da cópia inicial: `ad64e2cb47596461f35a6729b80921b1e7b7d815`
- O repositório PROXIA começa sem remote Git configurado.

## Inicialização

Requer Docker Engine e Docker Compose.

```bash
docker compose -f docker-compose.proxia.yml up --build
```

O CRM fica em `http://127.0.0.1:8010`. O PostgreSQL e o Redis ficam apenas na rede interna do Compose; use `docker compose exec db psql -U proxia -d proxia` para acessar o banco. O volume `proxia_db_data` não é compartilhado com outros projetos.

O acesso pelo proxy local (`localhost:8010` ou `127.0.0.1:8010`) está incluído nas origens confiáveis de CSRF somente quando `DEBUG=True`. Essa exceção permite os POSTs de formulários no endereço local e não é adicionada em produção.

As migrations são aplicadas manualmente ao banco isolado:

```bash
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py migrate
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py createsuperuser
```

Para executar a suíte:

```bash
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py test
```

Para parar os containers sem remover os dados:

```bash
docker compose -f docker-compose.proxia.yml down
```

## Isolamento e limites

- A configuração usa valores locais de exemplo; nenhum `.env` da origem é copiado ou carregado.
- O container Django e os serviços de dados usam apenas redes Docker internas, bloqueando conexões de saída para serviços externos. Um proxy Nginx separado expõe somente o acesso HTTP local e não possui credenciais de integração.
- E-mails são escritos no console do container.
- Não há worker Celery nem Celery Beat no Compose local. Tasks não são processadas em background.
- A aplicação usa `SECRET_KEY` e `API_TOKEN` fornecidos pelo ambiente; não há fallback para os valores herdados da base.
- O container web não roda migrations automaticamente. A aplicação localiza-se na porta 8010; banco e Redis não são publicados no host.
- Não executar esse Compose com dados reais nem tratar os valores de exemplo como credenciais de produção.

Esse ambiente cobre a inicialização local e a execução de testes Django. Integrações externas, workers e o primeiro fluxo PROXIA continuam pendentes conforme os cartões do planejamento.

## Compose legados

Os serviços `db` de `docker-compose.yml` e `docker-compose.dev.yml` foram alinhados ao `.env` atual (`POSTGRES_USER=proxia`, `POSTGRES_DB=proxia`). Como `POSTGRES_*` só é aplicado no initdb, volumes criados antes dessa mudança não ganham o role automaticamente — o role/banco `proxia` precisa ser criado manualmente (`psql -U postgres -c "CREATE ROLE proxia LOGIN; CREATE DATABASE proxia OWNER proxia;"`) ou o volume precisa ser recriado.

## Configuração de deploy e integrações

O workflow herdado foi desacoplado de recursos concretos da conta antiga. Ele depende das variáveis de repositório `PROXIA_ECR_REGISTRY` e `PROXIA_PORTAINER_URL` e dos secrets apropriados; sem esses valores, o deploy não deve ser executado. O CDN público e as integrações externas usam placeholders/ambiente até que os recursos reais do PROXIA sejam provisionados.
