"""Gera Logs de Manutenção (raw.maintenance_logs) correlacionados à degradação real do C-MAPSS."""
from datetime import date, timedelta

import pandas as pd

from engineering.synthetic.context import SyntheticContext


def _cycle_to_date(install_date: date, cycle: int, cycle_to_days: int) -> date:
    return install_date + timedelta(days=cycle * cycle_to_days)


def generate_maintenance_logs(
    asset_master_df: pd.DataFrame, rul_df: pd.DataFrame, ctx: SyntheticContext
) -> pd.DataFrame:
    rng = ctx.rng
    rules = ctx.rules
    cycle_to_days = rules["cycle_to_calendar_days"]
    inspection_interval = rules["inspection_interval_cycles"]
    lead_min, lead_max = rules["anomaly_lead_cycles_min"], rules["anomaly_lead_cycles_max"]
    repair_lag_min, repair_lag_max = rules["repair_lag_days_min"], rules["repair_lag_days_max"]

    rul_lookup = rul_df.set_index("unit_number")["rul"].to_dict()

    logs = []
    counter = 0

    def next_log_id() -> str:
        nonlocal counter
        counter += 1
        return f"LOG-{counter:07d}"

    for _, asset in asset_master_df.iterrows():
        install_date = date.fromisoformat(asset["install_date"])
        max_cycle = int(asset["cmapss_max_cycle"])
        is_train = asset["cmapss_dataset_split"] == "train"
        asset_id = asset["asset_id"]
        unit_number = int(asset["cmapss_unit_number"])

        # Inspecoes de rotina, independentes da degradacao
        for cycle in range(inspection_interval, max_cycle + 1, inspection_interval):
            logs.append(
                {
                    "log_id": next_log_id(),
                    "asset_id": asset_id,
                    "cmapss_unit_number": unit_number,
                    "cmapss_cycle": cycle,
                    "event_timestamp": _cycle_to_date(install_date, cycle, cycle_to_days).isoformat(),
                    "event_type": "inspection",
                    "severity": "low",
                    "description": "Inspecao de rotina programada",
                }
            )

        anomaly_lead = int(rng.integers(lead_min, lead_max + 1))

        if is_train:
            failure_cycle = max_cycle
            anomaly_cycle = max(1, failure_cycle - anomaly_lead)
        else:
            rul = rul_lookup.get(unit_number)
            if rul is None:
                continue
            implied_failure_cycle = max_cycle + int(rul)
            anomaly_cycle = implied_failure_cycle - anomaly_lead
            failure_cycle = None
            if not (1 <= anomaly_cycle <= max_cycle):
                anomaly_cycle = None

        if anomaly_cycle is not None:
            logs.append(
                {
                    "log_id": next_log_id(),
                    "asset_id": asset_id,
                    "cmapss_unit_number": unit_number,
                    "cmapss_cycle": anomaly_cycle,
                    "event_timestamp": _cycle_to_date(install_date, anomaly_cycle, cycle_to_days).isoformat(),
                    "event_type": "anomaly_detected",
                    "severity": "medium",
                    "description": "Padrao de sensores fora da faixa esperada",
                }
            )

        if is_train:
            logs.append(
                {
                    "log_id": next_log_id(),
                    "asset_id": asset_id,
                    "cmapss_unit_number": unit_number,
                    "cmapss_cycle": failure_cycle,
                    "event_timestamp": _cycle_to_date(install_date, failure_cycle, cycle_to_days).isoformat(),
                    "event_type": "failure",
                    "severity": "critical",
                    "description": "Falha do equipamento",
                }
            )

            repair_lag = int(rng.integers(repair_lag_min, repair_lag_max + 1))
            repair_date = _cycle_to_date(install_date, failure_cycle, cycle_to_days) + timedelta(days=repair_lag)
            logs.append(
                {
                    "log_id": next_log_id(),
                    "asset_id": asset_id,
                    "cmapss_unit_number": unit_number,
                    "cmapss_cycle": failure_cycle,
                    "event_timestamp": repair_date.isoformat(),
                    "event_type": "repair",
                    "severity": "high",
                    "description": "Reparo concluido apos falha",
                }
            )

    return pd.DataFrame(logs)
