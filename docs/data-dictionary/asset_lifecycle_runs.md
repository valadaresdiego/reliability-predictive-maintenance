# Ciclos de Vida do Ativo (`raw.asset_lifecycle_runs`)

Sintético — não existe no C-MAPSS nem em nenhum ERP real. É a fonte única de verdade para os limites (datas/duração) de cada ciclo falha→reparo de um ativo, usada tanto pelos outros geradores sintéticos (`maintenance_logs.py`, `maintenance_orders.py`, `production.py`) quanto pelos marts de MTBF/MTTR na Fase 2.

Cada ativo tem `n_historical_failures + 1` linhas: `n_historical_failures` ciclos **históricos** sintéticos (falha→reparo completos, sem série de sensores associada) seguidos de exatamente **1 ciclo atual**, que é o único ancorado 1:1 nos dados reais do C-MAPSS.

| Coluna | Tipo | Descrição |
|---|---|---|
| `lifecycle_run_id` | text | Chave primária, estilo `RUN-0000001` |
| `asset_id` | text | FK para `raw.asset_master.asset_id` |
| `cmapss_unit_number` | int | FK lógica para o C-MAPSS |
| `lifecycle_seq` | int | Posição do ciclo na vida do ativo, 1..N+1 (sempre consecutivo, sem buracos) |
| `is_current_lifecycle` | boolean | `true` só na última linha (o ciclo ancorado no C-MAPSS); `false` nas anteriores |
| `run_start_date` | timestamp | Início do ciclo. Para o primeiro ciclo histórico, é igual a `asset_master.install_date`; para o ciclo atual, é igual a `asset_master.current_cycle_start_date` |
| `run_length_cycles` | int | Duração do ciclo em "ciclos" (mesma unidade do C-MAPSS `time_in_cycles`). Para o ciclo atual, é sempre `asset_master.cmapss_max_cycle` (real, do C-MAPSS); para ciclos históricos, sorteado em `historical_cycle_length_cycles_min/max` (120-400, calibrado pela distribuição real do FD004 train) |
| `anomaly_cycle` | int, nullable | Ciclo (relativo ao início do run) em que uma anomalia foi detectada. `NULL` só é possível no ciclo atual de ativos `test` cuja janela observada termina antes do limiar de anomalia implícito pelo RUL |
| `failure_cycle` | int, nullable | Ciclo em que o run terminou em falha. `NULL` só no ciclo atual de ativos `test` (censurado — ainda não falhou na janela observada) |
| `failure_date` | timestamp, nullable | Data/hora da falha. Mesma regra de nulidade de `failure_cycle` |
| `run_end_date` | timestamp, nullable | Data/hora de conclusão do reparo (`failure_date` + duração de downtime sorteada por criticidade). `NULL` junto com `failure_date`/`failure_cycle` |
| `is_censored` | boolean | `true` só no ciclo atual de ativos `test` (run ainda em andamento, sem falha observada) |
| `data_source` | text | `'synthetic_history'` (ciclos históricos, só existem no "SAP", sem telemetria) ou `'cmapss_anchored'` (o ciclo atual, com sensores reais em `raw.cmapss_cycles`) — **flag explícita de linhagem**, existe para deixar claro que o histórico multi-falha é puramente sintético e não deve ser confundido com dado de sensor real ao consumir a tabela |

## Regra de geração

`engineering/synthetic/generators/lifecycle.py` é o **único** módulo que decide os limites de cada ciclo (datas/duração) — os demais geradores sintéticos apenas consomem essa estrutura, nunca a re-sorteiam, porque a RNG (seed fixa) é compartilhada e mutável entre todos os geradores em sequência.

Por ativo: sorteia `n_historical_failures` a partir de `historical_failures_by_criticality` (`high`: 3-5, `medium`: 2-3, `low`: 1-2). Para cada ciclo histórico, sorteia duração (`historical_cycle_length_cycles_min/max`), duração de reparo (reaproveitando `downtime_hours_by_criticality`, mesma faixa usada pelas ordens corretivas) e um gap de comissionamento entre ciclos (`inter_cycle_gap_days_min/max`, 1-3 dias). `asset_master.install_date` é calculado **retroativamente**: `current_cycle_start_date` menos a soma de todos os ciclos históricos (duração operacional + reparo + gaps).

## Por que isso existe

Sem histórico multi-falha, cada ativo `train` do C-MAPSS só teria 1 falha registrada — MTBF/MTTR por ativo individual não seria uma média estatisticamente real (amostra de 1). Com o histórico sintético, todo ativo (train ou test) tem múltiplas falhas completas para calcular MTBF/MTTR de verdade, sem tocar nos dados de sensores do C-MAPSS — que continuam reservados, intocados, para a Fase 3 (predição de falha/RUL).
