.PHONY: install lint format ingest-cmapss synth validate dbt-run dbt-test dbt-build dbt-freshness train-rul detect-anomalies cluster-fault-modes score-fleet api dashboard eval-copilot mlflow-ui-local airflow-up airflow-down test

install:
	pip install -e ".[dev]"

# `.` e nao uma lista de diretorios: e o mesmo comando que o CI roda, e uma
# lista precisa ser lembrada a cada pasta nova -- foi assim que .github/scripts/
# ficou sem lint. As exclusoes vivem em [tool.ruff] no pyproject, um lugar so.
lint:
	ruff check .

format:
	ruff format .
	ruff check --fix .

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

# --reload so faz sentido em desenvolvimento; em producao o processo e
# gerenciado por fora (container/systemd) e recarregar por mudanca de arquivo
# seria um risco, nao uma conveniencia.
api:
	uvicorn engineering.api.main:app --reload --port 8000

dashboard:
	streamlit run engineering/dashboard/app.py

# Avaliacao do copiloto: 20 perguntas com resposta esperada, contra o provedor
# detectado. Fora da suite de testes porque precisa de rede (ou de um modelo
# local) e leva minutos -- a logica de apuracao e coberta sem rede em
# tests/test_copilot_evaluation.py.
#
# --repeticoes 3 porque a Groq nao e deterministica nem com temperatura 0, e uma
# rodada de 20 perguntas nao e um numero. Ver docs/phase5-copilot.md.
eval-copilot:
	python -m engineering.copilot.evaluate --ambos --repeticoes 3 --saida docs/eval-copiloto.json

# A UI vem junto com o servidor de tracking do compose (http://localhost:5000).
# Este alvo so serve para inspecionar um store SQLite local, quando se roda
# sem o compose no ar.
mlflow-ui-local:
	mlflow ui --backend-store-uri sqlite:///mlflow.db

airflow-up:
	cd airflow && docker compose up -d

airflow-down:
	cd airflow && docker compose down

test:
	pytest tests/ -v
