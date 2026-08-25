"""Testes da montagem de janelas para os modelos sequenciais.

Erros aqui sao silenciosos por natureza: uma janela desalinhada, invertida ou
mal preenchida nao levanta excecao -- so entrega um modelo pior, sem dizer por
que.
"""

import numpy as np
import pandas as pd
import pytest

from engineering.ml.dataset import build_dataset
from engineering.ml.sequences import (
    _pad_or_trim,
    build_sequence_dataset,
    sequence_feature_columns,
)


@pytest.fixture
def fake_features():
    """2 unidades por split. Teste truncado com 40 ciclos de RUL sobrando."""
    rows = []
    for split, units in [("train", [1, 2]), ("test", [1, 2])]:
        for unit in units:
            max_cycle = 10
            leftover = 40 if split == "test" else 0
            for t in range(1, max_cycle + 1):
                rul = (max_cycle + leftover) - t
                rows.append(
                    {
                        "cycle_id": f"{split}-{unit}-{t}",
                        "unit_number": unit,
                        "dataset_split": split,
                        "asset_id": f"EQ-{split}-{unit}",
                        "operating_regime": "0|0.00|100",
                        "is_unseen_regime": False,
                        "time_in_cycles": t,
                        "rul_raw": rul,
                        "rul_capped": min(rul, 125),
                        "s2_z": float(t),
                        "s2_roll_mean": float(t),
                        "s2_roll_std": 0.1,
                    }
                )
    return pd.DataFrame(rows)


def test_only_z_scores_feed_the_sequence_model():
    """As features moveis sao derivaveis da janela -- o LSTM as reconstroi sozinho."""
    cols = ["s2_z", "s2_roll_mean", "s2_roll_std", "s11_z", "time_in_cycles"]
    assert sequence_feature_columns(cols) == ["s2_z", "s11_z"]


def test_pad_repeats_first_reading_instead_of_zero():
    """Zero e um z-score valido (media do regime).

    Preencher com zero faria o modelo ler o padding como 'sensor em condicao
    nominal' em vez de 'sem dado'.
    """
    window = np.array([[5.0], [6.0]])
    padded = _pad_or_trim(window, 4)

    assert padded.shape == (4, 1)
    assert padded[:, 0].tolist() == [5.0, 5.0, 5.0, 6.0]


def test_trim_keeps_the_most_recent_cycles():
    """A janela termina no ciclo avaliado -- o passado distante e que se descarta."""
    window = np.arange(10).reshape(10, 1).astype(float)
    trimmed = _pad_or_trim(window, 3)
    assert trimmed[:, 0].tolist() == [7.0, 8.0, 9.0]


def test_test_set_has_one_window_per_unit(fake_features):
    data = build_dataset(fake_features)
    seq = build_sequence_dataset(data, length=5)

    assert seq.X_test.shape[0] == 2  # duas unidades de teste
    assert seq.X_test.shape[1] == 5  # janela


def test_train_has_one_window_per_cycle(fake_features):
    """Stride 1 aproveita a serie inteira, nao so o ponto final."""
    data = build_dataset(fake_features)
    seq = build_sequence_dataset(data, length=5)

    assert seq.X_train.shape[0] == len(data.train)
    assert len(seq.y_train) == len(seq.X_train)
    assert len(seq.groups_train) == len(seq.X_train)


def test_test_window_ends_at_the_last_observed_cycle(fake_features):
    """A janela precisa terminar no ponto avaliado, com o passado a esquerda."""
    data = build_dataset(fake_features)
    seq = build_sequence_dataset(data, length=5)

    # s2_z == time_in_cycles no fixture, e a unidade vai ate o ciclo 10.
    assert seq.X_test[0][-1][0] == pytest.approx(10.0)
    assert seq.X_test[0][:, 0].tolist() == [6.0, 7.0, 8.0, 9.0, 10.0]


def test_sequence_targets_match_the_tabular_ones(fake_features):
    """As duas familias precisam ser avaliadas contra exatamente o mesmo alvo."""
    data = build_dataset(fake_features)
    seq = build_sequence_dataset(data, length=5)

    assert sorted(seq.y_test.tolist()) == sorted(data.y_test.tolist())
    assert sorted(seq.y_test_capped.tolist()) == sorted(data.y_test_capped.tolist())


def test_groups_allow_splitting_by_unit(fake_features):
    """Sem grupo por unidade, janelas vizinhas vazariam entre treino e validacao."""
    data = build_dataset(fake_features)
    seq = build_sequence_dataset(data, length=5)

    assert set(seq.groups_train) == set(data.train["unit_number"])
