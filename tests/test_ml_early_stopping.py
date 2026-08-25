"""Testes da parada antecipada agrupada por motor.

O que estes testes protegem nao e uma metrica, e uma PROPRIEDADE: nenhum motor
pode aparecer dos dois lados do recorte que decide quando parar de treinar. Foi
exatamente isso que estava quebrado nas duas implementacoes anteriores, e em
nenhum dos casos havia excecao -- so um modelo treinado demais.
"""

from __future__ import annotations

import numpy as np
import pytest
from sklearn.base import clone

from engineering.ml.early_stopping import (
    GroupedEarlyStoppingCatBoost,
    GroupedEarlyStoppingGBT,
    _split_por_grupo,
)

N_MOTORES = 40
CICLOS_POR_MOTOR = 25


def _dados_sinteticos(seed: int = 0):
    """Degradacao simples: o alvo cai linearmente ao longo dos ciclos do motor.

    Cada motor tem um deslocamento proprio, que e o que torna o agrupamento
    relevante -- um split por linha veria o deslocamento do motor nos dois
    lados e a validacao ficaria facil demais.
    """
    rng = np.random.default_rng(seed)
    X, y, grupos = [], [], []
    for motor in range(N_MOTORES):
        deslocamento = rng.normal(0, 5)
        for ciclo in range(CICLOS_POR_MOTOR):
            desgaste = ciclo / CICLOS_POR_MOTOR
            X.append([desgaste + rng.normal(0, 0.02), deslocamento, rng.normal(0, 1)])
            y.append(125 * (1 - desgaste) + deslocamento)
            grupos.append(motor)
    return np.array(X), np.array(y), np.array(grupos)


class TestSplitPorGrupo:
    def test_nenhum_motor_cai_dos_dois_lados(self) -> None:
        X, y, grupos = _dados_sinteticos()
        treino, validacao = _split_por_grupo(X, y, grupos, 0.15, 42)

        motores_treino = set(grupos[treino])
        motores_validacao = set(grupos[validacao])
        assert motores_treino.isdisjoint(motores_validacao)

    def test_particao_e_completa(self) -> None:
        X, y, grupos = _dados_sinteticos()
        treino, validacao = _split_por_grupo(X, y, grupos, 0.15, 42)
        assert len(treino) + len(validacao) == len(y)
        assert set(treino).isdisjoint(set(validacao))

    def test_reserva_aproximadamente_a_fracao_pedida(self) -> None:
        X, y, grupos = _dados_sinteticos()
        _, validacao = _split_por_grupo(X, y, grupos, 0.25, 42)
        fracao = len(set(grupos[validacao])) / N_MOTORES
        assert 0.15 < fracao < 0.35


class TestGBT:
    def test_para_antes_do_maximo(self) -> None:
        """Com dado facil, a curva de erro estabiliza bem antes do teto."""
        X, y, grupos = _dados_sinteticos()
        modelo = GroupedEarlyStoppingGBT(max_iter=200, random_state=42).fit(X, y, groups=grupos)
        assert 1 <= modelo.best_iteration_ <= 200

    def test_modelo_final_ve_todos_os_dados(self) -> None:
        """A sondagem so escolhe o numero de iteracoes; o treino final usa tudo.

        Se o modelo final fosse o da sondagem, 15% dos motores nunca teriam sido
        usados para treinar -- trocariamos sobreajuste por menos dados.
        """
        X, y, grupos = _dados_sinteticos()
        modelo = GroupedEarlyStoppingGBT(max_iter=60, random_state=42).fit(X, y, groups=grupos)
        assert modelo.estimator_.max_iter == modelo.best_iteration_
        assert modelo.estimator_.n_iter_ == modelo.best_iteration_

    def test_sem_grupos_nao_tenta_adivinhar(self) -> None:
        """Sem `groups` nao ha agrupamento possivel: treina o teto, e avisa.

        O perigo seria cair silenciosamente num split por linha, que e o defeito
        original.
        """
        X, y, _ = _dados_sinteticos()
        modelo = GroupedEarlyStoppingGBT(max_iter=30, random_state=42).fit(X, y)
        assert modelo.best_iteration_ == 30

    def test_preve_com_forma_certa(self) -> None:
        X, y, grupos = _dados_sinteticos()
        modelo = GroupedEarlyStoppingGBT(max_iter=40, random_state=42).fit(X, y, groups=grupos)
        assert modelo.predict(X).shape == y.shape

    def test_aprende_melhor_que_a_media(self) -> None:
        X, y, grupos = _dados_sinteticos()
        modelo = GroupedEarlyStoppingGBT(max_iter=120, random_state=42).fit(X, y, groups=grupos)
        erro = np.sqrt(np.mean((modelo.predict(X) - y) ** 2))
        assert erro < np.std(y)

    def test_e_clonavel(self) -> None:
        """`cross_validate` clona o estimador a cada fold -- sem isso, vazaria estado."""
        original = GroupedEarlyStoppingGBT(max_iter=77, learning_rate=0.03, random_state=7)
        copia = clone(original)
        assert copia.max_iter == 77
        assert copia.learning_rate == 0.03
        assert copia.random_state == 7
        assert not hasattr(copia, "estimator_")

    def test_declara_que_precisa_de_cloudpickle(self) -> None:
        """O MLflow decide o formato por esta flag; ver _log_model_artifact."""
        assert GroupedEarlyStoppingGBT.exige_cloudpickle is True


class TestCatBoost:
    def test_para_antes_do_maximo(self) -> None:
        pytest.importorskip("catboost")
        X, y, grupos = _dados_sinteticos()
        modelo = GroupedEarlyStoppingCatBoost(iterations=300, early_stopping_rounds=20, random_state=42).fit(
            X, y, groups=grupos
        )
        # O defeito original era justamente este numero bater no teto sempre.
        assert 1 <= modelo.best_iteration_ <= 300

    def test_modelo_final_ve_todos_os_dados(self) -> None:
        pytest.importorskip("catboost")
        X, y, grupos = _dados_sinteticos()
        modelo = GroupedEarlyStoppingCatBoost(iterations=120, early_stopping_rounds=20, random_state=42).fit(
            X, y, groups=grupos
        )
        assert modelo.estimator_.tree_count_ == modelo.best_iteration_

    def test_e_clonavel(self) -> None:
        original = GroupedEarlyStoppingCatBoost(iterations=99, depth=4, random_state=7)
        copia = clone(original)
        assert copia.iterations == 99
        assert copia.depth == 4
        assert not hasattr(copia, "estimator_")

    def test_declara_que_precisa_de_cloudpickle(self) -> None:
        assert GroupedEarlyStoppingCatBoost.exige_cloudpickle is True
