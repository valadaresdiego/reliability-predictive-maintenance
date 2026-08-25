"""Gera serie diaria de Producao (raw.production) por ativo, sensivel a downtime de ordens."""

from datetime import date, datetime, timedelta

import pandas as pd

from engineering.synthetic.context import SyntheticContext

_POST_FAILURE_BUFFER_DAYS = 30


def _daily_downtime_hours(day: date, order_start: datetime, order_end: datetime) -> float:
    day_start = datetime.combine(day, datetime.min.time())
    day_end = day_start + timedelta(days=1)
    overlap_start = max(day_start, order_start)
    overlap_end = min(day_end, order_end)
    overlap_hours = (overlap_end - overlap_start).total_seconds() / 3600.0
    return max(0.0, min(24.0, overlap_hours))


def generate_production(
    asset_master_df: pd.DataFrame, maintenance_orders_df: pd.DataFrame, ctx: SyntheticContext
) -> pd.DataFrame:
    rng = ctx.rng
    rules = ctx.rules
    cycle_to_days = rules["cycle_to_calendar_days"]
    baseline_by_criticality = rules["production_baseline_by_criticality"]
    noise_pct = rules["production_noise_pct"]
    weekend_factor = rules["production_weekend_factor"]
    uom = rules["production_uom"]

    orders_by_asset = {
        asset_id: grp.assign(
            actual_start=pd.to_datetime(grp["actual_start"], format="ISO8601"),
            actual_end=pd.to_datetime(grp["actual_end"], format="ISO8601"),
        )
        for asset_id, grp in maintenance_orders_df.groupby("asset_id")
    }

    rows = []
    counter = 0

    def next_production_id() -> str:
        nonlocal counter
        counter += 1
        return f"PRD-{counter:08d}"

    for _, asset in asset_master_df.iterrows():
        asset_id = asset["asset_id"]
        unit_number = int(asset["cmapss_unit_number"])
        plant_code = asset["plant_code"]
        criticality = asset["criticality"]
        install_date = date.fromisoformat(asset["install_date"])
        current_cycle_start_date = date.fromisoformat(asset["current_cycle_start_date"])
        max_cycle = int(asset["cmapss_max_cycle"])

        end_date = current_cycle_start_date + timedelta(days=max_cycle * cycle_to_days + _POST_FAILURE_BUFFER_DAYS)
        asset_orders = orders_by_asset.get(asset_id)
        baseline = baseline_by_criticality[criticality]

        current = install_date
        while current <= end_date:
            is_weekend = current.weekday() >= 5
            noise = 1.0 + float(rng.uniform(-noise_pct, noise_pct))
            planned_volume = baseline * (weekend_factor if is_weekend else 1.0) * noise

            downtime_hours = 0.0
            if asset_orders is not None:
                for _, order in asset_orders.iterrows():
                    downtime_hours += _daily_downtime_hours(current, order["actual_start"], order["actual_end"])
            downtime_hours = min(24.0, downtime_hours)

            produced_volume = planned_volume * max(0.0, 1.0 - downtime_hours / 24.0)

            rows.append(
                {
                    "production_id": next_production_id(),
                    "plant_code": plant_code,
                    "asset_id": asset_id,
                    "production_date": current.isoformat(),
                    "planned_volume": round(planned_volume, 2),
                    "produced_volume": round(produced_volume, 2),
                    "uom": uom,
                    "downtime_hours": round(downtime_hours, 2),
                    "cmapss_unit_number": unit_number,
                }
            )

            current += timedelta(days=1)

    return pd.DataFrame(rows)
