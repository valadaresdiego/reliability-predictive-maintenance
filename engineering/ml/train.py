"""Treino e avaliacao dos modelos de RUL, com rastreamento no MLflow.

Uso:
    python -m engineering.ml.train                 # todos os modelos
    python -m engineering.ml.train --model gbt     # so um
    python -m engineering.ml.train --no-mlflow     # sem rastreamento
"""
import argparse
import os

import numpy as np
import pandas as pd
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from engineering.common.config import REPO_ROOT
from engineering.common.logging_utils import get_logger
from engineering.ml.dataset import RulDataset, build_dataset
from engineering.ml.metrics import evaluate
from engineering.ml.report import write_report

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


def build_models() -> dict[str, object]:
    """Do trivial ao capaz, para que o ganho de cada passo seja mensuravel.

    Sem o baseline nao da para dizer se um RMSE de 30 e bom -- e ele que
    estabelece o piso do que "nao aprender nada" ja entrega.
    """
    return {
        # Preve sempre a media do treino. Piso de comparacao.
        "baseline_mean": DummyRegressor(strategy="mean"),
        # Linear: mostra quanto do sinal e capturado sem interacao entre features.
        "ridge": Pipeline([("scale", StandardScaler()), ("model", Ridge(alpha=1.0))]),
        # Gradient boosting: lida com nao-linearidade e interacao, que e onde
        # esta o sinal de degradacao.
        "gbt": HistGradientBoostingRegressor(
            max_iter=400,
            learning_rate=0.06,
            max_depth=None,
            min_samples_leaf=40,
            l2_regularization=1.0,
            early_stopping=True,
            validation_fraction=0.1,
            random_state=RANDOM_STATE,
        ),
    }


def cross_validate(model, data: RulDataset) -> dict[str, float]:
    """Validacao cruzada agrupada POR UNIDADE.

    Split aleatorio por linha vazaria: ciclos consecutivos do mesmo motor sao
    quase identicos, entao o mesmo motor apareceria no treino e na validacao e
    as metricas ficariam otimistas por larga margem. GroupKFold garante que
    todas as linhas de uma unidade caiam na mesma dobra.
    """
    X, y, groups = data.X_train, data.y_train, data.train_groups
    cv = GroupKFold(n_splits=N_SPLITS)

    fold_metrics = []
    for fold, (train_idx, val_idx) in enumerate(cv.split(X, y, groups), start=1):
        fitted = _clone_and_fit(model, X.iloc[train_idx], y.iloc[train_idx])
        preds = fitted.predict(X.iloc[val_idx])
        m = evaluate(y.iloc[val_idx].to_numpy(), preds)
        fold_metrics.append(m)
        logger.info("  fold %d/%d: rmse=%.2f", fold, N_SPLITS, m["rmse"])

    return {
        f"cv_{k}": float(np.mean([m[k] for m in fold_metrics]))
        for k in ("rmse", "mae", "cmapss_score_per_unit")
    }


def _clone_and_fit(model, X, y):
    from sklearn.base import clone

    fitted = clone(model)
    fitted.fit(X, y)
    return fitted


def train_and_evaluate(name: str, model, data: RulDataset) -> dict:
    logger.info("Treinando %s...", name)

    cv_metrics = cross_validate(model, data)

    fitted = _clone_and_fit(model, data.X_train, data.y_train)
    # Predicoes nao podem ser negativas nem passar do teto do alvo: o RUL vive
    # em [0, cap] por construcao e um regressor nao sabe disso sozinho.
    preds = np.clip(fitted.predict(data.X_test), 0, data.y_train.max())

    # Metrica principal contra o RUL VERDADEIRO (comparavel com a literatura);
    # a capada fica como diagnostico do objetivo de treino. Ver y_test.
    test_metrics = {f"test_{k}": v for k, v in evaluate(data.y_test.to_numpy(), preds).items()}
    capped_metrics = {
        f"test_capped_{k}": v for k, v in evaluate(data.y_test_capped.to_numpy(), preds).items()
    }

    metrics = {**cv_metrics, **test_metrics, **capped_metrics}
    logger.info(
        "%s -> cv_rmse=%.2f | test_rmse=%.2f (verdadeiro) / %.2f (capado) | score=%.1f",
        name,
        metrics["cv_rmse"],
        metrics["test_rmse"],
        metrics["test_capped_rmse"],
        metrics["test_cmapss_score"],
    )

    return {"name": name, "model": fitted, "metrics": metrics, "predictions": preds}


def _log_to_mlflow(name: str, fitted, data: RulDataset, metrics: dict, register: bool = False) -> None:
    import mlflow
    import mlflow.sklearn

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", DEFAULT_TRACKING_URI))
    mlflow.set_experiment(EXPERIMENT_NAME)

    with mlflow.start_run(run_name=name):
        mlflow.log_params(
            {
                "model": name,
                "n_features": len(data.feature_columns),
                "n_train_rows": len(data.train),
                "n_train_units": data.train["unit_number"].nunique(),
                "n_test_units": len(data.test),
                "cv_splits": N_SPLITS,
                "cv_strategy": "GroupKFold(unit_number)",
                "train_target": "rul_capped",
                "eval_target": "rul_raw (verdadeiro, sem teto)",
            }
        )
        mlflow.log_metrics(metrics)
        mlflow.sklearn.log_model(
            fitted,
            name=name,
            input_example=data.X_test.head(3),
            registered_model_name=REGISTERED_MODEL_NAME if register else None,
        )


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
    data = build_dataset()
    models = build_models()
    is_full_run = not models_to_run
    if models_to_run:
        models = {k: v for k, v in models.items() if k in models_to_run}
        if not models:
            raise ValueError(f"Nenhum modelo conhecido em {models_to_run}. Opcoes: {list(build_models())}")

    if write_results_report is None:
        write_results_report = is_full_run

    results = [train_and_evaluate(name, model, data) for name, model in models.items()]

    # O registro so acontece depois de todos treinarem: o vencedor e escolhido
    # pelo RMSE contra o RUL verdadeiro, entao registrar durante o laco exigiria
    # saber o resultado antes de te-lo.
    if use_mlflow:
        best = min(results, key=lambda r: r["metrics"]["test_rmse"])
        logger.info("Melhor modelo: %s -- registrando como '%s'", best["name"], REGISTERED_MODEL_NAME)
        for r in results:
            _log_to_mlflow(r["name"], r["model"], data, r["metrics"], register=(r is best))

    summary = pd.DataFrame(
        [{"model": r["name"], **r["metrics"]} for r in results]
    ).sort_values("test_rmse")
    logger.info(
        "\n%s",
        summary[
            ["model", "cv_rmse", "test_rmse", "test_capped_rmse", "test_mae", "test_cmapss_score"]
        ].to_string(index=False),
    )

    # Artefato versionado: o MLflow e gitignored, entao sem isto os resultados
    # so existiriam na maquina de quem treinou e a tabela na documentacao
    # dependeria de transcricao manual.
    if write_results_report:
        write_report(summary, data, cv_splits=N_SPLITS)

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
