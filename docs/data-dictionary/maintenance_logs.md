# Logs de Manutenção (`raw.maintenance_logs`)

Sintético — a NASA C-MAPSS não possui registros de manutenção; este dataset é construído para permitir o cálculo de MTBF/MTTR na Fase 2. Cada ativo tem eventos para **todos** os seus ciclos de vida (históricos + o atual, ver `raw.asset_lifecycle_runs`), não só o ciclo mais recente.

| Coluna | Tipo | Descrição |
|---|---|---|
| `log_id` | text | Chave primária |
| `asset_id` | text | FK para `raw.asset_master.asset_id` |
| `cmapss_unit_number` | int | FK lógica para o C-MAPSS |
| `cmapss_cycle` | int, nullable | Ciclo real do C-MAPSS em que o evento ocorreu — **preenchido só quando `is_current_lifecycle=true`**. Eventos de ciclos históricos não têm série de sensores real associada, então este campo fica `NULL` neles |
| `lifecycle_seq` | int | Posição do ciclo na vida do ativo (1..N+1), mesma numeração de `raw.asset_lifecycle_runs.lifecycle_seq` |
| `is_current_lifecycle` | boolean | `true` só no ciclo ancorado no C-MAPSS (o mais recente); `false` nos ciclos históricos sintéticos |
| `cycle_in_lifecycle` | int | Ciclo relativo **dentro daquele ciclo de vida específico** (sempre preenchido, histórico ou atual — é o equivalente "local" de `cmapss_cycle`) |
| `event_timestamp` | timestamp | Data/hora do evento (derivada de `run_start_date` daquele ciclo + escala cycle→dia) |
| `event_type` | text | `inspection` / `anomaly_detected` / `failure` / `repair` |
| `severity` | text | `low` / `medium` / `high` / `critical` |
| `description` | text | Texto livre sintético |

## Regra de geração

Para **cada** ciclo de vida do ativo (histórico ou atual — tratados uniformemente por `_generate_run_events` em `engineering/synthetic/generators/maintenance_logs.py`): inspeções de rotina periódicas (independente da degradação); `anomaly_detected` quando o ciclo cruza um limiar aleatório (20-40 ciclos antes do fim, sorteado por ciclo); e, se aquele ciclo termina em falha (`has_failure=true`, sempre verdadeiro para ciclos históricos, e para o ciclo atual só quando `cmapss_dataset_split='train'`), `failure` no ciclo de falha e `repair` na conclusão do reparo.

Para o ciclo atual de unidades **test** (censurado): mesma lógica, **sem** log de `failure`/`repair` — respeita o fato de que o RUL real (`raw.cmapss_rul`) ainda não chegou a zero na janela observada. Os ciclos **históricos** desses mesmos ativos **têm** falha/reparo normalmente (todo ciclo histórico é, por definição, um ciclo falha→reparo completo).

O evento `anomaly_detected` de cada ciclo é o mesmo gatilho que cria a ordem **preditiva** correspondente em `raw.maintenance_orders` — vínculo causal explícito entre os dois datasets, preservado por ciclo (via `lifecycle_seq`).
