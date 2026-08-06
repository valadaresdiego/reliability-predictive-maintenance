"""Gera a estrutura de ciclos de vida (falha->reparo) de cada ativo.

Cada ativo recebe N ciclos historicos sinteticos (falha->reparo completos,
sem serie de sensores associada -- so existem no "SAP", nao no C-MAPSS) mais
1 ciclo atual, que continua ancorado 1:1 nos dados reais do C-MAPSS (para
units train, termina na falha real; para test, ainda em andamento/censurado).

Este e o UNICO modulo que decide os limites (datas/duracao) de cada ciclo --
maintenance_logs.py e maintenance_orders.py apenas consomem essa estrutura,
nunca a re-sorteiam, porque ctx.rng e um numpy.random.Generator unico e
mutavel compartilhado por todos os geradores em sequencia (dessincronizar a
RNG entre dois modulos quebraria o determinismo).
"""
from datetime import date, datetime, timedelta

import pandas as pd

from engineering.synthetic.context import SyntheticContext


def _add_hours(dt: datetime, hours: float) -> datetime:
    return dt + timedelta(hours=hours)


def generate_asset_lifecycles(
    asset_master_partial_df: pd.DataFrame, rul_df: pd.DataFrame, ctx: SyntheticContext
) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = ctx.rng
    rules = ctx.rules
    cycle_to_days = rules["cycle_to_calendar_days"]
    hist_range_by_crit = rules["historical_failures_by_criticality"]
    hist_len_min = rules["historical_cycle_length_cycles_min"]
    hist_len_max = rules["historical_cycle_length_cycles_max"]
    gap_min = rules["inter_cycle_gap_days_min"]
    gap_max = rules["inter_cycle_gap_days_max"]
    downtime_ranges = rules["downtime_hours_by_criticality"]
    anomaly_lead_min = rules["anomaly_lead_cycles_min"]
    anomaly_lead_max = rules["anomaly_lead_cycles_max"]

    rul_lookup = rul_df.set_index("unit_number")["rul"].to_dict()

    runs: list[dict] = []
    overrides: list[dict] = []
    counter = 0

    def next_run_id() -> str:
        nonlocal counter
        counter += 1
        return f"RUN-{counter:07d}"

    for _, asset in asset_master_partial_df.iterrows():
        asset_id = asset["asset_id"]
        unit_number = int(asset["cmapss_unit_number"])
        is_train = asset["cmapss_dataset_split"] == "train"
        criticality = asset["criticality"]
        max_cycle = int(asset["cmapss_max_cycle"])
        current_cycle_start_dt = datetime.combine(
            date.fromisoformat(asset["current_cycle_start_date"]), datetime.min.time()
        )
        downtime_min, downtime_max = downtime_ranges[criticality]

        hist_low, hist_high = hist_range_by_crit[criticality]
        n_historical = int(rng.integers(hist_low, hist_high + 1))

        hist_specs = []
        for _ in range(n_historical):
            run_length = int(rng.integers(hist_len_min, hist_len_max + 1))
            repair_hours = float(rng.uniform(downtime_min, downtime_max))
            gap_days = int(rng.integers(gap_min, gap_max + 1))
            hist_specs.append(
                {"run_length_cycles": run_length, "repair_hours": repair_hours, "gap_days": gap_days}
            )

        gap_before_current = int(rng.integers(gap_min, gap_max + 1))

        total_delta = timedelta()
        for spec in hist_specs:
            total_delta += (
                timedelta(days=spec["run_length_cycles"] * cycle_to_days)
                + timedelta(hours=spec["repair_hours"])
                + timedelta(days=spec["gap_days"])
            )
        total_delta += timedelta(days=gap_before_current)

        install_date_dt = current_cycle_start_dt - total_delta

        cursor = install_date_dt
        for i, spec in enumerate(hist_specs):
            run_start = cursor
            failure_date = run_start + timedelta(days=spec["run_length_cycles"] * cycle_to_days)
            run_end = _add_hours(failure_date, spec["repair_hours"])
            anomaly_lead = int(rng.integers(anomaly_lead_min, anomaly_lead_max + 1))
            anomaly_cycle = max(1, spec["run_length_cycles"] - anomaly_lead)

            runs.append(
                {
                    "lifecycle_run_id": next_run_id(),
                    "asset_id": asset_id,
                    "cmapss_unit_number": unit_number,
                    "lifecycle_seq": i + 1,
                    "is_current_lifecycle": False,
                    "run_start_date": run_start.isoformat(),
                    "run_length_cycles": spec["run_length_cycles"],
                    "anomaly_cycle": anomaly_cycle,
                    "failure_cycle": spec["run_length_cycles"],
                    "failure_date": failure_date.isoformat(),
                    "run_end_date": run_end.isoformat(),
                    "is_censored": False,
                    "data_source": "synthetic_history",
                }
            )
            cursor = run_end + timedelta(days=spec["gap_days"])

        lifecycle_seq_current = n_historical + 1
        anomaly_lead = int(rng.integers(anomaly_lead_min, anomaly_lead_max + 1))

        if is_train:
            failure_cycle = max_cycle
            failure_date_current = current_cycle_start_dt + timedelta(days=max_cycle * cycle_to_days)
            repair_hours = float(rng.uniform(downtime_min, downtime_max))
            run_end_current = _add_hours(failure_date_current, repair_hours)
            anomaly_cycle_current = max(1, max_cycle - anomaly_lead)
            is_censored = False
        else:
            rul = rul_lookup.get(unit_number)
            failure_cycle = None
            failure_date_current = None
            run_end_current = None
            is_censored = True
            anomaly_cycle_current = None
            if rul is not None:
                implied_failure_cycle = max_cycle + int(rul)
                candidate = implied_failure_cycle - anomaly_lead
                if 1 <= candidate <= max_cycle:
                    anomaly_cycle_current = candidate

        runs.append(
            {
                "lifecycle_run_id": next_run_id(),
                "asset_id": asset_id,
                "cmapss_unit_number": unit_number,
                "lifecycle_seq": lifecycle_seq_current,
                "is_current_lifecycle": True,
                "run_start_date": current_cycle_start_dt.isoformat(),
                "run_length_cycles": max_cycle,
                "anomaly_cycle": anomaly_cycle_current,
                "failure_cycle": failure_cycle,
                "failure_date": failure_date_current.isoformat() if failure_date_current else None,
                "run_end_date": run_end_current.isoformat() if run_end_current else None,
                "is_censored": is_censored,
                "data_source": "cmapss_anchored",
            }
        )

        overrides.append(
            {
                "asset_id": asset_id,
                "install_date": install_date_dt.date().isoformat(),
                "n_historical_failures": n_historical,
            }
        )

    return pd.DataFrame(runs), pd.DataFrame(overrides)
