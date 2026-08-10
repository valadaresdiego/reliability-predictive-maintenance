# dbt — `reliability_dbt`

Transforma o schema `raw` (carregado pelos scripts em `engineering/`) em
`staging` → `intermediate` → `marts`.

## Setup local

1. `pip install -e ".[dev]"` (na raiz do repo) — instala `dbt-core` e `dbt-postgres` com versão pinada (ver [ADR 0003](../docs/adr/0003-dbt-version-pin.md)).
2. Preencha no `.env` da raiz: `SUPABASE_DB_HOST`, `SUPABASE_DB_PORT`, `SUPABASE_DB_USER`, `SUPABASE_DB_PASSWORD`, `SUPABASE_DB_NAME`, `DBT_PROFILES_DIR=./dbt/reliability_dbt/profiles`.
3. A partir da raiz, exporte as variáveis do `.env` no shell (ou use `direnv`/`dotenv run`) e rode os comandos de dentro de `dbt/reliability_dbt/`.

```
cd dbt/reliability_dbt
dbt seed              # carrega seeds/*.csv no schema seeds
dbt build             # staging -> intermediate -> marts + testes
dbt source freshness  # checa _ingested_at das 8 sources em raw
```

## Targets

| Target | Uso |
|---|---|
| `dev` (default) | Supabase. `sslmode: require`. |
| `ci` | Postgres efêmero do GitHub Actions. `sslmode: prefer` — é um container descartável na rede do runner. Usado como `dbt build --target ci`. |

## Camadas

- **staging** (`models/staging/`) — 1:1 com `raw.*`, renomeação/tipagem mínima, testes genéricos. A única lógica derivada é a surrogate key em `stg_cmapss__cycles`.
- **intermediate** (`models/intermediate/`) — joins e cálculos por linha (`downtime_hours`, `uptime_days`, `lost_volume`, `cycles_to_failure_estimate`). Referenciam **staging**, nunca marts.
- **marts** (`models/marts/`) — `dim_asset`, `fct_cmapss_cycle` e os três marts de confiabilidade (por ativo, por segmento e mensal), com os KPIs de MTBF/MTTR/disponibilidade/custo.

## Macros (`macros/`)

- `reliability_metrics.sql` — fonte única das 5 fórmulas de razão (`mtbf_days`, `mttr_hours`, `availability_pct`, `cost_per_downtime_hour`, `failure_rate_per_year`). Todas retornam `NULL` quando o denominador é zero: um ativo sem falha tem MTBF *indefinido*, não zero.
- `expected_failure_count.sql` — `n_historical_failures + (1 se train)`, regra usada por dois testes singulares.

## Contratos

Os três marts de confiabilidade têm `contract: enforced`. São a fronteira que a
Fase 4 (Power BI) e a Fase 5 (copiloto) consomem — uma coluna removida ou um
tipo alterado quebra o build aqui, em vez de quebrar um dashboard em silêncio.

## Testes singulares (`tests/singular/`)

| Teste | O que garante |
|---|---|
| `assert_no_negative_costs` | Nenhum custo negativo em `finance_costs`/`maintenance_orders`. |
| `assert_production_downtime_consistency` | `downtime_hours` entre 0 e 24 por dia. |
| `assert_breakdown_order_count_matches_lifecycle` | Ordens corretivas por ativo == falhas esperadas pelo ciclo de vida (camada staging). |
| `assert_asset_failure_count_matches_lifecycle` | Mesma regra, verificada na camada mart. |
| `assert_mtbf_mttr_availability_within_bounds` | MTBF/MTTR ≥ 0 e disponibilidade em [0, 100] nos 3 marts. |
| `assert_segment_totals_reconcile_to_asset_totals` | Somas brutas do mart por segmento == mart por ativo. |
| `assert_monthly_production_sums_to_daily` | Produção mensal por ativo == soma diária. |
| `assert_monthly_cost_sums_to_asset_total` | Custo mensal por ativo == `total_cost` do mart por ativo (guarda o left join que poderia descartar custo). |
| `assert_segment_grain_is_unique` | Grão `(equipment_type, plant_code, criticality)` sem duplicata. |
| `assert_monthly_grain_is_unique` | Grão `(asset_id, year_month)` sem duplicata. |

Escritos à mão em vez de `dbt_utils`: o projeto não instala pacotes dbt, para
manter a superfície de dependências mínima.

## Nota sobre a conexão

O adapter `postgres` do dbt não aceita uma connection string única — por isso a
conexão é decomposta em `SUPABASE_DB_*` no `.env`, além do `DATABASE_URL` usado
pelos scripts Python. Use o pooler em modo **session** (porta 5432) ou a conexão
direta; nunca o pooler em modo transaction (porta 6543). Ver
[ADR 0004](../docs/adr/0004-supabase-session-pooler.md).
