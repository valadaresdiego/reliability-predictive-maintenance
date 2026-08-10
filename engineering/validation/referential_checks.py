"""Checagens de integridade referencial e regras de negocio entre as 6 fontes de dados da Fase 1.

Uso: python -m engineering.validation.referential_checks (le de raw.* no Supabase)
"""
import sys
from datetime import date

import pandas as pd

from engineering.common.db import read_table
from engineering.common.logging_utils import get_logger

logger = get_logger(__name__)


def check_referential_integrity(tables: dict[str, pd.DataFrame]) -> list[str]:
    """Recebe um dict {nome_tabela: DataFrame} e retorna uma lista de problemas encontrados."""
    issues: list[str] = []

    asset_master = tables["asset_master"]
    lifecycle_runs = tables["lifecycle_runs"]
    maintenance_logs = tables["maintenance_logs"]
    maintenance_orders = tables["maintenance_orders"]
    production = tables["production"]
    finance_costs = tables["finance_costs"]

    asset_ids = set(asset_master["asset_id"])
    order_ids = set(maintenance_orders["order_id"])

    def _check_fk(df: pd.DataFrame, column: str, valid_values: set, label: str) -> None:
        missing = set(df[column]) - valid_values
        if missing:
            issues.append(
                f"{label}: {len(missing)} valores de '{column}' sem correspondencia (ex: {list(missing)[:5]})"
            )

    _check_fk(lifecycle_runs, "asset_id", asset_ids, "lifecycle_runs")
    _check_fk(maintenance_logs, "asset_id", asset_ids, "maintenance_logs")
    _check_fk(maintenance_orders, "asset_id", asset_ids, "maintenance_orders")
    _check_fk(production, "asset_id", asset_ids, "production")
    _check_fk(finance_costs, "order_id", order_ids, "finance_costs")

    if (maintenance_orders["total_cost"] < 0).any():
        issues.append("maintenance_orders: existe total_cost negativo")
    if (finance_costs["amount"] < 0).any():
        issues.append("finance_costs: existe amount negativo")

    # Estrutura de ciclos de vida: cada ativo tem exatamente n_historical_failures+1
    # linhas em lifecycle_runs, com exatamente 1 marcada is_current_lifecycle=True,
    # e install_date deve preceder current_cycle_start_date.
    lifecycle_counts = lifecycle_runs.groupby("asset_id").size()
    current_counts = lifecycle_runs[lifecycle_runs["is_current_lifecycle"]].groupby("asset_id").size()

    for _, asset in asset_master.iterrows():
        asset_id = asset["asset_id"]
        expected_runs = int(asset["n_historical_failures"]) + 1
        actual_runs = int(lifecycle_counts.get(asset_id, 0))
        if actual_runs != expected_runs:
            issues.append(
                f"lifecycle_runs {asset_id}: esperados {expected_runs} ciclos, encontrados {actual_runs}"
            )
        if int(current_counts.get(asset_id, 0)) != 1:
            issues.append(f"lifecycle_runs {asset_id}: esperada exatamente 1 linha is_current_lifecycle=True")

        install_date = date.fromisoformat(asset["install_date"])
        current_cycle_start = date.fromisoformat(asset["current_cycle_start_date"])
        if not (install_date < current_cycle_start):
            issues.append(f"asset_master {asset_id}: install_date deveria ser anterior a current_cycle_start_date")

    # Ordens corretivas: uma por ciclo de vida com falha (historico + atual se train).
    n_historical_by_asset = asset_master.set_index("asset_id")["n_historical_failures"]
    is_train_by_asset = asset_master.set_index("asset_id")["cmapss_dataset_split"] == "train"
    corrective_orders = maintenance_orders[maintenance_orders["order_type"] == "corrective"]
    corrective_counts = corrective_orders.groupby("asset_id").size()

    for asset_id in asset_master["asset_id"]:
        expected = int(n_historical_by_asset[asset_id]) + (1 if is_train_by_asset[asset_id] else 0)
        actual = int(corrective_counts.get(asset_id, 0))
        if actual != expected:
            issues.append(
                f"maintenance_orders (corrective) {asset_id}: esperadas {expected} ordens, encontradas {actual}"
            )

    # Linhagem: eventos/ordens de ciclos historicos nao tem referencia de cycle
    # C-MAPSS real (sem telemetria associada); so o ciclo atual tem.
    historical_logs_with_cycle = maintenance_logs[
        (~maintenance_logs["is_current_lifecycle"]) & (maintenance_logs["cmapss_cycle"].notna())
    ]
    if len(historical_logs_with_cycle) > 0:
        issues.append(
            f"maintenance_logs: {len(historical_logs_with_cycle)} eventos de ciclos historicos "
            "com cmapss_cycle preenchido"
        )
    current_logs_without_cycle = maintenance_logs[
        (maintenance_logs["is_current_lifecycle"]) & (maintenance_logs["cmapss_cycle"].isna())
    ]
    if len(current_logs_without_cycle) > 0:
        issues.append(
            f"maintenance_logs: {len(current_logs_without_cycle)} eventos do ciclo atual sem cmapss_cycle"
        )

    historical_orders_with_cycle = maintenance_orders[
        (~maintenance_orders["is_current_lifecycle"]) & (maintenance_orders["cmapss_cycle_reference"].notna())
    ]
    if len(historical_orders_with_cycle) > 0:
        issues.append(
            f"maintenance_orders: {len(historical_orders_with_cycle)} ordens de ciclos historicos com "
            "cmapss_cycle_reference preenchido"
        )

    return issues


def run_from_db() -> list[str]:
    table_names = {
        "asset_master": "asset_master",
        "lifecycle_runs": "asset_lifecycle_runs",
        "maintenance_logs": "maintenance_logs",
        "maintenance_orders": "maintenance_orders",
        "production": "production",
        "finance_costs": "finance_costs",
    }
    tables = {key: read_table(table) for key, table in table_names.items()}
    return check_referential_integrity(tables)


if __name__ == "__main__":
    issues = run_from_db()
    if issues:
        logger.error("Validacao encontrou %d problema(s):", len(issues))
        for issue in issues:
            logger.error(" - %s", issue)
        sys.exit(1)
    logger.info("Validacao de integridade referencial: OK, nenhum problema encontrado.")
