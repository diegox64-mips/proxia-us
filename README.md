# PROXIA US

CRM imobiliário para equipes que atuam nos Estados Unidos. O PROXIA reúne o funil de leads, o catálogo de imóveis e o acompanhamento de compradores e vendedores até o fechamento da transação.

[Ver o módulo Real Estate](docs/modules/realestate.md) · [Executar localmente](#executar-localmente) · [Consultar a documentação](docs/README.md)

![Dashboard do PROXIA com os volumes de entrada, relacionamento, oportunidades e vendas de uma equipe de demonstração](docs/screenshots/dashboard.png)

## Da carteira de imóveis ao fechamento

Na tela **Real Estate**, a equipe consulta o endereço, o preço em dólares e a disponibilidade de cada imóvel. Abaixo da carteira, cada oportunidade mostra o responsável e a etapa atual. O corretor pode registrar uma mudança de etapa, atualizar os termos da oferta ou agendar o próximo contato.

![Carteira de imóveis em Austin, oportunidades de compra e tarefas de acompanhamento](docs/screenshots/real-estate.png)

| Fluxo | O que a equipe acompanha |
| --- | --- |
| Leads | Entrada, relacionamento, oportunidades e conversão no dashboard. |
| Transação | Oferta, depósito de garantia (*earnest money*), inspeção, avaliação, financiamento e fechamento. |
| Follow-up | Tarefas internas com responsável, prazo e registro de conclusão. |

<details>
<summary><strong>Ver a tela de acesso</strong></summary>

![Tela de login do PROXIA com campos de e-mail e senha](docs/screenshots/login.png)

</details>

As capturas mostram a aplicação Django em execução local com dados fictícios.

## Executar localmente

Com Docker Engine e Docker Compose instalados, execute na raiz do projeto:

```bash
docker compose -f docker-compose.proxia.yml up -d --build
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py migrate
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py createsuperuser
```

Abra o [CRM local](http://127.0.0.1:8010/) ou a [administração Django](http://127.0.0.1:8010/admin/). O superusuário serve para a administração. Para acessar o CRM como uma equipe, use um perfil associado a uma central ativa e ao grupo correspondente.

O ambiente usa PostgreSQL e Redis próprios. O Django opera em redes internas, os e-mails vão para o console e o Compose local deixa os workers Celery desligados. Para habilitar o mapa de segmentação de campanhas, configure a variável opcional `GOOGLE_MAPS_API_KEY` no ambiente do serviço web. A chave é usada pelo navegador e deve ter restrições de origem e de API no Google Cloud.

**Rodar os testes**

```bash
docker compose -f docker-compose.proxia.yml exec web python leads/manage.py test
```

**Encerrar os serviços e preservar os dados locais**

```bash
docker compose -f docker-compose.proxia.yml down
```

O guia do ambiente detalha as redes, a persistência do banco e a origem da base Django. O plano de implantação descreve a evolução do produto para o mercado americano. [Ambiente local](docs/architecture/proxia-local-development.md) · [Plano de implantação](docs/plan-implantacao-real-estate-eua.md)
