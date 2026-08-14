.PHONY: install lint format ingest-cmapss synth validate dbt-run dbt-test dbt-build dbt-freshness train-rul detect-anomalies cluster-fault-modes score-fleet mlflow-ui airflow-up airflow-down test

install:
	pip install -e ".[dev]"

lint:
	ruff check engineering tests airflow/dags

format:
	ruff format engineering tests airflow/dags
	ruff check --fix engineering tests airflow/dags

ingest-cmapss:
	python -m engineering.ingestion.cmapss.load

synth:
	python -m engineering.synthetic.run_all

validate:
	python -m engineering.validation.referential_checks

dbt-run:
	cd dbt/reliability_dbt && dbt run

dbt-test:
	cd dbt/reliability_dbt && dbt test

dbt-build:
	cd dbt/reliability_dbt && dbt build

dbt-freshness:
	cd dbt/reliability_dbt && dbt source freshness

train-rul:
	python -m engineering.ml.train

detect-anomalies:
	python -m engineering.ml.anomaly

cluster-fault-modes:
	python -m engineering.ml.fault_modes

score-fleet:
	python -m engineering.ml.score

mlflow-ui:
	mlflow ui --backend-store-uri sqlite:///mlflow.db

airflow-up:
	cd airflow && docker compose up -d

airflow-down:
	cd airflow && docker compose down

test:
	pytest tests/ -v
