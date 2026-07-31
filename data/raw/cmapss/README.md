# NASA C-MAPSS — FD004 (dados brutos)

Este projeto usa o subset **FD004** do NASA C-MAPSS (Turbofan Engine Degradation Simulation), o mais complexo dos 4 subsets: combina 6 condições operacionais e 2 modos de falha.

## Como obter os arquivos

Baixe (fora deste repositório — os arquivos **não são versionados**, ver `.gitignore`) e coloque nesta pasta:

- `train_FD004.txt`
- `test_FD004.txt`
- `RUL_FD004.txt`

**Opção A — Kaggle** (mais simples de automatizar):
```
kaggle datasets download -d behrad3d/nasa-cmaps -p data/raw/cmapss --unzip
```
(dataset "NASA Turbofan Jet Engine Data Set" / CMAPSSData)

**Opção B — NASA Prognostics Center of Excellence (PCoE)**: pacote "Turbofan Engine Degradation Simulation Data Set", disponível em data.nasa.gov.

## Formato

Arquivos texto, **sem header**, colunas separadas por espaços múltiplos (`sep=r"\s+"` no pandas), 26 colunas:

```
unit_number  time_in_cycles  op_setting_1  op_setting_2  op_setting_3  sensor_01 ... sensor_21
```

- `train_FD004.txt`: histórico completo run-to-failure, ~249 unidades.
- `test_FD004.txt`: histórico censurado (não chega até a falha), ~248 unidades.
- `RUL_FD004.txt`: uma coluna, uma linha por unidade de teste, **na mesma ordem** de `unit_number` em `test_FD004.txt` — é o RUL real restante no último ciclo observado.

## Verificação após o download

```
wc -l train_FD004.txt test_FD004.txt RUL_FD004.txt
```

O script de ingestão (`engineering/ingestion/cmapss/`) valida o número de colunas e falha explicitamente se os arquivos estiverem ausentes ou malformados — não segue silenciosamente sem os dados.

## Fixture de testes

Para testes unitários sem depender do download real, use a amostra pequena e versionada em [`../samples/cmapss_fd004_sample/`](../samples/cmapss_fd004_sample/) (mesmo formato, poucas unidades/ciclos).
