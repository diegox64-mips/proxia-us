# ADR-011: Timezone por equipe

Data: **29/nov/2026**  
Status: **Aceita e implementada**

## Decisão

- O sistema passa a usar `USE_TZ=True` e persiste timestamps como instantes conscientes de fuso.
- A configuração padrão é `America/New_York` (Eastern), aprovada como valor inicial.
- Cada `Company` escolhe seu próprio IANA timezone em **Admin → Company → Fuso horário da equipe**. A lista cobre os principais fusos dos EUA e territórios.
- `CompanyTimezoneMiddleware` ativa o timezone da equipe durante a requisição autenticada. Usuários sem equipe usam o timezone padrão da aplicação.
- A agenda central de distribuição mantém sua janela configurada por Central, mas avalia dias e horários locais separadamente para cada equipe atendida.
- Novos timestamps devem usar `django.utils.timezone.now()`. Datas de negócio usam `timezone.localdate()` ou `timezone.localtime()` no timezone ativo/equipe.

## Dados existentes

O banco PostgreSQL já usa colunas `timestamp with time zone`. A migration adiciona `Company.time_zone` com default `America/New_York`; ela não reescreve nem apaga timestamps existentes. Portanto, os instantes gravados permanecem intactos e passam a ser exibidos no timezone da equipe. Não há reset do volume de banco.

## Consequências

- Equipes em fusos diferentes veem agenda e regras diárias conforme seu próprio horário local, inclusive mudanças de daylight saving time providas pelo banco IANA.
- Código novo que usa `datetime.now()` ou compara uma data UTC com o dia local da equipe viola esta decisão.
- A conversão de timestamps antigos que representem parede-horária de Brasília, em vez de instantes corretos, requer uma decisão de dados específica; esta migration não presume nem altera isso.
