"""Conexão com o Supabase/Postgres e carga idempotente (truncate + insert) em raw.*."""
import uuid
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import create_engine, inspect, text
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


def write_table(
    df: pd.DataFrame,
    table: str,
    engine: Engine | None = None,
    schema: str = RAW_SCHEMA,
) -> int:
    """Carrega um DataFrame em `schema.table` de forma idempotente.

    Cria a tabela na primeira execução; nas seguintes, trunca e reinsere
    (garante reprodutibilidade total a cada execução, dado o volume enxuto
    dos datasets desta fase).
    """
    engine = engine or get_engine()
    ensure_schema(engine, schema)

    batch_id = str(uuid.uuid4())
    df = df.copy()
    df["_ingested_at"] = datetime.now(timezone.utc)
    df["_batch_id"] = batch_id

    inspector = inspect(engine)
    table_exists = inspector.has_table(table, schema=schema)

    with engine.begin() as conn:
        if not table_exists:
            df.to_sql(table, conn, schema=schema, if_exists="replace", index=False)
        else:
            conn.execute(text(f'TRUNCATE TABLE "{schema}"."{table}"'))
            df.to_sql(table, conn, schema=schema, if_exists="append", index=False)

    logger.info("Carregadas %d linhas em %s.%s (batch=%s)", len(df), schema, table, batch_id)
    return len(df)


def read_table(table: str, schema: str = RAW_SCHEMA, engine: Engine | None = None) -> pd.DataFrame:
    engine = engine or get_engine()
    return pd.read_sql(f'SELECT * FROM "{schema}"."{table}"', engine)
