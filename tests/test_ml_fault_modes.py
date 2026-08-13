"""Testes do agrupamento de modos de falha.

Um agrupamento sem rotulo nao tem como falhar ruidosamente: o k-means sempre
devolve k grupos. Por isso os testes aqui cobrem duas coisas distintas -- que a
assinatura mede o que diz medir (direcao de desvio, nao severidade), e que a
validacao sem rotulo de fato reprova quando nao ha estrutura.
"""
import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import adjusted_rand_score

from engineering.ml.anomaly import HEALTHY_RUL_MIN
from engineering.ml.fault_modes import (
    EOL_WINDOW,
    _k_relationship,
    build_signatures,
    cluster_fault_modes,
)

FEATURES = ["s1_z", "s2_z", "s3_z", "s4_z"]


def _unit_frame(unit: int, life: int, drift: np.ndarray, rng) -> pd.DataFrame:
    """Uma unidade que roda ate a falha, derivando em `drift` no fim da vida."""
    rul = np.arange(life, 0, -1, dtype=float)
    # Degradacao so na regiao nao-saudavel, crescendo ate a falha.
    severity = np.clip((HEALTHY_RUL_MIN - rul) / HEALTHY_RUL_MIN, 0, None)[:, None]
    values = severity * drift[None, :] + rng.normal(scale=0.05, size=(life, len(drift)))
    return pd.DataFrame(
        {
            "unit_number": unit,
            "time_in_cycles": np.arange(1, life + 1),
            "rul_raw": rul,
            "operating_regime": "0|0.00|100",
            **{f: values[:, i] for i, f in enumerate(FEATURES)},
        }
    )


@pytest.fixture
def two_mode_fleet():
    """40 unidades em 2 modos: direcoes de desvio ortogonais entre si."""
    rng = np.random.default_rng(0)
    modes = {0: np.array([3.0, 3.0, 0.0, 0.0]), 1: np.array([0.0, 0.0, 3.0, 3.0])}
    frames, planted = [], {}
    for unit in range(1, 41):
        mode = unit % 2
        # Vidas diferentes de proposito: a assinatura nao pode depender disso.
        frames.append(_unit_frame(unit, life=200 + unit, drift=modes[mode], rng=rng))
        planted[unit] = mode
    return pd.concat(frames, ignore_index=True), pd.Series(planted)


def test_signature_is_a_unit_vector():
    """Norma 1 e o que separa modo de severidade -- e a premissa do agrupamento."""
    rng = np.random.default_rng(0)
    train = _unit_frame(1, life=200, drift=np.array([5.0, 1.0, 0.0, 0.0]), rng=rng)
    signatures = build_signatures(train, FEATURES)

    assert np.linalg.norm(signatures.iloc[0].to_numpy()) == pytest.approx(1.0)


def test_signature_captures_direction_not_severity():
    """Dois motores com a mesma falha e severidades diferentes tem a MESMA assinatura.

    Se a magnitude vazasse, o k-means separaria "degradou muito" de "degradou
    pouco" -- que nao e a pergunta.
    """
    rng = np.random.default_rng(0)
    mild = _unit_frame(1, life=200, drift=np.array([1.0, 1.0, 0.0, 0.0]), rng=rng)
    severe = _unit_frame(2, life=200, drift=np.array([9.0, 9.0, 0.0, 0.0]), rng=rng)
    signatures = build_signatures(pd.concat([mild, severe]), FEATURES)

    cosine = float(signatures.loc[1].to_numpy() @ signatures.loc[2].to_numpy())
    assert cosine > 0.99


def test_units_without_a_healthy_baseline_are_dropped():
    """Sem regiao saudavel propria, a subtracao mede o nivel do motor, nao a mudanca."""
    rng = np.random.default_rng(0)
    short = _unit_frame(1, life=HEALTHY_RUL_MIN - 10, drift=np.array([1.0, 0.0, 0.0, 0.0]), rng=rng)
    long = _unit_frame(2, life=300, drift=np.array([1.0, 0.0, 0.0, 0.0]), rng=rng)

    signatures = build_signatures(pd.concat([short, long]), FEATURES)
    assert signatures.index.tolist() == [2]


def test_signature_uses_the_end_of_life_window():
    """A janela de fim de vida precisa ser os ULTIMOS ciclos, nao os primeiros."""
    rng = np.random.default_rng(0)
    train = _unit_frame(1, life=300, drift=np.array([0.0, 0.0, 5.0, 0.0]), rng=rng)
    signatures = build_signatures(train, FEATURES)

    # A deriva plantada esta em s3: e ele que precisa dominar a assinatura.
    assert signatures.loc[1].idxmax() == "s3_z"
    assert len(train.tail(EOL_WINDOW)) == EOL_WINDOW


def test_clustering_recovers_planted_modes(two_mode_fleet, monkeypatch):
    train, planted = two_mode_fleet
    # Reamostragens reduzidas: o teste valida a logica, nao a precisao do nulo.
    monkeypatch.setattr("engineering.ml.fault_modes.N_BOOTSTRAP", 20)
    monkeypatch.setattr("engineering.ml.fault_modes.N_NULL_DRAWS", 20)

    result = cluster_fault_modes(train, FEATURES)

    assert adjusted_rand_score(planted.loc[result.labels.index], result.labels) == 1.0
    assert result.beats_null
    assert result.is_stable


def test_validation_rejects_a_structureless_cloud(monkeypatch):
    """O teste mais importante: sem estrutura, o veredito precisa ser negativo.

    O k-means devolve 2 grupos de qualquer jeito. Se o nulo parametrico nao
    reprovasse este caso, ele nao estaria validando nada e o relatorio
    afirmaria dois modos em cima de ruido.
    """
    monkeypatch.setattr("engineering.ml.fault_modes.N_BOOTSTRAP", 20)
    monkeypatch.setattr("engineering.ml.fault_modes.N_NULL_DRAWS", 20)

    rng = np.random.default_rng(0)
    frames = [
        _unit_frame(unit, life=200 + unit, drift=rng.normal(scale=3.0, size=4), rng=rng)
        for unit in range(1, 41)
    ]
    result = cluster_fault_modes(pd.concat(frames, ignore_index=True), FEATURES)

    assert not result.beats_null


def test_nesting_purity_is_one_when_the_finer_partition_is_nested():
    """k maior que apenas subdivide os modos nao contradiz a hipotese de 2 modos."""
    # Dois blocos bem separados; o bloco da direita tem duas sub-nuvens.
    X = np.array([[0.0, 0.0]] * 20 + [[10.0, 0.0]] * 10 + [[10.0, 5.0]] * 10)
    reference = np.array([0] * 20 + [1] * 20)

    assert _k_relationship(X, reference, best_k=3, k=2) == pytest.approx(1.0)


def test_nesting_purity_is_none_when_there_is_nothing_finer():
    assert _k_relationship(np.zeros((10, 2)), np.zeros(10, dtype=int), best_k=2, k=2) is None
