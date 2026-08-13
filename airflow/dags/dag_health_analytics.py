"""Fase 3: deteccao de anomalia e agrupamento de modos de falha.

Separado de `train_rul_model` de proposito. As tres analises leem o mesmo mart,
mas respondem perguntas diferentes e tem cadencias diferentes: o treino de RUL
justifica rodar a cada atualizacao de features, enquanto o agrupamento de modos
de falha e uma caracterizacao da frota que muda pouco. Junta-las em um DAG so
obrigaria as duas a rodar no ritmo da mais frequente.

Depende do `run_dbt` ter construido `mart_ml_features_cmapss`.
"""
from airflow.decorators import dag, task
from common import DEFAULT_ARGS, START_DATE


@dag(
    dag_id="health_analytics",
    schedule=None,
    start_date=START_DATE,
    catchup=False,
    default_args=DEFAULT_ARGS,
    tags=["phase3", "ml"],
)
def health_analytics():
    @task
    def detect_anomalies():
        """Avalia os detectores e falha se nenhum couber no orcamento de falso alarme.

        A guarda importa porque a degradacao silenciosa aqui e a mesma do
        modelo de RUL: uma regressao na normalizacao por regime nao quebraria
        nada visivelmente -- os detectores apenas passariam a disparar na frota
        saudavel, e o pipeline continuaria verde.
        """
        from engineering.common.logging_utils import get_logger
        from engineering.ml.anomaly import FALSE_ALARM_BUDGET, run

        # write_results_report=False: docs/ nao e montado no container, entao o
        # arquivo iria para um caminho descartado. O artefato versionado e
        # gerado no fluxo de desenvolvimento (`make detect-anomalies`).
        summary = run(write_results_report=False)
        get_logger(__name__).info("Detectores:\n%s", summary.to_string(index=False))

        within_budget = summary[summary["false_alarm_rate"] <= FALSE_ALARM_BUDGET]
        if within_budget.empty:
            raise ValueError(
                f"Nenhum detector respeita o orcamento de {FALSE_ALARM_BUDGET:.0%} de falso alarme "
                f"(menor observado: {summary['false_alarm_rate'].min():.1%})."
            )
        return summary.to_dict(orient="records")

    @task
    def cluster_fault_modes():
        """Agrupa as assinaturas e registra o veredito da validacao sem rotulo.

        NAO falha quando os grupos nao se sustentam: aqui o resultado negativo e
        um achado legitimo sobre os dados, nao um defeito do pipeline. Falhar
        criaria pressao para ajustar a analise ate o DAG ficar verde, que e
        exatamente o incentivo errado.
        """
        from engineering.common.logging_utils import get_logger
        from engineering.ml.fault_modes import run

        logger = get_logger(__name__)
        result = run(write_results_report=False)
        logger.info(
            "silhueta=%.3f (nulo p95=%.3f) | estabilidade ARI=%.3f | tamanhos=%s",
            result.silhouette,
            result.null_silhouette_p95,
            result.stability_ari,
            result.cluster_sizes.to_dict(),
        )
        if not (result.beats_null and result.is_stable):
            logger.warning(
                "Os grupos NAO se sustentam nesta execucao -- ver docs/phase3-anomaly.md antes de "
                "usar a atribuicao de modo de falha."
            )
        return {"silhouette": result.silhouette, "stability_ari": result.stability_ari}

    detect_anomalies()
    cluster_fault_modes()


health_analytics()
