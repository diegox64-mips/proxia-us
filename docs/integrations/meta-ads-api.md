# Facebook / Meta Ads API — Documentação de Integração

Última revisão: **junho/2026** — API versão **v25.0**

## Guardrails de anúncios imobiliários (29/nov/2026)

Campanhas criadas pelo PROXIA recebem `special_ad_categories=["HOUSING"]` no backend, independentemente do conteúdo enviado pelo formulário. O editor de público não oferece idade, interesses, comportamentos ou eventos de vida; o backend ignora esses valores mesmo se enviados manualmente e restringe locais a cidades/regiões. Campanhas existentes sem categoria Housing não podem ter o conjunto de anúncios alterado pelo editor; a categoria deve ser corrigida no Meta primeiro. Lead forms usam locale e textos em inglês.

Essa proteção implementa controles técnicos para reduzir segmentação discriminatória. O anunciante ainda é responsável por classificar corretamente o anúncio e revisar as regras atuais da Meta e Fair Housing antes de publicar.

---

## Arquivos da integração

| Arquivo | Responsabilidade |
|---|---|
| `leads/clients/facebookads_helper.py` | `FacebookAdsAPI` — criação de campanhas, adsets, criativos, formulários Lead Gen |
| `leads/pages/views.py` | Orquestra o formulário web e envia o targeting escolhido para criação/edição do Ad Set |
| `leads/pages/templates/pages/marketing/ads/facebook_campaign_details.html` | Formulário de targeting, incluindo a escolha de Advantage+ Audience |
| `leads/clients/facebook_capi_helper.py` | `FacebookCAPI` — envio de eventos para a Conversions API (CAPI) |
| `leads/precadastro/tasks.py` | Task Celery `send_meta_lead_event_task` — usa o SDK `facebook_business` para CAPI |
| `leads/precadastro/views.py` | Chama `FacebookCAPI.send_event()` diretamente no request (modo produção) |
| `leads/providers/tasks.py` | `process_fb_ads_leads` — recebe webhook do Lead Ads e busca dados do lead |
| `leads/providers/management/commands/fbads_provider.py` | Versão legacy da task acima, baseada em Redis (fila `proxia.facebookads.input`) |

## Caminho de acesso à criação de criativos no CRM

Não existe uma rota ou tela chamada literalmente **Creative Studio** no PROXIA. Esse nome descreve, na prática, o formulário/modal de criação ou edição do anúncio dentro da tela de detalhes da campanha Meta.

Fluxo normal, sem `?mock=1`:

1. O usuário autenticado abre **Configurações → Canais de Entrada → Facebook** (`/settings/entrance`) e clica em **Entrar com o Facebook**.
2. O callback OAuth salva um `FacebookProvider` com o token da Meta. Em seguida a tela lista as páginas disponíveis; o usuário seleciona uma página e clica em **Adicionar**, gravando `page_id`, `page_token` e `page_name` e inscrevendo a página no webhook `leadgen`.
3. Para operadores, a empresa precisa ter `can_use_facebook` habilitado; sem essa permissão, `/settings/entrance` redireciona para `/settings/import/`.
4. O usuário abre **Anúncios** (`/marketing/ads/`) no menu lateral. Na navegação do PROXIA, o item é voltado a `clientes` e `operadores`; ele não aparece para `centrais`, `vendas`, `credito`, `contrato` ou `recepcionistas`. Se não houver `FacebookProvider` compatível com o papel, o backend redireciona para `/settings/entrance`.
5. Em **Facebook Marketing**, o usuário seleciona **Visualizar** em um Business Manager existente ou cadastra um novo gerenciador.
6. Na tela do Business Manager (`/marketing/ads/<bm_id>/`), ele seleciona uma conta de anúncios ativa e abre uma campanha existente em **Visualizar Campanha** ou cria uma campanha em **Cadastrar Campanha**.
7. Na tela de detalhes (`/marketing/ads/<bm_id>/campaign/<campaign_id>/`), o botão **Criar anúncio** aparece quando a campanha ainda não tem anúncio; quando já existe, **Editar** abre o mesmo modal `#newAd`.
8. Esse modal é a área de criação do criativo e segmentação: título, descrição, imagem, página do Facebook, Instagram opcional, idade, localização, interesses, comportamentos, acontecimentos e Advantage+ Audience. Ao salvar, o backend cria/atualiza o adset, envia a imagem, cria/reutiliza o formulário Lead Gen, cria o Ad Creative e vincula o anúncio.

