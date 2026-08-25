"""Acesso a dados da API: toda leitura de `staging_marts.mart_asset_health` passa por aqui.

Centralizar em um repositorio -- em vez de SQL espalhado pelos handlers do
FastAPI -- e o que torna os testes de `main.py` viaveis sem banco: eles trocam
esta classe por um duble via `app.dependency_overrides`, e nenhum teste
precisa levantar Postgres para exercitar rota, validacao e serializacao.

Usa SQLAlchemy Core (Table/select), nunca pandas.read_sql()/to_sql(): mesma
regra de engineering/common/db.py. O Airflow 2.9.x trava o SQLAlchemy em
1.4.x, e pandas.read_sql() so reconhece a conexao como um Connectable moderno
a partir da 2.0 -- com 1.4 ele cai num caminho legado que espera uma conexao
DBAPI crua e quebra. O sintoma e traicoeiro: funciona local (SQLAlchemy 2.x)
e falha so dentro do container. Ver tests/test_ml_dataset.py::test_features_are_read_through_sqlalchemy_core.
"""

from sqlalchemy import MetaData, Table, and_, func, select
from sqlalchemy.engine import Engine

from engineering.common.db import get_engine
from engineering.common.logging_utils import get_logger

logger = get_logger(__name__)

MART_SCHEMA = "staging_marts"
MART_TABLE = "mart_asset_health"


class AssetHealthRepository:
    """Le `staging_marts.mart_asset_health`. Nao toca o banco na construcao -- so na primeira query.

    Isso importa para `/health`: instanciar o repositorio (o que acontece a
    cada request via `Depends`) nao pode, sozinho, exigir banco disponivel. Se
    a conexao ou a reflexao da tabela acontecessem no `__init__`, um banco fora
    do ar derrubaria ate a liveness -- o oposto do que um health check deve
    fazer.
    """

    def __init__(self, engine: Engine | None = None):
        self._injected_engine = engine
        self._metadata = MetaData()
        self._table: Table | None = None

    @property
    def _engine(self) -> Engine:
        # get_engine() so cria a Engine (e falha se DATABASE_URL faltar) na
        # primeira chamada real -- consistente com o resto do modulo, que so
        # bate no banco quando uma query de fato acontece.
        return self._injected_engine or get_engine()

    def _reflected_table(self) -> Table:
        if self._table is None:
            self._table = Table(MART_TABLE, self._metadata, schema=MART_SCHEMA, autoload_with=self._engine)
        return self._table

    def get_asset(self, asset_id: str) -> dict | None:
        """Devolve a linha do ativo, ou None se ele nao estiver no mart (nao existe ou nao esta em operacao)."""
        table = self._reflected_table()
        with self._engine.connect() as conn:
            row = conn.execute(select(table).where(table.c.asset_id == asset_id)).mappings().first()
        return dict(row) if row is not None else None

    def maintenance_queue(
        self,
        limit: int,
        tier: str | None = None,
        plant_code: str | None = None,
        only_alarmed: bool | None = None,
    ) -> list[dict]:
        """Fila priorizada, ordenada por `priority_rank` -- a MESMA ordem que o mart materializa.

        Ordenar aqui de novo (em vez de so respeitar a coluna) seria
        redundante mas inofensivo; o que importa e nunca reordenar por outro
        criterio, ou a API mostraria uma fila diferente da que o Power BI le
        do mesmo mart (ver docs/phase4-serving.md, secao "A fila").
        """
        table = self._reflected_table()
        stmt = select(table)

        conditions = []
        if tier is not None:
            conditions.append(table.c.priority_tier == tier)
        if plant_code is not None:
            conditions.append(table.c.plant_code == plant_code)
        if only_alarmed is not None:
            conditions.append(table.c.anomaly_alarm.is_(only_alarmed))
        if conditions:
            stmt = stmt.where(and_(*conditions))

        stmt = stmt.order_by(table.c.priority_rank).limit(limit)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).mappings().all()
        return [dict(r) for r in rows]

    def fleet_summary(self) -> dict:
        """Contagens agregadas por tier de prioridade e faixa de risco, mais quantos estao em alarme.

        Agregado no banco (group by), nao trazendo a frota inteira para somar
        em pandas: a API nao precisa da frota inteira em memoria so para
        alimentar 3 cartoes de dashboard.
        """
        table = self._reflected_table()
        with self._engine.connect() as conn:
            total = conn.execute(select(func.count()).select_from(table)).scalar_one()
            by_tier = conn.execute(select(table.c.priority_tier, func.count()).group_by(table.c.priority_tier)).all()
            by_risk = conn.execute(select(table.c.risk_band, func.count()).group_by(table.c.risk_band)).all()
            alarmed = conn.execute(
                select(func.count()).select_from(table).where(table.c.anomaly_alarm.is_(True))
            ).scalar_one()

        return {
            "total_assets": total,
            "by_priority_tier": dict(by_tier),
            "by_risk_band": dict(by_risk),
            "assets_in_alarm": alarmed,
        }
