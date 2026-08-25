"""Testes da deteccao de anomalia.

O que se protege aqui e sobretudo a **regra de alarme**: um erro de indice ou
de ordem nela nao levanta excecao, so muda o numero de ciclos de antecedencia
reportado -- exatamente a metrica em que a analise se apoia.
"""

import numpy as np
import pandas as pd
import pytest

from engineering.ml.anomaly import (
    HEALTHY_RUL_MIN,
    AlarmRule,
    Mahalanobis,
    MeanAbsZ,
    PcaResidual,
    _unit_outcome,
    build_detectors,
    first_alarm_position,
    select_best,
    smooth,
)


def test_smoothing_is_causal():
    """Um pico no fim nao pode alterar os valores anteriores.

    Se alterasse, a antecedencia medida incluiria informacao que o operador
    ainda nao teria no momento do alarme -- vazamento do futuro, silencioso.
    """
    base = np.zeros(10)
    spiked = base.copy()
    spiked[-1] = 100.0

    assert smooth(base, 0.3)[:-1].tolist() == smooth(spiked, 0.3)[:-1].tolist()


def test_alarm_requires_consecutive_cycles_above_threshold():
    """Picos isolados sao ruido de sensor, nao degradacao."""
    intermittent = np.array([0, 9, 0, 9, 0, 9, 0], dtype=float)
    assert first_alarm_position(intermittent, threshold=1.0, persistence=3) is None


def test_alarm_fires_at_the_cycle_that_confirms_persistence():
    """O alarme dispara no ULTIMO ciclo da sequencia, nao no primeiro.

    Creditar o primeiro inflaria a antecedencia com ciclos que o operador
    ainda nao teria visto no momento em que a regra dispara.
    """
    scores = np.array([0, 0, 9, 9, 9, 9], dtype=float)
    assert first_alarm_position(scores, threshold=1.0, persistence=3) == 4


def test_no_alarm_when_series_is_shorter_than_persistence():
    assert first_alarm_position(np.array([9.0, 9.0]), threshold=1.0, persistence=5) is None


def test_alarm_in_the_healthy_region_counts_as_false():
    """Nao ha degradacao a detectar com RUL alto: o alarme e falso por construcao."""
    n = 10
    unit = pd.DataFrame({"rul_raw": np.full(n, HEALTHY_RUL_MIN + 50.0)})
    outcome = _unit_outcome(unit, np.full(n, 99.0), threshold=1.0, rule=AlarmRule(persistence=3))

    assert outcome["alarmed"]
    assert outcome["false_alarm"]


def test_lead_time_is_the_rul_at_the_alarm():
    rul = np.arange(60, 0, -1, dtype=float)
    unit = pd.DataFrame({"rul_raw": rul})
    scores = np.where(rul <= 20, 99.0, 0.0)

    outcome = _unit_outcome(unit, scores, threshold=1.0, rule=AlarmRule(ewma_alpha=1.0, persistence=3))

    assert outcome["alarmed"] and not outcome["false_alarm"]
    # Alarme no 3o ciclo da sequencia acima do limiar: RUL 20 -> 19 -> 18.
    assert outcome["lead_time"] == pytest.approx(18.0)


@pytest.mark.parametrize("name", list(build_detectors()))
def test_every_detector_scores_the_anomalous_row_higher(name):
    """Contrato comum: maior score = mais anomalo. Sem isso, AUC e limiar invertem."""
    rng = np.random.default_rng(0)
    healthy = rng.normal(size=(500, 4))
    anomalous = np.full((1, 4), 8.0)

    detector = build_detectors()[name].fit(healthy)
    assert detector.score(anomalous)[0] > np.quantile(detector.score(healthy), 0.99)


def test_mahalanobis_catches_what_the_mean_absolute_z_misses():
    """A justificativa do detector: os sensores do C-MAPSS sao correlacionados.

    Uma leitura em que dois sensores que sempre andam juntos se separam e
    anomala mesmo com |z| pequeno em ambos. So a covariancia enxerga isso -- e
    se nao enxergasse, o detector nao pagaria o proprio custo sobre o piso.
    """
    rng = np.random.default_rng(0)
    shared = rng.normal(size=2000)
    healthy = np.column_stack([shared, shared + rng.normal(scale=0.05, size=2000)])
    # Cada sensor dentro da faixa normal, mas em direcoes opostas.
    broken_correlation = np.array([[1.5, -1.5]])

    maha = Mahalanobis().fit(healthy)
    plain = MeanAbsZ().fit(healthy)

    def percentile_of(detector):
        return float((detector.score(healthy) < detector.score(broken_correlation)[0]).mean())

    assert percentile_of(maha) > 0.999
    assert percentile_of(plain) < 0.99


def test_pca_residual_ignores_deviation_inside_the_healthy_subspace():
    """O residuo mede saida do subespaco, nao distancia ao centro.

    E a diferenca de comportamento entre PcaResidual e Mahalanobis, e o motivo
    de os dois estarem na comparacao em vez de so um.
    """
    rng = np.random.default_rng(0)
    shared = rng.normal(size=1000)
    healthy = np.column_stack([shared, shared * 2.0])

    pca = PcaResidual(variance_kept=0.99).fit(healthy)
    along_subspace = np.array([[5.0, 10.0]])  # longe do centro, DENTRO do subespaco
    off_subspace = np.array([[5.0, -10.0]])  # mesma distancia, FORA dele

    assert pca.score(off_subspace)[0] > pca.score(along_subspace)[0] * 100


def test_selection_treats_false_alarm_as_a_constraint_not_a_score():
    """Antecedencia enorme nao compra um detector que dispara na frota saudavel."""
    summary = pd.DataFrame(
        [
            {"detector": "cria_lobo", "auc": 0.99, "median_lead_time": 90.0, "false_alarm_rate": 0.40},
            {"detector": "confiavel", "auc": 0.95, "median_lead_time": 30.0, "false_alarm_rate": 0.05},
        ]
    )
    assert select_best(summary, max_false_alarm_rate=0.10)["detector"] == "confiavel"


def test_selection_falls_back_when_nobody_fits_the_budget():
    """Nao pode devolver vazio: o relatorio precisa recomendar algo e dizer o problema."""
    summary = pd.DataFrame(
        [
            {"detector": "ruim", "auc": 0.9, "median_lead_time": 90.0, "false_alarm_rate": 0.80},
            {"detector": "menos_ruim", "auc": 0.8, "median_lead_time": 10.0, "false_alarm_rate": 0.30},
        ]
    )
    assert select_best(summary, max_false_alarm_rate=0.10)["detector"] == "menos_ruim"
