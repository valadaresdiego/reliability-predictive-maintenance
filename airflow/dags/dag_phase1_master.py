"""Ponto de entrada unico da Fase 1: encadeia ingestao -> geracao sintetica -> dbt, de forma idempotente."""
from datetime import datetime

from airflow import DAG
from airflow.operators.trigger_dagrun import TriggerDagRunOperator

with DAG(
    dag_id="phase1_master",
    schedule=None,
    start_date=datetime(2024, 1, 1),
    catchup=False,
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
