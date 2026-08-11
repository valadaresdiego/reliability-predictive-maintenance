"""Testes do relatorio versionado de resultados.

O relatorio existe justamente para que os numeros publicados nao dependam de
transcricao manual -- entao ele precisa ser testado como qualquer outra parte
do produto.
"""
import pandas as pd
import pytest

from engineering.ml.report import build_report


@pytest.fixture
def summary():
    """Ja ordenado por test_rmse, como sai de train.run()."""
    return pd.DataFrame(
        [
            {
                "model": "gbt",
                "cv_rmse": 15.88,
                "test_rmse": 28.34,
                "test_capped_rmse": 17.33,
                "test_mae": 20.84,
                "test_cmapss_score": 5613.53,
            },
            {
                "model": "baseline_mean",
                "cv_rmse": 40.66,
                "test_rmse": 54.90,
                "test_capped_rmse": 45.57,
                "test_mae": 46.75,
                "test_cmapss_score": 189682.82,
            },
        ]
    )


@pytest.fixture
def context():
    return {
        "generated_at": "2026-01-01 00:00 UTC",
        "git_revision": "abc1234",
        "n_train_rows": 61249,
        "n_train_units": 249,
        "n_test_units": 248,
        "n_features": 49,
        "rul_cap": 125.0,
        "pct_above_cap": 27.0,
        "cv_splits": 5,
    }


def test_report_contains_every_model(summary, context):
    report = build_report(summary, context)
    for model in summary["model"]:
        assert model in report


def test_report_names_the_best_model(summary, context):
    """O melhor e o primeiro da tabela, ja ordenada por test_rmse."""
    report = build_report(summary, context)
    assert "**Melhor modelo:** `gbt`" in report


def test_report_carries_audit_context(summary, context):
    """Sem commit e dimensoes do dataset o numero nao e auditavel."""
    report = build_report(summary, context)
    assert context["git_revision"] in report
    assert context["generated_at"] in report
    assert "61.249" in report  # linhas de treino, formatadas em pt-BR
    assert "249" in report
    assert "GroupKFold(5)" in report


def test_report_warns_that_it_is_generated(summary, context):
    """Sem o aviso, alguem edita a mao e a divergencia volta."""
    report = build_report(summary, context)
    assert "ARQUIVO GERADO" in report
    assert "make train-rul" in report


def test_report_explains_the_capped_column(summary, context):
    """A coluna capada e a que mais convida a leitura errada."""
    report = build_report(summary, context)
    assert "27%" in report
    assert "125" in report


def test_numbers_use_ptbr_formatting(summary, context):
    report = build_report(summary, context)
    assert "28,34" in report  # decimal com virgula
    assert "189.682,82" in report  # milhar com ponto
