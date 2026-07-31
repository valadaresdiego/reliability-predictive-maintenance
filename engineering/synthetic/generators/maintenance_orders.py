"""Gera Ordens de Servico de Manutencao (raw.maintenance_orders), estilo SAP PM."""
from datetime import date, timedelta

import pandas as pd

from engineering.synthetic.context import SyntheticContext


def _cycle_to_date(install_date: date, cycle: int, cycle_to_days: int) -> date:
    return install_date + timedelta(days=cycle * cycle_to_days)


def generate_maintenance_orders(
    asset_master_df: pd.DataFrame, maintenance_logs_df: pd.DataFrame, ctx: SyntheticContext
) -> pd.DataFrame:
    rng = ctx.rng
    rules = ctx.rules
    cycle_to_days = rules["cycle_to_calendar_days"]
    prev_min, prev_max = rules["preventive_interval_cycles_min"], rules["preventive_interval_cycles_max"]
    prev_cost_min, prev_cost_max = rules["preventive_cost_range"]
    pred_cost_min, pred_cost_max = rules["predictive_cost_range"]
    downtime_ranges = rules["downtime_hours_by_criticality"]
    corrective_cost_ranges = rules["corrective_cost_multiplier_by_criticality"]

    anomaly_logs = maintenance_logs_df[maintenance_logs_df["event_type"] == "anomaly_detected"]
    anomaly_by_asset = {
        asset_id: grp for asset_id, grp in anomaly_logs.groupby("asset_id")
    }

    orders = []
    counter = 0

    def next_order_id() -> str:
        nonlocal counter
        counter += 1
        return str(40_000_000 + counter)

    for _, asset in asset_master_df.iterrows():
        asset_id = asset["asset_id"]
        unit_number = int(asset["cmapss_unit_number"])
        install_date = date.fromisoformat(asset["install_date"])
        max_cycle = int(asset["cmapss_max_cycle"])
        is_train = asset["cmapss_dataset_split"] == "train"
        criticality = asset["criticality"]
        cost_center = asset["cost_center"]
        functional_location = asset["functional_location"]

        # Preventivas: intervalo fixo por ativo, independente da degradacao
        interval = int(rng.integers(prev_min, prev_max + 1))
        for cycle in range(interval, max_cycle + 1, interval):
            start = _cycle_to_date(install_date, cycle, cycle_to_days)
            duration_hours = int(rng.integers(4, 12))
            end = start + timedelta(hours=duration_hours)
            orders.append(
                {
                    "order_id": next_order_id(),
                    "order_type": "preventive",
                    "asset_id": asset_id,
                    "functional_location": functional_location,
                    "description": "Manutencao preventiva programada",
                    "status": "CLSD",
                    "priority": "low",
                    "breakdown_indicator": False,
                    "created_date": start.isoformat(),
                    "planned_start": start.isoformat(),
                    "planned_end": end.isoformat(),
                    "actual_start": start.isoformat(),
                    "actual_end": end.isoformat(),
                    "cost_center": cost_center,
                    "total_cost": round(float(rng.uniform(prev_cost_min, prev_cost_max)), 2),
                    "currency": "BRL",
                    "cmapss_unit_number": unit_number,
                    "cmapss_cycle_reference": cycle,
                }
            )

        # Preditivas: disparadas pelo mesmo evento anomaly_detected dos logs
        for _, anomaly in anomaly_by_asset.get(asset_id, pd.DataFrame()).iterrows():
            cycle = int(anomaly["cmapss_cycle"])
            start = date.fromisoformat(anomaly["event_timestamp"]) + timedelta(days=1)
            duration_hours = int(rng.integers(4, 24))
            end = start + timedelta(hours=duration_hours)
            orders.append(
                {
                    "order_id": next_order_id(),
                    "order_type": "predictive",
                    "asset_id": asset_id,
                    "functional_location": functional_location,
                    "description": "Intervencao preditiva por deteccao de anomalia",
                    "status": "CLSD",
                    "priority": "medium",
                    "breakdown_indicator": False,
                    "created_date": anomaly["event_timestamp"],
                    "planned_start": start.isoformat(),
                    "planned_end": end.isoformat(),
                    "actual_start": start.isoformat(),
                    "actual_end": end.isoformat(),
                    "cost_center": cost_center,
                    "total_cost": round(float(rng.uniform(pred_cost_min, pred_cost_max)), 2),
                    "currency": "BRL",
                    "cmapss_unit_number": unit_number,
                    "cmapss_cycle_reference": cycle,
                }
            )

        # Corretiva/breakdown: apenas para units de train, sempre no max_cycle (falha real)
        if is_train:
            failure_date = _cycle_to_date(install_date, max_cycle, cycle_to_days)
            downtime_min, downtime_max = downtime_ranges[criticality]
            downtime_hours = float(rng.uniform(downtime_min, downtime_max))
            actual_start = failure_date
            actual_end = actual_start + timedelta(hours=downtime_hours)
            cost_min, cost_max = corrective_cost_ranges[criticality]
            orders.append(
                {
                    "order_id": next_order_id(),
                    "order_type": "corrective",
                    "asset_id": asset_id,
                    "functional_location": functional_location,
                    "description": "Manutencao corretiva emergencial apos quebra",
                    "status": "CLSD",
                    "priority": "emergency",
                    "breakdown_indicator": True,
                    "created_date": failure_date.isoformat(),
                    "planned_start": actual_start.isoformat(),
                    "planned_end": actual_end.isoformat(),
                    "actual_start": actual_start.isoformat(),
                    "actual_end": actual_end.isoformat(),
                    "cost_center": cost_center,
                    "total_cost": round(float(rng.uniform(cost_min, cost_max)), 2),
                    "currency": "BRL",
                    "cmapss_unit_number": unit_number,
                    "cmapss_cycle_reference": max_cycle,
                }
            )

    return pd.DataFrame(orders)
