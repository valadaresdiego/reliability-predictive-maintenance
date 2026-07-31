"""Gera e carrega os 5 datasets sinteticos correlacionados ao C-MAPSS, e valida integridade referencial."""
from datetime import datetime

from airflow.decorators import dag, task

RAW_DIR = "/opt/airflow/data/raw/cmapss"


@dag(
    dag_id="generate_synthetic_data",
    schedule=None,
    start_date=datetime(2024, 1, 1),
    catchup=False,
    tags=["phase1", "synthetic"],
)
def generate_synthetic_data():
    @task
    def generate_and_load():
        from pathlib import Path

        from engineering.synthetic.loaders import load_all
        from engineering.synthetic.run_all import generate_all

        datasets = generate_all(Path(RAW_DIR))
        counts = load_all(datasets)
        print(f"Linhas carregadas: {counts}")

    @task
    def validate_referential_integrity():
        from engineering.validation.referential_checks import run_from_db

        issues = run_from_db()
        if issues:
            raise ValueError(f"Problemas de integridade encontrados: {issues}")

    generate_and_load() >> validate_referential_integrity()


generate_synthetic_data()
