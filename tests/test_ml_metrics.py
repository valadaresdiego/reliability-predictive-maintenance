import numpy as np
import pytest

from engineering.ml.metrics import cmapss_score, evaluate, rmse


def test_rmse_is_zero_for_perfect_prediction():
    y = np.array([10.0, 50.0, 125.0])
    assert rmse(y, y) == pytest.approx(0.0)


def test_cmapss_score_is_zero_for_perfect_prediction():
    y = np.array([10.0, 50.0, 125.0])
    assert cmapss_score(y, y) == pytest.approx(0.0)


def test_cmapss_score_penalizes_late_prediction_more_than_early():
    """A assimetria e a razao de existir desta metrica.

    Prever RUL maior que o real (atrasado) significa a turbina falhar antes da
    manutencao chegar; prever menor (antecipado) so adianta uma intervencao.
    Erros de mesma magnitude precisam pesar diferente.
    """
    y_true = np.array([50.0])
    magnitude = 20.0

    early = cmapss_score(y_true, y_true - magnitude)
    late = cmapss_score(y_true, y_true + magnitude)

    assert late > early


def test_cmapss_score_grows_monotonically_with_error():
    y_true = np.array([50.0])
    errors = [5.0, 10.0, 20.0, 40.0]
    scores = [cmapss_score(y_true, y_true + e) for e in errors]
    assert scores == sorted(scores)


def test_rmse_treats_early_and_late_symmetrically():
    """Contraste deliberado com o score: e por isso que as duas sao reportadas."""
    y_true = np.array([50.0])
    assert rmse(y_true, y_true - 20) == pytest.approx(rmse(y_true, y_true + 20))


def test_evaluate_normalizes_score_by_sample_count():
    """O score bruto e uma soma, entao so o per_unit e comparavel entre conjuntos."""
    y_true = np.array([50.0, 50.0, 50.0, 50.0])
    y_pred = y_true + 10.0

    m = evaluate(y_true, y_pred)

    assert m["n"] == 4
    assert m["cmapss_score_per_unit"] == pytest.approx(m["cmapss_score"] / 4)
    single = evaluate(y_true[:1], y_pred[:1])
    assert single["cmapss_score_per_unit"] == pytest.approx(m["cmapss_score_per_unit"])
