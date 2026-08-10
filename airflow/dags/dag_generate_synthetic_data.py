"""Gera e carrega os 6 datasets sinteticos correlacionados ao C-MAPSS, e valida integridade referencial."""
from airflow.decorators import dag, task
from common import DEFAULT_ARGS, RAW_DIR, START_DATE


@dag(
    dag_id="generate_synthetic_data",
    schedule=None,
    start_date=START_DATE,
    catchup=False,
    default_args=DEFAULT_ARGS,
    tags=["phase1", "synthetic"],
)
def generate_synthetic_data():
    @task
    def generate_and_load():
        from pathlib import Path

        from engineering.common.logging_utils import get_logger
        from engineering.synthetic.loaders import load_all
        from engineering.synthetic.run_all import generate_all

        datasets = generate_all(Path(RAW_DIR))
        counts = load_all(datasets)
        get_logger(__name__).info("Linhas carregadas: %s", counts)

    @task
    def validate_referential_integrity():
        from engineering.validation.referential_checks import run_from_db

        issues = run_from_db()
        if issues:
            raise ValueError(f"Problemas de integridade encontrados: {issues}")

    generate_and_load() >> validate_referential_integrity()


generate_synthetic_data()
