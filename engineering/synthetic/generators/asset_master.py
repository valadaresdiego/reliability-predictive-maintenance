"""Gera o Cadastro de Ativos (raw.asset_master), 1:1 com as units do C-MAPSS."""

from datetime import datetime, timedelta

import pandas as pd

from engineering.synthetic.context import SyntheticContext

_SPLIT_PREFIX = {"train": "TRN", "test": "TST"}
_MANUFACTURERS = ["Turbomach Ind.", "Nortech Rotativos", "Helios Machinery", "Vantage Power Systems"]


def _asset_id(dataset_split: str, unit_number: int) -> str:
    return f"EQ-{_SPLIT_PREFIX[dataset_split]}-{unit_number:04d}"


def generate_asset_master(cycles_df: pd.DataFrame, ctx: SyntheticContext) -> pd.DataFrame:
    max_cycle = (
        cycles_df.groupby(["dataset_split", "unit_number"])["time_in_cycles"]
        .max()
        .reset_index()
        .rename(columns={"time_in_cycles": "max_cycle"})
        .sort_values(["dataset_split", "unit_number"])
        .reset_index(drop=True)
    )

    rng = ctx.rng
    rules = ctx.rules
    n = len(max_cycle)

    equipment_types = ctx.equipment_types.set_index("equipment_type")
    equipment_type_choices = ctx.equipment_types["equipment_type"].tolist()
    plant_choices = ctx.plants["plant_code"].tolist()

    cycle_start_base = datetime.fromisoformat(rules["current_cycle_start_date_start"])
    span_days = rules["current_cycle_start_span_days"]

    rows = []
    for i, row in max_cycle.iterrows():
        equipment_type = rng.choice(equipment_type_choices)
        plant_code = rng.choice(plant_choices)
        base_criticality = equipment_types.loc[equipment_type, "criticality_default"]

        cycle_start_offset_days = int((i / max(n - 1, 1)) * span_days + rng.integers(0, 15))
        current_cycle_start_date = cycle_start_base + timedelta(days=cycle_start_offset_days)

        rows.append(
            {
                "asset_id": _asset_id(row["dataset_split"], row["unit_number"]),
                "cmapss_unit_number": int(row["unit_number"]),
                "cmapss_dataset_split": row["dataset_split"],
                "cmapss_max_cycle": int(row["max_cycle"]),
                "equipment_type": equipment_type,
                "manufacturer": rng.choice(_MANUFACTURERS),
                "model": f"{equipment_type[:3].upper()}-{rng.integers(100, 999)}",
                "serial_number": f"SN{rng.integers(10_000_000, 99_999_999)}",
                "plant_code": plant_code,
                "functional_location": f"{plant_code}-{equipment_type[:4].upper()}-{i + 1:03d}",
                "cost_center": f"CC-{plant_code}-{rng.integers(100, 999)}",
                "criticality": base_criticality,
                "current_cycle_start_date": current_cycle_start_date.date().isoformat(),
                "status": "active",
            }
        )

    return pd.DataFrame(rows)