O parâmetro `?mock=1` é apenas um desvio de teste controlado pela feature flag `marketing_mock`; ele não faz parte do fluxo de produção.

### Constante de versão

A versão da API está centralizada em **`leads/clients/facebookads_helper.py`**:

```python
FB_GRAPH_VERSION = "v25.0"
```

Para atualizar a versão em todos os endpoints, basta alterar essa linha. Todos os outros arquivos importam essa constante.

---

## Ciclo de versões do Graph API / Marketing API

A Meta lança uma nova versão a cada ~6 meses e depreca versões com ~2 anos de antecedência.

| Versão | Lançamento | Expiração |
|---|---|---|
| v25.0 | fev/2026 | a definir |
| v24.0 | out/2025 | a definir |
| v23.0 | abr/2025 | a definir |
| v22.0 | jan/2025 | a definir |
| v21.0 | ago/2024 | a definir |
| v20.0 | — | set/2026 |
| v19.0 | — | mai/2026 ✗ |

Fonte: https://developers.facebook.com/docs/graph-api/changelog/versions/

**Recomendação:** atualizar `FB_GRAPH_VERSION` a cada nova versão lançada. Versões v19 e anteriores não são mais aceitas.

---

## Breaking changes aplicadas (histórico)

### v25.0 — fevereiro/2026
- **Advantage+ Shopping/App Campaigns (ASC/AAC):** criação e edição via API proibidas a partir de v25.0. Em setembro/2026 todas as campanhas ASC/AAC serão pausadas automaticamente.
- **Parâmetro `metadata=1`:** depreciado em v25, removido em maio/2026.
- **mTLS webhooks:** Meta migrou de DigiCert para CA própria em mar/2026. Se o app usar mTLS para receber webhooks, o certificado `meta-outbound-api-ca-2025-12.pem` precisa estar no trust store.

### v22.0 — janeiro/2025 ✅ corrigido
- **`standard_enhancements` bundle removido.** O bloco `degrees_of_freedom_spec.creative_features_spec.standard_enhancements` deixou de ser aceito. Substituído por features individuais (ver seção Criativos abaixo).

### Fora de ciclo — março/2025 ✅ corrigido
- **`exclusions` com `work_positions`, `interests`, `behaviors`:** exclusões de targeting detalhado foram removidas da API. O campo `exclusions` dentro de `targeting` não aceita mais `work_positions`. Para excluir públicos, usar `excluded_custom_audiences`.

### Fora de ciclo — janeiro/2026
- **Interesses de targeting detalhado (`flexible_spec`):** campanhas usando IDs de interesse criados antes de out/2025 pararam de rodar em jan/2026. Os IDs foram consolidados em grupos mais amplos. **Ação necessária:** revisar os IDs de `interests`, `behaviors` e `life_events` armazenados no banco e substituir pelos novos IDs consolidados.

---

## Criativos (Ad Creatives)

### `degrees_of_freedom_spec` — estrutura atual (v22.0+)

O bundle `standard_enhancements` foi removido. Cada feature Advantage+ Creative deve ser habilitada individualmente:

```python
# CORRETO (v22.0+)
"degrees_of_freedom_spec": {
    "creative_features_spec": {
        "image_touchups":    {"enroll_status": "OPT_IN"},  # Retoques visuais
        "image_template":    {"enroll_status": "OPT_IN"},  # Sobreposições
        "text_optimizations":{"enroll_status": "OPT_IN"},  # Melhorias de texto
        "inline_comment":    {"enroll_status": "OPT_IN"},  # Comentários relevantes
    }
}
```

