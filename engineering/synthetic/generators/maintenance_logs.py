"""Gera Logs de Manutencao (raw.maintenance_logs) para cada ciclo de vida de cada ativo.

Consome a estrutura de ciclos ja decidida por lifecycle.py (nao re-sorteia
limites de ciclo). Ciclos historicos (`is_current_lifecycle=False`) nao tem
serie de sensores real associada -- por isso `cmapss_cycle` fica NULL nesses
eventos; so o ciclo atual (`is_current_lifecycle=True`, ancorado no C-MAPSS)
preenche `cmapss_cycle`.
"""
from datetime import datetime, timedelta

import pandas as pd

from engineering.synthetic.context import SyntheticContext


def _generate_run_events(asset_row: pd.Series, run_row: pd.Series, ctx: SyntheticContext, next_log_id) -> list[dict]:
    rules = ctx.rules
    cycle_to_days = rules["cycle_to_calendar_days"]
    inspection_interval = rules["inspection_interval_cycles"]

    run_start = datetime.fromisoformat(run_row["run_start_date"])
    run_length = int(run_row["run_length_cycles"])
    is_current = bool(run_row["is_current_lifecycle"])
    lifecycle_seq = int(run_row["lifecycle_seq"])
    has_failure = pd.notna(run_row["failure_cycle"])
    anomaly_cycle = run_row["anomaly_cycle"]

    asset_id = asset_row.name
    unit_number = int(asset_row["cmapss_unit_number"])

    def cycle_to_dt(cycle: int) -> datetime:
        return run_start + timedelta(days=cycle * cycle_to_days)

    def cmapss_cycle_for(cycle: int):
        return cycle if is_current else None

    def base_row(cycle: int, event_type: str, severity: str, description: str, event_timestamp: datetime) -> dict:
        return {
            "log_id": next_log_id(),
            "asset_id": asset_id,
            "cmapss_unit_number": unit_number,
            "cmapss_cycle": cmapss_cycle_for(cycle),
            "lifecycle_seq": lifecycle_seq,
            "is_current_lifecycle": is_current,
            "cycle_in_lifecycle": cycle,
            "event_timestamp": event_timestamp.isoformat(),
            "event_type": event_type,
            "severity": severity,
            "description": description,
        }

    events: list[dict] = []

    for cycle in range(inspection_interval, run_length + 1, inspection_interval):
        events.append(
            base_row(cycle, "inspection", "low", "Inspecao de rotina programada", cycle_to_dt(cycle))
        )

    if pd.notna(anomaly_cycle):
        anomaly_cycle_int = int(anomaly_cycle)
        events.append(
            base_row(
                anomaly_cycle_int,
                "anomaly_detected",
                "medium",
                "Padrao de sensores fora da faixa esperada",
                cycle_to_dt(anomaly_cycle_int),
            )
        )

    if has_failure:
        failure_cycle = int(run_row["failure_cycle"])
        failure_date = datetime.fromisoformat(run_row["failure_date"])
        run_end_date = datetime.fromisoformat(run_row["run_end_date"])
        events.append(base_row(failure_cycle, "failure", "critical", "Falha do equipamento", failure_date))
        events.append(
            base_row(failure_cycle, "repair", "high", "Reparo concluido apos falha", run_end_date)
        )

    return events


def generate_maintenance_logs(
    asset_master_df: pd.DataFrame, lifecycle_runs_df: pd.DataFrame, ctx: SyntheticContext
) -> pd.DataFrame:
    counter = 0

    def next_log_id() -> str:
        nonlocal counter
        counter += 1
        return f"LOG-{counter:07d}"

    asset_lookup = asset_master_df.set_index("asset_id")

    logs: list[dict] = []
    for _, run_row in lifecycle_runs_df.iterrows():
        asset_row = asset_lookup.loc[run_row["asset_id"]]
        logs.extend(_generate_run_events(asset_row, run_row, ctx, next_log_id))

    return pd.DataFrame(logs)
