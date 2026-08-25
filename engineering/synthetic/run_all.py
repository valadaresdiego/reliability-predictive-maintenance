"""Orquestra a geracao (e opcionalmente a carga) dos 6 datasets sinteticos.

Uso: python -m engineering.synthetic.run_all [--raw-dir DIR] [--no-load]
"""

import argparse
from pathlib import Path

from engineering.common.config import CMAPSS_RAW_DIR
from engineering.common.logging_utils import get_logger
from engineering.ingestion.cmapss.extract import read_cycles_file, read_rul_file
from engineering.ingestion.cmapss.transform import combine_cycles, enforce_dtypes
from engineering.synthetic.context import load_context
from engineering.synthetic.generators.asset_master import generate_asset_master
from engineering.synthetic.generators.finance_costs import generate_finance_costs
from engineering.synthetic.generators.lifecycle import generate_asset_lifecycles
from engineering.synthetic.generators.maintenance_logs import generate_maintenance_logs
from engineering.synthetic.generators.maintenance_orders import generate_maintenance_orders
from engineering.synthetic.generators.production import generate_production
from engineering.synthetic.loaders import load_all

logger = get_logger(__name__)


def generate_all(raw_dir: Path = CMAPSS_RAW_DIR, seed: int | None = None) -> dict:
    ctx = load_context(seed)

    train = enforce_dtypes(read_cycles_file(raw_dir / "train_FD004.txt", "train"))
    test = enforce_dtypes(read_cycles_file(raw_dir / "test_FD004.txt", "test"))
    rul = read_rul_file(raw_dir / "RUL_FD004.txt")
    cycles = combine_cycles(train, test)

    asset_master_partial = generate_asset_master(cycles, ctx)
    lifecycle_runs, asset_overrides = generate_asset_lifecycles(asset_master_partial, rul, ctx)
    asset_master = asset_master_partial.merge(asset_overrides, on="asset_id", how="left")

    maintenance_logs = generate_maintenance_logs(asset_master, lifecycle_runs, ctx)
    maintenance_orders = generate_maintenance_orders(asset_master, lifecycle_runs, maintenance_logs, ctx)
    production = generate_production(asset_master, maintenance_orders, ctx)
    finance_costs = generate_finance_costs(maintenance_orders, ctx)

    return {
        "asset_master": asset_master,
        "lifecycle_runs": lifecycle_runs,
        "maintenance_logs": maintenance_logs,
        "maintenance_orders": maintenance_orders,
        "production": production,
        "finance_costs": finance_costs,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Gera (e carrega) os 6 datasets sinteticos")
    parser.add_argument("--raw-dir", type=Path, default=CMAPSS_RAW_DIR)
    parser.add_argument("--no-load", action="store_true", help="Apenas gera, nao grava no banco")
    args = parser.parse_args()

    datasets = generate_all(args.raw_dir)
    for name, df in datasets.items():
        logger.info("%s: %d linhas", name, len(df))

    if not args.no_load:
        counts = load_all(datasets)
        logger.info("Carga concluida: %s", counts)
