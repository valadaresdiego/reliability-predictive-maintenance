.PHONY: install ingest-cmapss synth validate dbt-run dbt-test dbt-build airflow-up airflow-down test

install:
	pip install -e ".[dev]"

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

airflow-up:
	cd airflow && docker compose up -d

airflow-down:
	cd airflow && docker compose down

test:
	pytest tests/ -v
