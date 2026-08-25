"""Testes da API HTTP (Fase 4).

Roda inteiramente offline, como o resto da suite: o repositorio e trocado por
um duble em memoria via `app.dependency_overrides`, e o carregador de modelo
(`engineering.ml.score.load_rul_model`) e trocado via monkeypatch. Nenhum
teste aqui toca Postgres nem MLflow -- o que se protege e o encaixe entre os
handlers, o schema Pydantic e a camada (a) de consulta vs. (b) de predicao.
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from engineering.api import main
from engineering.api.repository import AssetHealthRepository
from engineering.ml import score


def _asset_row(**overrides) -> dict:
    """Uma linha valida de mart_asset_health, com todos os campos do contrato preenchidos.

    `overrides` deixa cada teste mexer so no que importa para ele, sem
    reescrever o payload inteiro -- e assim que se garante que um teste de
    filtro, por exemplo, nao esconde um campo faltante em outro lugar do
    schema.
    """
    row = {
        "asset_id": "EQ-test-101",
        "equipment_type": "turbofan",
        "plant_code": "PLANT-01",
        "functional_location": "FL-01",
        "criticality": "high",
        "scored_at_cycle": 200,
        "predicted_rul": 45.0,
        "anomaly_alarm": False,
        "anomaly_alarm_cycle": None,
        "cycles_since_alarm": None,
        "fault_mode_cluster": 0,
        "fault_mode_deviation": 1.2,
        "risk_band": "alto",
        "mtbf_days": 30.0,
        "mttr_hours": 5.0,
        "availability_pct": 98.5,
        "failure_rate_per_year": 2.1,
        "n_failures_total": 3,
        "total_cost": 15000.0,
        "cost_per_downtime_hour": 500.0,
        "total_production_lost": 120.0,
        "rul_model_name": "cmapss_rul_regressor",
        "rul_model_version": "3",
        "scored_at": datetime(2026, 8, 1, tzinfo=UTC),
        "priority_tier": "P1",
        "priority_rank": 1,
    }
    row.update(overrides)
    return row


class _BoomRepository:
    """Levanta excecao em qualquer metodo -- prova que um handler nao chamou o repositorio."""

    def get_asset(self, *a, **k):
        raise AssertionError("repositorio nao deveria ter sido chamado")

    def maintenance_queue(self, *a, **k):
        raise AssertionError("repositorio nao deveria ter sido chamado")

    def fleet_summary(self, *a, **k):
        raise AssertionError("repositorio nao deveria ter sido chamado")


class _FakeRepository:
    """Filtra e ordena em Python a mesma logica que `AssetHealthRepository` delega ao SQL.

    Reimplementar o filtro aqui (em vez de so devolver uma lista fixa) e o que
    torna o teste de `/maintenance-queue` capaz de provar que os query params
    chegam de fato ate o repositorio, e nao so que o handler devolve o que
    recebe.
    """

    def __init__(self, rows: list[dict]):
        self.rows = rows

    def get_asset(self, asset_id: str) -> dict | None:
        return next((r for r in self.rows if r["asset_id"] == asset_id), None)

    def maintenance_queue(self, limit, tier=None, plant_code=None, only_alarmed=None) -> list[dict]:
        result = self.rows
        if tier is not None:
            result = [r for r in result if r["priority_tier"] == tier]
        if plant_code is not None:
            result = [r for r in result if r["plant_code"] == plant_code]
        if only_alarmed is not None:
            result = [r for r in result if r["anomaly_alarm"] == only_alarmed]
        result = sorted(result, key=lambda r: r["priority_rank"])
        return result[:limit]

    def fleet_summary(self) -> dict:
        by_tier: dict[str, int] = {}
        by_risk: dict[str, int] = {}
        for r in self.rows:
            by_tier[r["priority_tier"]] = by_tier.get(r["priority_tier"], 0) + 1
            by_risk[r["risk_band"]] = by_risk.get(r["risk_band"], 0) + 1
        return {
            "total_assets": len(self.rows),
            "by_priority_tier": by_tier,
            "by_risk_band": by_risk,
            "assets_in_alarm": sum(1 for r in self.rows if r["anomaly_alarm"]),
        }


class _FakeRulModel:
    """Modelo dubles: devolve um valor fixo para qualquer entrada."""

    def __init__(self, value: float):
        self.value = value

    def predict(self, X):
        import numpy as np

        return np.full(len(X), self.value)


@pytest.fixture(autouse=True)
def _reset_model_cache():
    """`_model_state` e um cache de processo -- sem reset, um teste vazaria o modelo/erro do anterior."""
    main._model_state.reset()
    yield
    main._model_state.reset()


@pytest.fixture
def client():
    return TestClient(main.app)


def _override_repository(fake_repository) -> None:
    main.app.dependency_overrides[main.get_repository] = lambda: fake_repository


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    main.app.dependency_overrides.clear()


def test_health_does_not_touch_the_repository(client):
    """`/health` precisa responder mesmo com o repositorio quebrado -- e o proprio sentido de liveness.

    Se o handler chamasse o repositorio, o `_BoomRepository` levantaria
    AssertionError e o teste falharia -- e assim que se prova a ausencia de
    dependencia, nao so que a rota devolveu 200.
    """
    _override_repository(_BoomRepository())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_get_asset_returns_the_expected_payload(client):
    """`/assets/{id}` devolve exatamente a linha do mart, serializada pelo schema."""
    _override_repository(_FakeRepository([_asset_row(asset_id="EQ-test-101", predicted_rul=45.0)]))

    response = client.get("/assets/EQ-test-101")

    assert response.status_code == 200
    body = response.json()
    assert body["asset_id"] == "EQ-test-101"
    assert body["predicted_rul"] == 45.0
    assert body["priority_tier"] == "P1"


def test_get_asset_404_explains_the_train_test_split(client):
    """404 precisa dizer POR QUE o ativo nao aparece -- e a duvida obvia de quem chama.

    Sem essa explicacao, quem integra a API assume bug (ativo 'sumiu') em vez
    de entender que unidades de treino nunca entram no mart por desenho.
    """
    _override_repository(_FakeRepository([]))

    response = client.get("/assets/EQ-train-1")

    assert response.status_code == 404
    detail = response.json()["detail"]
    assert "train" in detail
    assert "test" in detail


def test_maintenance_queue_respects_limit(client):
    """`limit` precisa reduzir de fato o numero de linhas devolvidas, nao so aceitar o parametro."""
    rows = [_asset_row(asset_id=f"EQ-test-{i}", priority_rank=i) for i in range(1, 11)]
    _override_repository(_FakeRepository(rows))

    response = client.get("/maintenance-queue", params={"limit": 3})

    assert response.status_code == 200
    assert len(response.json()) == 3


def test_maintenance_queue_filters_by_tier(client):
    """O filtro por tier precisa de fato reduzir a fila -- nao ser um parametro decorativo."""
    rows = [
        _asset_row(asset_id="EQ-test-1", priority_tier="P1", priority_rank=1),
        _asset_row(asset_id="EQ-test-2", priority_tier="P3", priority_rank=2),
    ]
    _override_repository(_FakeRepository(rows))

    response = client.get("/maintenance-queue", params={"tier": "P1"})

    body = response.json()
    assert len(body) == 1
    assert body[0]["asset_id"] == "EQ-test-1"


def test_maintenance_queue_limit_above_max_is_rejected(client):
    """Sem teto, uma chamada distraida ('limit=100000') puxaria a frota inteira de uma vez."""
    _override_repository(_FakeRepository([_asset_row()]))

    response = client.get("/maintenance-queue", params={"limit": 500})

    assert response.status_code == 422


def test_fleet_summary_aggregates_correctly(client):
    """Os cartoes de topo do dashboard dependem dessas contagens baterem exatamente."""
    rows = [
        _asset_row(asset_id="EQ-1", priority_tier="P1", risk_band="critico", anomaly_alarm=True),
        _asset_row(asset_id="EQ-2", priority_tier="P1", risk_band="alto", anomaly_alarm=False),
        _asset_row(asset_id="EQ-3", priority_tier="P4", risk_band="baixo", anomaly_alarm=False),
    ]
    _override_repository(_FakeRepository(rows))

    response = client.get("/fleet-summary")

    assert response.status_code == 200
    body = response.json()
    assert body["total_assets"] == 3
    assert body["by_priority_tier"] == {"P1": 2, "P4": 1}
    assert body["by_risk_band"] == {"critico": 1, "alto": 1, "baixo": 1}
    assert body["assets_in_alarm"] == 1


def test_predict_returns_rul_with_model_provenance(client, monkeypatch):
    """`/predict` precisa devolver o numero JUNTO com nome+versao do modelo -- sem isso nao e auditavel."""
    monkeypatch.setattr(score, "load_rul_model", lambda: (_FakeRulModel(42.0), "cmapss_rul_regressor", "9"))

    response = client.post("/predict", json={"features": {"s2_z": 0.5, "s3_z": -1.2}})

    assert response.status_code == 200
    body = response.json()
    assert body["predicted_rul"] == 42.0
    assert body["rul_model_name"] == "cmapss_rul_regressor"
    assert body["rul_model_version"] == "9"


def test_predict_clips_out_of_range_predictions(client, monkeypatch):
    """RUL vive em [0, 125] por construcao (ADR 0006) -- vale tambem na API, nao so em score.py.

    Sem o clip aqui, um modelo real perto do fim de vida (negativo) ou com
    ruido (acima do teto) vazaria numeros nao confiaveis para quem chama a API.
    """
    monkeypatch.setattr(score, "load_rul_model", lambda: (_FakeRulModel(-10.0), "modelo_falso", "1"))
    low = client.post("/predict", json={"features": {"s2_z": 0.1}})
    assert low.json()["predicted_rul"] == pytest.approx(score.RUL_CLIP_MIN)

    main._model_state.reset()
    monkeypatch.setattr(score, "load_rul_model", lambda: (_FakeRulModel(500.0), "modelo_falso", "1"))
    high = client.post("/predict", json={"features": {"s2_z": 0.1}})
    assert high.json()["predicted_rul"] == pytest.approx(score.RUL_CLIP_MAX)


def test_predict_503_when_registry_unreachable_but_query_endpoints_still_work(client, monkeypatch):
    """O teste mais importante do arquivo: o registry fora do ar so pode derrubar `/predict`.

    Se um erro no carregamento do modelo (cache incluido) vazasse para os
    endpoints de consulta -- por exemplo, se `/predict` e `/assets/{id}`
    compartilhassem alguma inicializacao -- a API inteira ficaria inutil so
    porque o MLflow esta fora do ar, quando so a predicao sob demanda depende
    dele.
    """

    def _boom():
        raise RuntimeError("MLflow Model Registry indisponivel (dublê de teste)")

    monkeypatch.setattr(score, "load_rul_model", _boom)
    _override_repository(_FakeRepository([_asset_row(asset_id="EQ-test-101")]))

    predict_response = client.post("/predict", json={"features": {"s2_z": 0.1}})
    assert predict_response.status_code == 503
    assert "MLflow" in predict_response.json()["detail"] or "indisponivel" in predict_response.json()["detail"]

    assert client.get("/health").status_code == 200
    assert client.get("/assets/EQ-test-101").status_code == 200
    assert client.get("/maintenance-queue").status_code == 200
    assert client.get("/fleet-summary").status_code == 200


def test_repository_default_provider_returns_asset_health_repository():
    """`get_repository` (o provider default injetado via Depends) precisa devolver o repositorio real.

    Protege contra um erro bobo -- trocar o provider por um duble esquecido em
    codigo -- que so apareceria em producao, nunca nos testes que substituem
    via dependency_overrides.
    """
    assert isinstance(main.get_repository(), AssetHealthRepository)
