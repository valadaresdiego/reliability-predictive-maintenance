"""Gera Ordens de Servico de Manutencao (raw.maintenance_orders), estilo SAP PM, por ciclo de vida.

Consome a estrutura de ciclos ja decidida por lifecycle.py. Ciclos historicos
nao tem `cmapss_cycle_reference` (sem telemetria real associada); so o ciclo
atual (ancorado no C-MAPSS) preenche essa coluna.
"""
from datetime import datetime, timedelta

import pandas as pd

from engineering.synthetic.context import SyntheticContext


def _generate_run_orders(
    asset_row: pd.Series,
    run_row: pd.Series,
    ctx: SyntheticContext,
    anomaly_log_for_run: dict | None,
    next_order_id,
) -> list[dict]:
    rng = ctx.rng
    rules = ctx.rules
    cycle_to_days = rules["cycle_to_calendar_days"]
    prev_min, prev_max = rules["preventive_interval_cycles_min"], rules["preventive_interval_cycles_max"]
    prev_cost_min, prev_cost_max = rules["preventive_cost_range"]
    pred_cost_min, pred_cost_max = rules["predictive_cost_range"]
    corrective_cost_ranges = rules["corrective_cost_multiplier_by_criticality"]

    run_start = datetime.fromisoformat(run_row["run_start_date"])
    run_length = int(run_row["run_length_cycles"])
    is_current = bool(run_row["is_current_lifecycle"])
    lifecycle_seq = int(run_row["lifecycle_seq"])
    has_failure = pd.notna(run_row["failure_cycle"])

    asset_id = asset_row.name
    unit_number = int(asset_row["cmapss_unit_number"])
    criticality = asset_row["criticality"]
    cost_center = asset_row["cost_center"]
    functional_location = asset_row["functional_location"]

    def cycle_to_dt(cycle: int) -> datetime:
        return run_start + timedelta(days=cycle * cycle_to_days)

    def cmapss_cycle_for(cycle: int):
        return cycle if is_current else None

    def base_row(order_type: str, cycle: int) -> dict:
        return {
            "order_id": next_order_id(),
            "order_type": order_type,
            "asset_id": asset_id,
            "functional_location": functional_location,
            "cost_center": cost_center,
            "currency": "BRL",
            "cmapss_unit_number": unit_number,
            "cmapss_cycle_reference": cmapss_cycle_for(cycle),
            "lifecycle_seq": lifecycle_seq,
            "is_current_lifecycle": is_current,
        }

    orders: list[dict] = []

    # Preventivas: intervalo fixo dentro do run, independente da degradacao
    interval = int(rng.integers(prev_min, prev_max + 1))
    for cycle in range(interval, run_length + 1, interval):
        start = cycle_to_dt(cycle)
        end = start + timedelta(hours=int(rng.integers(4, 12)))
        order = base_row("preventive", cycle)
        order.update(
            {
                "description": "Manutencao preventiva programada",
                "status": "CLSD",
                "priority": "low",
                "breakdown_indicator": False,
                "created_date": start.date().isoformat(),
                "planned_start": start.isoformat(),
                "planned_end": end.isoformat(),
                "actual_start": start.isoformat(),
                "actual_end": end.isoformat(),
                "total_cost": round(float(rng.uniform(prev_cost_min, prev_cost_max)), 2),
            }
        )
        orders.append(order)

    # Preditiva: disparada pelo mesmo evento anomaly_detected dos logs deste run
    if anomaly_log_for_run is not None:
        cycle = int(anomaly_log_for_run["cycle_in_lifecycle"])
        start = datetime.fromisoformat(anomaly_log_for_run["event_timestamp"]) + timedelta(days=1)
        end = start + timedelta(hours=int(rng.integers(4, 24)))
        order = base_row("predictive", cycle)
        order.update(
            {
                "description": "Intervencao preditiva por deteccao de anomalia",
                "status": "CLSD",
                "priority": "medium",
                "breakdown_indicator": False,
                "created_date": anomaly_log_for_run["event_timestamp"][:10],
                "planned_start": start.isoformat(),
                "planned_end": end.isoformat(),
                "actual_start": start.isoformat(),
                "actual_end": end.isoformat(),
                "total_cost": round(float(rng.uniform(pred_cost_min, pred_cost_max)), 2),
            }
        )
        orders.append(order)

    # Corretiva/breakdown: sempre que o run termina em falha (historico ou atual)
    if has_failure:
        failure_cycle = int(run_row["failure_cycle"])
        actual_start = datetime.fromisoformat(run_row["failure_date"])
        actual_end = datetime.fromisoformat(run_row["run_end_date"])
        cost_min, cost_max = corrective_cost_ranges[criticality]
        order = base_row("corrective", failure_cycle)
        order.update(
            {
                "description": "Manutencao corretiva emergencial apos quebra",
                "status": "CLSD",
                "priority": "emergency",
                "breakdown_indicator": True,
                "created_date": actual_start.date().isoformat(),
                "planned_start": actual_start.isoformat(),
                "planned_end": actual_end.isoformat(),
                "actual_start": actual_start.isoformat(),
                "actual_end": actual_end.isoformat(),
                "total_cost": round(float(rng.uniform(cost_min, cost_max)), 2),
            }
        )
        orders.append(order)

    return orders


def generate_maintenance_orders(
    asset_master_df: pd.DataFrame,
    lifecycle_runs_df: pd.DataFrame,
    maintenance_logs_df: pd.DataFrame,
    ctx: SyntheticContext,
) -> pd.DataFrame:
    asset_lookup = asset_master_df.set_index("asset_id")

    anomaly_logs = maintenance_logs_df[maintenance_logs_df["event_type"] == "anomaly_detected"]
    anomaly_by_asset_and_seq = {
        (row["asset_id"], int(row["lifecycle_seq"])): row for _, row in anomaly_logs.iterrows()
    }

    counter = 0

    def next_order_id() -> str:
        nonlocal counter
        counter += 1
        return str(40_000_000 + counter)

    orders: list[dict] = []
    for _, run_row in lifecycle_runs_df.iterrows():
        asset_row = asset_lookup.loc[run_row["asset_id"]]
        anomaly_log = anomaly_by_asset_and_seq.get((run_row["asset_id"], int(run_row["lifecycle_seq"])))
        orders.extend(_generate_run_orders(asset_row, run_row, ctx, anomaly_log, next_order_id))

    return pd.DataFrame(orders)
