"""Parada antecipada AGRUPADA POR MOTOR, para gbt e catboost.

Corrige dois defeitos auditados e registrados em `docs/phase3-ml.md`:

**1. O `HistGradientBoostingRegressor` separava a validacao interna por LINHA.**
Com `early_stopping=True` e `validation_fraction=0.1`, o sklearn faz um
`train_test_split` aleatorio de linhas -- verificado no codigo-fonte. Ciclos
consecutivos do mesmo motor sao quase identicos, entao o mesmo motor caia dos
dois lados desse recorte. A validacao que decide *quando parar de treinar*
ficava otimista, e o modelo treinava mais do que devia.

**2. O `early_stopping_rounds` do CatBoost era decorativo.** Estava configurado
sem `eval_set`, e sem conjunto de avaliacao ele nunca dispara -- verificado
empiricamente (`tree_count_` = 1500 de 1500). O parametro existia e nao fazia
nada.

Os dois nao eram vazamento para o TESTE: a avaliacao final sempre foi em
motores nunca vistos. Eram defeito de desempenho -- os modelos provavelmente
sobreajustavam dentro do fold e entregavam menos do que podiam.

A correcao e a mesma nos dois casos, em tres passos:

1. Separar um conjunto de validacao interno **por motor** (`GroupShuffleSplit`
   sobre `groups`), nunca por linha.
2. Descobrir em qual iteracao o erro nesse conjunto para de cair.
3. **Retreinar com TODOS os dados** ate aquela iteracao.

O passo 3 e o que impede a correcao de virar uma piora: parar de usar 15% dos
dados de treino para poder validar seria trocar sobreajuste por menos dados.
O numero de iteracoes e o unico aprendizado que sai da sondagem; o modelo final
ve o conjunto inteiro.

Quando `groups` nao vem (uso fora da validacao cruzada), nao ha como agrupar --
o codigo entao NAO tenta parada antecipada e treina o numero fixo de iteracoes,
que e o comportamento previsivel. Silenciosamente cair para um split por linha
seria reintroduzir exatamente o defeito.
"""

from __future__ import annotations

import numpy as np
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import GroupShuffleSplit

from engineering.common.logging_utils import get_logger
from engineering.ml.metrics import rmse

logger = get_logger(__name__)

# Fracao de MOTORES (nao de linhas) reservada para a sondagem interna. 15% de
# ~200 motores de treino por fold deixa ~30 motores na validacao -- suficiente
# para a curva de erro ter forma, e pouco o bastante para a sondagem enxergar
# quase o mesmo problema que o treino final.
VALIDACAO_INTERNA = 0.15


def _split_por_grupo(X, y, groups, tamanho: float, random_state):
    """Indices de treino/validacao interna, separados POR MOTOR."""
    splitter = GroupShuffleSplit(n_splits=1, test_size=tamanho, random_state=random_state)
    return next(splitter.split(X, y, groups))


