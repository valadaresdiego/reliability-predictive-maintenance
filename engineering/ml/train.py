"""Treino e avaliacao dos modelos de RUL, com rastreamento no MLflow.

Duas familias convivem aqui:

- **tabular** -- cada ciclo e uma linha independente, e a tendencia chega
  mastigada nas features moveis calculadas no dbt.
- **sequencial** -- recebe janelas (n, timesteps, sensores) e aprende a
  estrutura temporal sozinho.

Elas precisam de dados com formatos diferentes, mas compartilham o mesmo
protocolo de avaliacao (ultimo ciclo de cada unidade de teste, contra o RUL
verdadeiro) e a mesma validacao (GroupKFold por unidade). E isso que mantem os
numeros comparaveis na mesma tabela.

Uso:
    python -m engineering.ml.train                  # todos
    python -m engineering.ml.train --model lstm     # so um
    python -m engineering.ml.train --no-mlflow      # sem rastreamento
"""

import argparse
import os

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.dummy import DummyRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from engineering.common.config import REPO_ROOT
from engineering.common.logging_utils import get_logger
from engineering.ml.dataset import build_dataset
from engineering.ml.early_stopping import GroupedEarlyStoppingCatBoost, GroupedEarlyStoppingGBT
from engineering.ml.metrics import evaluate
from engineering.ml.promotion import SCORE_COLUMN, SEQUENCE, TABULAR, select_serving_model
from engineering.ml.report import write_report
from engineering.ml.sequences import build_sequence_dataset

logger = get_logger(__name__)

EXPERIMENT_NAME = "cmapss_rul"
# SQLite e nao file store: o backend de arquivos entrou em modo de manutencao
# no MLflow 3.x e, mais importante, nao suporta Model Registry -- que e
# justamente o que a Fase 4 precisa para versionar modelos. Sobrescrevivel por
# MLFLOW_TRACKING_URI para apontar para um servidor remoto.
DEFAULT_TRACKING_URI = f"sqlite:///{(REPO_ROOT / 'mlflow.db').as_posix()}"
REGISTERED_MODEL_NAME = "cmapss_rul_regressor"
N_SPLITS = 5
RANDOM_STATE = 42


def build_models() -> dict[str, dict]:
    """Do trivial ao capaz, para que o ganho de cada passo seja mensuravel.

    Sem o baseline nao da para dizer se um RMSE de 30 e bom -- e ele que
    estabelece o piso do que "nao aprender nada" ja entrega.
    """
    from engineering.ml.lstm import LstmRulRegressor

    return {
        # Preve sempre a media do treino. Piso de comparacao.
        "baseline_mean": {"family": TABULAR, "estimator": DummyRegressor(strategy="mean")},
        # Linear: mostra quanto do sinal e capturado sem interacao entre features.
        "ridge": {
            "family": TABULAR,
            "estimator": Pipeline([("scale", StandardScaler()), ("model", Ridge(alpha=1.0))]),
        },
        # Gradient boosting: lida com nao-linearidade e interacao, que e onde
        # esta o sinal de degradacao.
        "gbt": {
            "family": TABULAR,
            # Parada antecipada AGRUPADA POR MOTOR. O early stopping nativo do
            # sklearn separa a validacao interna por linha, e ciclos vizinhos do
            # mesmo motor caem dos dois lados -- ver engineering/ml/early_stopping.py.
            "estimator": GroupedEarlyStoppingGBT(
                max_iter=400,
                learning_rate=0.06,
                min_samples_leaf=40,
                l2_regularization=1.0,
                random_state=RANDOM_STATE,
            ),
        },
        # CatBoost: mesmo territorio do gbt, com crescimento simetrico de
        # arvore e regularizacao propria. Entra como contraponto direto -- se
        # dois boosters independentes chegam perto, o numero e do sinal nos
        # dados e nao de uma escolha feliz de hiperparametro.
        "catboost": {
            "family": TABULAR,
            # Mesmo motivo do gbt: sem `eval_set` o early_stopping_rounds do
            # CatBoost nunca dispara. O wrapper passa um conjunto agrupado.
            "estimator": GroupedEarlyStoppingCatBoost(
                iterations=1500,
                learning_rate=0.05,
                depth=8,
                l2_leaf_reg=3.0,
                early_stopping_rounds=80,
                random_state=RANDOM_STATE,
            ),
        },
        # LSTM: unico que ve a serie, em vez de um resumo dela.
        "lstm": {"family": SEQUENCE, "estimator": LstmRulRegressor(random_state=RANDOM_STATE)},
    }


def _fit(model, X, y, groups=None):
    """Clona e treina. Passa `groups` so a quem sabe usar (o LSTM, no split interno)."""
    fitted = clone(model)
    if groups is not None and hasattr(fitted, "fit") and _accepts_groups(fitted):
        fitted.fit(X, y, groups=groups)
    else:
        fitted.fit(X, y)
    return fitted


