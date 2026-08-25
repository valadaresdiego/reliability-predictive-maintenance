"""Tipagem e combinação dos DataFrames extraídos do C-MAPSS."""

import pandas as pd

_FLOAT_PREFIXES = ("sensor_", "op_setting_")


def enforce_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["unit_number"] = df["unit_number"].astype(int)
    df["time_in_cycles"] = df["time_in_cycles"].astype(int)
    for col in df.columns:
        if col.startswith(_FLOAT_PREFIXES):
            df[col] = df[col].astype(float)
    return df


def combine_cycles(train_df: pd.DataFrame, test_df: pd.DataFrame) -> pd.DataFrame:
    return pd.concat([train_df, test_df], ignore_index=True)


def max_cycle_per_unit(cycles_df: pd.DataFrame, dataset_split: str) -> pd.DataFrame:
    """Retorna o ciclo máximo observado por unit_number, para um split especifico."""
    subset = cycles_df[cycles_df["dataset_split"] == dataset_split]
    return (
        subset.groupby("unit_number")["time_in_cycles"]
        .max()
        .reset_index()
        .rename(columns={"time_in_cycles": "max_cycle"})
    )
