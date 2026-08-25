"""Carga dos DataFrames sinteticos em raw.* (drop+create idempotente, ver db.py)."""

import pandas as pd

from engineering.common.db import write_table

_TABLE_NAMES = {
    "asset_master": "asset_master",
    "lifecycle_runs": "asset_lifecycle_runs",
    "maintenance_logs": "maintenance_logs",
    "maintenance_orders": "maintenance_orders",
    "production": "production",
    "finance_costs": "finance_costs",
}


def load_all(datasets: dict[str, pd.DataFrame]) -> dict[str, int]:
    counts = {}
    for key, table in _TABLE_NAMES.items():
        df = datasets[key]
        counts[table] = write_table(df, table)
    return counts
