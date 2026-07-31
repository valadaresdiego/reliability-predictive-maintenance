# dbt — `reliability_dbt`

Projeto dbt da Fase 1: transforma o schema `raw` (carregado pelos scripts em `engineering/`) em `staging` → `intermediate` → `marts`.

## Setup local

1. `pip install -e ".[dev]"` (na raiz do repo) — instala `dbt-postgres`.
2. Preencha no `.env` da raiz: `SUPABASE_DB_HOST`, `SUPABASE_DB_PORT`, `SUPABASE_DB_USER`, `SUPABASE_DB_PASSWORD`, `SUPABASE_DB_NAME`, `DBT_PROFILES_DIR=./dbt/reliability_dbt/profiles`.
3. A partir da raiz, exporte as variáveis do `.env` no shell (ou use `direnv`/`dotenv run`) e rode os comandos de dentro de `dbt/reliability_dbt/`.

```
cd dbt/reliability_dbt
dbt seed    # carrega reference_data/*.csv no schema seeds
dbt build   # staging -> intermediate -> marts + testes
```

## Camadas

- **staging** (`models/staging/`) — 1:1 com `raw.*`, renomeação/tipagem mínima, testes genéricos.
- **intermediate** (`models/intermediate/`) — `int_cmapss__cycles_enriched`: junta ciclos + ativos + RUL.
- **marts** (`models/marts/`) — `dim_asset` e `fct_cmapss_cycle`, smoke test do pipeline completo. KPIs de confiabilidade (MTBF, MTTR, disponibilidade) ficam para a Fase 2.

## Testes singulares (`tests/singular/`)

- `assert_no_negative_costs` — nenhum custo negativo em `finance_costs`/`maintenance_orders`.
- `assert_one_breakdown_order_per_failed_unit` — toda unit train tem exatamente 1 ordem corretiva.
- `assert_production_downtime_consistency` — `downtime_hours` sempre entre 0 e 24 por dia.

## Nota sobre a conexão

O adapter `postgres` do dbt não aceita uma connection string única — por isso a conexão é decomposta em `SUPABASE_DB_*` no `.env`, além do `DATABASE_URL` usado pelos scripts Python. Use o pooler em modo **session** (porta 5432) ou a conexão direta — o pooler em modo transaction (porta 6543) pode quebrar `search_path`/estado de sessão.
