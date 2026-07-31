"""Leitura bruta dos arquivos C-MAPSS (.txt, sem header, sep=espacos)."""
from pathlib import Path

import pandas as pd

CYCLE_COLUMNS = (
    ["unit_number", "time_in_cycles", "op_setting_1", "op_setting_2", "op_setting_3"]
    + [f"sensor_{i:02d}" for i in range(1, 22)]
)


def read_cycles_file(path: Path, dataset_split: str) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"Arquivo C-MAPSS não encontrado: {path}. Veja data/raw/cmapss/README.md "
            "para instruções de download."
        )
    df = pd.read_csv(path, sep=r"\s+", header=None, names=CYCLE_COLUMNS, engine="python")
    if df.shape[1] != len(CYCLE_COLUMNS):
        raise ValueError(
            f"{path.name}: esperado {len(CYCLE_COLUMNS)} colunas, encontrado {df.shape[1]}"
        )
    df["dataset_split"] = dataset_split
    df["source_file_name"] = path.name
    return df


def read_rul_file(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"Arquivo RUL não encontrado: {path}. Veja data/raw/cmapss/README.md "
            "para instruções de download."
        )
    df = pd.read_csv(path, sep=r"\s+", header=None, names=["rul"], engine="python")
    df["unit_number"] = df.index + 1
    df["dataset_split"] = "test"
    return df[["unit_number", "rul", "dataset_split"]]