```python
# ERRADO — depreciado desde v22.0 (jan/2025)
"degrees_of_freedom_spec": {
    "creative_features_spec": {
        "standard_enhancements": {"enroll_status": "OPT_IN"}  # ← NÃO USAR
    }
}
```

Features disponíveis por tipo de anúncio:

| Feature | Tipo | Descrição |
|---|---|---|
| `image_touchups` | imagem | Retoques visuais automáticos |
| `image_template` | imagem | Adiciona sobreposições/overlays |
| `text_optimizations` | imagem e vídeo | Melhora textos automaticamente |
| `inline_comment` | imagem e vídeo | Exibe comentários relevantes |
| `video_auto_crop` | vídeo | Recorte automático do vídeo |
| `enhance_cta` | imagem e vídeo | Aprimora o call-to-action |
| `image_brightness_and_contrast` | imagem | Ajuste de brilho/contraste |

---

## Campanhas

### `special_ad_categories`

Campo **obrigatório** na criação de campanhas. Deve ser um **array JSON**, nunca uma string.

```python
# CORRETO — sem categoria especial
"special_ad_categories": []

# CORRETO — imóveis (obrigatório para campanhas de habitação no Brasil)
"special_ad_categories": ["HOUSING"]

# ERRADO — string Python (causa erro 400)
"special_ad_categories": "['NONE']"  # ← NÃO USAR
```

Para o mercado imobiliário brasileiro, o formulário atual declara `["HOUSING"]`; essa decisão afeta as opções de targeting disponíveis e deve permanecer alinhada à classificação efetiva da campanha.

O backend aceita o valor JSON enviado pelo formulário e usa `[]` quando recebe uma categoria inválida. Não usar strings Python como `['NONE']`, porque elas não são JSON válido e podem ser descartadas silenciosamente.

### Advantage+ Campaigns (ASC/AAC)

A partir de v24.0 (out/2025) não é mais possível criar campanhas ASC/AAC via API legada. O novo fluxo usa uma estrutura unificada com três "automation levers":
1. **Budget:** `daily_budget` com `campaign_budget_optimization = true` ao nível da campanha
2. **Audience:** `targeting_optimization = "expansion_all"`
3. **Placement:** `automated_placements = true`

---

## Targeting (Adsets)

### Advantage+ Audience (`targeting_automation`)

A criação e a edição de conjuntos de anúncios enviam explicitamente a sinalização do Advantage+ Audience dentro de `targeting`:

```json
"targeting_automation": {
  "advantage_audience": 1
}
```

A opção `1` permite a expansão automática do público pela Meta; `0` mantém o público manualmente definido. A tela `facebook_campaign_details.html` permite escolher o valor, com `1` como padrão, e `marketing_ads_campaign` valida o valor antes de chamar `FacebookAdsAPI.create_adsets()` ou `update_adsets()`.

Esse campo é diferente de `targeting_optimization`, que controla a expansão do direcionamento detalhado (interesses e comportamentos). Não enviar `targeting_optimization` automaticamente é intencional: ele possui semântica e compatibilidade próprias.

Desde a versão v23.0, a Meta pode exigir `advantage_audience` explicitamente quando o conjunto usa configuração não padrão de idade, público ou direcionamento detalhado. O erro de “público Advantage” ocorre no endpoint de Ad Sets, não no endpoint inicial de campanhas.

### `flexible_spec`

O campo `flexible_spec` ainda é válido, mas os **IDs de interesse/comportamento** precisam estar atualizados. Desde jan/2026, IDs antigos não entregam anúncios.

```python
# Estrutura válida — mas os IDs precisam ser os novos consolidados
"flexible_spec": [
    {
        "interests":   [{"id": "...", "name": "..."}],
        "life_events": [{"id": "...", "name": "..."}],
        "behaviors":   [{"id": "...", "name": "..."}],
    }
]
```

Para buscar IDs válidos, usar `GET /search?type=adinterest&q=<termo>&access_token=<token>`.

### Exclusões de targeting

O campo `exclusions` com `work_positions`, `interests` ou `behaviors` foi removido. Para excluir públicos:

