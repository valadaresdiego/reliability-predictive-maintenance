"""Ingestao do C-MAPSS FD004: extract -> transform -> load em raw.cmapss_* + validacao de contagens."""
from airflow.decorators import dag, task
from common import DEFAULT_ARGS, RAW_DIR, START_DATE


@dag(
    dag_id="ingest_cmapss",
    schedule=None,
    start_date=START_DATE,
    catchup=False,
    default_args=DEFAULT_ARGS,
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
        from engineering.common.logging_utils import get_logger

        logger = get_logger(__name__)

        cycles = read_table("cmapss_cycles")
        rul = read_table("cmapss_rul")

        n_train = cycles[cycles["dataset_split"] == "train"]["unit_number"].nunique()
        n_test = cycles[cycles["dataset_split"] == "test"]["unit_number"].nunique()
        logger.info("units train=%d test=%d linhas rul=%d", n_train, n_test, len(rul))

        if n_train == 0 or n_test == 0:
            raise ValueError("Ingestao C-MAPSS retornou 0 units em train ou test")
        if len(rul) != n_test:
            raise ValueError(f"RUL tem {len(rul)} linhas, esperado {n_test} (1 por unit de teste)")

    run_ingestion() >> validate_counts()


ingest_cmapss()
