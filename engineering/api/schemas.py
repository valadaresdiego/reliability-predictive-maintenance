"""Modelos Pydantic de request/response da API.

Os campos de `AssetHealth` espelham o contrato de `staging_marts.mart_asset_health`
(ver dbt/reliability_dbt/models/marts/mart_asset_health.sql e o bloco de
`columns` em _marts__models.yml). Ficam declarados a mao aqui, e nao inferidos
por reflexao de banco, para que a nulabilidade de cada campo seja uma decisao
explicita e revisavel em code review -- reflexao automatica erraria em
silencio se uma coluna do mart mudasse de tipo.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AssetHealth(BaseModel):
    """Uma linha de `mart_asset_health`: risco (Fase 3) + consequencia (Fase 2) + prioridade.

    Os campos opcionais caem em dois grupos, por motivos diferentes:

    - `anomaly_alarm_cycle` / `cycles_since_alarm` / `fault_mode_cluster` /
      `fault_mode_deviation`: ficam nulos quando o ativo nao alarmou ou nao tem
      regiao saudavel observavel (ver a nulabilidade condicional documentada em
      engineering/ml/score.py).
    - Os KPIs de confiabilidade (`mtbf_days` ate `total_production_lost`): vem
      de um LEFT JOIN com `mart_reliability_by_asset` dentro do mart -- um
      ativo sem contrapartida la ainda precisa aparecer na fila de manutencao,
      so sem esses numeros.
    """

    model_config = ConfigDict(from_attributes=True)

    asset_id: str
    equipment_type: str
    plant_code: str
    functional_location: str
    criticality: str

    # Risco (Fase 3)
    scored_at_cycle: int
    predicted_rul: float
    anomaly_alarm: bool
    anomaly_alarm_cycle: int | None
    cycles_since_alarm: int | None
    fault_mode_cluster: int | None
    fault_mode_deviation: float | None
    risk_band: str

    # Consequencia (Fase 2) -- left join, pode faltar
    mtbf_days: float | None
    mttr_hours: float | None
    availability_pct: float | None
    failure_rate_per_year: float | None
    n_failures_total: int | None
    total_cost: float | None
    cost_per_downtime_hour: float | None
    total_production_lost: float | None

    # Proveniencia (sem isto uma previsao no painel nao e auditavel)
    rul_model_name: str
    rul_model_version: str
    scored_at: datetime

    # Prioridade (fila de manutencao)
    priority_tier: str
    priority_rank: int


class HealthStatus(BaseModel):
    """Resposta de liveness. So confirma que o processo responde -- nada de banco aqui."""

    status: str


class FleetSummary(BaseModel):
    """Contagens que alimentam os cartoes de topo de um dashboard, nunca a lista inteira da frota."""

    total_assets: int
    by_priority_tier: dict[str, int]
    by_risk_band: dict[str, int]
    assets_in_alarm: int


class PredictRequest(BaseModel):
    """Features de um unico ciclo, no mesmo formato que `RulDataset.X_test` usa no treino.

    `features` e um dict solto (nao um campo Pydantic por sensor) de proposito:
    a lista de colunas de feature vem do mart `mart_ml_features_cmapss` via dbt
    e muda se a engenharia de features mudar (ver engineering/ml/dataset.py).
    Hardcodar os nomes aqui duplicaria esse contrato num segundo lugar que
    ninguem lembraria de atualizar junto -- o preco e que um nome de coluna
    errado so falha dentro do `model.predict()`, e nao na validacao Pydantic.
    """

    features: dict[str, float] = Field(..., description="Nome da feature (coluna do mart) -> valor do ciclo.")


class PredictResponse(BaseModel):
    """RUL previsto sob demanda, sempre com a proveniencia do modelo que o gerou."""

    predicted_rul: float
    rul_model_name: str
    rul_model_version: str
