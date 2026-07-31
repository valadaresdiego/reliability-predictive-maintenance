# Cadastro de Ativos (`raw.asset_master`)

Sintético, estilo SAP S/4HANA — módulo PM (equipment master, `EQUI`). Uma linha por `unit_number` do C-MAPSS (train + test combinados, ~497 ativos).

| Coluna | Tipo | Descrição |
|---|---|---|
| `asset_id` | text | Chave primária, estilo `EQUNR` (ex. `EQ-000123`) |
| `cmapss_unit_number` | int | FK lógica para `raw.cmapss_cycles.unit_number` |
| `cmapss_dataset_split` | text | `'train'` ou `'test'` — de qual arquivo a unidade veio |
| `equipment_type` | text | Ver `reference_data/equipment_types.csv` |
| `manufacturer` | text | Fabricante fictício |
| `model` | text | Modelo fictício |
| `serial_number` | text | Número de série sintético |
| `plant_code` | text | FK para `reference_data/plants.csv` |
| `functional_location` | text | Localização funcional sintética (estilo `IFLOT`) |
| `cost_center` | text | Centro de custo sintético (estilo `KOSTL`) |
| `criticality` | text | `high` / `medium` / `low`, derivado de `equipment_type` + ruído |
| `install_date` | date | Data de instalação sintética, escalonada ao longo de ~3 anos |
| `status` | text | `active` / `decommissioned` |

## Regra de geração

`equipment_type` e `plant_code` sorteados a partir dos CSVs de referência (seed fixa). Escala cycle→calendário configurável em `rules_config.yaml` (padrão: 1 ciclo ≈ 1 dia), de forma que `install_date + max_cycle(unit)` dias corresponda à data de falha simulada em `maintenance_logs`/`maintenance_orders`.
