# C-MAPSS (NASA Turbofan Degradation, FD004)

Fonte: NASA Prognostics Center of Excellence — subset FD004 (o mais complexo do C-MAPSS: 6 condições operacionais + 2 modos de falha combinados). Ver instruções de download em [../../data/raw/cmapss/README.md](../../data/raw/cmapss/README.md).

## `raw.cmapss_cycles`

Uma linha por (unidade, ciclo). `train_FD004.txt` é run-to-failure completo (~249 units); `test_FD004.txt` é censurado (~248 units, não chega até a falha).

| Coluna | Tipo | Descrição |
|---|---|---|
| `unit_number` | int | Identificador da unidade (motor turbofan simulando um ativo industrial) |
| `time_in_cycles` | int | Ciclo operacional (proxy de tempo/uso) |
| `op_setting_1..3` | float | Condições operacionais |
| `sensor_01..21` | float | Leituras de sensores de degradação |
| `dataset_split` | text | `'train'` ou `'test'` |
| `source_file_name` | text | Nome do arquivo de origem |

Chave natural: (`unit_number`, `dataset_split`, `time_in_cycles`).

## `raw.cmapss_rul`

Uma linha por unidade de **teste**, na mesma ordem de `unit_number` do `test_FD004.txt` — é o RUL restante no último ciclo registrado (dado real, não estimado).

| Coluna | Tipo | Descrição |
|---|---|---|
| `unit_number` | int | Identificador da unidade |
| `rul` | int | Ciclos restantes até a falha real, a partir do último ciclo observado |
| `dataset_split` | text | Sempre `'test'` |

## Uso na Fase 1

`unit_number` é a chave de correlação com todos os datasets sintéticos (`cmapss_unit_number` em `asset_master`, `maintenance_logs`, `maintenance_orders`, `production`). Para units de train, `max_cycle` = ciclo de falha real; para units de test, o RUL de `cmapss_rul` define até onde a "vida restante" é conhecida.