def _accepts_groups(estimator) -> bool:
    import inspect

    try:
        return "groups" in inspect.signature(estimator.fit).parameters
    except (TypeError, ValueError):
        return False


def cross_validate(model, X: np.ndarray, y: np.ndarray, groups: np.ndarray) -> dict[str, float]:
    """Validacao cruzada agrupada POR UNIDADE.

    Split aleatorio por linha vazaria: ciclos consecutivos do mesmo motor sao
    quase identicos, entao o mesmo motor apareceria no treino e na validacao e
    as metricas ficariam otimistas por larga margem. No caso sequencial e pior
    ainda -- janelas vizinhas se sobrepoem em ate 29 dos 30 passos.
    """
    fold_metrics = []
    for fold, (train_idx, val_idx) in enumerate(GroupKFold(n_splits=N_SPLITS).split(X, y, groups), 1):
        fitted = _fit(model, X[train_idx], y[train_idx], groups[train_idx])
        m = evaluate(y[val_idx], fitted.predict(X[val_idx]))
        fold_metrics.append(m)
        logger.info("  fold %d/%d: rmse=%.2f", fold, N_SPLITS, m["rmse"])

    return {f"cv_{k}": float(np.mean([m[k] for m in fold_metrics])) for k in ("rmse", "mae", "cmapss_score_per_unit")}


def _arrays_for(family: str, data, seq):
    """Devolve (X_train, y_train, groups, X_test, y_test, y_test_capped) da familia."""
    if family == SEQUENCE:
        return (
            seq.X_train,
            seq.y_train,
            seq.groups_train,
            seq.X_test,
            seq.y_test,
            seq.y_test_capped,
        )
    return (
        data.X_train.to_numpy(),
        data.y_train.to_numpy(),
        data.train_groups.to_numpy(),
        data.X_test.to_numpy(),
        data.y_test.to_numpy(),
        data.y_test_capped.to_numpy(),
    )


def train_and_evaluate(name: str, spec: dict, data, seq) -> dict:
    logger.info("Treinando %s (%s)...", name, spec["family"])
    model = spec["estimator"]
    X_tr, y_tr, groups, X_te, y_te, y_te_capped = _arrays_for(spec["family"], data, seq)

    cv_metrics = cross_validate(model, X_tr, y_tr, groups)

    fitted = _fit(model, X_tr, y_tr, groups)
    # Predicoes nao podem ser negativas nem passar do teto do alvo: o RUL vive
    # em [0, cap] por construcao e um regressor nao sabe disso sozinho.
    preds = np.clip(fitted.predict(X_te), 0, float(y_tr.max()))

    # Metrica principal contra o RUL VERDADEIRO (comparavel com a literatura);
    # a capada fica como diagnostico do objetivo de treino.
    metrics = {
        **cv_metrics,
        **{f"test_{k}": v for k, v in evaluate(y_te, preds).items()},
        **{f"test_capped_{k}": v for k, v in evaluate(y_te_capped, preds).items()},
    }
    logger.info(
        "%s -> cv_rmse=%.2f | test_rmse=%.2f (verdadeiro) / %.2f (capado) | score=%.1f",
        name,
        metrics["cv_rmse"],
        metrics["test_rmse"],
        metrics["test_capped_rmse"],
        metrics["test_cmapss_score"],
    )
    return {"name": name, "family": spec["family"], "model": fitted, "metrics": metrics}


def select_best(results: list[dict]) -> dict:
    """Modelo a promover, pela politica de engineering/ml/promotion.py.

    A regra nao mora aqui de proposito: o relatorio publica qual modelo foi
    promovido, e duas implementacoes da mesma decisao divergiriam em silencio
    -- a documentacao anunciaria um modelo diferente do que esta servindo.
    """
    summary = pd.DataFrame(
        [
            {
                "model": r["name"],
                "family": r["family"],
                SCORE_COLUMN: r["metrics"][SCORE_COLUMN],
            }
            for r in results
        ]
    )
    promoted = select_serving_model(summary)["model"]
    return next(r for r in results if r["name"] == promoted)


def _log_to_mlflow(result: dict, data, seq, register: bool = False) -> None:
    import mlflow
    import mlflow.sklearn

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", DEFAULT_TRACKING_URI))
    mlflow.set_experiment(EXPERIMENT_NAME)

    is_seq = result["family"] == SEQUENCE
    with mlflow.start_run(run_name=result["name"]):
        mlflow.log_params(
            {
                "model": result["name"],
                "family": result["family"],
                "n_features": len(seq.feature_columns) if is_seq else len(data.feature_columns),
                "n_train_rows": len(seq.X_train) if is_seq else len(data.train),
                "n_train_units": data.train["unit_number"].nunique(),
                "n_test_units": len(data.test),
                "cv_splits": N_SPLITS,
                "cv_strategy": "GroupKFold(unit_number)",
                "train_target": "rul_capped",
                "eval_target": "rul_raw (verdadeiro, sem teto)",
                "sequence_length": seq.X_train.shape[1] if is_seq else None,
            }
        )
        mlflow.log_metrics(result["metrics"])
        _log_model_artifact(result, register)


