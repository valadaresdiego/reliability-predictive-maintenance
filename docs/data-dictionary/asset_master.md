# Cadastro de Ativos (`raw.asset_master`)

Sintético, estilo SAP S/4HANA — módulo PM (equipment master, `EQUI`). Uma linha por `unit_number` do C-MAPSS (train + test combinados, ~497 ativos).

| Coluna | Tipo | Descrição |
|---|---|---|
| `asset_id` | text | Chave primária, estilo `EQUNR` (ex. `EQ-TRN-0001`/`EQ-TST-0001`) |
| `cmapss_unit_number` | int | FK lógica para `raw.cmapss_cycles.unit_number` |
| `cmapss_dataset_split` | text | `'train'` ou `'test'` — de qual arquivo a unidade veio. Metadado de linhagem; a Fase 2 trata train+test como população única, a separação volta a importar só na Fase 3 (ML) |
| `cmapss_max_cycle` | int | Ciclo de falha real (train) ou último ciclo observado (test) do C-MAPSS |
| `equipment_type` | text | Ver `dbt/reliability_dbt/seeds/equipment_types.csv` |
| `manufacturer` | text | Fabricante fictício |
| `model` | text | Modelo fictício |
| `serial_number` | text | Número de série sintético |
| `plant_code` | text | FK para `dbt/reliability_dbt/seeds/plants.csv` |
| `functional_location` | text | Localização funcional sintética (estilo `IFLOT`) |
| `cost_center` | text | Centro de custo sintético (estilo `KOSTL`) |
| `criticality` | text | `high` / `medium` / `low`, derivado de `equipment_type` + ruído |
| `current_cycle_start_date` | date | Início do **ciclo atual** — o ciclo ancorado 1:1 nos dados reais do C-MAPSS (train termina na falha real; test ainda em andamento/censurado). Escalonado ao longo de ~3 anos |
| `install_date` | date | Início real da **vida do ativo**, calculado retroativamente a partir de `current_cycle_start_date` menos a soma de todos os ciclos históricos (ver `raw.asset_lifecycle_runs`). Sempre anterior a `current_cycle_start_date` |
| `n_historical_failures` | int | Nº de ciclos de falha-reparo **anteriores** ao ciclo atual, sorteado por `criticality` (ver `rules_config.yaml: historical_failures_by_criticality`) — é o que dá a MTBF/MTTR por ativo uma amostra estatisticamente real na Fase 2 |
| `status` | text | `active` / `decommissioned` |

## Regra de geração

`equipment_type` e `plant_code` sorteados a partir dos CSVs de referência (seed fixa). `current_cycle_start_date` é escalonado pela janela `current_cycle_start_date_start`/`current_cycle_start_span_days` de `rules_config.yaml`. `install_date` e `n_historical_failures` vêm de `engineering/synthetic/generators/lifecycle.py` (ver `raw.asset_lifecycle_runs`) — só depois de gerada a estrutura completa de ciclos de vida é que esses dois campos são calculados e mesclados de volta em `asset_master`.
