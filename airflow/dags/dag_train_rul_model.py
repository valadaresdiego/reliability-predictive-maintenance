"""Fase 3: treina os modelos de RUL sobre mart_ml_features_cmapss e registra no MLflow.

Depende do `run_dbt` ter construido o mart de features -- por isso e um DAG
separado, e nao mais uma task de `phase1_master`: o treino consome o produto
publicado da camada analitica, nao o schema `raw`.
"""
from airflow.decorators import dag, task
from common import DEFAULT_ARGS, START_DATE


@dag(
    dag_id="train_rul_model",
    schedule=None,
    start_date=START_DATE,
    catchup=False,
    default_args=DEFAULT_ARGS,
    tags=["phase3", "ml"],
)
def train_rul_model():
    @task
    def check_features_are_fresh():
        """Falha cedo se o mart de features nao existir ou estiver vazio.

        Sem isto, o erro apareceria la na frente como um traceback do sklearn
        sobre um DataFrame vazio, bem menos obvio de diagnosticar.
        """
        from engineering.common.logging_utils import get_logger
        from engineering.ml.dataset import load_features

        df = load_features()
        if df.empty:
            raise ValueError("mart_ml_features_cmapss esta vazio -- rode o DAG run_dbt antes.")
        get_logger(__name__).info("Features prontas: %d linhas", len(df))

    @task
    def train():
        from engineering.common.logging_utils import get_logger
        from engineering.ml.train import run

        # write_results_report=False de proposito: docs/ nao e montado no
        # container, entao o relatorio iria para um caminho descartado -- e
        # pior, criaria a impressao de estar atualizado enquanto o arquivo
        # versionado envelhece. O artefato de docs/ml-results/ e gerado no
        # fluxo de desenvolvimento (`make train-rul`) e commitado por uma
        # pessoa; o registro de execucao do orquestrador e o MLflow.
        summary = run(write_results_report=False)
        get_logger(__name__).info("Resultados:\n%s", summary.to_string(index=False))
        # Serializavel para XCom, para o passo de validacao.
        return summary.to_dict(orient="records")

    @task
    def assert_model_beats_baseline(results: list[dict]):
        """Um modelo pior que a media do treino nao deve ser promovido.

        Esta e a guarda minima de qualidade da fase: sem ela, uma regressao na
        camada de features (por exemplo a normalizacao por regime quebrar)
        passaria despercebida -- o pipeline continuaria verde e so entregaria
        um modelo ruim.
        """
        by_model = {r["model"]: r for r in results}
        baseline = by_model.get("baseline_mean")
        if baseline is None:
            raise ValueError("baseline_mean ausente: nao ha como validar o ganho do modelo.")

        best = min((r for r in results if r["model"] != "baseline_mean"), key=lambda r: r["test_rmse"])
        if best["test_rmse"] >= baseline["test_rmse"]:
            raise ValueError(
                f"Melhor modelo ({best['model']}, rmse={best['test_rmse']:.2f}) nao supera o "
                f"baseline (rmse={baseline['test_rmse']:.2f})."
            )

    check_features_are_fresh() >> assert_model_beats_baseline(train())


train_rul_model()
