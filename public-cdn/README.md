# public-cdn

Arquivos públicos servidos em `https://static.proxia.local/` (bucket/CDN reais ainda pendentes de provisionamento; use placeholders até definir a infraestrutura). Não fazem parte da imagem Docker nem do `collectstatic` do Django.

| Arquivo | URL |
|---|---|
| `js/integration.js` | `https://static.proxia.local/js/integration.js` — script de integração de formulários de LP (`docs/integrations/landing-page-forms.md`) |

## Publicar

Quando o CDN real do PROXIA for provisionado, a URL deve permanecer estável nos sites dos clientes: **não renomeie nem mova** o arquivo. Ative versionamento no bucket para permitir rollback de uma publicação errada.

```bash
aws s3 cp public-cdn/js/integration.js s3://<proxia-static-bucket>/js/integration.js \
  --content-type "application/javascript; charset=utf-8" \
  --cache-control "public, max-age=300"

# opcional: invalidar para valer na hora (senão, até 5 min pelo max-age)
aws cloudfront create-invalidation --distribution-id <distribution-id> --paths /js/integration.js
```
