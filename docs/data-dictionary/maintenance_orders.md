# Ordens de Serviço de Manutenção (`raw.maintenance_orders`)

Sintético, estilo SAP S/4HANA — módulo PM (`AUFK`: ordem de manutenção).

| Coluna | Tipo | Descrição |
|---|---|---|
| `order_id` | text | Chave primária, estilo `AUFNR` (ex. `40001234`) |
| `order_type` | text | `corrective` / `preventive` / `predictive` — ver `reference_data/order_types.csv` |
| `asset_id` | text | FK para `raw.asset_master.asset_id` |
| `functional_location` | text | Copiado do ativo no momento da abertura |
| `description` | text | Texto curto sintético (estilo `KTEXT`) |
| `status` | text | `CRTD` / `REL` / `TECO` / `CLSD` |
| `priority` | text | `low` / `medium` / `high` / `emergency` |
| `breakdown_indicator` | boolean | `true` para ordens corretivas de quebra |
| `created_date` | date | Data de abertura |
| `planned_start` / `planned_end` | date | Janela planejada |
| `actual_start` / `actual_end` | timestamp | Janela real (usada para calcular downtime em `production`) |
| `cost_center` | text | Copiado do ativo |
| `total_cost` | numeric | Soma das linhas em `raw.finance_costs` para este `order_id` |
| `currency` | text | `BRL` |
| `cmapss_unit_number` | int | FK lógica para o C-MAPSS |
| `cmapss_cycle_reference` | int | Ciclo que originou a ordem |

## Regra de geração

- **Preventiva**: intervalo fixo independente da degradação (ex. a cada 45-60 ciclos), sempre concluída (`TECO`/`CLSD`), custo baixo.
- **Preditiva**: disparada pelo mesmo evento `anomaly_detected` de `raw.maintenance_logs` (mesmo ciclo de referência).
- **Corretiva/breakdown**: sempre criada no `max_cycle` de cada unidade de **train** (reflete o run-to-failure real do C-MAPSS); downtime (`actual_end - actual_start`) sorteado por criticidade do ativo (8-72h). **Nenhuma** ordem corretiva é gerada para unidades de **test** — ainda não falharam na janela observada, preservando coerência com o RUL real.
