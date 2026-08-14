# Airflow (Docker Compose)

Orquestra o pipeline via `LocalExecutor`. O metastore do Airflow roda em um
Postgres **próprio** neste compose — não usa o Supabase, que é reservado como
destino dos dados de negócio (`raw.*` e schemas do dbt).

## Setup

1. Copie `.env.example` para `.env` nesta pasta e preencha as credenciais do Supabase (mesmas do `.env` da raiz).
2. Baixe os arquivos do C-MAPSS em `../data/raw/cmapss/` (ver [../data/raw/cmapss/README.md](../data/raw/cmapss/README.md)) — a pasta `data/` é montada dentro dos containers.
3. `docker compose up -d --build`
4. Acesse `http://localhost:8080` (usuário/senha do `.env`, default `admin`/`admin`).

## DAGs

| DAG | O que faz |
|---|---|
| `ingest_cmapss` | Ingestão do C-MAPSS FD004 em `raw.cmapss_cycles`/`raw.cmapss_rul` + validação de contagens. |
| `generate_synthetic_data` | Gera e carrega os **6** datasets sintéticos (`asset_master`, `asset_lifecycle_runs`, `maintenance_logs`, `maintenance_orders`, `production`, `finance_costs`) + validação de integridade referencial. Depende logicamente do anterior (usa `max_cycle` por unit). |
| `run_dbt` | `dbt seed` + `dbt run`/`test` por camada (staging → intermediate → marts). Os testes singulares entram junto: `--select <camada>` já arrasta os testes que dependem dos modelos selecionados. |
| `phase1_master` | Encadeia os três acima (via `TriggerDagRunOperator`, aguardando conclusão) — ponto de entrada único e idempotente para reproduzir o pipeline do zero. |
| `train_rul_model` | Fase 3: treina os modelos de RUL sobre `mart_ml_features_cmapss`, registra no MLflow e falha se o melhor não superar o baseline. |
| `health_analytics` | Fase 3: avalia os detectores de anomalia (falha se nenhum couber no orçamento de falso alarme) e agrupa as assinaturas de modo de falha. |
| `score_fleet` | Fase 4: pontua a frota em operação, grava em `ml.asset_scores`, verifica que nenhum ativo ficou de fora e reconstrói `mart_asset_health`. |

Rode `phase1_master` manualmente pela UI (ou `airflow dags trigger phase1_master` dentro do container).
Os DAGs das Fases 3 e 4 consomem o mart de features publicado, então dependem de
`run_dbt` já ter rodado — por isso não entram no encadeamento do `phase1_master`.
A ordem completa é `run_dbt` → `train_rul_model` → `score_fleet`. Eles são
separados por **cadência**, não por dependência técnica: treinar é caro e só faz
sentido quando a camada de features muda; pontuar é barato e faz sentido a cada
leitura nova de sensor.

Nenhum dos dois grava em `docs/ml-results/`: `docs/` não é montado no container,
e o arquivo iria para um caminho descartado dando a impressão de estar
atualizado. Os artefatos versionados saem do fluxo de desenvolvimento
(`make train-rul`, `make detect-anomalies`, `make cluster-fault-modes`); o
registro de execução do orquestrador é o MLflow e o log da task.

## Confiabilidade das tasks

`dags/common.py` centraliza os `default_args`: `retries=2` com backoff
exponencial a partir de 5 min e `execution_timeout` de 45 min por task (2 h nos
triggers do `phase1_master`, que ficam bloqueados esperando um DAG inteiro).

Os 5 minutos de espera inicial não são arbitrários: o projeto Supabase no plano
gratuito pausa sozinho após dias de inatividade e a primeira conexão depois
disso dá timeout — exatamente o caso que uma retentativa resolve. Ver
[ADR 0004](../docs/adr/0004-supabase-session-pooler.md).

## Notas

- Conexão com o Supabase: use o pooler em modo **session** (porta 5432) ou a conexão direta — **não** o pooler em modo transaction (porta 6543), que pode quebrar `search_path`/estado de sessão usado pelo dbt.
- Credenciais chegam como variáveis de ambiente do container (consumidas por `engineering/common/db.py` e pelo `profiles.yml` do dbt). Os DAGs **não** usam Connections do Airflow — não há `BaseHook`/`get_connection` no código.
- `./dags`, `./plugins`, `./logs` são os volumes padrão do Airflow; `../engineering`, `../dbt` e `../data` são montados adicionalmente para os DAGs importarem o código Python e rodarem o dbt sem duplicação. Os seeds do dbt vivem em `../dbt/reliability_dbt/seeds/` e vêm junto no mount de `../dbt`.
- `PYTHONPATH=/opt/airflow` permite `import engineering.*` diretamente dentro dos DAGs.
