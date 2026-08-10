# Produção (`raw.production`)

Sintético — série diária de produção por ativo, usada na Fase 2 para calcular o impacto financeiro de paradas.

| Coluna | Tipo | Descrição |
|---|---|---|
| `production_id` | text | Chave primária |
| `plant_code` | text | FK para `dbt/reliability_dbt/seeds/plants.csv` |
| `asset_id` | text | FK para `raw.asset_master.asset_id` |
| `production_date` | date | Data de referência |
| `planned_volume` | numeric | Volume planejado (baseline + ruído + sazonalidade leve) |
| `produced_volume` | numeric | Volume real — reduzido proporcionalmente ao downtime de ordens no dia |
| `uom` | text | Unidade de medida (ex. `bbl`, `m3`) |
| `downtime_hours` | numeric | Horas de parada no dia, somadas de `raw.maintenance_orders` |
| `cmapss_unit_number` | int | FK lógica para o C-MAPSS |

Chave natural: (`asset_id`, `production_date`).

## Regra de geração

Baseline diário por ativo com ruído gaussiano leve e sazonalidade; nos dias cobertos por `actual_start`–`actual_end` de qualquer ordem daquele ativo (`raw.maintenance_orders`), `produced_volume` cai proporcionalmente a `downtime_hours` (podendo zerar se a ordem cobrir o dia inteiro).
