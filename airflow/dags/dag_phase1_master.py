"""Ponto de entrada unico da Fase 1: encadeia ingestao -> geracao sintetica -> dbt, de forma idempotente."""
from datetime import timedelta

from airflow import DAG
from airflow.operators.trigger_dagrun import TriggerDagRunOperator
from common import DEFAULT_ARGS, START_DATE

# Timeout proprio, maior que o das tasks individuais: cada trigger fica
# bloqueado esperando um DAG inteiro terminar. Sem isto, `wait_for_completion`
# faz poll indefinidamente se o DAG disparado travar.
_TRIGGER_ARGS = {**DEFAULT_ARGS, "execution_timeout": timedelta(hours=2)}

with DAG(
    dag_id="phase1_master",
    schedule=None,
    start_date=START_DATE,
    catchup=False,
    default_args=_TRIGGER_ARGS,
    tags=["phase1", "master"],
) as dag:
    trigger_ingest = TriggerDagRunOperator(
        task_id="trigger_ingest_cmapss",
        trigger_dag_id="ingest_cmapss",
        wait_for_completion=True,
        poke_interval=10,
    )
    trigger_synthetic = TriggerDagRunOperator(
        task_id="trigger_generate_synthetic_data",
        trigger_dag_id="generate_synthetic_data",
        wait_for_completion=True,
        poke_interval=10,
    )
    trigger_dbt = TriggerDagRunOperator(
        task_id="trigger_run_dbt",
        trigger_dag_id="run_dbt",
        wait_for_completion=True,
        poke_interval=10,
    )

    trigger_ingest >> trigger_synthetic >> trigger_dbt