class GroupedEarlyStoppingGBT(RegressorMixin, BaseEstimator):
    """`HistGradientBoostingRegressor` com parada antecipada agrupada por motor.

    Usa `staged_predict` para varrer a curva de erro de uma sondagem so, em vez
    de retreinar por numero de iteracoes -- o custo fica proximo de um treino
    unico.
    """

    # O MLflow precisa saber que esta classe nao e sklearn puro; ver
    # `_log_model_artifact` em train.py.
    exige_cloudpickle = True

    def __init__(
        self,
        max_iter: int = 400,
        learning_rate: float = 0.06,
        min_samples_leaf: int = 40,
        l2_regularization: float = 1.0,
        validacao_interna: float = VALIDACAO_INTERNA,
        random_state: int | None = None,
    ):
        self.max_iter = max_iter
        self.learning_rate = learning_rate
        self.min_samples_leaf = min_samples_leaf
        self.l2_regularization = l2_regularization
        self.validacao_interna = validacao_interna
        self.random_state = random_state

    def _construir(self, n_iter: int) -> HistGradientBoostingRegressor:
        return HistGradientBoostingRegressor(
            max_iter=n_iter,
            learning_rate=self.learning_rate,
            min_samples_leaf=self.min_samples_leaf,
            l2_regularization=self.l2_regularization,
            # Sempre desligada: a parada quem decide e esta classe, com um
            # conjunto agrupado. Deixar ligada reintroduziria o split por linha.
            early_stopping=False,
            random_state=self.random_state,
        )

    def _melhor_iteracao(self, X, y, groups) -> int:
        treino, validacao = _split_por_grupo(X, y, groups, self.validacao_interna, self.random_state)
        sondagem = self._construir(self.max_iter).fit(X[treino], y[treino])
        erros = [rmse(y[validacao], pred) for pred in sondagem.staged_predict(X[validacao])]
        return int(np.argmin(erros)) + 1

    def fit(self, X, y, groups=None):
        X, y = np.asarray(X), np.asarray(y)
        if groups is None:
            logger.warning(
                "GBT sem `groups`: treinando %d iteracoes fixas. Parada antecipada exige agrupamento por motor.",
                self.max_iter,
            )
            self.best_iteration_ = self.max_iter
        else:
            self.best_iteration_ = self._melhor_iteracao(X, y, np.asarray(groups))
            logger.info("  gbt: parada agrupada em %d/%d iteracoes", self.best_iteration_, self.max_iter)
        self.estimator_ = self._construir(self.best_iteration_).fit(X, y)
        return self

    def predict(self, X):
        return self.estimator_.predict(np.asarray(X))


class GroupedEarlyStoppingCatBoost(RegressorMixin, BaseEstimator):
    """`CatBoostRegressor` com `eval_set` agrupado por motor.

    Diferente do gbt, aqui o CatBoost tem parada antecipada nativa -- so faltava
    passar o conjunto de avaliacao. `get_best_iteration()` devolve onde ele
    parou, e o modelo final e retreinado com todos os dados ate ali.
    """

    exige_cloudpickle = True

    def __init__(
        self,
        iterations: int = 1500,
        learning_rate: float = 0.05,
        depth: int = 8,
        l2_leaf_reg: float = 3.0,
        early_stopping_rounds: int = 80,
        validacao_interna: float = VALIDACAO_INTERNA,
        random_state: int | None = None,
    ):
        self.iterations = iterations
        self.learning_rate = learning_rate
        self.depth = depth
        self.l2_leaf_reg = l2_leaf_reg
        self.early_stopping_rounds = early_stopping_rounds
        self.validacao_interna = validacao_interna
        self.random_state = random_state

    def _construir(self, n_iter: int):
        from catboost import CatBoostRegressor

        return CatBoostRegressor(
            iterations=n_iter,
            learning_rate=self.learning_rate,
            depth=self.depth,
            l2_leaf_reg=self.l2_leaf_reg,
            loss_function="RMSE",
            random_seed=self.random_state,
            verbose=False,
            allow_writing_files=False,
        )

    def _melhor_iteracao(self, X, y, groups) -> int:
        treino, validacao = _split_por_grupo(X, y, groups, self.validacao_interna, self.random_state)
        sondagem = self._construir(self.iterations)
        sondagem.fit(
            X[treino],
            y[treino],
            eval_set=(X[validacao], y[validacao]),
            early_stopping_rounds=self.early_stopping_rounds,
            use_best_model=True,
        )
        return int(sondagem.get_best_iteration()) + 1

    def fit(self, X, y, groups=None):
        X, y = np.asarray(X), np.asarray(y)
        if groups is None:
            logger.warning("CatBoost sem `groups`: treinando %d iteracoes fixas.", self.iterations)
            self.best_iteration_ = self.iterations
        else:
            self.best_iteration_ = self._melhor_iteracao(X, y, np.asarray(groups))
            logger.info(
                "  catboost: parada agrupada em %d/%d iteracoes",
                self.best_iteration_,
                self.iterations,
            )
        self.estimator_ = self._construir(self.best_iteration_)
        self.estimator_.fit(X, y)
        return self

    def predict(self, X):
        return self.estimator_.predict(np.asarray(X))
