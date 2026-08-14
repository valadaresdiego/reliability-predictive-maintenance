"""Testes da politica de promocao.

A regra decide o que vai para producao, e um erro aqui nao levanta excecao --
so coloca o modelo errado servindo, com o relatorio anunciando outro.
"""
import pandas as pd
import pytest

from engineering.ml.promotion import (
    SEQUENCE,
    SERVING_SCORE_TOLERANCE,
    TABULAR,
    promotion_rationale,
    select_serving_model,
)


def _summary(rows):
    return pd.DataFrame(
        [{"model": m, "family": f, "test_cmapss_score": s} for m, f, s in rows]
    )


def test_cheaper_model_wins_when_practically_tied():
    """O caso real que motivou a regra: LSTM 1,1% melhor nao paga a janela de 30 ciclos."""
    summary = _summary([("lstm", SEQUENCE, 5554.0), ("gbt", TABULAR, 5614.0), ("catboost", TABULAR, 6088.0)])
    assert select_serving_model(summary)["model"] == "gbt"


def test_sequential_wins_when_the_margin_is_real():
    """A tolerancia nao pode virar um veto permanente ao modelo sequencial.

    Se ela vetasse, a regra seria um hardcode disfarcado de politica.
    """
    summary = _summary([("lstm", SEQUENCE, 4000.0), ("gbt", TABULAR, 5614.0)])
    assert select_serving_model(summary)["model"] == "lstm"


def test_model_just_outside_the_tolerance_is_not_eligible():
    """Fronteira exata: equivalencia pratica precisa ter um limite verificavel."""
    best = 1000.0
    inside = _summary([("lstm", SEQUENCE, best), ("gbt", TABULAR, best * (1 + SERVING_SCORE_TOLERANCE))])
    outside = _summary(
        [("lstm", SEQUENCE, best), ("gbt", TABULAR, best * (1 + SERVING_SCORE_TOLERANCE) + 1)]
    )

    assert select_serving_model(inside)["model"] == "gbt"
    assert select_serving_model(outside)["model"] == "lstm"


def test_cheapest_among_equivalents_still_uses_the_score_to_break_ties():
    """Dois tabulares empatados em custo: decide o score, nao a ordem da tabela."""
    summary = _summary([("gbt", TABULAR, 5614.0), ("catboost", TABULAR, 5600.0)])
    assert select_serving_model(summary)["model"] == "catboost"


def test_baseline_never_gets_promoted():
    """O piso de comparacao esta longe demais para entrar na tolerancia -- por construcao."""
    summary = _summary(
        [("gbt", TABULAR, 5614.0), ("lstm", SEQUENCE, 5554.0), ("baseline_mean", TABULAR, 189682.0)]
    )
    assert select_serving_model(summary)["model"] == "gbt"


def test_perfect_score_does_not_collapse_the_tolerance():
    """Score 0 zera a margem multiplicativa; o melhor precisa continuar elegivel a si mesmo."""
    summary = _summary([("lstm", SEQUENCE, 0.0), ("gbt", TABULAR, 10.0)])
    assert select_serving_model(summary)["model"] == "lstm"


def test_rationale_reports_the_trade_when_there_is_one():
    summary = _summary([("lstm", SEQUENCE, 5554.0), ("gbt", TABULAR, 5614.0)])
    r = promotion_rationale(summary)

    assert r["traded_complexity"]
    assert r["promoted"]["model"] == "gbt"
    assert r["best_by_score"]["model"] == "lstm"
    assert r["gap_to_best"] == pytest.approx((5614.0 - 5554.0) / 5554.0)


def test_rationale_reports_no_trade_when_the_best_is_also_the_cheapest():
    """O relatorio precisa saber a diferenca: sem isso explicaria um dilema inexistente."""
    r = promotion_rationale(_summary([("gbt", TABULAR, 5554.0), ("lstm", SEQUENCE, 6600.0)]))

    assert not r["traded_complexity"]
    assert r["gap_to_best"] == pytest.approx(0.0)
