# Ordens de Serviço de Manutenção (`raw.maintenance_orders`)

Sintético, estilo SAP S/4HANA — módulo PM (`AUFK`: ordem de manutenção). Cobre **todos** os ciclos de vida do ativo (históricos + o atual, ver `raw.asset_lifecycle_runs`), não só o mais recente.

| Coluna | Tipo | Descrição |
|---|---|---|
| `order_id` | text | Chave primária, estilo `AUFNR` (ex. `40001234`) |
| `order_type` | text | `corrective` / `preventive` / `predictive` — ver `dbt/reliability_dbt/seeds/order_types.csv` |
| `asset_id` | text | FK para `raw.asset_master.asset_id` |
| `functional_location` | text | Copiado do ativo no momento da abertura |
| `description` | text | Texto curto sintético (estilo `KTEXT`) |
| `status` | text | `CRTD` / `REL` / `TECO` / `CLSD` |
| `priority` | text | `low` / `medium` / `high` / `emergency` |
| `breakdown_indicator` | boolean | `true` para ordens corretivas de quebra |
| `created_date` | date | Data de abertura |
| `planned_start` / `planned_end` | date | Janela planejada |
| `actual_start` / `actual_end` | timestamp | Janela real (usada para calcular downtime em `production` e MTTR na Fase 2) |
| `cost_center` | text | Copiado do ativo |
| `total_cost` | numeric | Soma das linhas em `raw.finance_costs` para este `order_id` |
| `currency` | text | `BRL` |
| `cmapss_unit_number` | int | FK lógica para o C-MAPSS |
| `cmapss_cycle_reference` | int, nullable | Ciclo real do C-MAPSS que originou a ordem — **preenchido só quando `is_current_lifecycle=true`**; ordens de ciclos históricos não têm referência de telemetria real, ficam `NULL` |
| `lifecycle_seq` | int | Posição do ciclo na vida do ativo (1..N+1), mesma numeração de `raw.asset_lifecycle_runs.lifecycle_seq` |
| `is_current_lifecycle` | boolean | `true` só no ciclo ancorado no C-MAPSS; `false` nos ciclos históricos sintéticos |

## Regra de geração

Para **cada** ciclo de vida do ativo (histórico ou atual — `_generate_run_orders` em `engineering/synthetic/generators/maintenance_orders.py`):

- **Preventiva**: intervalo fixo dentro daquele ciclo, independente da degradação (ex. a cada 45-60 ciclos), sempre concluída (`TECO`/`CLSD`), custo baixo.
- **Preditiva**: disparada pelo mesmo evento `anomaly_detected` de `raw.maintenance_logs` daquele ciclo (mesmo `lifecycle_seq`).
- **Corretiva/breakdown**: criada sempre que aquele ciclo termina em falha (`has_failure=true`) — todo ciclo **histórico** termina em falha por definição; o ciclo **atual** só termina em falha quando `cmapss_dataset_split='train'`. Downtime (`actual_end - actual_start`) sorteado por criticidade do ativo (8-72h). Resultado: cada ativo tem `n_historical_failures + (1 se train, 0 se test)` ordens corretivas no total — nenhum ativo fica com apenas 1 falha, o que dá a MTBF/MTTR por ativo uma base estatística real na Fase 2.
