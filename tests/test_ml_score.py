"""Testes da camada de inferencia (pontuacao da frota em operacao).

Roda inteiramente offline: o modelo de RUL e sempre um dublê injetado via
monkeypatch em `score.load_rul_model`, e o detector de anomalia / k-means
rodam de verdade sobre dados sinteticos pequenos -- sao calculo local, nao
rede. O que se protege aqui e sobretudo o encaixe entre as tres previsoes e o
grao de saida: um erro de junção (`merge`) ou de agrupamento por unidade nao
levanta excecao, so embaralha ou perde linhas em silencio, e a tabela que sai
daqui alimenta `mart_asset_health` sem checagem humana no meio.
"""
import numpy as np
import pandas as pd
import pytest

from engineering.ml import score
from engineering.ml.anomaly import HEALTHY_RUL_MIN
from engineering.ml.dataset import build_dataset

FEATURES = ["s1_z", "s2_z", "s3_z", "s4_z"]


def _life_frame(unit: int, split: str, life: int, drift: np.ndarray, rng: np.random.Generator) -> pd.DataFrame:
    """Historico completo de uma unidade: saudavel ate HEALTHY_RUL_MIN, depois deriva para `drift`.

    `life` e o tamanho da vida INTEIRA simulada (ate a falha), nao o numero de
    ciclos observados -- quem trunca para simular uma unidade de teste ainda
    em operacao e o chamador, cortando as primeiras `observed` linhas. E assim
    que o RUL_FD004 real funciona: o rotulo de RUL de cada ciclo vem da vida
    inteira conhecida, mesmo quando so um prefixo dela e observado.
    """
    rul = np.arange(life, 0, -1, dtype=float)
    severity = np.clip((HEALTHY_RUL_MIN - rul) / HEALTHY_RUL_MIN, 0, None)[:, None]
    values = severity * drift[None, :] + rng.normal(scale=0.05, size=(life, len(drift)))
    return pd.DataFrame(
        {
            "cycle_id": [f"{split}-{unit}-{t}" for t in range(1, life + 1)],
            "unit_number": unit,
            "dataset_split": split,
            "asset_id": f"EQ-{split}-{unit}",
            "operating_regime": "0|0.00|100",
            "is_unseen_regime": False,
            "time_in_cycles": np.arange(1, life + 1),
            "rul_raw": rul,
            "rul_capped": np.minimum(rul, 125.0),
            **{f: values[:, i] for i, f in enumerate(FEATURES)},
        }
    )


def _truncate(unit_life: pd.DataFrame, observed: int) -> pd.DataFrame:
    """Mantem so os primeiros `observed` ciclos -- simula a unidade de teste ainda em operacao."""
    return unit_life[unit_life["time_in_cycles"] <= observed].copy()


@pytest.fixture
def fleet():
    """6 unidades de treino (2 direcoes de deriva, para o k-means ter o que separar) + 2 de teste.

    Teste unit 101 e truncada cedo (observed=50, life=300): no ciclo 50 o RUL
    verdadeiro e 251, ainda bem acima de HEALTHY_RUL_MIN -- a unidade nunca
    saiu da regiao saudavel. Unit 102 e truncada tarde (observed=280, life=300):
    RUL verdadeiro 21, fundo da degradacao. As duas existem para o teste que
    compara `fault_mode_deviation` entre uma unidade que degradou e uma que
    mal saiu da linha de base.
    """
    rng = np.random.default_rng(0)
    modes = {0: np.array([3.0, 3.0, 0.0, 0.0]), 1: np.array([0.0, 0.0, 3.0, 3.0])}

    train_frames = [
        _life_frame(unit, "train", life=200 + unit, drift=modes[unit % 2], rng=rng) for unit in range(1, 7)
    ]

    unit_101 = _truncate(_life_frame(101, "test", life=300, drift=modes[0], rng=rng), observed=50)
    unit_102 = _truncate(_life_frame(102, "test", life=300, drift=modes[0], rng=rng), observed=280)

    features = pd.concat(train_frames + [unit_101, unit_102], ignore_index=True)
    return build_dataset(features)


class _FakeRulModel:
    """Modelo dublê: devolve valores fixos, um por unidade de teste, na ordem de `data.X_test`."""

    def __init__(self, predictions: list[float]):
        self.predictions = predictions

    def predict(self, X):
        assert len(X) == len(self.predictions), "dublê chamado com um numero de linhas inesperado"
        return np.array(self.predictions)


def _patch_model(monkeypatch, predictions, name="modelo_falso", version="7"):
    monkeypatch.setattr(score, "load_rul_model", lambda: (_FakeRulModel(predictions), name, version))


