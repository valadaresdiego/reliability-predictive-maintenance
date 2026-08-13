"""Testes da montagem do dataset de RUL.

Roda offline sobre um DataFrame sintetico com a mesma forma do mart -- nao
toca banco, igual ao resto da suite.
"""
import numpy as np
import pandas as pd
import pytest

from engineering.ml.dataset import build_dataset


@pytest.fixture
def fake_features():
    """2 unidades de treino e 2 de teste, com 10 ciclos cada."""
    rows = []
    for split, units in [("train", [1, 2]), ("test", [1, 2])]:
        for unit in units:
            max_cycle = 10
            # Unidades de teste sao truncadas: sobra RUL no ultimo ciclo.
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
                        "time_in_cycles": t,
                        "rul_raw": rul,
                        "rul_capped": min(rul, 125),
                        "s2_z": np.float64(t) / 10,
                        "s2_roll_mean": np.float64(t) / 10,
                        "s2_roll_std": 0.1,
                    }
                )
    return pd.DataFrame(rows)


def test_test_set_has_exactly_one_row_per_unit(fake_features):
    """Protocolo do C-MAPSS: avalia-se o ultimo ciclo de cada unidade de teste."""
    data = build_dataset(fake_features)

    assert len(data.test) == fake_features.query("dataset_split == 'test'")["unit_number"].nunique()
    assert data.test["unit_number"].is_unique


def test_test_set_uses_the_last_cycle_of_each_unit(fake_features):
    data = build_dataset(fake_features)
    assert (data.test["time_in_cycles"] == 10).all()


def test_train_set_keeps_all_train_rows(fake_features):
    data = build_dataset(fake_features)
    assert len(data.train) == len(fake_features.query("dataset_split == 'train'"))
    assert set(data.train["dataset_split"]) == {"train"}


def test_identifier_and_target_columns_are_not_features(fake_features):
    """Vazamento obvio: rul_raw como feature tornaria o problema trivial."""
    data = build_dataset(fake_features)

    for leaked in ["rul_raw", "rul_capped", "cycle_id", "unit_number", "dataset_split", "asset_id"]:
        assert leaked not in data.feature_columns


def test_evaluation_target_is_uncapped_and_training_target_is_capped(fake_features):
    """Treina com teto, avalia contra o RUL verdadeiro (ver ADR 0006)."""
    data = build_dataset(fake_features)

    assert (data.y_train <= 125).all()
    # No fixture o ultimo ciclo de teste tem RUL 40, abaixo do teto; o que
    # importa e que y_test venha da coluna sem teto.
    assert data.y_test.tolist() == data.test["rul_raw"].tolist()
    assert data.y_test_capped.tolist() == data.test["rul_capped"].tolist()


def test_groups_align_with_train_rows(fake_features):
    """GroupKFold quebra se os grupos nao tiverem o mesmo comprimento das linhas."""
    data = build_dataset(fake_features)
    assert len(data.train_groups) == len(data.X_train)


def test_features_are_read_through_sqlalchemy_core(monkeypatch):
    """`load_features` NAO pode usar pandas.read_sql().

    O Airflow 2.9.x traz SQLAlchemy 1.4.x e quebra se for forcado para >=2.0,
    mas `pandas.read_sql()` so reconhece a conexao a partir da 2.0 -- com a 1.4
    ele cai no caminho de DBAPI cru e levanta "Query must be a string unless
    using sqlalchemy". O sintoma e traicoeiro: funciona no dev local (onde a
    SQLAlchemy e 2.x) e falha so dentro do container.

    Este teste fixa a regra que engineering/common/db.py ja segue desde a Fase
    1, porque a alternativa e descobrir de novo pela task vermelha.
    """
    from engineering.ml import dataset

    called = {}

    def fake_read_table(table, schema, engine=None):
        called["table"], called["schema"] = table, schema
        return pd.DataFrame({"unit_number": [1]})

    monkeypatch.setattr(dataset, "read_table", fake_read_table)
    monkeypatch.setattr(
        pd, "read_sql", lambda *a, **k: pytest.fail("load_features usou pandas.read_sql()")
    )

    dataset.load_features()

    assert called == {"table": dataset.FEATURES_TABLE, "schema": dataset.FEATURES_SCHEMA}
