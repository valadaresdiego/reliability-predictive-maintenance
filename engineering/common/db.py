"""Conexão com o Supabase/Postgres e carga idempotente (truncate + insert) em raw.*.

Usa SQLAlchemy Core diretamente (Table/insert/select) em vez de
pandas.to_sql()/read_sql(). Motivo: pandas exige SQLAlchemy>=2.0 para
reconhecer a conexão como um Connectable moderno (ver
pandas.compat._optional.VERSIONS); sem isso ele trata SQLAlchemy como "não
instalado" e cai num caminho legado que espera uma conexão DBAPI crua
(AttributeError: 'Connection'/'Engine' object has no attribute 'cursor').
Como o Airflow 2.9.x trava o SQLAlchemy em 1.4.x, essa combinação quebra
sempre que roda dentro do container. SQLAlchemy Core (Table/insert/select) é
estável entre 1.4 e 2.0 e funciona igual nos dois ambientes.
"""
import uuid
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import BigInteger, Boolean, Column, Float, MetaData, Table, Text, create_engine, inspect, select, text
from sqlalchemy.engine import Engine

from engineering.common.config import RAW_SCHEMA, require_database_url
from engineering.common.logging_utils import get_logger

logger = get_logger(__name__)

_engine: Engine | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(require_database_url(), pool_pre_ping=True)
    return _engine


def ensure_schema(engine: Engine, schema: str = RAW_SCHEMA) -> None:
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))


def _sqlalchemy_type_for_series(series: pd.Series):
    if pd.api.types.is_bool_dtype(series):
        return Boolean
    if pd.api.types.is_integer_dtype(series):
        return BigInteger
    if pd.api.types.is_float_dtype(series):
        return Float
    return Text


def write_table(
    df: pd.DataFrame,
    table: str,
    engine: Engine | None = None,
    schema: str = RAW_SCHEMA,
) -> int:
    """Carrega um DataFrame em `schema.table` de forma idempotente.

    Cria a tabela na primeira execução (tipos inferidos a partir dos dtypes
    do DataFrame); nas seguintes, trunca e reinsere (garante reprodutibilidade
    total a cada execução, dado o volume enxuto dos datasets desta fase).
    """
    engine = engine or get_engine()
    ensure_schema(engine, schema)

    batch_id = str(uuid.uuid4())
    df = df.copy()
    df["_ingested_at"] = datetime.now(timezone.utc).isoformat()
    df["_batch_id"] = batch_id

    metadata = MetaData()
    columns = [Column(col, _sqlalchemy_type_for_series(df[col])) for col in df.columns]
    sa_table = Table(table, metadata, *columns, schema=schema)

    records = df.astype(object).where(df.notnull(), None).to_dict(orient="records")

    # Uma unica conexao/transacao para todo o write (inclusive o has_table
    # check) -- usar inspect(engine) separadamente abre sua propria conexao,
    # que pode ficar "idle in transaction" e travar o TRUNCATE/INSERT
    # seguinte por lock.
    with engine.begin() as conn:
        table_exists = inspect(conn).has_table(table, schema=schema)
        if not table_exists:
            sa_table.create(conn)
        else:
            conn.execute(text(f'TRUNCATE TABLE "{schema}"."{table}"'))
        if records:
            conn.execute(sa_table.insert(), records)

    logger.info("Carregadas %d linhas em %s.%s (batch=%s)", len(df), schema, table, batch_id)
    return len(df)


def read_table(table: str, schema: str = RAW_SCHEMA, engine: Engine | None = None) -> pd.DataFrame:
    engine = engine or get_engine()
    metadata = MetaData()
    sa_table = Table(table, metadata, schema=schema, autoload_with=engine)
    with engine.connect() as conn:
        rows = conn.execute(select(sa_table)).mappings().all()
    return pd.DataFrame([dict(r) for r in rows])
