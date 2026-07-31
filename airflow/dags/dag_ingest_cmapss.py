"""Ingestao do C-MAPSS FD004: extract -> transform -> load em raw.cmapss_* + validacao de contagens."""
from datetime import datetime

from airflow.decorators import dag, task

RAW_DIR = "/opt/airflow/data/raw/cmapss"


@dag(
    dag_id="ingest_cmapss",
    schedule=None,
    start_date=datetime(2024, 1, 1),
    catchup=False,
    tags=["phase1", "ingestion"],
)
def ingest_cmapss():
    @task
    def run_ingestion():
        from pathlib import Path

        from engineering.ingestion.cmapss.load import run

        run(Path(RAW_DIR))

    @task
    def validate_counts():
        from engineering.common.db import read_table

        cycles = read_table("cmapss_cycles")
        rul = read_table("cmapss_rul")

        n_train = cycles[cycles["dataset_split"] == "train"]["unit_number"].nunique()
        n_test = cycles[cycles["dataset_split"] == "test"]["unit_number"].nunique()
        print(f"units train={n_train} test={n_test} linhas rul={len(rul)}")

        if n_train == 0 or n_test == 0:
            raise ValueError("Ingestao C-MAPSS retornou 0 units em train ou test")
        if len(rul) != n_test:
            raise ValueError(f"RUL tem {len(rul)} linhas, esperado {n_test} (1 por unit de teste)")

    run_ingestion() >> validate_counts()


ingest_cmapss()
