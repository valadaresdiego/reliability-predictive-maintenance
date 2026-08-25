"""Contexto compartilhado pelos geradores sintéticos: regras + dados de referência + RNG."""

from dataclasses import dataclass, field

import pandas as pd
import yaml

from engineering.common.config import REFERENCE_DATA_DIR, SYNTHETIC_RULES_PATH


@dataclass
class SyntheticContext:
    rules: dict
    plants: pd.DataFrame
    equipment_types: pd.DataFrame
    order_types: pd.DataFrame
    cost_elements: pd.DataFrame
    rng: "object" = field(repr=False)


def load_context(seed: int | None = None) -> SyntheticContext:
    import numpy as np

    with open(SYNTHETIC_RULES_PATH, encoding="utf-8") as f:
        rules = yaml.safe_load(f)

    resolved_seed = seed if seed is not None else rules["seed"]

    return SyntheticContext(
        rules=rules,
        plants=pd.read_csv(REFERENCE_DATA_DIR / "plants.csv"),
        equipment_types=pd.read_csv(REFERENCE_DATA_DIR / "equipment_types.csv"),
        order_types=pd.read_csv(REFERENCE_DATA_DIR / "order_types.csv"),
        cost_elements=pd.read_csv(REFERENCE_DATA_DIR / "cost_elements.csv"),
        rng=np.random.default_rng(resolved_seed),
    )