def test_output_has_one_row_per_asset_with_the_last_observed_cycle(fleet, monkeypatch):
    """O grao e um registro por asset_id, e scored_at_cycle e o ULTIMO ciclo observado.

    Se a pontuacao usasse a base errada (ex: test_source inteiro em vez do
    ultimo ciclo de cada unidade), a tabela sairia com uma linha por CICLO em
    vez de por ATIVO -- o dbt quebraria ou, pior, agregaria errado em silencio.
    """
    _patch_model(monkeypatch, [50.0, 20.0])
    result = score.score_fleet(fleet)

    assert sorted(result["asset_id"]) == sorted(["EQ-test-101", "EQ-test-102"])
    by_asset = result.set_index("asset_id")
    assert by_asset.loc["EQ-test-101", "scored_at_cycle"] == 50
    assert by_asset.loc["EQ-test-102", "scored_at_cycle"] == 280


def test_train_units_are_absent_from_the_output(fleet, monkeypatch):
    """Unidades de treino sao historico ate a falha, nao frota em operacao -- nao podem aparecer aqui.

    Um vazamento de unidade de treino na saida inflaria mart_asset_health com
    motores que ja nao existem, misturando ativos reais com o material usado
    so para ajustar modelo/detector/agrupamento.
    """
    _patch_model(monkeypatch, [50.0, 20.0])
    result = score.score_fleet(fleet)

    assert set(result["unit_number"]) == {101, 102}


def test_predicted_rul_is_clipped_to_the_training_cap(fleet, monkeypatch):
    """RUL vive em [0, 125] por construcao (ADR 0006) -- o regressor nao sabe disso sozinho.

    Sem o clip, um modelo real (nao so o dublê) podia devolver negativo perto
    do fim de vida ou um valor acima do teto por ruido, e esses numeros
    vazariam para um dashboard de manutencao como se fossem confiaveis.
    """
    _patch_model(monkeypatch, [-10.0, 500.0])
    result = score.score_fleet(fleet)

    assert result["predicted_rul"].min() == pytest.approx(0.0)
    assert result["predicted_rul"].max() == pytest.approx(125.0)


def test_fault_mode_deviation_is_larger_for_a_degraded_unit(fleet, monkeypatch):
    """A norma pre-normalizacao precisa distinguir 'degradou' de 'mal saiu da linha de base'.

    E o que sustenta a leitura de confiabilidade da atribuicao de cluster: se
    a norma nao separasse os dois casos, `fault_mode_deviation` seria so um
    numero decorativo na tabela, e um operador confiaria igualmente num
    cluster atribuido a uma unidade que nunca degradou.
    """
    _patch_model(monkeypatch, [50.0, 20.0])
    result = score.score_fleet(fleet).set_index("asset_id")

    barely_degraded = result.loc["EQ-test-101", "fault_mode_deviation"]
    degraded = result.loc["EQ-test-102", "fault_mode_deviation"]
    assert degraded > barely_degraded * 5


def test_cycles_since_alarm_is_consistent_with_the_alarm_cycle(fleet, monkeypatch):
    """cycles_since_alarm precisa ser exatamente scored_at_cycle - anomaly_alarm_cycle.

    Um desalinhamento aqui nao quebraria a execucao -- so reportaria uma
    antecedencia errada para a equipe de manutencao, silenciosamente.
    """
    _patch_model(monkeypatch, [50.0, 20.0])
    result = score.score_fleet(fleet).set_index("asset_id")

    degraded = result.loc["EQ-test-102"]
    if degraded["anomaly_alarm"]:
        assert degraded["cycles_since_alarm"] == degraded["scored_at_cycle"] - degraded["anomaly_alarm_cycle"]
    else:
        pytest.skip("detector nao alarmou para esta semente; nada a comparar")


def test_no_alarm_leaves_the_cycle_columns_null(fleet, monkeypatch):
    """Sem alarme, anomaly_alarm e falso e as colunas de ciclo ficam nulas -- nunca um numero arbitrario.

    Um zero ou um NaN mal tratado aqui poderia ser lido como 'alarmou no ciclo
    0', o que e uma afirmacao falsa e enganosa para quem consome a tabela.
    """
    _patch_model(monkeypatch, [50.0, 20.0])
    result = score.score_fleet(fleet).set_index("asset_id")

    barely_degraded = result.loc["EQ-test-101"]
    assert not barely_degraded["anomaly_alarm"]
    assert pd.isna(barely_degraded["anomaly_alarm_cycle"])
    assert pd.isna(barely_degraded["cycles_since_alarm"])


def test_model_provenance_columns_are_populated(fleet, monkeypatch):
    """Uma previsao sem nome+versao do modelo nao e auditavel um mes depois."""
    _patch_model(monkeypatch, [50.0, 20.0], name="cmapss_rul_regressor", version="12")
    result = score.score_fleet(fleet)

    assert (result["rul_model_name"] == "cmapss_rul_regressor").all()
    assert (result["rul_model_version"] == "12").all()