def _log_model_artifact(result: dict, register: bool) -> None:
    """Grava o modelo no formato que sabe serializa-lo.

    O flavor `sklearn` valida os tipos e recusa o que nao for sklearn puro
    ("untrusted types"). Tres modelos aqui nao sao: o wrapper do LSTM (classe
    Python segurando um modulo torch) e os dois wrappers de parada antecipada
    agrupada, que carregam um CatBoost ou um HistGBR dentro. Todos vao por
    cloudpickle, que serializa a propria classe junto em vez de exigir que ela
    seja um tipo conhecido.

    `exige_cloudpickle` e declarado pela classe, e nao inferido do nome do
    modelo: inferir voltaria a quebrar no dia em que um wrapper novo aparecer.
    """
    import mlflow.sklearn

    registered = REGISTERED_MODEL_NAME if register else None
    model, name = result["model"], result["name"]

    if result["family"] == SEQUENCE or getattr(model, "exige_cloudpickle", False):
        mlflow.sklearn.log_model(model, name=name, registered_model_name=registered, serialization_format="cloudpickle")
    else:
        mlflow.sklearn.log_model(model, name=name, registered_model_name=registered)


def run(
    models_to_run: list[str] | None = None,
    use_mlflow: bool = True,
    write_results_report: bool | None = None,
) -> pd.DataFrame:
    """Treina, avalia e (por padrao) grava o relatorio versionado.

    `write_results_report=None` significa "so quando o run for completo": um
    treino parcial (--model gbt) produziria uma tabela de uma linha, que
    sobrescreveria a comparacao publicada e a deixaria sem o baseline que da
    escala aos numeros.
    """
    specs = build_models()
    is_full_run = not models_to_run
    if models_to_run:
        unknown = set(models_to_run) - set(specs)
        if unknown:
            raise ValueError(f"Modelo(s) desconhecido(s): {sorted(unknown)}. Opcoes: {list(specs)}")
        specs = {k: v for k, v in specs.items() if k in models_to_run}

    if write_results_report is None:
        write_results_report = is_full_run

    data = build_dataset()
    # So monta janelas se algum modelo sequencial for rodar -- e trabalho
    # inutil (e memoria) para um run so de modelos tabulares.
    seq = build_sequence_dataset(data) if any(s["family"] == SEQUENCE for s in specs.values()) else None

    results = [train_and_evaluate(name, spec, data, seq) for name, spec in specs.items()]

    summary = pd.DataFrame([{"model": r["name"], "family": r["family"], **r["metrics"]} for r in results]).sort_values(
        "test_rmse"
    )
    logger.info(
        "\n%s",
        summary[
            [
                "model",
                "family",
                "cv_rmse",
                # Criterio de PROMOCAO -- fica na tabela para o leitor poder
                # conferir a decisao, nao so o resultado dela.
                "cv_cmapss_score_per_unit",
                "test_rmse",
                "test_capped_rmse",
                "test_mae",
                "test_cmapss_score",
            ]
        ].to_string(index=False),
    )

    # Artefato versionado ANTES do MLflow: o treino sequencial leva dezenas de
    # minutos e uma falha na serializacao do artefato nao pode levar junto o
    # resultado. (Ja aconteceu: o flavor sklearn recusou o CatBoost e derrubou
    # a execucao inteira depois de todos os modelos terem treinado.)
    if write_results_report:
        write_report(summary, data, cv_splits=N_SPLITS)

    # O registro so acontece depois de todos treinarem: o vencedor sai da
    # comparacao, entao registrar durante o laco exigiria saber o resultado
    # antes de te-lo.
    if use_mlflow:
        best = select_best(results)
        logger.info("Melhor modelo: %s -- registrando como '%s'", best["name"], REGISTERED_MODEL_NAME)
        for r in results:
            _log_to_mlflow(r, data, seq, register=(r is best))

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Treina modelos de RUL sobre o C-MAPSS FD004.")
    parser.add_argument("--model", action="append", dest="models", help="Modelo a treinar (repetivel).")
    parser.add_argument("--no-mlflow", action="store_true", help="Nao registrar no MLflow.")
    parser.add_argument(
        "--no-report",
        action="store_true",
        help="Nao regravar docs/ml-results/ (por padrao so e gravado em run completo).",
    )
    args = parser.parse_args()

    run(
        models_to_run=args.models,
        use_mlflow=not args.no_mlflow,
        write_results_report=False if args.no_report else None,
    )


if __name__ == "__main__":
    main()