```python
# CORRETO — usar custom audiences
"excluded_custom_audiences": [{"id": "<audience_id>"}]

# ERRADO — removido em mar/2025
"exclusions": {
    "work_positions": [{"id": "118568778192364"}]  # ← NÃO USAR
}
```

---

## Conversions API (CAPI)

### Endpoint atual

```
POST https://graph.facebook.com/v25.0/<PIXEL_ID>/events
```

### Payload recomendado

```python
{
    "data": [{
        "event_name": "Lead",
        "event_time": int(time.time()),
        "event_id": "precadastro_123",          # Para deduplicação com o Pixel browser
        "event_source_url": "https://...",       # URL onde o evento ocorreu — melhora match rate
        "action_source": "website",
        "user_data": {
            # Dados hasheados com SHA-256 (lowercase + strip antes de hashing)
            "em": ["<hash do email>"],
            "ph": ["<hash do telefone com DDI>"],  # Ex: "5511999999999"
            "fn": ["<hash do primeiro nome>"],
            "ln": ["<hash do sobrenome>"],
            "zp": ["<hash do CEP>"],
            "ct": ["<hash da cidade>"],
            "st": ["<hash da UF em minúsculo>"],
            # Não hasheados — enviados direto
            "fbp": "_fbp cookie do browser do usuário",
            "fbc": "_fbc cookie (click ID) do usuário",
            "client_ip_address": "IP do usuário",
            "client_user_agent": "User-Agent do browser do usuário",
        }
    }],
    "access_token": "<CAPI_TOKEN>"
}
```

### Event Match Quality Score

A Meta atribui um score de 0–10 para cada evento. Campos que mais impactam o score:

| Campo | Impacto |
|---|---|
| `em` (email hasheado) | Alto |
| `ph` (telefone hasheado) | Alto |
| `fbp` + `fbc` (cookies) | Alto |
| `client_ip_address` | Médio |
| `client_user_agent` | Médio |
| `fn` + `ln` | Médio |
| `event_source_url` | Médio |
| `zp`, `ct`, `st` | Baixo-Médio |

### Deduplicação

Para evitar contagem dupla entre o Pixel do browser e a CAPI:
- Pixel: `fbq('track', 'Lead', {}, {eventID: 'precadastro_123'})`
- CAPI: `"event_id": "precadastro_123"` — **mesmo valor**

O campo `fbp` e `fbc` também ajudam o Meta a deduplicar automaticamente.

### Credenciais da task `send_meta_lead_event_task`

`META_PIXEL_ID`, `META_CAPI_TOKEN` e `META_TEST_EVENT_CODE` vêm do ambiente e são lidas em `PrecadastroConfig.ready()` (`leads/precadastro/apps.py`), ficando como atributos do **AppConfig**, não de `django.conf.settings`. A task acessa por `apps.get_app_config('precadastro')` (helper `_capi_config()`), igual a `precadastro/views.py`. Antes lia `settings.META_PIXEL_ID`, que não existe, e levantava `AttributeError`: o evento CAPI do pré-cadastro nunca chegava à Meta. Sem as variáveis, a task registra um aviso e encerra sem erro.

### Modo teste

Para testar sem afetar os dados de produção, usar `test_event_code`:
```python
{
    ...,
    "test_event_code": "TEST12345"  # Obtido em Gerenciador de Eventos → Testar Eventos
}
```

---

## Lead Ads (Webhook + Retrieve)

### Fluxo

1. Meta envia webhook para o endpoint configurado no app
2. O payload contém `leadgen_id`, `page_id` e `form_id`
3. O sistema busca os dados do lead:

```
GET https://graph.facebook.com/v25.0/<LEADGEN_ID>
    ?fields=id,adset_id,campaign_name,campaign_id,field_data
    &access_token=<PAGE_TOKEN>
```

4. `field_data` retorna array com `name` e `values[0]` para cada campo do formulário

### Falhas e reprocessamento (`process_fb_ads_leads`)

A task é declarada com `autoretry_for=(Exception,)`, no máximo 5 tentativas com intervalo de 15 min.

