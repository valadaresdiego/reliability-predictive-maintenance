"""Roda o projeto dbt por camada: seed -> staging (run+test) -> intermediate (run+test) -> marts (run+test)."""
from datetime import datetime

from airflow.decorators import dag
from airflow.operators.bash import BashOperator

DBT_DIR = "/opt/airflow/dbt/reliability_dbt"
DBT_ENV = {"DBT_PROFILES_DIR": f"{DBT_DIR}/profiles"}


@dag(
    dag_id="run_dbt",
    schedule=None,
    start_date=datetime(2024, 1, 1),
    catchup=False,
    tags=["phase1", "dbt"],
)
def run_dbt():
    def bash_task(task_id: str, dbt_command: str) -> BashOperator:
        return BashOperator(
            task_id=task_id,
            bash_command=f"cd {DBT_DIR} && {dbt_command}",
            env=DBT_ENV,
            append_env=True,
        )

    dbt_seed = bash_task("dbt_seed", "dbt seed")
    dbt_run_staging = bash_task("dbt_run_staging", "dbt run --select staging")
    dbt_test_staging = bash_task("dbt_test_staging", "dbt test --select staging")
    dbt_run_intermediate = bash_task("dbt_run_intermediate", "dbt run --select intermediate")
    dbt_test_intermediate = bash_task("dbt_test_intermediate", "dbt test --select intermediate")
    dbt_run_marts = bash_task("dbt_run_marts", "dbt run --select marts")
    dbt_test_marts = bash_task("dbt_test_marts", "dbt test --select marts")

    (
        dbt_seed
        >> dbt_run_staging
        >> dbt_test_staging
        >> dbt_run_intermediate
        >> dbt_test_intermediate
        >> dbt_run_marts
        >> dbt_test_marts
    )


run_dbt()
