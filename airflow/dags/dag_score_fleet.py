"""Fase 4: pontua a frota em operacao e publica `mart_asset_health`.

DAG separado de `train_rul_model` por causa da **cadencia**, nao da dependencia
tecnica. Treinar e caro e so faz sentido quando a camada de features muda;
pontuar e barato e faz sentido a cada leitura nova de sensor. Junta-los
obrigaria a retreinar para atualizar o painel, que e exatamente o erro que faz
equipe de dados virar gargalo da operacao.

Ordem: `run_dbt` (features) -> `train_rul_model` (registro) -> este DAG.
O passo final reconstroi so o ramo do mart de saude, e nao o projeto inteiro:
`ml.asset_scores` acabou de mudar, o resto nao. Ver ADR 0007 para a razao de o
resultado do ML voltar ao warehouse como source.
"""
from airflow.decorators import dag, task
from airflow.operators.bash import BashOperator
from common import DBT_DIR, DEFAULT_ARGS, START_DATE


@dag(
    dag_id="score_fleet",
    schedule=None,
    start_date=START_DATE,
    catchup=False,
    default_args=DEFAULT_ARGS,
    tags=["phase4", "ml", "serving"],
)
def score_fleet():
    @task
    def score():
        """Carrega o modelo promovido, pontua e grava em `ml.asset_scores`."""
        from engineering.common.logging_utils import get_logger
        from engineering.ml.score import run

        scores = run(write_to_db=True)
        get_logger(__name__).info(
            "Frota pontuada: %d ativos | %d em alarme | RUL previsto mediano %.1f ciclos",
            len(scores),
            int(scores["anomaly_alarm"].sum()),
            float(scores["predicted_rul"].median()),
        )
        return {"n_assets": len(scores), "model_version": scores["rul_model_version"].iloc[0]}

    @task
    def assert_fleet_is_fully_scored(summary: dict):
        """Nenhum ativo em operacao pode ficar de fora do painel.

        A guarda vale a pena porque a falha seria silenciosa e do pior tipo:
        uma turbina que a manutencao simplesmente nao ve na fila. Um erro
        barulhento no pipeline e muito melhor do que uma linha faltando em uma
        tabela que ninguem confere.
        """
        from engineering.common.db import read_table

        fleet = read_table("asset_master")
        expected = int((fleet["cmapss_dataset_split"] == "test").sum())
        if summary["n_assets"] != expected:
            raise ValueError(
                f"Pontuados {summary['n_assets']} ativos, esperados {expected} em operacao."
            )

    publish = BashOperator(
        task_id="dbt_build_asset_health",
        # `stg_ml__asset_scores+` = o staging das predicoes e tudo que DEPENDE
        # dele, com os testes. E a selecao certa porque so `ml.asset_scores`
        # mudou -- o resto do projeto esta intacto desde o `run_dbt`.
        #
        # A tentacao seria `+mart_asset_health` (o mart e seus ancestrais), mas
        # isso e uma armadilha: reconstruir as views de staging faz o dbt
        # emitir `drop view ... cascade`, o que DERRUBA views intermediarias
        # que dependem delas e estao fora da selecao. O projeto fica quebrado
        # para os outros marts, e o sintoma so aparece na proxima execucao de
        # outra coisa. Verificado na pratica, nao em teoria.
        bash_command=f"cd {DBT_DIR} && dbt build --select stg_ml__asset_scores+",
        env={"DBT_PROFILES_DIR": f"{DBT_DIR}/profiles"},
        append_env=True,
    )

    scored = score()
    assert_fleet_is_fully_scored(scored) >> publish


score_fleet()
