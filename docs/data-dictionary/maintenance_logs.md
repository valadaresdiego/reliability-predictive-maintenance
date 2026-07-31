# Logs de Manutenção (`raw.maintenance_logs`)

Sintético — a NASA C-MAPSS não possui registros de manutenção; este dataset é construído para permitir o cálculo de MTBF/MTTR na Fase 2, correlacionado com a degradação real de cada unidade.

| Coluna | Tipo | Descrição |
|---|---|---|
| `log_id` | text | Chave primária |
| `asset_id` | text | FK para `raw.asset_master.asset_id` |
| `cmapss_unit_number` | int | FK lógica para o C-MAPSS |
| `cmapss_cycle` | int | Ciclo em que o evento ocorreu |
| `event_timestamp` | timestamp | Data/hora do evento (derivada de `install_date` + escala cycle→dia) |
| `event_type` | text | `inspection` / `anomaly_detected` / `failure` / `repair` |
| `severity` | text | `low` / `medium` / `high` / `critical` |
| `description` | text | Texto livre sintético |

## Regra de geração

Por unidade de **train**: inspeções de rotina periódicas (independente da degradação); `anomaly_detected` quando `cycles_to_failure` cruza um limiar aleatório (20-40 ciclos antes do fim, sorteado por unidade); `failure` no `max_cycle`; `repair` alguns dias depois.

Por unidade de **test** (censurada): mesma lógica, **sem** log de `failure` — respeita o fato de que o RUL real (`raw.cmapss_rul`) ainda não chegou a zero na janela observada.

O evento `anomaly_detected` é o mesmo gatilho que cria a ordem **preditiva** em `raw.maintenance_orders` — vínculo causal explícito entre os dois datasets.
