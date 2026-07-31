# Airflow (Docker Compose) — Fase 1

Orquestra a Fase 1 (Engenharia de Dados) via `LocalExecutor`. O metastore do Airflow roda em um Postgres **próprio** neste compose — não usa o Supabase, que é reservado como destino dos dados de negócio (`raw.*` e schemas do dbt).

## Setup

1. Copie `.env.example` para `.env` nesta pasta e preencha as credenciais do Supabase (mesmas do `.env` da raiz).
2. Baixe os arquivos do C-MAPSS em `../data/raw/cmapss/` (ver [../data/raw/cmapss/README.md](../data/raw/cmapss/README.md)) — a pasta `data/` é montada dentro dos containers.
3. `docker compose up -d --build`
4. Acesse `http://localhost:8080` (usuário/senha do `.env`, default `admin`/`admin`).

## DAGs

| DAG | O que faz |
|---|---|
| `ingest_cmapss` | Ingestão do C-MAPSS FD004 em `raw.cmapss_cycles`/`raw.cmapss_rul` + validação de contagens. |
| `generate_synthetic_data` | Gera e carrega os 5 datasets sintéticos (asset_master, logs, orders, production, finance_costs) + validação de integridade referencial. Depende logicamente do anterior (usa `max_cycle` por unit). |
| `run_dbt` | `dbt seed` + `dbt run`/`test` por camada (staging → intermediate → marts). |
| `phase1_master` | Encadeia os três acima (via `TriggerDagRunOperator`, aguardando conclusão) — ponto de entrada único e idempotente para reproduzir a Fase 1 do zero. |

Rode `phase1_master` manualmente pela UI (ou `airflow dags trigger phase1_master` dentro do container) para executar a Fase 1 de ponta a ponta.

## Notas

- Conexão com o Supabase: use o pooler em modo **session** (porta 5432) ou a conexão direta — **não** o pooler em modo transaction (porta 6543), que pode quebrar `search_path`/estado de sessão usado pelo dbt.
- `./dags`, `./plugins`, `./logs` são os volumes padrão do Airflow; `../engineering`, `../dbt`, `../reference_data` e `../data` são montados adicionalmente para os DAGs importarem o código Python e rodarem o dbt sem duplicação.
- `PYTHONPATH=/opt/airflow` permite `import engineering.*` diretamente dentro dos DAGs.
