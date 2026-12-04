# Formulários de landing page (script de integração) — Documentação

Última revisão: **out/2026**

---

## Visão geral

Clientes integram formulários dos **próprios sites** ao CRM incluindo um script público e marcando o formulário com a classe `proxia`. Quando o formulário é submetido, o script envia os campos para o webhook `forms_webook`; uma task Celery cria o lead e o distribui conforme a `LandingPageDistribution` do token.

---

## Arquivos da integração

| Arquivo | Responsabilidade |
|---|---|
| `public-cdn/js/integration.js` | Script público. Fonte versionada; publicado em `https://static.proxia.local/js/integration.js` (ver `public-cdn/README.md`) |
| `leads/pages/views.py` → `forms_webook` | Webhook `POST /api/internal/form_integrations/` — público, `csrf_exempt`; só enfileira o corpo e responde 200 |
| `leads/providers/tasks.py` → `process_website_lead` | Valida token, checa duplicidade, cria o `Context`, grava a mensagem e chama `distribution_orchestrator` |
| `leads/distributions/models.py` → `LandingPageDistribution` | Cadastro da LP: token, central/empresa e regras de distribuição |
| `leads/pages/templates/pages/distributions/landingpage_edit.html` | Tela com as instruções e o token para o cliente |

---

## Instalação no site do cliente

```html
<form class="proxia" method="POST">
  <input name="nome">  <input name="email">  <input name="telefone">
  <input type="hidden" name="proxia_token" value="<token da LP>">
  <button type="submit">Enviar</button>
</form>
<script async src="https://static.proxia.local/js/integration.js"></script>
```

A classe `proxia` pode estar na própria `<form>` ou em qualquer contêiner dela — no Elementor, basta colocá-la em **Avançado → Classes CSS** do widget de formulário (o Elementor aplica a classe na `<div>` do widget).

Campos reconhecidos pela task (atributo `name`). Maiúsculas/minúsculas são ignoradas e, se o nome tiver colchetes, vale o que está nos últimos colchetes — `form_fields[phone]` (Elementor) e `wpforms[fields][phone]` (WPForms) contam como `phone`:

| Dado | Nomes aceitos | Obrigatório |
|---|---|---|
| Token | qualquer nome contendo `proxia_token` ou `landingpage_token` | sim |
| Nome | `name`, `nome` | sim |
| Telefone | `phone`, `telefone`, `tel` | sim |
| E-mail | `email` | sim |
| Campanha | `campaign` (sobrescrita pelo nome da LP) | não |

Demais campos vão para o texto da primeira mensagem do lead (`nome: valor`).

---

## Fluxo principal

1. O visitante submete o `form.proxia`.
2. O script (listener de `submit` em `document`, fase de captura) serializa os campos como JSON de `[{name, value}]` — mesmo formato do `jQuery.serializeArray` usado pelo script antigo — e envia com `fetch` + `keepalive` (se falhar, `navigator.sendBeacon`, depois XHR). **Não** cancela nem reenvia o formulário: o envio nativo ou o JS do próprio site seguem normalmente.
3. `forms_webook` enfileira `process_website_lead(body)` e responde 200.
4. A task procura a `LandingPageDistribution` pelo token; se a LP tem empresa fixa, checa duplicidade por telefone (`find_active_duplicate_lead`) e, se houver, só registra a entrada no lead existente.
5. Cria o `Context` (`provider='site'`, `campaign` = nome da LP, `status='1'`), grava os campos numa `Message` e chama `distribution_orchestrator(context, None, form.pk)`.

---

## Decisões não óbvias

- **`fetch` com `keepalive` em vez de `$.post`**: o script antigo chamava `$.post` e, no mesmo instante, `form.submit()`; a navegação cancelava o POST e o lead se perdia. `keepalive` (e o beacon) é concluído pelo navegador mesmo após a troca de página. `fetch` vem antes do beacon porque bloqueadores de anúncio/rastreamento barram requisições do tipo beacon (`ping`) — foi o que impediu o primeiro teste em produção (02/10/2026, site em Elementor).
- **Sem jQuery**: o script antigo usava `jQuery(...)` na primeira linha (quebrava em sites sem jQuery) e recarregava o jQuery 1.12.4 por cima do jQuery do site, apagando plugins já carregados.
- **Não intercepta o submit**: o antigo fazia `preventDefault` + `submit()` nativo, o que também quebrava formulários enviados por AJAX pelo site.
- **Nomes com colchetes** (`_website_field_key` em `providers/tasks.py`): construtores como Elementor/WPForms prefixam os campos (`form_fields[...]`); sem isso nome/telefone/e-mail não eram achados e o lead era descartado em silêncio.
- **Deduplicação no cliente**: o mesmo payload não é reenviado em menos de 3 s (duplo clique).
- **Domínio próprio**: o script era servido por domínios `*.cloudfront.net` herdados que deixaram de existir — esses domínios não podem ser recriados. `static.proxia.local` evita depender de um endereço de CDN.

---

## Infra (`static.proxia.local`)

| Recurso | Detalhe |
|---|---|
| Bucket | `<proxia-static-bucket>` a provisionar, privado, **versionamento ligado**, acesso só via OAC da distribuição |
| CloudFront | `<cloudfront-distribution-id>` (`<distribution-domain>`), alias `static.proxia.local`, certificado wildcard ACM, HTTPS obrigatório, cache `CachingOptimized` (respeita o `Cache-Control` do objeto) |
| DNS | A/AAAA alias para a distribuição quando o domínio real for provisionado |

Publicação de uma nova versão: ver `public-cdn/README.md`.

---

## Limitações conhecidas

- O webhook responde 200 sempre; token inválido ou campo obrigatório vazio fazem a task descartar o lead **sem log**.
- O endpoint é público e o token fica no HTML do cliente — qualquer um com o token consegue enviar leads.
- Clientes com a tag antiga (`cloudfront.net`) precisam trocá-la manualmente.
