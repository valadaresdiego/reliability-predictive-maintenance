"""Checagens de integridade referencial e regras de negocio entre as 6 fontes de dados da Fase 1.

Uso: python -m engineering.validation.referential_checks (le de raw.* no Supabase)
"""
import sys

import pandas as pd

from engineering.common.db import read_table
from engineering.common.logging_utils import get_logger

logger = get_logger(__name__)


def check_referential_integrity(tables: dict[str, pd.DataFrame]) -> list[str]:
    """Recebe um dict {nome_tabela: DataFrame} e retorna uma lista de problemas encontrados."""
    issues: list[str] = []

    asset_master = tables["asset_master"]
    maintenance_logs = tables["maintenance_logs"]
    maintenance_orders = tables["maintenance_orders"]
    production = tables["production"]
    finance_costs = tables["finance_costs"]

    asset_ids = set(asset_master["asset_id"])
    order_ids = set(maintenance_orders["order_id"])

    def _check_fk(df: pd.DataFrame, column: str, valid_values: set, label: str) -> None:
        missing = set(df[column]) - valid_values
        if missing:
            issues.append(f"{label}: {len(missing)} valores de '{column}' sem correspondencia (ex: {list(missing)[:5]})")

    _check_fk(maintenance_logs, "asset_id", asset_ids, "maintenance_logs")
    _check_fk(maintenance_orders, "asset_id", asset_ids, "maintenance_orders")
    _check_fk(production, "asset_id", asset_ids, "production")
    _check_fk(finance_costs, "order_id", order_ids, "finance_costs")

    if (maintenance_orders["total_cost"] < 0).any():
        issues.append("maintenance_orders: existe total_cost negativo")
    if (finance_costs["amount"] < 0).any():
        issues.append("finance_costs: existe amount negativo")

    train_assets = asset_master[asset_master["cmapss_dataset_split"] == "train"]
    corrective_orders = maintenance_orders[maintenance_orders["order_type"] == "corrective"]
    corrective_counts = corrective_orders.groupby("asset_id").size()

    for asset_id in train_assets["asset_id"]:
        count = corrective_counts.get(asset_id, 0)
        if count != 1:
            issues.append(
                f"asset_master (train) {asset_id}: esperada exatamente 1 ordem corretiva, encontrada {count}"
            )

    test_assets = asset_master[asset_master["cmapss_dataset_split"] == "test"]
    test_corrective = corrective_orders[corrective_orders["asset_id"].isin(test_assets["asset_id"])]
    if len(test_corrective) > 0:
        issues.append(
            f"asset_master (test): {len(test_corrective)} ordens corretivas geradas para units censuradas "
            "(nao deveria haver, ainda nao falharam na janela observada)"
        )

    return issues


def run_from_db() -> list[str]:
    tables = {
        name: read_table(name)
        for name in ["asset_master", "maintenance_logs", "maintenance_orders", "production", "finance_costs"]
    }
    return check_referential_integrity(tables)


if __name__ == "__main__":
    issues = run_from_db()
    if issues:
        logger.error("Validacao encontrou %d problema(s):", len(issues))
        for issue in issues:
            logger.error(" - %s", issue)
        sys.exit(1)
    logger.info("Validacao de integridade referencial: OK, nenhum problema encontrado.")
