"""API HTTP da Fase 4: consulta ao estado publicado da frota, e predicao sob demanda.

Dois papeis distintos convivem aqui, e a separacao importa (ver docs/phase4-serving.md):

(a) CONSULTA -- `/assets/{id}`, `/maintenance-queue`, `/fleet-summary`. Leem
    `staging_marts.mart_asset_health` atraves do `AssetHealthRepository`.
    Caminho barato, sem modelo nenhum: e o que um dashboard ou um app de campo
    bateria a cada poucos segundos.

(b) PREDICAO -- `POST /predict`. Carrega o modelo promovido do MLflow Registry
    (`engineering.ml.score.load_rul_model`) e roda inferencia sob demanda.
    Caminho caro e isolado dos demais: se o MLflow estiver fora do ar, SO este
    endpoint fica indisponivel (503) -- os de consulta (a) nao dependem do
    registry e continuam respondendo. Ver `_ModelState` abaixo.

`GET /health` nao toca banco nem MLflow, de proposito: um health check que
depende de um servico externo vira alarme falso quando esse servico pisca --
e e exatamente o tipo de falso positivo que acorda gente de madrugada.
"""

import numpy as np
import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query

from engineering.api.repository import AssetHealthRepository
from engineering.api.schemas import (
    AssetHealth,
    FleetSummary,
    HealthStatus,
    PredictRequest,
    PredictResponse,
)
from engineering.common.logging_utils import get_logger
from engineering.ml import score

logger = get_logger(__name__)

app = FastAPI(
    title="Reliability Predictive Maintenance API",
    description=(
        "Consulta ao estado publicado da frota (mart_asset_health) e predicao "
        "de RUL sob demanda a partir do modelo promovido no MLflow Registry."
    ),
)


def get_repository() -> AssetHealthRepository:
    """Provider default do repositorio. Os testes trocam via `app.dependency_overrides[get_repository]`."""
    return AssetHealthRepository()


# Singleton de modulo, e nao `Depends(get_repository)` inline em cada assinatura:
# ruff (regra B008) reclama de chamada de funcao em default de argumento -- o
# efeito colateral de FastAPI reavaliar `Depends(...)` a cada request e
# inofensivo aqui (so cria a instancia leve do repositorio), mas o linter nao
# sabe disso, entao seguimos a forma que ele recomenda.
_repository_dependency = Depends(get_repository)


class _ModelState:
    """Cache do modelo promovido, em nivel de processo.

    Carregar do MLflow Registry por request seria inviavel em latencia (uma
    chamada de rede ao tracking server, mais o download/deserializacao do
    artefato). O cache fica num objeto simples aqui, e nao em `app.state`,
    porque os testes precisam poder resetar entre casos: cada teste monkeypatcha
    `score.load_rul_model` com um duble diferente, e sem `reset()` o segundo
    teste enxergaria o modelo (ou o erro) que o primeiro deixou em cache.
    """

    def __init__(self) -> None:
        self._cached: tuple[object, str, str] | None = None

    def get(self) -> tuple[object, str, str]:
        if self._cached is None:
            self._cached = score.load_rul_model()
        return self._cached

    def reset(self) -> None:
        self._cached = None


_model_state = _ModelState()


@app.get("/health", response_model=HealthStatus)
def health() -> HealthStatus:
    """Liveness pura. Nao consulta o repositorio nem o MLflow -- ver docstring do modulo."""
    return HealthStatus(status="ok")


@app.get("/assets/{asset_id}", response_model=AssetHealth)
def get_asset(asset_id: str, repository: AssetHealthRepository = _repository_dependency) -> AssetHealth:
    row = repository.get_asset(asset_id)
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Ativo '{asset_id}' nao encontrado em mart_asset_health. "
                "Este mart cobre APENAS os 248 ativos do split 'test' do C-MAPSS -- "
                "os motores ainda EM OPERACAO, cujo RUL verdadeiro nao e observavel. "
                "Ativos do split 'train' ja rodaram ate a falha e nunca aparecem aqui: "
                "sao historico usado para ajustar modelo/detector/agrupamento, nao "
                "frota a monitorar. Se o id existe mas nao aparece, confira o split "
                "em dim_asset (ver docs/phase4-serving.md, secao 'Quem e pontuado')."
            ),
        )
    return AssetHealth(**row)


@app.get("/maintenance-queue", response_model=list[AssetHealth])
def maintenance_queue(
    limit: int = Query(default=20, ge=1, le=200, description="Maximo de ativos retornados."),
    tier: str | None = Query(default=None, pattern="^P[1-4]$", description="Filtra por priority_tier (P1..P4)."),
    plant_code: str | None = Query(default=None, description="Filtra por planta."),
    only_alarmed: bool | None = Query(default=None, description="Se true/false, filtra por anomaly_alarm."),
    repository: AssetHealthRepository = _repository_dependency,
) -> list[AssetHealth]:
    rows = repository.maintenance_queue(limit=limit, tier=tier, plant_code=plant_code, only_alarmed=only_alarmed)
    return [AssetHealth(**row) for row in rows]


@app.get("/fleet-summary", response_model=FleetSummary)
def fleet_summary(repository: AssetHealthRepository = _repository_dependency) -> FleetSummary:
    return FleetSummary(**repository.fleet_summary())


@app.post("/predict", response_model=PredictResponse)
def predict(payload: PredictRequest) -> PredictResponse:
    """Roda o modelo promovido sobre as features de um ciclo. Nao reimplementa `score.py` -- reaproveita."""
    try:
        model, model_name, model_version = _model_state.get()
    except RuntimeError as exc:
        # RuntimeError e o que load_rul_model levanta quando o registry esta
        # inacessivel (ver score._registry_unreachable_message) -- e a UNICA
        # excecao que vira 503. Qualquer outra (bug de shape, por exemplo) deve
        # se propagar como 500: mascara-la de "modelo indisponivel" esconderia
        # um bug de verdade atras de uma mensagem de infraestrutura.
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    frame = pd.DataFrame([payload.features])
    # Mesmo clip de score.py, pelas constantes importadas -- nao redigitadas:
    # um regressor real pode devolver negativo perto do fim de vida, ou um
    # valor acima do teto por ruido (ADR 0006).
    predicted = np.clip(np.asarray(model.predict(frame), dtype=float), score.RUL_CLIP_MIN, score.RUL_CLIP_MAX)

    return PredictResponse(
        predicted_rul=float(predicted[0]),
        rul_model_name=model_name,
        rul_model_version=model_version,
    )
