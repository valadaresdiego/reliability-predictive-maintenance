"""Configuracao compartilhada pelos DAGs: retries, timeouts e metadados.

Os DAGs nao tinham nenhuma politica de retry. Isso nao e um risco teorico
neste projeto -- duas falhas transitorias ja aconteceram de verdade:

1. O projeto do Supabase no plano gratuito pausa sozinho apos dias de
   inatividade, e a primeira conexao apos a pausa da timeout.
2. Uma conexao presa em `idle in transaction` segurou um lock e travou a
   carga por ~20 minutos (causa raiz corrigida em engineering/common/db.py,
   mas a classe de problema continua possivel contra um Postgres gerenciado).

Ambas sao exatamente o caso em que um retry com espera resolve sozinho.
"""
from datetime import datetime, timedelta

DEFAULT_ARGS = {
    "owner": "data-engineering",
    "retries": 2,
    # 5 min da tempo de o Supabase sair da pausa automatica antes da retentativa.
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=20),
    # Teto por task: a carga completa de raw.production (~496k linhas) leva
    # ~2 min; 45 min e folga larga sem deixar uma task pendurada para sempre.
    "execution_timeout": timedelta(minutes=45),
}

START_DATE = datetime(2024, 1, 1)

# Caminhos dentro do container (ver os bind mounts em docker-compose.yaml).
RAW_DIR = "/opt/airflow/data/raw/cmapss"
DBT_DIR = "/opt/airflow/dbt/reliability_dbt"