- **Falha antes de gravar o lead** (Meta fora do ar, timeout de 15 s, token inválido, status diferente de 200): o Context ainda não foi persistido e a exceção é **relançada**, para o Celery reenfileirar. Cada tentativa é logada como `[tentativa N]`. Antes, o `except` engolia o erro: a task terminava "com sucesso" e o lead era descartado sem nova tentativa.
- **Falha depois de gravar o lead** (distribuição, webhook): o lead **é mantido** (fica no bolsão, se a distribuição não concluiu) e a task **não** é reenfileirada, o que recriaria o lead e repetiria distribuição e webhook. O erro é logado com stack trace.
- Page desconhecida ou inativa continua sendo descartada sem erro.

### Reentrada e duplicidade por contato

Lead Ads é uma exceção ao filtro de duplicidade configurado em cada Central. O webhook Celery, o consumidor Redis legado e as importações CSV Facebook criam um novo `Context` em cada entrega, inclusive quando o mesmo `leadgen_id` ou contato já foi recebido. Cada novo Context pode disparar uma nova distribuição, notificação e integrações externas.

Isso também significa que um retry/redelivery poderá duplicar registros: não há garantia exactly-once para o ID Meta. A deduplicação Pixel/CAPI por `event_id` descrita acima não muda; é independente da criação de Context no CRM. O cadastro manual marcado com provider Facebook não é uma integração Lead Ads e continua sujeito ao filtro da Central.

### Mapeamento de campos do formulário

Os nomes dos campos variam conforme configuração do formulário. Campos conhecidos:

| `field.name` | Dado |
|---|---|
| `full_name`, `first_name`, `nome_completo` | Nome |
| `email`, `e-mail` | Email |
| `phone_number`, `telefone` | Telefone |

### Verificação de assinatura do webhook

A Meta assina cada notificação com `X-Hub-Signature-256`. Validar antes de processar:

```python
import hmac, hashlib

def verify_signature(payload_body: bytes, signature_header: str, app_secret: str) -> bool:
    expected = "sha256=" + hmac.new(
        app_secret.encode(), payload_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)
```

> **Atenção:** o código atual em `pages/views.py` não valida a assinatura do webhook. Considerar adicionar essa validação.

---

## Checklist para próxima atualização de versão

Ao lançar uma nova versão do Graph API:

- [ ] Atualizar `FB_GRAPH_VERSION` em `clients/facebookads_helper.py`
- [ ] Verificar o changelog em https://developers.facebook.com/docs/graph-api/changelog/
- [ ] Verificar out-of-cycle changes em https://developers.facebook.com/docs/marketing-api/out-of-cycle-changes/
- [ ] Testar `create_campaign`, `create_adsets`, `create_adcreative` com a nova versão
- [ ] Verificar se novos campos CAPI foram adicionados ou tornados obrigatórios
- [ ] Revisar IDs de targeting em `flexible_spec` no banco de dados
- [ ] Atualizar este documento com as mudanças encontradas

---

## Referências

- [Graph API Changelog](https://developers.facebook.com/docs/graph-api/changelog/)
- [Graph API Versions](https://developers.facebook.com/docs/graph-api/changelog/versions/)
- [Marketing API Out-of-Cycle Changes 2025](https://developers.facebook.com/docs/marketing-api/out-of-cycle-changes/occ-2025/)
- [Conversions API — Documentação](https://developers.facebook.com/docs/marketing-api/conversions-api/)
- [Conversions API — Payload Specification](https://developers.facebook.com/docs/marketing-api/conversions-api/payload-specification/)
- [Lead Ads — Retrieving Leads](https://developers.facebook.com/docs/marketing-api/guides/lead-ads/retrieving/)
- [Advantage+ Creative — Get Started](https://developers.facebook.com/docs/marketing-api/creative/advantage-creative/get-started/)
- [v22.0 — Advantage+ Creative Enhancements](https://developers.facebook.com/blog/post/2025/01/17/marketing-api-v22-impacts-to-advantage-plus-creative-enhancements/)
- [v25.0 — Lançamento](https://developers.facebook.com/blog/post/2026/02/18/introducing-graph-api-v25-and-marketing-api-v25/)
